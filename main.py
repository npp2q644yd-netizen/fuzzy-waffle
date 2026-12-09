import os, time, json
from collections import defaultdict
import pandas as pd
import requests

ROOTS = ['MCL','GC','MGC','SI','HG','NQ','MNQ','ES']
SYMBOLS = [r+'.v.0' for r in ROOTS]
DATASET = 'GLBX.MDP3'
DELTA = float(os.getenv('DELTA_THRESHOLD','0.20'))
WICK = float(os.getenv('WICK_RATIO','1.4'))
seen = set()

def alert(key, message):
    if key in seen: return
    print(message, flush=True)
    token, chat = os.getenv('TELEGRAM_BOT_TOKEN'), os.getenv('TELEGRAM_CHAT_ID')
    if token and chat:
        r = requests.post(f'https://api.telegram.org/bot{token}/sendMessage',json={'chat_id':chat,'text':message},timeout=15)
        r.raise_for_status()
    seen.add(key)

def bars(df, freq, now):
    # CME-style 17:00 Chicago anchor; DST-aware local clock.
    d = df.tz_convert('America/Chicago')
    b = d.resample(freq, origin='start_day', offset='17h', closed='left', label='right').agg({'open':'first','high':'max','low':'min','close':'last','volume':'sum','buy':'sum','sell':'sum'})
    return b.dropna(subset=['open']).loc[:now.tz_convert('America/Chicago')]

def pivots(b, n=2):
    out=[]
    for i in range(n,len(b)-n):
        w=b.iloc[i-n:i+n+1]; r=b.iloc[i]
        if r.low == w.low.min() and (w.low==r.low).sum()==1: out.append((i,'low',r.low))
        if r.high == w.high.max() and (w.high==r.high).sum()==1: out.append((i,'high',r.high))
    return out

def trend(b):
    p=pivots(b); h=[v for _,k,v in p if k=='high']; l=[v for _,k,v in p if k=='low']
    if len(h)<2 or len(l)<2: return 0
    return 1 if h[-1]>h[-2] and l[-1]>l[-2] else -1 if h[-1]<h[-2] and l[-1]<l[-2] else 0

def sessions(h):
    # Configurable approximation: Chicago clock, overnight / Europe / US.
    groups=defaultdict(list)
    for t,r in h.iterrows():
        s=t-pd.Timedelta(hours=1); hour=s.hour
        name='Asia' if hour>=17 or hour<1 else 'London' if hour<7 else 'New York' if hour<16 else 'break'
        day=(s+pd.Timedelta(hours=7)).date()
        if name!='break': groups[(day,name)].append((t,r.high,r.low))
    out=[]
    for (_,name), rows in groups.items():
        end=rows[-1][0]
        if end.hour not in {'Asia':(1,), 'London':(7,), 'New York':(16,)}[name]: continue
        for k,price in [('high',max(r[1] for r in rows)),('low',min(r[2] for r in rows))]: out.append((end,k,price,name))
    return out

def scan(symbol, df, now):
    h=bars(df,'1h',now); q=bars(df,'15min',now); d=bars(df,'1D',now); f=bars(df,'4h',now)
    if len(h)<25 or len(d)<8 or len(f)<8: return
    # Keep recent setups eligible for later 15m confirmation.
    for t in h.index[-4:]:
        prior=h.loc[h.index<t]; c=h.loc[t]; start=t-pd.Timedelta(hours=1)
        if len(prior)<19: continue
        ff=f.loc[:start]; dd=d.loc[:start]; direction=trend(dd)
        if not direction or trend(ff)!=direction: continue
        long=direction==1; kind='low' if long else 'high'; opp='high' if long else 'low'
        closes=pd.concat([prior.close.tail(19),pd.Series([c.close])]); mid=closes.mean(); sd=closes.std(ddof=0); band=mid-2*sd if long else mid+2*sd
        span=c.high-c.low; body=max(abs(c.close-c.open),span*.05)
        if span<=0: continue
        if long: rejection=c.low<band<c.close and min(c.open,c.close)-c.low>=WICK*body and (c.close-c.low)/span>=.6
        else: rejection=c.high>band>c.close and c.high-max(c.open,c.close)>=WICK*body and (c.high-c.close)/span>=.6
        if not rejection: continue
        levels=[]; p=pivots(ff)
        for i,k,v in p:
            if k!=kind: continue
            earlier=[x for j,kk,x in p if j<i and kk==opp]
            if not earlier: continue
            after=ff.iloc[i+1:]; base=ff.iloc[i]; typical=(ff.high-ff.low).iloc[max(0,i-20):i+1].median()
            if after.empty: continue
            broken=after.close>earlier[-1] if long else after.close<earlier[-1]
            impulse=(after.high.max()-v if long else v-after.low.min())>=2*typical
            if broken.any() and impulse: levels.append((1,v,'4H displacement origin',ff.index[i]))
        ss=sessions(prior)
        levels += [(2,v,name+' '+k,end) for end,k,v,name in ss if k==kind]
        pp=[(i,v) for i,k,v in pivots(prior) if k==kind]
        for (i,a),(j,b) in zip(pp,pp[1:]):
            if abs(a-b)<=abs(b)*.0005: levels.append((3,min(a,b) if long else max(a,b),'Double peak/trough',prior.index[j]))
        def fresh(v,end,k):
            later=prior.loc[prior.index>end]; return later.empty or (later.low.min()>=v if k=='low' else later.high.max()<=v)
        matches=[x for x in levels if fresh(x[1],x[3],kind) and (c.low<x[1]<c.close if long else c.high>x[1]>c.close)]
        if not matches: continue
        rank,v,name,_=min(matches,key=lambda x:(x[0],abs(x[1]-c.close)))
        targets=[x for x in ss if x[1]==opp and fresh(x[2],x[0],opp) and (x[2]>c.high if long else x[2]<c.low)]
        target=min(targets,key=lambda x:abs(x[2]-c.close)) if targets else None
        msg=f'{symbol} {"BULLISH" if long else "BEARISH"} | {t}\nPriority {rank}: {name} @ {v:g}\n1H BB sweep + rejection\nTarget: {target[3]} {target[2]:g}' if target else f'{symbol} {"BULLISH" if long else "BEARISH"} | {t}\nPriority {rank}: {name} @ {v:g}\n1H BB sweep + rejection\nNo unswept session target found'
        key=(symbol,str(t)); alert((*key,'setup'),'SETUP\n'+msg)
        for qt,r in q.loc[(q.index>start)&(q.index<=t+pd.Timedelta(hours=2))].iterrows():
            total=r.buy+r.sell
            if total<=0 or total<.8*r.volume or r.high<=r.low: continue
            delta=(r.buy-r.sell)/total
            near=r.low<=v if long else r.high>=v
            recovery=(r.close-r.low)/(r.high-r.low)>=.65 if long else (r.high-r.close)/(r.high-r.low)>=.65
            if near and recovery and (delta<=-DELTA if long else delta>=DELTA):
                alert((*key,'absorption'),f'15M ABSORPTION CANDIDATE\n{msg}\n15M delta: {delta:.1%} at {qt}\nReview manually; no order placed.'); break

def run(stop=None, status=None, api_key=None):
    import databento as db
    key=api_key or os.environ['DATABENTO_API_KEY']; hist=db.Historical(key=key)
    # Historical minute bars warm up daily structure. Historical entitlement required.
    end=pd.Timestamp.now(tz='UTC').floor('min')-pd.Timedelta(hours=24)
    start=end-pd.Timedelta(days=75)
    history=hist.timeseries.get_range(dataset=DATASET,schema='ohlcv-1m',symbols=SYMBOLS,stype_in='continuous',start=start.isoformat(),end=end.isoformat()).to_df()
    frames={}; active={}; pending=defaultdict(dict)
    for symbol,g in history.groupby('symbol'):
        # Do not mix different delivery contracts in the warm-up.
        iid=int(g.instrument_id.iloc[-1]); g=g[g.instrument_id==iid].copy(); g=g[['open','high','low','close','volume']]; g['buy']=0; g['sell']=0; frames[symbol]=g
        active[symbol]=iid
    live=db.Live(key=key)
    live.subscribe(dataset=DATASET,schema='trades',symbols=SYMBOLS,stype_in='continuous',start=end.isoformat())
    print('Connecting to live trades; replaying recent gap before alerts.',flush=True)
    mapping={}; last_scan={}
    if status: status("Connected; waiting for live trades", None, None)
    for rec in live:
        if stop is not None and stop.is_set():
            live.stop(); return
        if isinstance(rec,db.SymbolMappingMsg):
            mapping[rec.instrument_id]=str(rec.stype_in_symbol); continue
        if not isinstance(rec,db.TradeMsg): continue
        symbol=mapping.get(rec.instrument_id)
        if symbol not in frames: continue
        if active[symbol]!=rec.instrument_id:
            print(f'{symbol}: contract changed; restart with fresh history',flush=True); continue
        ts=pd.Timestamp(rec.ts_event,unit='ns',tz='UTC'); minute=ts.floor('min'); price=rec.price/1e9; size=rec.size
        p=pending[symbol]; old=p.get('minute')
        if old is not None and minute<old: continue
        if old is not None and minute>old:
            frames[symbol].loc[old]=p['bar']; frames[symbol]=frames[symbol].sort_index(); frames[symbol]=frames[symbol].loc[minute-pd.Timedelta(days=80):]
            if minute.floor('15min')!=last_scan.get(symbol) and pd.Timestamp.now(tz='UTC')-ts<pd.Timedelta(minutes=3):
                scan(symbol,frames[symbol],minute); last_scan[symbol]=minute.floor('15min')
        if old!=minute: p['minute']=minute; p['bar']=[price,price,price,price,0,0,0]
        b=p['bar']; b[1]=max(b[1],price); b[2]=min(b[2],price); b[3]=price; b[4]+=size
        if status: status('Receiving trades', symbol, (str(ts), price))
        side=getattr(rec.side, 'value', str(rec.side))
        if side in ('B','Side.BID'): b[5]+=size
        elif side in ('A','Side.ASK'): b[6]+=size

if __name__=='__main__':
    if '--demo' in __import__('sys').argv: alert(('demo',),'TEST ONLY: scanner notification works; no market signal.')
    else: run()

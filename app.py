import os
import threading
from collections import deque
from datetime import datetime, timezone
import streamlit as st
import main

st.set_page_config(page_title='Liquidity Sweep Scanner', layout='wide')

def secret(name):
    try:
        return st.secrets.get(name, os.getenv(name, ''))
    except FileNotFoundError:
        return os.getenv(name, '')

class Scanner:
    def __init__(self):
        self.lock = threading.Lock()
        self.alerts = deque(maxlen=200)
        self.quotes = {}
        self.state = 'Stopped'
        self.stop = threading.Event()
        self.thread = None

    def update(self, state, symbol=None, quote=None):
        with self.lock:
            self.state = state
            if symbol: self.quotes[symbol] = quote

    def start(self, key, token, chat):
        if self.thread and self.thread.is_alive(): return
        self.stop.clear()
        self.update('Loading historical warm-up data')
        def notify(k, msg):
            with self.lock:
                if k in main.seen: return
                main.seen.add(k)
                self.alerts.appendleft((datetime.now(timezone.utc).isoformat(), msg))
            if token and chat:
                try:
                    r = main.requests.post(f'https://api.telegram.org/bot{token}/sendMessage', json={'chat_id':chat,'text':msg}, timeout=15)
                    r.raise_for_status()
                except Exception:
                    with self.lock: self.alerts.appendleft((datetime.now(timezone.utc).isoformat(), 'Telegram delivery failed; check credentials.'))
        def worker():
            main.alert = notify
            try:
                main.run(stop=self.stop, status=self.update, api_key=key)
                self.update('Stopped / feed ended')
            except Exception as exc:
                self.update(f'Feed error ({type(exc).__name__}); check subscription, credentials and hosting logs.')
        self.thread = threading.Thread(target=worker, daemon=True)
        self.thread.start()

@st.cache_resource
def scanner():
    return Scanner()

s = scanner()
st.title('Liquidity Sweep Scanner')
st.caption('CME futures · 1D / 4H / 1H / 15M · Alert only')
key = secret('DATABENTO_API_KEY')
a,b,c = st.columns(3)
if a.button('Start live scanner', disabled=not bool(key)):
    s.start(key, secret('TELEGRAM_BOT_TOKEN'), secret('TELEGRAM_CHAT_ID'))
if b.button('Stop scanner'):
    s.stop.set()
if c.button('Test dashboard alert'):
    with s.lock: s.alerts.appendleft((datetime.now(timezone.utc).isoformat(), 'TEST ONLY — not a market signal'))
if not key: st.warning('Add DATABENTO_API_KEY in Streamlit app secrets to enable live scanning.')
st.caption('Stop takes effect when the feed next yields a record. Keep this app private; its scanner and alerts are shared across sessions.')

@st.fragment(run_every='5s')
def dashboard():
    with s.lock:
        state, quotes, alerts = s.state, dict(s.quotes), list(s.alerts)
    st.subheader('Feed status')
    st.write(state)
    rows=[]
    for root in main.ROOTS:
        q=quotes.get(root+'.v.0')
        age=(datetime.now(timezone.utc)-datetime.fromisoformat(q[0])).total_seconds() if q else None
        rows.append({'Market':root,'Last trade':q[1] if q else None,'Trade time (UTC)':q[0] if q else '—','Status': 'Recent trade' if age is not None and 0<=age<180 else 'Stale / replay' if q else 'Waiting'})
    st.dataframe(rows, hide_index=True, use_container_width=True)
    st.subheader('Strategy alerts')
    if not alerts: st.info('No alerts received yet.')
    for ts,msg in alerts:
        st.caption(ts)
        st.text(msg)

dashboard()
st.caption('Absorption is inferred from actual aggressor-side trade delta and price recovery; order-book replenishment is not measured. Thresholds are provisional.')

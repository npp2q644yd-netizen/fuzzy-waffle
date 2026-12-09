# Liquidity Sweep Scanner — Streamlit

Private alert-only dashboard for MCL, GC, MGC, SI, HG, NQ, MNQ, ES. Uses the existing Databento scanner with daily/4H structure, 1H Bollinger rejection and 15-minute trade delta absorption candidates. No 5-minute analysis or order execution.

## Streamlit Community Cloud
1. Extract this ZIP and upload its files to a private GitHub repository (app.py and main.py at root).
2. Visit https://share.streamlit.io/ and create an app from the repository. Main file: app.py.
3. In Advanced settings / Secrets, enter the following TOML, replacing placeholders. Never commit credentials.

```toml
DATABENTO_API_KEY = "your-key"
TELEGRAM_BOT_TOKEN = "optional-token"
TELEGRAM_CHAT_ID = "optional-chat-id"
```

4. Deploy, open the app, test the dashboard alert, then click Start live scanner. A live CME entitlement and historical data access are required; data charges may apply. Keep app access private.

## Local or Replit
`pip install -r requirements.txt` then `streamlit run app.py`. Use environment variables or a local .streamlit/secrets.toml file.

## Limitations
Cloud apps can sleep/restart; this is not reliable always-on monitoring. Alerts and scanner state are in memory. Feed errors require restart. Stop waits for a feed record. Existing scanner uses approximate session hours and structural rules, trade delta and price recovery (not book replenishment). Contract changes require restart; warm-up may be insufficient for recently rolled contracts. No authenticated feed or historical strategy validation has been performed. Replay trades are shown with timestamps and stale status. No automated trades.

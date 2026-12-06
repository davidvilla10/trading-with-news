"""Un ciclo de ingesta SEC EDGAR para la watchlist (Fase 1, sin LLM).

Uso:  python run_ingest.py            (guarda en SQLite y avisa por Telegram)
      python run_ingest.py --dry-run  (solo imprime, no guarda ni envía)
Pensado para ejecutarse cada 1-2 min (bucle o tarea programada).
"""
import sys
import time
from datetime import datetime, timezone

from twn.config import load_env, load_settings
from twn.db import connect, insert_news
from twn.ingest.edgar import feed_url, fetch, parse_feed
from twn.telegram_bot import send_message

dry = "--dry-run" in sys.argv
cfg, env = load_settings(), load_env()
ua = env.get("SEC_USER_AGENT")
if not ua:
    raise SystemExit("Falta SEC_USER_AGENT en .env (la SEC exige identificarte)")
conn = None if dry else connect()
token, chat = env.get("TELEGRAM_BOT_TOKEN"), env.get("TELEGRAM_CHAT_ID")

for ticker, info in cfg["watchlist"].items():
    try:
        items = parse_feed(fetch(feed_url(info["cik"]), ua))
    except Exception as e:  # una empresa que falla no debe parar el ciclo
        print(f"[{ticker}] error: {e}")
        continue
    for it in items:
        now = datetime.now(timezone.utc).isoformat()
        if dry:
            print(f"[{ticker}] {it['published_at']} {it['title']}")
            continue
        nid = insert_news(conn, source="edgar", external_id=it["external_id"], ticker=ticker,
                          title=it["title"], url=it["url"], published_at=it["published_at"], received_at=now)
        if nid and token and chat:  # solo noticias nuevas
            send_message(token, chat, f"⚪ {ticker} · {it['title']}\n{it['url']}", silent=True)
    time.sleep(0.2)  # cortesía con la SEC (límite ~10 req/s)

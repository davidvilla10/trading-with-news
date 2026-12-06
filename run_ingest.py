"""Ciclo de ingesta SEC EDGAR para la watchlist (Fase 1, sin LLM).

Uso:  python run_ingest.py               un ciclo (guarda y avisa por Telegram)
      python run_ingest.py --dry-run     solo imprime las noticias relevantes; no guarda ni envía
      python run_ingest.py --loop        repite cada ingest.poll_seconds (Ctrl+C para parar)

Solo se tratan como noticia los formularios de ingest.forms (8-K, 6-K...).
La primera ejecución con la base vacía guarda el histórico SIN avisar (seed_silently).
"""
import sys
import time
from datetime import datetime, timezone

from twn.config import load_env, load_settings
from twn.db import connect, insert_news
from twn.ingest.edgar import feed_url, fetch, is_relevant, label_items, parse_feed
from twn.telegram_bot import send_message

dry = "--dry-run" in sys.argv
loop = "--loop" in sys.argv
cfg, env = load_settings(), load_env()
ing = cfg["ingest"]
ua = env.get("SEC_USER_AGENT")
if not ua:
    raise SystemExit("Falta SEC_USER_AGENT en .env (la SEC exige identificarte)")
token, chat = env.get("TELEGRAM_BOT_TOKEN"), env.get("TELEGRAM_CHAT_ID")
conn = None if dry else connect()


def _delay_min(published_iso, received_iso):
    if not published_iso:
        return None
    pub = datetime.fromisoformat(published_iso)
    rec = datetime.fromisoformat(received_iso)
    return max(0.0, (rec - pub).total_seconds() / 60)


def run_cycle(seed: bool) -> int:
    new_total = 0
    for ticker, info in cfg["watchlist"].items():
        try:
            items = parse_feed(fetch(feed_url(info["cik"], count=ing["count"]), ua))
        except Exception as e:  # una empresa que falla no debe parar el ciclo
            print(f"[{ticker}] error: {e}")
            continue
        relevant = [it for it in items if is_relevant(it["form"], ing["forms"])]
        for it in relevant:
            now = datetime.now(timezone.utc).isoformat()
            labels = label_items(it["items"])
            if dry:
                print(f"[{ticker}] {it['published_at']} {it['form']} {','.join(it['items'])} {labels}".rstrip())
                continue
            nid = insert_news(conn, source="edgar", external_id=it["external_id"], ticker=ticker,
                              title=it["title"], url=it["url"], published_at=it["published_at"],
                              received_at=now, form=it["form"], items=",".join(it["items"]))
            if not nid:
                continue
            new_total += 1
            if seed or not (token and chat):
                continue
            d = _delay_min(it["published_at"], now)
            retraso = f" · llegó con {d:.0f} min de retraso" if d is not None else ""
            texto = f"⚪ {ticker} · {it['form']}" + (f" ({labels})" if labels else "") + retraso + f"\n{it['url']}"
            try:
                send_message(token, chat, texto, silent=True)
            except Exception as e:
                print(f"[{ticker}] no se pudo enviar a Telegram: {e}")
        time.sleep(0.2)  # cortesía con la SEC (límite ~10 req/s)
    return new_total


def main():
    seed = False
    if conn is not None and ing.get("seed_silently"):
        seed = conn.execute("SELECT COUNT(*) FROM news").fetchone()[0] == 0
        if seed:
            print("Base vacía: primera pasada silenciosa (se guarda el histórico, sin avisos).")
    n = run_cycle(seed)
    if not dry:
        print(f"{datetime.now():%H:%M:%S} · noticias nuevas guardadas: {n}")
    return n


if __name__ == "__main__":
    if loop and not dry:
        while True:
            try:
                main()
            except Exception as e:
                print(f"error en el ciclo: {e}")
            time.sleep(ing["poll_seconds"])
    else:
        main()

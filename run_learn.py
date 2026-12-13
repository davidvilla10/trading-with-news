"""Aprendizaje diario: evalúa los avisos ya cerrados, actualiza las lecciones del LLM e informa.

Uso:  python run_learn.py              evalúa, guarda y actualiza las lecciones (no envía nada)
      python run_learn.py --send       además envía el informe semanal a tu Telegram
      python run_learn.py --offline    precios solo de data/backtest/prices/<TICKER>.csv

Lee data/shadow/alerts.jsonl y escribe (fuera de Git):
- data/learning/evaluations.jsonl  predicción + resultado de cada aviso (una vez cerrado d1);
- data/learning/lessons.json       el historial resumido que el clasificador recibe en su prompt;
- data/learning/report.txt         el informe, en texto.
Sin look-ahead: solo cuenta lo que ya cerró. Envía solo a TELEGRAM_CHAT_ID, en silencio.
Detalles en twn/learning.py.
"""
import argparse
import re
from datetime import datetime, timedelta, timezone
from html import unescape

from twn.backtest.data import fetch_yahoo, read_bars_csv
from twn.config import ROOT, load_env, load_settings
from twn.learning import (DEFAULT_FAIL_BELOW, EvalStore, lessons_text, save_lessons, update_store,
                          weekly_report_html)
from twn.shadow import BENCH, ShadowLog

p = argparse.ArgumentParser()
p.add_argument("--send", action="store_true", help="envía el informe semanal a Telegram")
p.add_argument("--offline", action="store_true")
args = p.parse_args()

cfg = load_settings()
lc = cfg.get("learning") or {}
min_n = cfg["alerts"]["min_n_reliable"]
learn_dir = ROOT / "data" / "learning"
now = datetime.now(timezone.utc)

records = ShadowLog(ROOT / "data" / "shadow" / "alerts.jsonl").read()
store = EvalStore(learn_dir / "evaluations.jsonl")
hechas = {r["key"] for r in store.read()}
por_evaluar = [r for r in records if r["key"] not in hechas]

bars = {}
if por_evaluar:
    hoy = now.date()
    for ticker in sorted({r["ticker"] for r in por_evaluar} | {BENCH}):
        desde = min((datetime.fromisoformat(r["created_utc"]).date() for r in por_evaluar
                     if r["ticker"] == ticker), default=hoy - timedelta(days=30))
        try:
            if args.offline:
                bars[ticker] = read_bars_csv(ROOT / "data" / "backtest" / "prices" / f"{ticker}.csv")
            else:
                bars[ticker] = fetch_yahoo(ticker, desde - timedelta(days=7), hoy)
        except Exception as e:   # un ticker sin precios no para el resto
            print(f"[{ticker}] sin precios: {type(e).__name__}: {e}")
bench = {b.day: b for b in bars.get(BENCH, [])}
nuevos, pendientes = update_store(por_evaluar, bars, bench, store)
rows = store.read()
print(f"Aprendizaje: {nuevos} avisos evaluados hoy · {len(rows)} en total · {pendientes} pendientes de cierre")

texto = lessons_text(rows, now, min_n, max_examples=int(lc.get("max_examples", 4))) \
    if lc.get("enabled", True) else ""
save_lessons(learn_dir / "lessons.json", texto, now)
print("Lecciones para el clasificador:\n" + (texto or "(todavía ninguna)"))

html = weekly_report_html(rows, now, min_n, float(lc.get("fail_below", DEFAULT_FAIL_BELOW)))
plano = unescape(re.sub(r"<[^>]+>", "", html))
(learn_dir / "report.txt").write_text(plano, encoding="utf-8")
print(plano)

if args.send:
    env = load_env()
    token, chat = env.get("TELEGRAM_BOT_TOKEN"), env.get("TELEGRAM_CHAT_ID")
    if not (token and chat):
        raise SystemExit("Falta TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID: informe no enviado")
    from twn.telegram_bot import send_message
    try:
        send_message(token, chat, html, silent=True, parse_mode="HTML")
        print("Informe semanal enviado")
    except Exception as e:
        raise SystemExit(f"No se pudo enviar el informe: {type(e).__name__}: "
                         f"{str(e).replace(token, '***')}")

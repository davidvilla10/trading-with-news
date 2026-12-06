"""Evalúa los avisos del modo sombra: qué hizo el precio después de cada uno.

Uso:  python run_shadow.py              descarga precios diarios de Yahoo (sin clave) y evalúa
      python run_shadow.py --offline    usa solo data/backtest/prices/<TICKER>.csv

Lee data/shadow/alerts.jsonl (lo escribe `run_ingest.py --dry-run --llm --shadow`).
Los aciertos se miden frente a QQQ (rentabilidad anormal), para que una subida general del
mercado no cuente como acierto, y diciembre (rally de fin de año) se muestra aparte.
No envía nada a Telegram ni escribe en la base de datos. Siempre muestra el N.
"""
import argparse
from datetime import datetime, timedelta, timezone

from twn.backtest.data import fetch_yahoo, read_bars_csv
from twn.config import ROOT, load_settings
from twn.shadow import BENCH, ShadowLog, evaluate_record, summarize_evaluations

p = argparse.ArgumentParser()
p.add_argument("--offline", action="store_true")
args = p.parse_args()

cfg = load_settings()
records = ShadowLog(ROOT / "data" / "shadow" / "alerts.jsonl").read()
if not records:
    raise SystemExit("No hay avisos sombra todavía: ejecuta python run_ingest.py --dry-run --llm --shadow")

hoy = datetime.now(timezone.utc).date()
primero = min(datetime.fromisoformat(r["created_utc"]).date() for r in records)
bars = {}
for ticker in sorted({r["ticker"] for r in records} | {BENCH}):
    desde = min((datetime.fromisoformat(r["created_utc"]).date() for r in records
                 if r["ticker"] == ticker), default=primero)
    try:
        if args.offline:
            bars[ticker] = read_bars_csv(ROOT / "data" / "backtest" / "prices" / f"{ticker}.csv")
        else:
            bars[ticker] = fetch_yahoo(ticker, desde - timedelta(days=7), hoy)
    except Exception as e:   # un ticker sin precios no para el resto
        print(f"[{ticker}] sin precios: {type(e).__name__}: {e}")

bench = {b.day: b for b in bars.get(BENCH, [])}
results, pending = [], 0
for r in records:
    ev = evaluate_record(r, bars.get(r["ticker"], []), bench)
    if ev is None:
        pending += 1
    else:
        results.append(ev)
print("\n".join(summarize_evaluations(results, pending, cfg["alerts"]["min_n_reliable"])))

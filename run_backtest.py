"""Backtest: cómo se movió el precio tras las 8-K/6-K de la watchlist (último año por defecto).

Uso:  python run_backtest.py                 descarga (o usa la caché) y escribe el informe
      python run_backtest.py --refresh       vuelve a descargar presentaciones y precios
      python run_backtest.py --offline       solo caché (data/backtest/), sin red
      python run_backtest.py --days 365 --bench QQQ --train-frac 0.7

No envía nada a Telegram ni escribe en la base de datos. Solo lee SEC_USER_AGENT de .env.
Salida: data/backtest/report.md (informe) y data/backtest/events.csv (una fila por presentación).
"""
import argparse
import csv
from datetime import datetime, timedelta, timezone

from twn.backtest.data import load_filings, load_prices
from twn.backtest.reaction import HORIZONS, analyze_event, event_groups
from twn.backtest.report import build_report
from twn.config import ROOT, load_env, load_settings

p = argparse.ArgumentParser()
p.add_argument("--days", type=int, default=365)
p.add_argument("--bench", default="QQQ")
p.add_argument("--train-frac", type=float, default=0.7)
p.add_argument("--refresh", action="store_true")
p.add_argument("--offline", action="store_true")
args = p.parse_args()

cfg = load_settings()
min_n = cfg["alerts"]["min_n_reliable"]
cache = ROOT / "data" / "backtest"
ua = None if args.offline else load_env().get("SEC_USER_AGENT")

filings = load_filings(cfg["watchlist"], cfg["ingest"]["forms"], ua, cache, args.refresh, args.offline)
end = datetime.now(timezone.utc)
start = end - timedelta(days=args.days)

rango = {"start": start.date(), "end": end.date()}   # Yahoo y la caché siguen a --days
bench_bars = {b.day: b for b in load_prices(args.bench, cache, args.refresh, args.offline, **rango)}
prices, skipped, events = {}, [], []
for ticker in cfg["watchlist"]:
    try:
        prices[ticker] = load_prices(ticker, cache, args.refresh, args.offline, **rango)
    except Exception as e:  # un ticker sin precios no para el resto
        skipped.append(f"{ticker}: sin precios ({type(e).__name__})")

for f in filings:
    t = datetime.fromisoformat(f["published_at"])
    if not (start <= t <= end) or f["ticker"] not in prices:
        continue
    r = analyze_event(t, prices[f["ticker"]], bench_bars)
    if r is None:
        skipped.append(f"{f['ticker']} {f['form']} {f['published_at']}: faltan precios alrededor")
        continue
    events.append({**r, "ticker": f["ticker"], "form": f["form"], "items": f["items"],
                   "t_utc": t.astimezone(timezone.utc).isoformat(),
                   "groups": event_groups(f["form"], f["items"])})

cache.mkdir(parents=True, exist_ok=True)
with open(cache / "events.csv", "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["t_utc", "ticker", "form", "items", "timing", "ref_day", "d0_day",
                *[f"raw_{h}" for h in HORIZONS], *[f"abn_{h}" for h in HORIZONS], "normal_abs", "ratio"])
    for e in sorted(events, key=lambda e: e["t_utc"]):
        w.writerow([e["t_utc"], e["ticker"], e["form"], ",".join(e["items"]), e["timing"],
                    e["ref_day"], e["d0_day"], *[e["raw"][h] for h in HORIZONS],
                    *[e["abn"][h] for h in HORIZONS], e["normal_abs"], e["ratio"]])

report = build_report(events, start=start.date().isoformat(), end=end.date().isoformat(),
                      bench=args.bench, min_n=min_n, train_frac=args.train_frac, skipped=skipped)
(cache / "report.md").write_text(report, encoding="utf-8")
print(report)
print(f"\nInforme: {cache / 'report.md'}  |  Detalle: {cache / 'events.csv'}")

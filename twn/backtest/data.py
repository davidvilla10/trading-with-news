"""Descarga y caché de datos para el backtest: presentaciones SEC y precios diarios.

- Presentaciones: feed Atom de EDGAR (el mismo que la ingesta), con la hora de aceptación real.
- Precios: API pública de gráficos de Yahoo Finance (diario, ajustado por splits, sin clave).
  Si Yahoo no responde, puedes dejar tú un CSV por ticker en data/backtest/prices/<TICKER>.csv
  con columnas date,open,close (fecha de Nueva York, AAAA-MM-DD) y el script lo usará.
"""
from __future__ import annotations

import csv
import json
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from twn.backtest.reaction import Bar
from twn.ingest.edgar import feed_url, fetch as sec_fetch, is_relevant, parse_feed
from twn.ingest.net import RateLimiter, with_retries
from twn.market_hours import NY_TZ

YAHOO_URL = ("https://query1.finance.yahoo.com/v8/finance/chart/{t}"
             "?period1={p1}&period2={p2}&interval=1d")
# Días naturales extra antes del inicio: la "normalidad" de cada evento usa 60 sesiones previas.
WARMUP_DAYS = 120
# Tolerancia al comprobar si la caché cubre el inicio (fines de semana y festivos).
COVER_SLACK_DAYS = 7
YAHOO_LIMITER = RateLimiter(0.5)  # 2 peticiones/s como mucho: margen amplio


def parse_yahoo_chart(payload: str) -> list[Bar]:
    """Convierte la respuesta JSON de Yahoo en barras diarias (fecha de Nueva York)."""
    data = json.loads(payload)
    res = (data.get("chart") or {}).get("result") or []
    if not res:
        err = (data.get("chart") or {}).get("error")
        raise ValueError(f"Yahoo sin datos: {err}")
    r = res[0]
    q = r["indicators"]["quote"][0]
    bars = []
    for ts, o, c in zip(r.get("timestamp") or [], q.get("open") or [], q.get("close") or []):
        if o is None or c is None:
            continue
        d = datetime.fromtimestamp(ts, timezone.utc).astimezone(NY_TZ).date()
        bars.append(Bar(d, float(o), float(c)))
    return dedupe_sorted(bars)


def dedupe_sorted(bars: list[Bar]) -> list[Bar]:
    by_day = {b.day: b for b in bars}
    return [by_day[d] for d in sorted(by_day)]


def _ts(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())


def yahoo_url(ticker: str, start: date, end: date) -> str:
    """URL de Yahoo para [start, end] (fechas), con margen previo para la línea base."""
    return YAHOO_URL.format(t=ticker, p1=_ts(start - timedelta(days=WARMUP_DAYS)),
                            p2=_ts(end + timedelta(days=1)))


def fetch_yahoo(ticker: str, start: date, end: date, *, sleep=time.sleep) -> list[Bar]:
    url = yahoo_url(ticker, start, end)

    def _get() -> str:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read().decode("utf-8", "replace")

    return parse_yahoo_chart(with_retries(_get, limiter=YAHOO_LIMITER, label="Yahoo", sleep=sleep))


def write_bars_csv(path: Path, bars: list[Bar]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "open", "close"])
        for b in bars:
            w.writerow([b.day.isoformat(), f"{b.open:.6f}", f"{b.close:.6f}"])


def read_bars_csv(path: Path) -> list[Bar]:
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return dedupe_sorted([Bar(date.fromisoformat(r["date"][:10]), float(r["open"]), float(r["close"]))
                          for r in rows if r.get("open") and r.get("close")])


def covers(bars: list[Bar], start: date) -> bool:
    """¿La serie empieza a tiempo para medir eventos desde start (con su línea base)?"""
    need = start - timedelta(days=WARMUP_DAYS - COVER_SLACK_DAYS)
    return bool(bars) and bars[0].day <= need


def load_prices(ticker: str, cache_dir: Path, refresh: bool = False, offline: bool = False,
                start: date | None = None, end: date | None = None) -> list[Bar]:
    """Precios de la caché o, si no hay, no cubre start o hay refresh, de Yahoo (se guardan).

    Sin start se pide el último año. Offline usa la caché tal cual aunque sea corta.
    """
    end = end or datetime.now(timezone.utc).date()
    start = start or end - timedelta(days=365)
    path = cache_dir / "prices" / f"{ticker}.csv"
    if path.exists() and not refresh:
        cached = read_bars_csv(path)
        if offline or covers(cached, start):
            return cached
        print(f"[{ticker}] la caché de precios empieza el {cached[0].day if cached else '-'}: "
              f"se descarga desde {start - timedelta(days=WARMUP_DAYS)}")
    elif offline:
        raise FileNotFoundError(f"No hay precios en caché para {ticker}: {path}")
    bars = fetch_yahoo(ticker, start, end)
    write_bars_csv(path, bars)
    return bars


def fetch_filings(watchlist: dict, forms: list[str], user_agent: str, count: int = 100) -> list[dict]:
    """Presentaciones 8-K/6-K de cada empresa. Una empresa que falla no para el resto."""
    out, seen = [], set()
    for ticker, info in watchlist.items():
        for form_type in ("8-K", "6-K"):
            try:
                entries = parse_feed(sec_fetch(feed_url(info["cik"], form_type, count=count), user_agent))
            except Exception as e:
                print(f"[{ticker}] error SEC ({form_type}): {type(e).__name__}: {e}")
                continue
            for it in entries:
                if not is_relevant(it["form"], forms) or not it["published_at"]:
                    continue
                if it["external_id"] in seen:
                    continue
                seen.add(it["external_id"])
                out.append({"ticker": ticker, "form": it["form"], "items": it["items"],
                            "published_at": it["published_at"], "url": it["url"]})
    return out


def load_filings(watchlist: dict, forms: list[str], user_agent: str | None, cache_dir: Path,
                 refresh: bool = False, offline: bool = False) -> list[dict]:
    path = cache_dir / "filings.json"
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    if offline:
        raise FileNotFoundError(f"No hay presentaciones en caché: {path}")
    if not user_agent:
        raise SystemExit("Falta SEC_USER_AGENT en .env (la SEC exige identificarte)")
    filings = fetch_filings(watchlist, forms, user_agent)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(filings, ensure_ascii=False, indent=1), encoding="utf-8")
    return filings

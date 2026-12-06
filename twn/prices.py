"""Precio reciente y volatilidad de un ticker (Yahoo Finance, sin clave).

Una sola petición al gráfico diario de Yahoo (últimos 3 meses) da:
- el último precio conocido y su hora (`meta.regularMarketPrice` / `regularMarketTime`);
- las barras diarias, de las que salen el cierre de referencia y la volatilidad.

Sin look-ahead: el cierre de referencia es el de la última sesión ya cerrada en `now`, y la
volatilidad solo usa sesiones cerradas (la barra del día en curso, parcial, no cuenta).

Ojo: el precio de Yahoo puede llegar con algunos minutos de retraso. Si es más viejo que
`stale_after_s` con el mercado abierto, el snapshot se marca como desfasado.
"""
from __future__ import annotations

import json
import statistics
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone

from twn.backtest.data import YAHOO_LIMITER, parse_yahoo_chart
from twn.backtest.reaction import Bar, reference_index
from twn.ingest.net import with_retries
from twn.market_hours import is_market_open

SNAPSHOT_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{t}?range=3mo&interval=1d"
VOL_SESSIONS = 20          # sesiones para medir la volatilidad diaria
STALE_AFTER_S = 20 * 60    # con mercado abierto, un precio de hace > 20 min se marca desfasado


@dataclass(frozen=True)
class Snapshot:
    ticker: str
    price: float                 # último precio conocido
    price_time_utc: datetime     # hora de ese precio
    ref_close: float             # cierre de la última sesión cerrada (P0, igual que el backtest)
    ref_day: str                 # fecha de esa sesión (Nueva York, ISO)
    vol_daily: float             # mediana de |rentabilidad diaria| en VOL_SESSIONS sesiones cerradas
    vol_n: int                   # sesiones usadas para la volatilidad
    stale: bool                  # precio desfasado con el mercado abierto

    @property
    def move_since_ref(self) -> float:
        return self.price / self.ref_close - 1.0


def daily_vol(bars: list[Bar], n: int = VOL_SESSIONS) -> tuple[float | None, int]:
    """Mediana de |rent. diaria| de las últimas n sesiones (cierre a cierre) y cuántas se usaron."""
    tail = bars[-(n + 1):]
    rets = [abs(b.close / a.close - 1.0) for a, b in zip(tail, tail[1:]) if a.close > 0]
    return (statistics.median(rets) if rets else None), len(rets)


def build_snapshot(ticker: str, payload: str, now_utc: datetime,
                   stale_after_s: float = STALE_AFTER_S) -> Snapshot:
    """Snapshot a partir de la respuesta JSON de Yahoo. ValueError si faltan datos."""
    if now_utc.tzinfo is None:
        raise ValueError("now_utc debe llevar zona horaria")
    meta = ((json.loads(payload).get("chart") or {}).get("result") or [{}])[0].get("meta") or {}
    bars = parse_yahoo_chart(payload)
    i_ref = reference_index(now_utc, bars)
    if i_ref is None:
        raise ValueError(f"{ticker}: no hay ninguna sesión cerrada en los datos")
    closed = bars[: i_ref + 1]
    vol, vol_n = daily_vol(closed)
    if vol is None:
        raise ValueError(f"{ticker}: pocas sesiones para medir la volatilidad")

    price, ts = meta.get("regularMarketPrice"), meta.get("regularMarketTime")
    if price is None or ts is None:   # sin precio en vivo: el último cierre conocido
        price, ptime = bars[-1].close, bars[-1].close_utc
    else:
        ptime = datetime.fromtimestamp(int(ts), timezone.utc)
    if ptime > now_utc:               # nunca usar un precio "del futuro" respecto a now
        ptime = now_utc
    stale = is_market_open(now_utc) and (now_utc - ptime).total_seconds() > stale_after_s
    ref = closed[-1]
    return Snapshot(ticker=ticker, price=float(price), price_time_utc=ptime,
                    ref_close=ref.close, ref_day=ref.day.isoformat(), vol_daily=vol,
                    vol_n=vol_n, stale=stale)


def fetch_snapshot(ticker: str, now_utc: datetime | None = None, *, sleep=time.sleep,
                   opener=urllib.request.urlopen) -> Snapshot:
    """Descarga y construye el snapshot. Reintenta fallos puntuales; el último error se relanza."""
    url = SNAPSHOT_URL.format(t=ticker)

    def _get() -> str:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with opener(req, timeout=20) as r:
            return r.read().decode("utf-8", "replace")

    payload = with_retries(_get, limiter=YAHOO_LIMITER, label="Yahoo", sleep=sleep)
    return build_snapshot(ticker, payload, now_utc or datetime.now(timezone.utc))

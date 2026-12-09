"""Resumen diario al cierre: los avisos sombra de la sesión y qué hizo el precio después.

Lo pidió David (2026-12-08): durante el modo sombra, al cierre de NYSE (22:00 en Madrid,
16:00 en Nueva York; el cambio de hora y los cierres anticipados salen de twn.market_hours)
recibir en Telegram, marcado como 🧪 PRUEBA, cada aviso que el bot habría mandado durante la
sesión regular, con su hora, el precio y la zona de compra sugeridos y el resultado al cierre.

El resultado es hipotético y solo usa lo que pasó **después** del aviso:
- Compra al precio del aviso: cierre del día frente a ese precio, en % y en dólares por
  `notional` invertidos (cifra ilustrativa, no un tamaño de posición: el tamaño lo decides tú).
- Si el aviso daba zona de compra y hay velas de 5 min, si el precio bajó hasta la zona
  después del aviso y, en ese caso, el resultado de comprar en lo alto de la zona.
- Avisos negativos: nunca se sugieren cortos. Solo se dice si la dirección acertó.

No escribe en la base de datos ni cambia el ciclo de ingesta (que sigue sin enviar nada).
"""
from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from html import escape

from twn.backtest.data import YAHOO_LIMITER
from twn.ingest.net import with_retries
from twn.market_hours import MADRID_TZ, NY_TZ, regular_session
from twn.telegram_format import COMPANY_NAMES, DIRECTION, TEST_HEADER, _pct, _usd

TELEGRAM_LIMIT = 4000   # Telegram corta en 4096 caracteres: margen para el HTML
INTRADAY_URL = ("https://query1.finance.yahoo.com/v8/finance/chart/{t}"
                "?period1={p1}&period2={p2}&interval=5m")
BENCH = "QQQ"


@dataclass(frozen=True)
class Candle:
    """Vela intradía (5 min). `start_utc` es la hora de inicio de la vela."""
    start_utc: datetime
    low: float
    close: float


@dataclass(frozen=True)
class DayPrices:
    """Lo que hace falta de un ticker para juzgar los avisos de un día."""
    close: float                     # cierre de la sesión
    candles: tuple[Candle, ...] = ()  # velas de 5 min de la sesión (vacío si no hay)


def session_alerts(records: list[dict], day: date) -> list[dict]:
    """Avisos creados durante la sesión regular de `day` (día de Nueva York), por hora."""
    session = regular_session(day)
    if session is None:
        return []
    open_ny, close_ny = session
    out = [r for r in records
           if open_ny <= datetime.fromisoformat(r["created_utc"]) < close_ny]
    return sorted(out, key=lambda r: r["created_utc"])


def outcome(rec: dict, prices: DayPrices | None, notional: float) -> dict:
    """Resultado hipotético de un aviso con el cierre del día. Sin look-ahead: solo velas
    que empiezan en o después de la hora del aviso cuentan para la zona de compra."""
    rng = rec["range"]
    p = rng["price"]
    out = {"rec": rec, "close": None, "ret": None, "pnl": None, "acierta": None,
           "zone_touched": None, "zone_ret": None, "zone_pnl": None}
    if prices is None or not prices.close or not p:
        return out
    ret = prices.close / p - 1
    out.update(close=prices.close, ret=ret)
    if rng.get("action") == "zona_compra":
        out["pnl"] = notional * ret
    if rec["direction"] == "positive":
        out["acierta"] = ret > 0
    elif rec["direction"] == "negative":
        out["acierta"] = ret < 0
    if rng.get("action") == "zona_compra" and rng.get("entry_high") and prices.candles:
        t = datetime.fromisoformat(rec["created_utc"])
        later = [c for c in prices.candles if c.start_utc >= t]
        if later:
            touched = any(c.low <= rng["entry_high"] for c in later)
            out["zone_touched"] = touched
            if touched:
                out["zone_ret"] = prices.close / rng["entry_high"] - 1
                out["zone_pnl"] = notional * out["zone_ret"]
    return out


def _hora(created_utc: str) -> str:
    return datetime.fromisoformat(created_utc).astimezone(MADRID_TZ).strftime("%H:%M")


def _money(x: float) -> str:
    signo = "+" if x >= 0 else "−"
    return f"{signo}{_usd(abs(x))}"


def _alert_block(i: int, o: dict, notional: float, held: frozenset = frozenset()) -> str:
    rec, rng = o["rec"], o["rec"]["range"]
    emoji, palabra = DIRECTION.get(rec["direction"], ("⚪", rec["direction"]))
    nombre = COMPANY_NAMES.get(rec["ticker"], rec["ticker"])
    lines = [f"<b>{i}. {_hora(rec['created_utc'])} · {emoji} {escape(nombre)} "
             f"({escape(rec['ticker'])})</b> · {palabra}"
             + (" · 📌 en cartera" if rec["ticker"] in held else ""),
             f"📰 {escape(rec['title'][:140])}"]
    a = rng.get("action")
    precio = f"💵 Precio del aviso: {_usd(rng['price'])}"
    if a == "zona_compra":
        precio += (f" · 🛒 zona {_usd(rng['entry_low'])} – {_usd(rng['entry_high'])}"
                   f" · 🛑 stop {_usd(rng['stop'])}")
    elif a == "ya_descontado":
        precio += " · ⏸️ ya descontado, no perseguir"
    elif a == "zona_reducir":
        precio += f" · ✂️ zona para reducir {_usd(rng['reduce_low'])} – {_usd(rng['reduce_high'])}"
    elif a == "sin_accion":
        precio += " · ⏸️ no era de compra (sin cortos)"
    else:
        precio += " · ℹ️ solo información"
    lines.append(precio)

    if o["ret"] is None:
        lines.append("❔ Sin precio de cierre: no se puede juzgar.")
        return "\n".join(lines)
    flecha = "📈" if o["ret"] >= 0 else "📉"
    res = f"{flecha} Cierre {_usd(o['close'])} ({_pct(o['ret'])})"
    if o["pnl"] is not None:
        res += f" → comprando al aviso: <b>{_money(o['pnl'])}</b> por cada {_usd(notional)}"
    elif o["acierta"] is not None:
        res += " → dirección " + ("acertada ✓" if o["acierta"] else "fallida ✗")
    lines.append(res)
    if o["zone_touched"] is True:
        lines.append(f"🛒 Bajó a la zona: comprando a {_usd(rng['entry_high'])}, "
                     f"{_pct(o['zone_ret'])} = <b>{_money(o['zone_pnl'])}</b>")
    elif o["zone_touched"] is False:
        lines.append("🛒 No bajó a la zona de compra después del aviso: no habrías comprado ahí.")
    return "\n".join(lines)


def build_summary(day: date, alerts: list[dict], prices: dict[str, DayPrices | None], *,
                  notional: float, min_n: int, bench: tuple[float, float] | None = None,
                  held: set[str] | frozenset = frozenset()) -> list[str]:
    """Mensajes HTML de Telegram (uno o varios, por el límite de longitud).

    `prices`: ticker -> DayPrices del día. `bench`: (cierre anterior, cierre) de QQQ.
    """
    fecha = day.strftime("%d/%m/%Y")
    head = [TEST_HEADER, "", f"📊 <b>Resumen del cierre · {fecha}</b>",
            "<i>Avisos que el bot habría enviado en la sesión (15:30–22:00 en Madrid) y qué "
            "hizo el precio hasta el cierre. Hipotético: no es una recomendación.</i>"]
    if not alerts:
        return ["\n".join(head + ["", "Hoy no hubo avisos en la sesión. El bot sigue en marcha."])]

    outs = [outcome(r, prices.get(r["ticker"]), notional) for r in alerts]
    blocks = [_alert_block(i, o, notional, frozenset(held)) for i, o in enumerate(outs, 1)]

    compras = [o for o in outs if o["pnl"] is not None]
    dirigidos = [o["acierta"] for o in outs if o["acierta"] is not None]
    zona = [o for o in outs if o["zone_pnl"] is not None]
    fiable = "" if len(outs) >= min_n else " (poco fiable: muestra pequeña)"
    tot = [f"🧾 <b>Balance del día</b> · N={len(outs)} avisos{fiable}"]
    if compras:
        total = sum(o["pnl"] for o in compras)
        ganan = sum(o["pnl"] > 0 for o in compras)
        tot.append(f"Con zona de compra: {len(compras)} · comprando al aviso {_usd(notional)} en cada "
                   f"uno: <b>{_money(total)}</b> ({ganan} de {len(compras)} en positivo)")
    if zona:
        tot.append(f"Comprando solo si bajaba a la zona: {len(zona)} compras, "
                   f"<b>{_money(sum(o['zone_pnl'] for o in zona))}</b>")
    if dirigidos:
        tot.append(f"Dirección acertada al cierre: {sum(dirigidos)} de {len(dirigidos)}")
    if bench:
        tot.append(f"{BENCH} (el mercado) en el día: {_pct(bench[1] / bench[0] - 1)}: "
                   "si todo sube, acertar «positiva» cuesta poco.")
    tot.append("<i>Precios de Yahoo; el cierre de hoy puede variar unos céntimos. "
               "La evaluación frente al mercado, a d1, sigue en el informe diario.</i>")

    msgs, cur = [], "\n".join(head)
    for b in blocks + ["\n".join(tot)]:
        if len(cur) + len(b) + 2 > TELEGRAM_LIMIT:
            msgs.append(cur)
            cur = b
        else:
            cur += "\n\n" + b
    msgs.append(cur)
    return msgs


# --- Precios (Yahoo, sin clave) ------------------------------------------------------------

def parse_intraday(payload: str, day: date) -> DayPrices | None:
    """Velas de 5 min de la sesión de `day` y su cierre (última vela de la sesión)."""
    session = regular_session(day)
    data = json.loads(payload)
    res = (data.get("chart") or {}).get("result") or []
    if not res or session is None:
        return None
    r = res[0]
    q = r["indicators"]["quote"][0]
    open_ny, close_ny = session
    candles = []
    for ts, lo, c in zip(r.get("timestamp") or [], q.get("low") or [], q.get("close") or []):
        if lo is None or c is None:
            continue
        t = datetime.fromtimestamp(ts, timezone.utc)
        if open_ny <= t < close_ny:
            candles.append(Candle(t, float(lo), float(c)))
    if not candles:
        return None
    return DayPrices(close=candles[-1].close, candles=tuple(candles))


def fetch_intraday(ticker: str, day: date) -> DayPrices | None:
    """Velas de 5 min de Yahoo para `day` (Yahoo guarda unos 60 días)."""
    session = regular_session(day)
    if session is None:
        return None
    p1 = int(session[0].timestamp()) - 3600
    p2 = int(session[1].timestamp()) + 3600
    url = INTRADAY_URL.format(t=ticker, p1=p1, p2=p2)

    def _get() -> str:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.read().decode("utf-8", "replace")

    return parse_intraday(with_retries(_get, limiter=YAHOO_LIMITER, label="Yahoo"), day)


def day_prices(ticker: str, day: date, *, intraday_fn=fetch_intraday, daily_fn=None,
               out=print) -> DayPrices | None:
    """Cierre del día (y velas si las hay). Si fallan las velas, usa el cierre diario.

    El cierre oficial sale de la barra diaria cuando existe; las velas solo sirven para ver
    si se tocó la zona de compra. Un ticker sin datos devuelve None y no para el resumen.
    """
    intra = None
    try:
        intra = intraday_fn(ticker, day)
    except Exception as e:
        out(f"[{ticker}] sin velas de 5 min: {type(e).__name__}: {e}")
    close = None
    if daily_fn is not None:
        try:
            bar = next((b for b in daily_fn(ticker, day) if b.day == day), None)
            close = bar.close if bar else None
        except Exception as e:
            out(f"[{ticker}] sin cierre diario: {type(e).__name__}: {e}")
    if close is None and intra is None:
        return None
    if close is None:
        return intra
    return DayPrices(close=close, candles=intra.candles if intra else ())


def daily_bars(ticker: str, day: date):
    """Barras diarias alrededor de `day` (para el cierre oficial y el cierre anterior)."""
    from twn.backtest.data import fetch_yahoo
    return fetch_yahoo(ticker, day - timedelta(days=7), day)


def bench_move(day: date, daily_fn=daily_bars) -> tuple[float, float] | None:
    """(cierre anterior, cierre de `day`) de QQQ, o None si no hay datos."""
    try:
        bars = [b for b in daily_fn(BENCH, day) if b.day <= day]
    except Exception:
        return None
    if len(bars) < 2 or bars[-1].day != day:
        return None
    return bars[-2].close, bars[-1].close


def in_period(day: date, cfg: dict) -> bool:
    """True si el resumen está activo ese día (sección daily_summary de settings.yaml)."""
    ds = cfg.get("daily_summary") or {}
    if not ds.get("enabled", False):
        return False
    until = ds.get("until")
    if until and day > date.fromisoformat(str(until)):
        return False
    since = ds.get("since")
    return not (since and day < date.fromisoformat(str(since)))


def ny_today(now_utc: datetime) -> date:
    return now_utc.astimezone(NY_TZ).date()

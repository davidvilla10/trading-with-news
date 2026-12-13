"""Formato visual de los avisos para Telegram (HTML de Telegram, parse_mode="HTML").

Formato «A», elegido por David el 2026-12-13: corto, tipo semáforo, para leerse en el móvil
de un vistazo. Primera línea = qué hacer (COMPRA POSIBLE, YA DESCONTADO, NEGATIVA...), luego
la noticia, el precio con lo que ya se ha movido, qué hacer con el precio de ahora, el stop,
los niveles para poner alertas en el bróker y cuánto acierta de verdad el bot en noticias así
(twn.learning). Los detalles técnicos (N, grupo) van al final, en pequeño.
Todo texto de terceros (titulares, motivos) se escapa con html.escape.
Los niveles vienen del rango calculado en código (twn.ranges); aquí solo se presentan.
"""
from __future__ import annotations

from html import escape

from twn.universe import EXPLORE, name_of

# Nombre corto de las empresas de la watchlist (solo para mostrar).
COMPANY_NAMES = {t: name_of(t) for t in ("NVDA", "AMD", "AVGO", "TSM", "ASML", "INTC", "MU", "QCOM",
                                          "MSFT", "GOOGL", "META", "AMZN", "AAPL", "TSLA", "PLTR")}
DIRECTION = {"positive": ("🟢", "positiva"), "negative": ("🔴", "negativa"),
             "neutral": ("⚪", "neutral")}
TEST_HEADER = "🧪 <b>PRUEBA</b> · modo sombra · no operar"


def _num(x: float) -> str:
    return f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _usd(x: float) -> str:
    return f"{_num(x)} $"


def _pct(x: float, signo: bool = True) -> str:
    s = f"{x * 100:+.1f}%" if signo else f"{x * 100:.1f}%"
    return s.replace(".", ",")


def _line(label: str, value: str) -> str:
    return f"<b>{label}:</b> {value}"


def conf_word(conf: float | None) -> str | None:
    if conf is None:
        return None
    return "alta" if conf >= 0.85 else "media" if conf >= 0.7 else "baja"


def broker_alerts(rec: dict) -> list[tuple[str, float, str]]:
    """Niveles para poner alertas de precio en el bróker: (qué, nivel, cuándo).

    Solo largos: «venta» es vender lo que se tiene (stop u objetivo), nunca un corto.
    """
    r = rec["range"]
    a = r.get("action")
    if a == "zona_compra":
        out = [("Compra", r["entry_low"], "si baja a")]
        if r.get("stop") is not None:
            out.append(("Venta (stop)", r["stop"], "si cae a"))
        out.append(("Venta (objetivo)", r["no_chase_above"], "si sube a"))
        return out
    if a == "ya_descontado":
        return [("Compra", r["no_chase_above"], "si vuelve a bajar a")]
    if a == "zona_reducir":
        return [("Venta (reducir)", r["reduce_high"], "si sube a"),
                ("Venta (stop)", r["reduce_low"], "si cae a")]
    return []


def _headline(rec: dict) -> str:
    r, ticker = rec["range"], rec["ticker"]
    quien = f"{escape(name_of(ticker))} ({escape(ticker)})"
    a = r.get("action")
    if a == "zona_compra":
        return f"🟢 <b>COMPRA POSIBLE · {quien}</b>"
    if a == "ya_descontado":
        return f"🟡 <b>YA HA SUBIDO · {quien}</b>"
    if a == "zona_reducir":
        return f"🔴 <b>NOTICIA NEGATIVA · {quien}</b> · tienes posición"
    if a == "sin_accion":
        return f"🔴 <b>NOTICIA NEGATIVA · {quien}</b>"
    emoji, palabra = DIRECTION.get(rec.get("direction"), ("⚪", ""))
    return f"{emoji} <b>INFORMACIÓN · {quien}</b>" + (f" · {palabra}" if palabra else "")


def format_alert_html(rec: dict, min_n: int, *, test: bool = True, badge: str | None = None) -> str:
    """Aviso en HTML de Telegram (formato A) a partir de un registro del modo sombra.

    `badge`: línea de acierto real del bot en ese tipo de noticia (twn.learning.Calibration.badge).
    """
    r = rec["range"]
    out = [TEST_HEADER, ""] if test else []
    if rec.get("explore"):
        sector = EXPLORE.get(rec["ticker"], ("", "", []))[1]
        out.append(f"🔭 <b>Fuera de tu lista</b> · NASDAQ-100{' · ' + escape(sector) if sector else ''}")
    out.append(_headline(rec))
    # Algo más extensa (pedido por David): titular hasta 280 caracteres y por qué importa.
    noticia = f"📰 <b>NOTICIA:</b> {escape(rec['title'][:280])}"
    if rec.get("url"):
        noticia += f' · <a href="{escape(rec["url"], quote=True)}">abrir</a>'
    out.append(noticia)
    if rec.get("reason"):
        out.append(f"💡 <b>Por qué importa:</b> {escape(rec['reason'])}")

    out.append(f"💵 {_usd(r['price'])} (ya se ha movido {_pct(r['moved'])} hoy) · lo normal tras "
               f"algo así: ±{_pct(r['typical'], False)}")
    a = r.get("action")
    if a == "zona_compra":
        out.append(f"👉 <b>Se puede entrar ya, hasta {_usd(r['entry_high'])}</b> · mejor si baja a "
                   f"{_usd(r['entry_low'])}")
        out.append(f"🛑 Stop {_usd(r['stop'])} ({_pct(r['stop'] / r['price'] - 1)})")
        if r.get("stop_in_noise"):
            out.append("<i>⚠️ El stop está dentro del movimiento normal: puede saltar sin que la "
                       "noticia falle.</i>")
    elif a == "ya_descontado":
        out.append(f"⏸️ <b>Ya ha subido demasiado: no perseguir</b> (techo de lo normal "
                   f"{_usd(r['no_chase_above'])})")
    elif a == "zona_reducir":
        out.append(f"✂️ <b>Si quieres reducir: entre {_usd(r['reduce_low'])} y "
                   f"{_usd(r['reduce_high'])}</b>")
    elif a == "sin_accion":
        out.append("⏸️ No tienes posición: nada que hacer (los cortos están bloqueados)")
    else:
        out.append("ℹ️ Solo información")
    if r.get("stale"):
        out.append("⚠️ <i>Precio desfasado: compruébalo en tu bróker.</i>")

    alertas = broker_alerts(rec)
    if alertas:
        out.append("🚨 <b>Alertas para tu bróker</b>")
        for que, nivel, cuando in alertas:
            extra = " (ahí la noticia ya suele estar descontada)" if que == "Venta (objetivo)" else ""
            out.append(f" · {que}: {cuando} {_num(nivel)}{extra}")

    conf = conf_word(rec.get("confidence"))
    final = " · ".join(x for x in (badge, f"confianza {conf}" if conf else None) if x)
    if final:
        out.append(final)

    # Detalles técnicos, compactos y al final. Siempre con N.
    if r.get("typical_from") == "historico":
        base = f"histórico «{escape(r.get('group') or '')}»"
    else:
        base = "movimiento propio del valor en días con noticia"
    fiable = "" if r.get("n", 0) >= min_n and r.get("reliable", True) else " · poco fiable"
    tipo = f"{escape(rec['event_type'])} · " if rec.get("event_type") else ""
    out.append(f"<i>{tipo}N={r.get('n', 0)} · {base}{fiable} · orientativo, la decisión es tuya</i>")
    return "\n".join(out)

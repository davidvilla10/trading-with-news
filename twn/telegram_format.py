"""Formato visual de los avisos para Telegram (HTML de Telegram, parse_mode="HTML").

Pensado para leerse en el móvil de un vistazo: una etiqueta en negrita por línea
(Empresa, Noticia, Precio, Zona de compra...) y los detalles técnicos (N, grupo) al final,
en pequeño. Todo texto de terceros (titulares, motivos) se escapa con html.escape.
Los niveles vienen del rango calculado en código (twn.ranges); aquí solo se presentan.
"""
from __future__ import annotations

from html import escape

# Nombre corto de las empresas de la watchlist (solo para mostrar).
COMPANY_NAMES = {
    "NVDA": "Nvidia", "AMD": "AMD", "AVGO": "Broadcom", "TSM": "TSMC", "ASML": "ASML",
    "INTC": "Intel", "MU": "Micron", "QCOM": "Qualcomm", "MSFT": "Microsoft",
    "GOOGL": "Alphabet (Google)", "META": "Meta", "AMZN": "Amazon", "AAPL": "Apple",
    "TSLA": "Tesla", "PLTR": "Palantir",
}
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


def format_alert_html(rec: dict, min_n: int, *, test: bool = True) -> str:
    """Aviso en HTML de Telegram a partir de un registro del modo sombra (twn.shadow)."""
    r = rec["range"]
    ticker = rec["ticker"]
    emoji, palabra = DIRECTION.get(rec["direction"], ("⚪", rec["direction"]))
    nombre = COMPANY_NAMES.get(ticker, ticker)
    out = [TEST_HEADER, ""] if test else []
    out.append(f"{emoji} <b>{escape(nombre)} ({escape(ticker)})</b> · noticia {palabra}")
    out.append("")

    noticia = escape(rec["title"][:160])
    if rec.get("url"):
        noticia += f' · <a href="{escape(rec["url"], quote=True)}">abrir</a>'
    out.append(_line("📰 Noticia", noticia))
    if rec.get("reason"):
        out.append(_line("💡 Por qué importa", escape(rec["reason"])))
    tipo = escape(rec["event_type"]) if rec.get("event_type") else None
    conf = f"{rec['confidence'] * 100:.0f}%" if rec.get("confidence") is not None else None
    extra = " · ".join(x for x in (f"tipo {tipo}" if tipo else None,
                                   f"confianza {conf}" if conf else None) if x)
    if extra:
        out.append(_line("🏷️ Clasificación", extra))
    out.append("")

    out.append(_line("💵 Precio", f"{_usd(r['price'])} ({_pct(r['moved'])} desde el cierre "
                                   f"{_usd(r['ref_close'])})"))
    out.append(_line("📏 Movimiento típico", f"±{_pct(r['typical'], False)} → "
                                            f"{_usd(r['typical_low'])} a {_usd(r['typical_high'])}"))
    a = r["action"]
    if a == "zona_compra":
        out.append(_line("🛒 Zona de compra", f"{_usd(r['entry_low'])} – {_usd(r['entry_high'])}"))
        out.append(_line("🚫 No perseguir por encima de", _usd(r["no_chase_above"])))
        stop = _line("🛑 Stop", f"{_usd(r['stop'])} ({_pct(r['stop'] / r['price'] - 1)})")
        if r.get("stop_in_noise"):
            stop += "\n⚠️ <i>El stop está dentro del movimiento normal: puede saltar sin que la noticia falle.</i>"
        out.append(stop)
    elif a == "ya_descontado":
        out.append(_line("⏸️ Qué hacer", f"ya se movió más de lo típico: no perseguir por encima de "
                                          f"{_usd(r['no_chase_above'])}"))
    elif a == "zona_reducir":
        out.append(_line("✂️ Si tienes posición, zona para reducir",
                         f"{_usd(r['reduce_low'])} – {_usd(r['reduce_high'])}"))
    elif a == "sin_accion":
        out.append(_line("⏸️ Qué hacer", "nada (no tienes posición y los cortos están bloqueados)"))
    else:
        out.append(_line("ℹ️ Qué hacer", "solo información"))
    if r.get("stale"):
        out.append("⚠️ <i>Precio desfasado: compruébalo en tu bróker.</i>")

    # Detalles técnicos, compactos y al final. Siempre con N.
    if r.get("typical_from") == "historico":
        base = f"histórico «{escape(r.get('group') or '')}»"
    else:
        base = "movimiento propio del valor en días con noticia"
    fiable = "" if r.get("n", 0) >= min_n and r.get("reliable", True) else " · poco fiable"
    out.append("")
    out.append(f"<i>N={r.get('n', 0)} · {base}{fiable} · orientativo, la decisión es tuya</i>")
    return "\n".join(out)

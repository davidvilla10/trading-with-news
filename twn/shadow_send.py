"""Miniensayo: enviar a Telegram unos pocos avisos sombra ya guardados, marcados como PRUEBA.

Lo pidió David de forma explícita para ver cómo llegan los avisos a su chat. No cambia el ciclo
de ingesta (que sigue en modo sombra, sin enviar): solo lee data/shadow/alerts.jsonl y manda,
como mucho, MAX_SEND avisos a TELEGRAM_CHAT_ID (el único chat autorizado). No escribe en la base
de datos. El token nunca se imprime: los errores se redactan.
"""
from __future__ import annotations

from datetime import date, datetime

import re

from twn.market_hours import MADRID_TZ
from twn.telegram_format import TEST_HEADER, format_alert_html

MAX_SEND = 5   # tope duro del ensayo, aunque se pida más
FOOTER = "<i>Ensayo: copia de prueba del modo sombra, no es un aviso en vivo.</i>"


def pick_recent(records: list[dict], n: int, day: date | None = None) -> list[dict]:
    """Los n avisos más recientes (de `day`, fecha de Madrid, si se indica)."""
    n = max(0, min(n, MAX_SEND))
    if day is not None:
        records = [r for r in records
                   if datetime.fromisoformat(r["created_utc"]).astimezone(MADRID_TZ).date() == day]
    return sorted(records, key=lambda r: r["created_utc"], reverse=True)[:n]


def trial_text(rec: dict, min_n: int) -> str:
    """Aviso en HTML de Telegram, siempre marcado como PRUEBA."""
    texto = format_alert_html(rec, min_n, test=True)
    assert texto.startswith(TEST_HEADER)
    return f"{texto}\n{FOOTER}"


def plain(html_text: str) -> str:
    """Versión sin etiquetas para verla en la consola (--print)."""
    from html import unescape
    return unescape(re.sub(r"<[^>]+>", "", html_text))


def send_sample(records: list[dict], *, n: int, token: str, chat_id: str, min_n: int,
                send_fn, day: date | None = None, out=print) -> int:
    """Envía hasta n avisos (máx. MAX_SEND) en silencio. Un fallo no para el resto. Devuelve enviados."""
    if not token or not chat_id:
        raise ValueError("Falta TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID en .env")
    enviados = 0
    for rec in pick_recent(records, n, day):
        try:
            send_fn(token, chat_id, trial_text(rec, min_n), silent=True, parse_mode="HTML")
            enviados += 1
            out(f"[{rec['ticker']}] enviado: {rec['title'][:70]}")
        except Exception as e:
            out(f"[{rec['ticker']}] no se pudo enviar: {type(e).__name__}: "
                f"{str(e).replace(token, '***')}")
    return enviados

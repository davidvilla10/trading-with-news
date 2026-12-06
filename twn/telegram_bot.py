"""Envío por Telegram (Bot API vía urllib, sin dependencias). Solo tu chat ID."""
from __future__ import annotations
import json
import urllib.parse
import urllib.request


def send_message(token: str, chat_id: str, text: str, *, silent: bool = False,
                 thread_id: int | None = None, timeout: int = 15,
                 parse_mode: str | None = None) -> dict:
    params = {"chat_id": chat_id, "text": text, "disable_notification": str(silent).lower()}
    if parse_mode:   # "HTML": negritas y enlaces (el texto de terceros debe ir escapado)
        params["parse_mode"] = parse_mode
        params["disable_web_page_preview"] = "true"
    if thread_id is not None:
        params["message_thread_id"] = str(thread_id)
    data = urllib.parse.urlencode(params).encode()
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=timeout) as r:
        return json.loads(r.read().decode())


def is_authorized(update: dict, allowed_chat_id: str) -> bool:
    """Solo se atiende al chat autorizado. Cualquier otro se ignora en silencio."""
    msg = update.get("message") or update.get("callback_query", {}).get("message") or {}
    return str(msg.get("chat", {}).get("id")) == str(allowed_chat_id)

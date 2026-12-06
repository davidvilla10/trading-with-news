"""Ingesta de noticias de empresa de Finnhub (plan gratuito: 60 llamadas/min).

Endpoint: /company-news?symbol=&from=&to=&token=
El token NUNCA debe aparecer en logs ni mensajes: se redacta en los errores.
"""
from __future__ import annotations
import json
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

BASE = "https://finnhub.io/api/v1/company-news"


def news_url(symbol: str, token: str, today: datetime | None = None, lookback_days: int = 1) -> str:
    today = today or datetime.now(timezone.utc)
    q = urllib.parse.urlencode({
        "symbol": symbol,
        "from": (today - timedelta(days=lookback_days)).date().isoformat(),
        "to": today.date().isoformat(),
        "token": token,
    })
    return f"{BASE}?{q}"


def parse_news(json_text: str) -> list[dict]:
    """Devuelve [{external_id, title, summary, url, publisher, published_at(UTC ISO)}, ...]. Tolerante."""
    data = json.loads(json_text)
    if not isinstance(data, list):
        return []
    out = []
    for n in data:
        title = (n.get("headline") or "").strip()
        if not title:
            continue
        ts = n.get("datetime")
        published = (datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
                     if isinstance(ts, (int, float)) and ts > 0 else None)
        ext = str(n.get("id") or n.get("url") or title)
        out.append({"external_id": ext, "title": title,
                    "summary": (n.get("summary") or "").strip(),
                    "url": n.get("url"), "publisher": n.get("source"),
                    "published_at": published})
    return out


def keyword_hits(text: str, keywords: list[str]) -> list[str]:
    """Palabras clave presentes como palabra completa (admite plural/-ed/-ing). Insensible a mayúsculas."""
    hits = []
    for kw in keywords:
        if re.search(rf"\b{re.escape(kw)}(s|es|ed|ing)?\b", text or "", flags=re.IGNORECASE):
            hits.append(kw)
    return hits


def fetch(url: str, timeout: int = 15) -> str:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def redact(msg: str, token: str) -> str:
    return msg.replace(token, "***") if token else msg

"""Ingesta de noticias de empresa de Finnhub (plan gratuito: 60 llamadas/min).

Endpoint: /company-news?symbol=&from=&to=
La clave viaja en la cabecera X-Finnhub-Token (documentada por Finnhub), no en la URL:
así no acaba en logs de proxys ni en mensajes de error. Aun así se redacta en los errores.
"""
from __future__ import annotations
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from twn.ingest.net import RateLimiter, with_retries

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


def to_raw(item: dict) -> dict:
    """Inversa de parse_news para guardar titulares como fixture (formato de la API)."""
    ts = (int(datetime.fromisoformat(item["published_at"]).timestamp())
          if item.get("published_at") else 0)
    return {"id": item["external_id"], "headline": item["title"], "summary": item.get("summary", ""),
            "url": item.get("url"), "source": item.get("publisher"), "datetime": ts}


def keyword_hits(text: str, keywords: list[str]) -> list[str]:
    """Palabras clave presentes como palabra completa (admite plural/-ed/-ing). Insensible a mayúsculas."""
    hits = []
    for kw in keywords:
        if re.search(rf"\b{re.escape(kw)}(s|es|ed|ing)?\b", text or "", flags=re.IGNORECASE):
            hits.append(kw)
    return hits


# Plan gratuito: 60 llamadas/min → 1 s entre peticiones, reintentos incluidos.
FINNHUB_LIMITER = RateLimiter(1.0)
_DEFAULT = object()


class FinnhubError(Exception):
    """Error final de Finnhub con el mensaje ya redactado (sin el token)."""


# User-Agent identificable: algunos cortafuegos y CDN frenan o retienen el genérico
# "Python-urllib/x.y". La SEC ya lo recibía (por eso funcionaba) y Finnhub no.
USER_AGENT = "trading-with-news/1.0 (+https://github.com/davidvilla10/trading-with-news)"


def _token_of(url: str) -> str:
    return (urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("token") or [""])[0]


def build_request(url: str) -> urllib.request.Request:
    """Quita el token de la URL y lo manda en la cabecera X-Finnhub-Token, con UA propio."""
    parts = urllib.parse.urlsplit(url)
    pares = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    token = next((v for k, v in pares if k == "token"), "")
    limpia = urllib.parse.urlunsplit(parts._replace(
        query=urllib.parse.urlencode([(k, v) for k, v in pares if k != "token"])))
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if token:
        headers["X-Finnhub-Token"] = token
    return urllib.request.Request(limpia, headers=headers)


def fetch(url: str, timeout: int = 15, *, attempts: int = 3, base_delay_s: float = 1.0,
          limiter=_DEFAULT, sleep=time.sleep) -> str:
    """Descarga con reintentos ante fallos puntuales (DNS, timeout, 429/5xx).

    Si al final falla, lanza FinnhubError con el token redactado y sin encadenar la
    excepción original (que puede llevar la URL completa con el token).
    """
    limiter = FINNHUB_LIMITER if limiter is _DEFAULT else limiter
    token = _token_of(url)

    req = build_request(url)

    def _get() -> str:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")

    try:
        return with_retries(_get, attempts=attempts, base_delay_s=base_delay_s, limiter=limiter,
                            label="Finnhub", describe=lambda e: redact(str(e), token), sleep=sleep)
    except Exception as e:
        msg = redact(f"{type(e).__name__}: {e}", token)
        raise FinnhubError(msg) from None


def redact(msg: str, token: str) -> str:
    return msg.replace(token, "***") if token else msg

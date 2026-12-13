"""Texto de una presentación de la SEC (8-K/6-K) para que el LLM la clasifique.

Hasta ahora las 8-K salían con dirección neutral porque solo se conocían los números de Item.
Aquí se abre el índice de la presentación, se busca el comunicado adjunto (EX-99.1, o el
primer EX-99) y, si no lo hay, el documento principal, y se devuelve un extracto en texto plano.
Sin dependencias nuevas: expresiones regulares y html.unescape.
Un fallo devuelve "" y quien llama sigue como antes (dirección neutral).
"""
from __future__ import annotations

import re
from html import unescape
from urllib.parse import urljoin

SEC_ROOT = "https://www.sec.gov"

_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.IGNORECASE | re.DOTALL)
_HREF = re.compile(r'href="([^"]+\.(?:htm|html|txt))"', re.IGNORECASE)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.IGNORECASE | re.DOTALL)


def _cells(row: str) -> list[str]:
    return [" ".join(unescape(re.sub(r"<[^>]+>", " ", c)).split()) for c in _CELL.findall(row)]


def document_url(index_html: str, index_url: str) -> str | None:
    """URL del comunicado (EX-99.1 > otro EX-99 > documento principal 8-K/6-K) en el índice."""
    candidatos: list[tuple[int, str]] = []
    for row in _ROW.findall(index_html or ""):
        m = _HREF.search(row)
        if not m:
            continue
        tipo = next((c.upper() for c in _cells(row) if re.fullmatch(r"(EX-\d+(\.\d+)?|8-K|6-K)(/A)?", c.upper())), "")
        href = m.group(1)
        if "/ix?doc=" in href:   # visor iXBRL: el documento real va detrás de doc=
            href = href.split("/ix?doc=", 1)[1]
        if tipo == "EX-99.1":
            candidatos.append((0, href))
        elif tipo.startswith("EX-99"):
            candidatos.append((1, href))
        elif tipo.startswith(("8-K", "6-K")):
            candidatos.append((2, href))
    if not candidatos:
        return None
    href = min(candidatos, key=lambda c: c[0])[1]
    return urljoin(index_url or SEC_ROOT, href)


def html_to_text(html: str) -> str:
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html or "", flags=re.IGNORECASE | re.DOTALL)
    t = re.sub(r"<[^>]+>", " ", t)
    return " ".join(unescape(t).replace("\xa0", " ").split())


def filing_excerpt(index_url: str | None, fetch_fn, max_chars: int = 1500) -> str:
    """Extracto del comunicado de la presentación. `fetch_fn(url) -> str`. "" si algo falla."""
    if not index_url:
        return ""
    try:
        doc = document_url(fetch_fn(index_url), index_url)
        if not doc:
            return ""
        return html_to_text(fetch_fn(doc))[:max_chars]
    except Exception:
        return ""

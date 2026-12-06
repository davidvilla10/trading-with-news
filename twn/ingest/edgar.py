"""Ingesta SEC EDGAR (feed Atom por empresa). Gratis, casi en directo.

SEC exige un User-Agent identificable (SEC_USER_AGENT en .env) y máx. ~10 req/s.
"""
from __future__ import annotations
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

from twn.ingest.net import RateLimiter, with_retries

NS = {"a": "http://www.w3.org/2005/Atom"}
BASE = "https://www.sec.gov/cgi-bin/browse-edgar"


def feed_url(cik: int, form_type: str = "", count: int = 20) -> str:
    return (f"{BASE}?action=getcompany&CIK={int(cik):010d}&type={form_type}"
            f"&dateb=&owner=include&count={count}&output=atom")


def parse_feed(xml_text: str) -> list[dict]:
    """Devuelve [{external_id, title, url, published_at(UTC ISO), form}, ...]."""
    root = ET.fromstring(xml_text)
    out = []
    for e in root.findall("a:entry", NS):
        title = (e.findtext("a:title", default="", namespaces=NS) or "").strip()
        link = e.find("a:link", NS)
        url = link.get("href") if link is not None else None
        updated = (e.findtext("a:updated", default="", namespaces=NS) or "").strip()
        ext_id = (e.findtext("a:id", default="", namespaces=NS) or url or title).strip()
        form = title.split(" - ")[0].strip() if " - " in title else ""
        summary = e.findtext("a:summary", default="", namespaces=NS) or ""
        out.append({"external_id": ext_id, "title": title, "url": url,
                    "published_at": _to_utc_iso(updated), "form": form,
                    "items": extract_items(summary)})
    return out


def _to_utc_iso(s: str) -> str | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(re.sub(r"Z$", "+00:00", s)).astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


# Máx. ~10 req/s según la SEC: 0.15 s entre peticiones (≈6,7/s) deja margen. Incluye reintentos.
SEC_LIMITER = RateLimiter(0.15)
_DEFAULT = object()


def fetch(url: str, user_agent: str, timeout: int = 15, *, attempts: int = 3,
          base_delay_s: float = 1.0, limiter=_DEFAULT, sleep=time.sleep) -> str:
    """Descarga con reintentos ante fallos puntuales (DNS, timeout, 429/5xx)."""
    limiter = SEC_LIMITER if limiter is _DEFAULT else limiter

    def _get() -> str:
        req = urllib.request.Request(url, headers={"User-Agent": user_agent})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")

    return with_retries(_get, attempts=attempts, base_delay_s=base_delay_s,
                        limiter=limiter, label="SEC", sleep=sleep)


# Etiquetas orientativas de los "Items" de un 8-K (no sustituyen al clasificador LLM).
ITEM_LABELS = {
    "1.01": "acuerdo material", "1.02": "fin de acuerdo", "1.05": "ciberincidente",
    "2.01": "adquisición/venta de activos", "2.02": "resultados", "2.03": "deuda/obligación",
    "2.05": "reestructuración", "3.02": "venta de acciones no registrada",
    "5.02": "cambios en directivos", "5.07": "votaciones de accionistas",
    "7.01": "comunicado Reg FD", "8.01": "otros eventos", "9.01": "anexos",
}


def extract_items(summary_html: str) -> list[str]:
    """Extrae los números de Item (p. ej. '2.02') del resumen de una entrada. Tolerante a formato."""
    return sorted(set(re.findall(r"Item\s+(\d\.\d{2})", summary_html or "")))


def label_items(items: list[str]) -> str:
    labels = [ITEM_LABELS[i] for i in items if i in ITEM_LABELS and i != "9.01"]
    return ", ".join(labels)


def is_relevant(form: str, allowed: list[str]) -> bool:
    return form in set(allowed)


def is_recent(published_iso: str | None, max_age_days: float | None,
              now: datetime | None = None) -> bool:
    """True si la presentación tiene como mucho `max_age_days` días.

    Sin límite configurado (None o 0) todo vale. Sin fecha se conserva: es mejor revisar
    una presentación de más que perder una nueva por un feed mal formado.
    """
    if not max_age_days or not published_iso:
        return True
    try:
        pub = datetime.fromisoformat(published_iso)
    except ValueError:
        return True
    if pub.tzinfo is None:
        pub = pub.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    return now - pub <= timedelta(days=max_age_days)

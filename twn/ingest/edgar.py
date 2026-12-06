"""Ingesta SEC EDGAR (feed Atom por empresa). Gratis, casi en directo.

SEC exige un User-Agent identificable (SEC_USER_AGENT en .env) y máx. ~10 req/s.
"""
from __future__ import annotations
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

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
        out.append({"external_id": ext_id, "title": title, "url": url,
                    "published_at": _to_utc_iso(updated), "form": form})
    return out


def _to_utc_iso(s: str) -> str | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(re.sub(r"Z$", "+00:00", s)).astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


def fetch(url: str, user_agent: str, timeout: int = 15) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": user_agent})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")

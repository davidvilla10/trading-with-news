"""Prefiltro barato por código: descarta lo claramente genérico antes de gastar en el LLM.

Dos pasos, en este orden:
1. Titulares genéricos (listas de "N acciones", consejos de compra, opinión, cripto, dividendos...).
2. La noticia tiene que nombrar a la empresa (ticker o alias) en el titular o en el resumen:
   Finnhub mete en el feed de NVDA artículos que solo mencionan a Nvidia de pasada o nada.

No decide si una noticia es buena o mala; solo quita ruido. Ante la duda, deja pasar.
"""
from __future__ import annotations
import re
from dataclasses import dataclass

# Alias por ticker (minúsculas). El ticker en mayúsculas también cuenta como mención.
ALIASES: dict[str, list[str]] = {
    "NVDA": ["nvidia", "jensen huang"],
    "AMD": ["advanced micro devices", "lisa su"],
    "AVGO": ["broadcom"],
    "TSM": ["tsmc", "taiwan semiconductor"],
    "ASML": ["asml"],
    "INTC": ["intel"],
    "MU": ["micron"],
    "QCOM": ["qualcomm"],
    "MSFT": ["microsoft", "satya nadella"],
    "GOOGL": ["alphabet", "google", "goog", "sundar pichai"],
    "META": ["meta platforms", "meta", "facebook", "instagram", "whatsapp", "zuckerberg"],
    "AMZN": ["amazon", "aws", "andy jassy"],
    "AAPL": ["apple", "iphone", "tim cook"],
    "TSLA": ["tesla"],
    "PLTR": ["palantir"],
}

# (nombre, patrón). Se buscan en el titular, sin distinguir mayúsculas.
GENERIC_PATTERNS: list[tuple[str, str]] = [
    ("lista de valores", r"\b(\d+|two|three|four|five|six|seven|ten)\s+(?:[\w()&'-]+\s+){0,4}"
                         r"(stocks?|shares|etfs?|businesses|companies|picks)\b"),
    ("consejo de compra", r"\b(stocks?|shares?) to (buy|sell|own|hold|watch|avoid)\b"),
    ("consejo de compra", r"\bshould you (buy|sell|avoid|own|hold)\b"),
    ("consejo de compra", r"\bbetter buy\b|\bbuy and hold\b|\bmust-own\b|\bset you up for life\b"),
    ("consejo de compra", r"\b(is it|is this|still) a buy\b|\bbuy (it )?now\b"),
    ("opinión personal", r"\bhere's what i'm doing\b|\bi'd (buy|hold|sell)\b|\bi wouldn't (buy|sell)\b"),
    ("opinión personal", r"\bi'm \d+\b|\bwhat would (change my mind|get me off)\b"),
    ("predicción", r"^prediction:|\bonce-in-a-(generation|lifetime)\b"),
    ("finanzas personales", r"\bgot \$[\d,]+|\$[\d,]+ invested\b|\bpassive income\b|\bretire(ment|d)?\b"),
    ("finanzas personales", r"\bindex funds?\b|\bsavings\b|\bhigh-yield\b|\bdividend stocks?\b"),
    ("cripto", r"\b(bitcoin|ethereum|crypto|xrp)\b"),
    ("fondos", r"\betfs?\b|\bvanguard\b"),
    ("resumen semanal", r"\bthis week in\b|\bwhat to watch\b|\bweek ahead\b"),
    ("famosos y carteras", r"\bbillionaire\b|\bsmart money\b|\bcathie wood\b|\bsoros\b|\bbuffett\b"),
]
_GENERIC = [(n, re.compile(p, re.IGNORECASE)) for n, p in GENERIC_PATTERNS]


@dataclass(frozen=True)
class Verdict:
    keep: bool
    reason: str


def _norm(text: str) -> str:
    # Apóstrofos y comillas tipográficas → rectas, para que los patrones casen.
    return (text or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')


def generic_reason(title: str) -> str | None:
    """Motivo si el titular es genérico; None si no lo parece."""
    t = _norm(title)
    for name, rx in _GENERIC:
        if rx.search(t):
            return name
    return None


def mentions(text: str, ticker: str, aliases: dict[str, list[str]] | None = None) -> bool:
    """¿El texto nombra a la empresa? Ticker en mayúsculas (palabra completa) o alias."""
    text = _norm(text)
    if re.search(rf"(?<![A-Za-z]){re.escape(ticker)}(?![A-Za-z])", text):
        return True
    for alias in (aliases or ALIASES).get(ticker, []):
        if re.search(rf"\b{re.escape(alias)}('s)?\b", text, flags=re.IGNORECASE):
            return True
    return False


def prefilter(title: str, summary: str, ticker: str,
              aliases: dict[str, list[str]] | None = None) -> Verdict:
    """Decide si un titular pasa al clasificador. No consulta red ni LLM."""
    g = generic_reason(title)
    if g:
        return Verdict(False, f"genérico ({g})")
    if mentions(title, ticker, aliases):
        return Verdict(True, "nombra la empresa en el titular")
    if mentions(summary, ticker, aliases):
        return Verdict(True, "nombra la empresa en el resumen")
    return Verdict(False, "no habla de la empresa")

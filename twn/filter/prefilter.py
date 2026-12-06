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
    # Preguntas de compra: "Is Nvidia Stock a Buy Below $140?", "Buy, Sell or Hold?".
    # Una subida de recomendación ("upgrades MU to Buy") no es pregunta y sí pasa.
    ("consejo de compra", r"^(is|are) .{0,80}\ba (good |great |smart )?buy\b|\ba buy\b[^.]*\?"),
    ("consejo de compra", r"\bbuy,? sell,? or hold\b|\bbuy or sell\b"),
    ("consejo de compra", r"\bno-brainer\b|\bload up\b|\bbuy the dip\b|\bscreaming buy\b"),
    ("consejo de compra", r"\btime to (buy|sell)\b|\bwhy i('m| am) (buying|selling)\b"),
    ("consejo de compra", r"\btop (ai |tech |growth |dividend )?stocks?\b|\bmillionaire\b|\bunstoppable\b"),
    ("consejo de compra", r"\b(undervalued|bargain|cheap)\b[^.]*\?"),
    ("opinión personal", r"\bhere's what i'm doing\b|\bi'd (buy|hold|sell)\b|\bi wouldn't (buy|sell)\b"),
    ("opinión personal", r"\bi'm \d+\b|\bwhat would (change my mind|get me off)\b"),
    ("predicción", r"^prediction:|\bonce-in-a-(generation|lifetime)\b"),
    ("finanzas personales", r"\bgot \$[\d,]+|\$[\d,]+ invested\b|\bpassive income\b|\bretire(ment|d)?\b"),
    ("finanzas personales", r"\bindex funds?\b|\bsavings\b|\bhigh-yield\b|\bdividend stocks?\b"),
    ("cripto", r"\b(bitcoin|ethereum|crypto|xrp)\b"),
    ("fondos", r"\betfs?\b|\bvanguard\b"),
    ("resumen semanal", r"\bthis week in\b|\bwhat to watch\b|\bweek ahead\b"),
    # Opiniones de analistas: precio objetivo o "potencial" sin cambio de recomendación.
    # Un upgrade/downgrade ("Goldman upgrades Micron to Buy") no casa y sigue pasando.
    ("opinión de analista", r"\b(sees?|eyes?|predicts?|expects?|forecasts?)\b[^.]{0,40}?"
                            r"\d+(\.\d+)?%\s+(upside|downside|gain|rally|jump|surge)\b"),
    ("opinión de analista", r"\b\d+(\.\d+)?%\s+(upside|downside)\b"),
    ("opinión de analista", r"\bwhy (one |this |an? )?(wall street )?analysts?\b"),
    ("opinión de analista", r"\b(reiterates?|maintains?|keeps?|sets?|raises?|lifts?|cuts?|lowers?)\b"
                            r"[^.]{0,40}\bprice target\b"),
    ("citas", r"\bsteve jobs\b|\bonce said\b|\bquotes? (from|by)\b"),
    ("famosos y carteras", r"\bbillionaire\b|\bsmart money\b|\bcathie wood\b|\bsoros\b|\bbuffett\b"),
]
_GENERIC = [(n, re.compile(p, re.IGNORECASE)) for n, p in GENERIC_PATTERNS]
# Un cambio de recomendación sí es noticia aunque el titular hable también de precio objetivo.
_RATING_CHANGE = re.compile(r"\b(upgrade[sd]?|downgrade[sd]?|initiates?|starts? coverage)\b",
                            re.IGNORECASE)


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
            if name == "opinión de analista" and _RATING_CHANGE.search(t):
                continue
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


def first_mentioned(text: str, aliases: dict[str, list[str]] | None = None) -> str | None:
    """Ticker de la watchlist que aparece antes en el texto (o None)."""
    text = _norm(text)
    best, pos = None, len(text) + 1
    for t, names in (aliases or ALIASES).items():
        pats = [rf"(?<![A-Za-z]){re.escape(t)}(?![A-Za-z])"]
        pats += [rf"(?i:\b{re.escape(a)}('s)?\b)" for a in names]
        for pat in pats:
            m = re.search(pat, text)
            if m and m.start() < pos:
                best, pos = t, m.start()
    return best


def prefilter(title: str, summary: str, ticker: str,
              aliases: dict[str, list[str]] | None = None) -> Verdict:
    """Decide si un titular pasa al clasificador. No consulta red ni LLM.

    Finnhub repite el mismo artículo en varios tickers. Para quedarse solo con el dueño:
    - si el titular nombra a esta empresa, pasa;
    - si nombra a otra de la watchlist y no a esta, es de otra empresa;
    - si el titular no nombra a ninguna, decide el resumen: esta empresa tiene que ser
      la primera de la watchlist que aparece.
    """
    al = aliases or ALIASES
    g = generic_reason(title)
    if g:
        return Verdict(False, f"genérico ({g})")
    if mentions(title, ticker, al):
        return Verdict(True, "nombra la empresa en el titular")
    if first_mentioned(title, al):
        return Verdict(False, "trata de otra empresa")
    if mentions(summary, ticker, al):
        if first_mentioned(summary, al) == ticker:
            return Verdict(True, "nombra la empresa en el resumen")
        return Verdict(False, "trata de otra empresa")
    return Verdict(False, "no habla de la empresa")


_STOP = {"the", "a", "an", "to", "of", "in", "on", "for", "and", "as", "at", "is", "its", "with", "by"}


def title_tokens(title: str) -> frozenset[str]:
    words = re.findall(r"[a-z0-9$%.]+", _norm(title).lower().replace("'s", ""))
    return frozenset(w.strip(".") for w in words if w.strip(".") and w not in _STOP)


def near_duplicate(title: str, seen: list[frozenset[str]], threshold: float = 0.8) -> bool:
    """¿El titular es casi igual (Jaccard de palabras >= threshold) a uno ya visto?

    Gratis y conservador: solo quita copias casi literales (mismo titular en dos medios o con
    una palabra cambiada). Las redacciones distintas del mismo hecho las agrupa el LLM.
    """
    t = title_tokens(title)
    if not t:
        return False
    return any(len(t & s) / len(t | s) >= threshold for s in seen if s)

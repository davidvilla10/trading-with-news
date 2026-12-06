"""Une prefiltro y clasificador para el ciclo de ingesta (por ahora solo en modo prueba)."""
from __future__ import annotations
from collections import Counter

from twn.filter.llm import LLMError, classify, format_line
from twn.filter.prefilter import prefilter


def screen(items: list[dict], ticker: str) -> tuple[list[dict], Counter]:
    """Aplica el prefiltro. Devuelve (los que pasan, recuento de motivos de descarte)."""
    kept, dropped = [], Counter()
    for it in items:
        v = prefilter(it["title"], it.get("summary", ""), ticker)
        if v.keep:
            kept.append(it)
        else:
            dropped[v.reason] += 1
    return kept, dropped


def dry_report(items: list[dict], ticker: str, tickers: list[str], *, client=None,
               model: str | None = None, effort: str | None = None,
               min_confidence: float = 0.0) -> list[str]:
    """Líneas para imprimir en --dry-run. Con client, clasifica lo que pasa el prefiltro.

    Un fallo del LLM se anota en una línea y no corta nada.
    """
    kept, dropped = screen(items, ticker)
    lines = [f"[{ticker}] FH {it['published_at']} {it.get('publisher') or ''}: {it['title'][:90]}"
             for it in kept]
    if dropped:
        motivos = ", ".join(f"{n} {m}" for m, n in dropped.most_common())
        lines.append(f"[{ticker}] prefiltro: pasan {len(kept)} de {len(items)} · descartados: {motivos}")
    if client is None or not kept:
        return lines
    batch = [{**it, "id": str(i)} for i, it in enumerate(kept)]
    kw = {k: v for k, v in (("model", model), ("effort", effort)) if v}
    try:
        res = classify(batch, ticker, tickers, client=client, **kw)
    except LLMError as e:
        lines.append(f"[{ticker}] LLM: error, se sigue sin clasificar ({e})")
        return lines
    relevantes = 0
    for it in batch:
        c = res.get(it["id"])
        if c is None:
            lines.append(f"    ? sin clasificar · {it['title'][:70]}")
            continue
        if c.relevant and c.confidence >= min_confidence:
            relevantes += 1
        lines.append(format_line(c, it["title"]))
    lines.append(f"[{ticker}] LLM: {relevantes} relevantes (confianza >= {min_confidence:.2f}) "
                 f"de {len(batch)} clasificados")
    return lines

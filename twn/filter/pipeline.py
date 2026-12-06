"""Une prefiltro y clasificador para el ciclo de ingesta (por ahora solo en modo prueba)."""
from __future__ import annotations
from collections import Counter

from twn.filter.events import group_relevant
from twn.filter.llm import LLMError, Usage, classify, format_line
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
               min_confidence: float = 0.0, usage: Usage | None = None) -> list[str]:
    """Líneas para imprimir en --dry-run. Con client, clasifica lo que pasa el prefiltro.

    Los titulares relevantes del mismo hecho se agrupan en un paso aparte y se muestran juntos:
    el de más confianza como cabecera y el resto con «≡». Un evento cuenta una vez, con la
    confianza de su mejor titular. Los irrelevantes se listan sueltos y no se agrupan.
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
        res = classify(batch, ticker, tickers, client=client, usage=usage, **kw)
    except LLMError as e:
        lines.append(f"[{ticker}] LLM: error, se sigue sin clasificar ({e})")
        return lines
    titles = {it["id"]: it["title"] for it in batch}
    rel = [{"id": i, "title": titles[i], "reason": c.reason} for i, c in res.items() if c.relevant]
    grupos, err = group_relevant(rel, ticker, client=client, usage=usage, **kw)
    if err:
        lines.append(f"[{ticker}] agrupación: error, cada titular va solo ({err})")
    relevantes = 0
    for etiqueta, grupo in grupos:
        cabeza = max(grupo, key=lambda i: res[i].confidence)   # max se queda con el primero en empate
        c = res[cabeza]
        if c.confidence >= min_confidence:
            relevantes += 1
        extra = f" (+{len(grupo) - 1} del mismo evento: {etiqueta})" if len(grupo) > 1 else ""
        lines.append(format_line(c, titles[cabeza]) + extra)
        lines += [f"      ≡ {titles[i][:80]}" for i in grupo if i != cabeza]
    lines += [format_line(c, titles[i]) for i, c in res.items() if not c.relevant]
    for it in batch:
        if it["id"] not in res:
            lines.append(f"    ? sin clasificar · {it['title'][:70]}")
    lines.append(f"[{ticker}] LLM: {relevantes} eventos relevantes (confianza >= {min_confidence:.2f}) "
                 f"en {len(res)} titulares clasificados")
    return lines

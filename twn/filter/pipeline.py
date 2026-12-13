"""Une prefiltro y clasificador para el ciclo de ingesta (por ahora solo en modo prueba)."""
from __future__ import annotations
from collections import Counter
from dataclasses import replace

from twn.filter.cache import LLMCache, groups_key, item_key
from twn.filter.events import group_relevant
from twn.filter.guard import LLMUnavailable
from twn.filter.llm import (DEFAULT_EFFORT, DEFAULT_MODEL, ESCALATE_BELOW, PROMPT_VERSION, Classification, LLMError,
                            Usage, classify, format_line)
from twn.filter.prefilter import near_duplicate, prefilter, title_tokens


def screen(items: list[dict], ticker: str,
           aliases: dict[str, list[str]] | None = None) -> tuple[list[dict], Counter]:
    """Aplica el prefiltro y quita copias casi literales (gratis, antes de pagar el LLM).

    Devuelve (los que pasan, recuento de motivos de descarte).
    """
    kept, dropped, seen = [], Counter(), []
    for it in items:
        v = prefilter(it["title"], it.get("summary", ""), ticker, aliases)
        if not v.keep:
            dropped[v.reason] += 1
        elif near_duplicate(it["title"], seen):
            dropped["casi duplicado"] += 1
        else:
            kept.append(it)
            seen.append(title_tokens(it["title"]))
    return kept, dropped


def classify_cached(batch: list[dict], ticker: str, tickers: list[str], *, client,
                    model: str = DEFAULT_MODEL, effort: str = DEFAULT_EFFORT,
                    first_pass_model: str | None = None, cache: LLMCache | None = None,
                    usage: Usage | None = None, summary_chars: int = 500,
                    escalate_below: float = ESCALATE_BELOW, lessons: str = "",
                    ) -> tuple[dict[str, Classification], Counter, dict]:
    """Clasifica solo lo que no está en caché.

    Con first_pass_model (p. ej. Haiku), una primera pasada barata clasifica todo lo nuevo y
    solo se reenvía al modelo final lo que puede importar: lo que marca como relevante y lo
    que descarta con poca confianza (< escalate_below). Lo que descarta con seguridad se queda
    con su veredicto. Si la primera pasada falla, todo va al modelo final. Devuelve ({id: Classification}, recuento por origen, {id: clave}).
    LLMError se propaga si falla la llamada principal.
    `lessons` (historial de aciertos y fallos) no entra en la clave de caché: un titular ya
    clasificado conserva su veredicto aunque las lecciones cambien al día siguiente.
    """
    chain = f"{first_pass_model}>{model}@{escalate_below}" if first_pass_model else model
    chain += f"|v{PROMPT_VERSION}"
    if summary_chars != 500:
        chain += f"|resumen={summary_chars}"
    keys = {it["id"]: item_key(ticker, it["title"], it.get("summary", ""), chain) for it in batch}
    res: dict[str, Classification] = {}
    origen = Counter()
    nuevos = []
    for it in batch:
        c = cache.get_class(keys[it["id"]]) if cache else None
        if c is not None:
            res[it["id"]] = replace(c, id=it["id"])
            origen["caché"] += 1
        else:
            nuevos.append(it)
    if not nuevos:
        return res, origen, keys
    primera = None
    if first_pass_model:
        try:
            primera = classify(nuevos, ticker, tickers, client=client, model=first_pass_model,
                               effort=effort, usage=usage, summary_chars=summary_chars, lessons=lessons)
        except LLMError:
            origen["primera pasada falló"] += 1   # se clasifica todo con el modelo final
    if primera is not None:
        subir = [it for it in nuevos if it["id"] not in primera
                 or primera[it["id"]].relevant or primera[it["id"]].confidence < escalate_below]
        ids_subir = {it["id"] for it in subir}
        for it in nuevos:
            if it["id"] not in ids_subir:
                res[it["id"]] = primera[it["id"]]
                origen[first_pass_model] += 1
    else:
        subir = nuevos
    if subir:
        final = classify(subir, ticker, tickers, client=client, model=model, effort=effort,
                         usage=usage, summary_chars=summary_chars, lessons=lessons)
        res.update(final)
        origen[model] += len(final)
    if cache:
        for it in nuevos:
            if it["id"] in res:
                cache.put_class(keys[it["id"]], res[it["id"]])
    return res, origen, keys


SEC_SUMMARY_CHARS = 1500   # extracto del comunicado de una 8-K/6-K que ve el LLM


def classify_filing(ticker: str, title: str, excerpt: str, tickers: list[str], *, client,
                    model: str = DEFAULT_MODEL, effort: str = DEFAULT_EFFORT,
                    cache: LLMCache | None = None, usage: Usage | None = None,
                    lessons: str = "") -> Classification | None:
    """Clasifica una presentación de la SEC con su extracto. None si el LLM falla o no responde.

    Un fallo no corta nada: quien llama sigue con la presentación como información (neutral).
    """
    batch = [{"id": "0", "title": title, "summary": excerpt, "publisher": "SEC EDGAR"}]
    try:
        res, _, _ = classify_cached(batch, ticker, tickers, client=client, model=model, effort=effort,
                                    cache=cache, usage=usage, summary_chars=SEC_SUMMARY_CHARS,
                                    lessons=lessons)
    except LLMError:
        return None
    return res.get("0")


def grouped_cached(rel: list[dict], ticker: str, keys: dict[str, str], *, client, model: str,
                   effort: str, cache: LLMCache | None = None, usage: Usage | None = None):
    """Agrupa los relevantes; si el mismo conjunto ya se agrupó, reutiliza el resultado."""
    gk = groups_key(ticker, [keys[r["id"]] for r in rel], model)
    if cache:
        hit = cache.get_groups(gk)
        if hit is not None:
            by_key = {keys[r["id"]]: r["id"] for r in rel}
            return [(lab, [by_key[k] for k in ks if k in by_key]) for lab, ks in hit], None
    grupos, err = group_relevant(rel, ticker, client=client, model=model, effort=effort, usage=usage)
    if cache and err is None:
        cache.put_groups(gk, [(lab, [keys[i] for i in g]) for lab, g in grupos])
    return grupos, err


def dry_report(items: list[dict], ticker: str, tickers: list[str], *, client=None,
               model: str | None = None, effort: str | None = None,
               min_confidence: float = 0.0, usage: Usage | None = None,
               first_pass_model: str | None = None, cache: LLMCache | None = None,
               escalate_below: float = ESCALATE_BELOW, on_event=None, lessons: str = "",
               aliases: dict[str, list[str]] | None = None) -> list[str]:
    """Líneas para imprimir en --dry-run. Con client, clasifica lo que pasa el prefiltro.

    Los titulares relevantes del mismo hecho se agrupan en un paso aparte y se muestran juntos:
    el de más confianza como cabecera y el resto con «≡». Un evento cuenta una vez, con la
    confianza de su mejor titular. Los irrelevantes se listan sueltos y no se agrupan.
    Un fallo del LLM se anota en una línea y no corta nada.
    Con `on_event(c, item)`, se llama una vez por evento relevante (su mejor titular) con
    confianza >= min_confidence; lo usa el modo sombra.
    `aliases`: nombres de la empresa para el prefiltro (exploración fuera de la lista).
    """
    kept, dropped = screen(items, ticker, aliases)
    lines = [f"[{ticker}] FH {it['published_at']} {it.get('publisher') or ''}: {it['title'][:90]}"
             for it in kept]
    if dropped:
        motivos = ", ".join(f"{n} {m}" for m, n in dropped.most_common())
        lines.append(f"[{ticker}] prefiltro: pasan {len(kept)} de {len(items)} · descartados: {motivos}")
    if client is None or not kept:
        return lines
    batch = [{**it, "id": str(i)} for i, it in enumerate(kept)]
    model, effort = model or DEFAULT_MODEL, effort or DEFAULT_EFFORT
    try:
        res, origen, keys = classify_cached(batch, ticker, tickers, client=client, model=model,
                                            effort=effort, first_pass_model=first_pass_model,
                                            cache=cache, usage=usage, escalate_below=escalate_below,
                                            lessons=lessons)
    except LLMUnavailable:
        return lines   # sin crédito o tope diario: el aviso ya salió una vez; solo prefiltro
    except LLMError as e:
        lines.append(f"[{ticker}] LLM: error, se sigue sin clasificar ({e})")
        return lines
    titles = {it["id"]: it["title"] for it in batch}
    items_by_id = {it["id"]: it for it in batch}
    rel = [{"id": i, "title": titles[i], "reason": c.reason} for i, c in res.items() if c.relevant]
    grupos, err = grouped_cached(rel, ticker, keys, client=client, model=model, effort=effort,
                                 cache=cache, usage=usage)
    if err:
        lines.append(f"[{ticker}] agrupación: error, cada titular va solo ({err})")
    relevantes = 0
    for etiqueta, grupo in grupos:
        cabeza = max(grupo, key=lambda i: res[i].confidence)   # max se queda con el primero en empate
        c = res[cabeza]
        if c.confidence >= min_confidence:
            relevantes += 1
            if on_event is not None:
                on_event(c, items_by_id[cabeza])
        extra = f" (+{len(grupo) - 1} del mismo evento: {etiqueta})" if len(grupo) > 1 else ""
        lines.append(format_line(c, titles[cabeza]) + extra)
        lines += [f"      ≡ {titles[i][:80]}" for i in grupo if i != cabeza]
    lines += [format_line(c, titles[i]) for i, c in res.items() if not c.relevant]
    for it in batch:
        if it["id"] not in res:
            lines.append(f"    ? sin clasificar · {it['title'][:70]}")
    de_donde = ", ".join(f"{n} {o}" for o, n in origen.most_common())
    lines.append(f"[{ticker}] LLM: {relevantes} eventos relevantes (confianza >= {min_confidence:.2f}) "
                 f"en {len(res)} titulares clasificados ({de_donde})")
    return lines

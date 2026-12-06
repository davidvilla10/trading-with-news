"""Prioridad de alertas con reglas en código."""
from __future__ import annotations
from dataclasses import dataclass


@dataclass
class NewsContext:
    ticker_in_watchlist: bool
    event_type: str          # acuerdo, gobierno, regulacion, resultados, directivos, demanda, analista, otro
    sentiment: str           # positive, negative, neutral
    is_new: bool
    age_seconds: float
    market_open: bool
    price_move_pct: float | None = None   # movimiento desde la noticia (abs se usa)
    held: bool = False                    # ya tienes posición en el valor


def classify_priority(ctx: NewsContext, cfg: dict, urgent_today: int = 0,
                      frozen: bool = False) -> str:
    """Devuelve 'urgent' | 'relevant' | 'digest' | 'suppressed'."""
    a = cfg["alerts"]
    if not ctx.ticker_in_watchlist or not ctx.is_new or ctx.sentiment == "neutral":
        return "digest"
    # Freno del 20%: no más alertas de compra; las negativas sobre lo que tienes sí pasan.
    if frozen and ctx.sentiment == "positive":
        return "suppressed"
    if frozen and ctx.sentiment == "negative" and not ctx.held:
        return "digest"
    if not ctx.market_open:
        return "digest"
    interesting = ctx.event_type in a["urgent_event_types"] or ctx.held
    big_move = ctx.price_move_pct is not None and abs(ctx.price_move_pct) >= a["min_move_pct"]
    if not (interesting and big_move):
        return "relevant"
    if ctx.age_seconds > a["late_after_seconds"]:
        return "relevant"
    if urgent_today >= a["max_urgent_per_day"]:
        return "relevant"
    return "urgent"

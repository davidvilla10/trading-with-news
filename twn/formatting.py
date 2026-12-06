"""Formato del mensaje de alerta."""
from __future__ import annotations

ICON = {"urgent": "🔴", "relevant": "🟡", "digest": "⚪"}


def _age(seconds: float) -> str:
    return f"{int(seconds // 60)} min" if seconds >= 60 else f"{int(seconds)} s"


def format_alert(*, priority: str, ticker: str, age_seconds: float, source: str,
                 summary: str, move_pct: float | None = None,
                 volume_x: float | None = None, sector_move_pct: float | None = None,
                 levels: dict | None = None, max_size_eur: float | None = None,
                 hist_n: int | None = None, hist_mean_pct: float | None = None,
                 min_n_reliable: int = 20, related: list[str] | None = None) -> str:
    lines = [f"{ICON.get(priority, '')} {ticker} · hace {_age(age_seconds)} · {source}", summary]
    ctx = []
    if move_pct is not None:
        ctx.append(f"Precio: {move_pct:+.1f}%".replace(".", ","))
    if volume_x is not None:
        ctx.append(f"volumen {volume_x:.1f}× lo normal".replace(".", ","))
    if sector_move_pct is not None:
        ctx.append(f"sector {sector_move_pct:+.1f}%".replace(".", ","))
    if ctx:
        lines.append(" · ".join(ctx))
    if levels:
        lines.append(f"Zona de entrada: {levels['entry_low']}–{levels['entry_high']} · "
                     f"no perseguir sobre {levels['no_chase_above']} · stop sugerido: {levels['stop']}")
    if max_size_eur is not None:
        lines.append(f"Tamaño máx. por tu tope: {max_size_eur:.0f} €")
    if hist_n is not None:
        fiable = "" if hist_n >= min_n_reliable else " (poco fiable)"
        mean = f", media {hist_mean_pct:+.1f}% a 30 min".replace(".", ",") if hist_mean_pct is not None else ""
        lines.append(f"Históricos similares: N={hist_n}{mean}{fiable}")
    if related:
        lines.append("Relacionadas en tu lista: " + ", ".join(related))
    return "\n".join(lines)

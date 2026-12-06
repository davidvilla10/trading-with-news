"""Reglas de riesgo en código (el LLM nunca decide esto).

- Drawdown sobre un índice de rentabilidad que NO cuenta las aportaciones.
- Freno general: si el drawdown supera max_drawdown, no se envían alertas de compra.
- Tope de tamaño por posición.
"""
from __future__ import annotations


def performance_index(rows: list[tuple[float, float]]) -> list[float]:
    """rows = [(valor_cartera, aportacion_del_dia), ...] en orden cronológico.

    Índice base 1.0. La aportación se resta del valor antes de medir la
    rentabilidad del día, así un ingreso no tapa una caída ni cuenta como ganancia.
    """
    if not rows:
        return []
    idx = [1.0]
    for i in range(1, len(rows)):
        prev_v = rows[i - 1][0]
        v, contrib = rows[i]
        if prev_v <= 0:
            idx.append(idx[-1])
            continue
        idx.append(idx[-1] * (v - contrib) / prev_v)
    return idx


def current_drawdown(rows: list[tuple[float, float]]) -> float:
    """Drawdown actual (<= 0) desde el máximo del índice."""
    idx = performance_index(rows)
    if not idx:
        return 0.0
    peak = max(idx)
    return idx[-1] / peak - 1.0


def is_frozen(rows: list[tuple[float, float]], max_drawdown: float) -> bool:
    # tolerancia para errores de coma flotante en el límite exacto
    return current_drawdown(rows) <= -abs(max_drawdown) + 1e-9


def max_position_size(portfolio_value: float, current_position_value: float,
                      cash: float, max_position_pct: float) -> float:
    """Importe máximo que se puede añadir a una posición (nunca negativo)."""
    room = max_position_pct * portfolio_value - current_position_value
    return max(0.0, min(room, cash))


def suggested_levels(price: float, stop_pct: float) -> dict:
    """Niveles orientativos como zona (no una cifra única)."""
    return {
        "entry_low": round(price * 0.995, 2),
        "entry_high": round(price * 1.005, 2),
        "no_chase_above": round(price * 1.02, 2),
        "stop": round(price * (1 - stop_pct), 2),
    }

"""Rangos de precio orientativos tras una noticia, calculados en código (nunca por el LLM).

Entradas:
- Snapshot de precio (twn.prices): último precio, cierre de referencia y volatilidad diaria.
- Dirección de la noticia (positive / negative / neutral), que da el clasificador. Es lo único
  que viene del LLM: los precios, el stop y los topes salen de aquí y de settings.yaml.
- Reacción histórica de ese tipo de evento, del backtest (data/backtest/events.csv):
  |rentabilidad anormal d0| frente al índice. Solo cuentan eventos anteriores a la alerta
  (sin look-ahead) y siempre se muestra el N; con N < min_n_reliable va marcado "poco fiable".

Salidas (todo es orientativo; la decisión es del usuario):
- positive: zona de compra alrededor del precio actual y un "no perseguir por encima de"
  igual al cierre de referencia más la reacción típica. Si el precio ya se movió más que la
  reacción típica, no hay zona: "ya descontado".
- negative: nunca cortos. Solo si ya tienes posición, una zona para reducir; si no, nada.
- neutral: solo información (reacción típica y lo que ya se ha movido).
"""
from __future__ import annotations

import csv
import statistics
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from twn.backtest.reaction import event_groups, percentile
from twn.prices import Snapshot

# Tipo de evento del clasificador -> item de 8-K cuya reacción histórica sirve de referencia.
# Es una aproximación (un titular no es una presentación a la SEC) y se indica en el aviso.
EVENT_TYPE_TO_ITEM = {
    "resultados": "2.02",
    "acuerdo": "1.01",
    "directivos": "5.02",
    "demanda": "8.01",
    "regulacion": "8.01",
    "gobierno": "8.01",
    "otro": "8.01",
}

# Anchura de las zonas en fracciones de la volatilidad diaria (mediana de |rent. diaria|).
BUY_BELOW_VOL = 0.5     # la zona de compra baja medio día normal por debajo del precio
BUY_ABOVE_VOL = 0.25    # y sube un cuarto por encima
REDUCE_BELOW_VOL = 0.25
REDUCE_ABOVE_VOL = 0.5
STOP_NOISE_X = 1.5      # aviso si el stop está a menos de 1,5 días normales


@dataclass(frozen=True)
class ReactionStats:
    group: str          # grupo del backtest usado, p. ej. "2.02 resultados"
    timing: str | None  # pre / intra / post si se pudo filtrar por momento; None = todos
    n: int
    median_abs: float   # mediana de |anormal d0|
    p90_abs: float      # p90 de |anormal d0|
    reliable: bool


def load_events(path: str | Path) -> list[dict]:
    """Lee events.csv del backtest. Las filas sin anormal d0 se descartan."""
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if not r.get("abn_d0"):
                continue
            items = [i for i in (r.get("items") or "").split(",") if i]
            out.append({"t_utc": datetime.fromisoformat(r["t_utc"]), "ticker": r["ticker"],
                        "timing": r["timing"], "abn_d0": float(r["abn_d0"]),
                        "groups": event_groups(r["form"], items)})
    return out


def group_for(event_type: str | None = None, form: str | None = None,
              items: list[str] | None = None) -> str:
    """Grupo del backtest para una presentación (form + items) o un tipo de evento del LLM."""
    if form:
        return event_groups(form, items or [])[0]
    item = EVENT_TYPE_TO_ITEM.get(event_type or "otro", "8.01")
    return event_groups("8-K", [item])[0]


def reaction_stats(events: list[dict], group: str, before: datetime, min_n: int,
                   timing: str | None = None) -> ReactionStats | None:
    """Reacción histórica de un grupo con eventos estrictamente anteriores a `before`.

    Con `timing`, se usa solo ese momento (pre/intra/post) si así llega a min_n; si no,
    todos los momentos juntos (más N, menos precisión). None si no hay ningún evento.
    """
    if before.tzinfo is None:
        raise ValueError("before debe llevar zona horaria")
    pool = [e for e in events if group in e["groups"] and e["t_utc"] < before]
    used_timing = None
    if timing:
        same = [e for e in pool if e["timing"] == timing]
        if len(same) >= min_n:
            pool, used_timing = same, timing
    if not pool:
        return None
    xs = [abs(e["abn_d0"]) for e in pool]
    return ReactionStats(group=group, timing=used_timing, n=len(xs),
                         median_abs=statistics.median(xs), p90_abs=percentile(xs, 0.90),
                         reliable=len(xs) >= min_n)


def _r(x: float) -> float:
    return round(x, 2)


def compute_range(snap: Snapshot, direction: str, stats: ReactionStats | None, *,
                  stop_pct: float, held: bool = False) -> dict:
    """Rango orientativo. Devuelve un dict con 'action' y los niveles (o None).

    action: 'zona_compra' | 'ya_descontado' | 'zona_reducir' | 'sin_accion' | 'info'.
    `stop_pct` sale de risk.suggested_stop_pct (settings.yaml); aquí no se cambia.
    """
    if direction not in ("positive", "negative", "neutral"):
        raise ValueError(f"dirección desconocida: {direction}")
    p, ref, vol = snap.price, snap.ref_close, snap.vol_daily
    moved = snap.move_since_ref
    typical = stats.median_abs if stats else None
    # Sin histórico se usa la volatilidad diaria como reacción típica (y se marca poco fiable).
    typ = typical if typical is not None else vol
    out = {
        "direction": direction, "price": _r(p), "ref_close": _r(ref), "moved": moved,
        "vol_daily": vol, "typical": typ, "typical_from": "historico" if stats else "volatilidad",
        "p90": stats.p90_abs if stats else None, "n": stats.n if stats else 0,
        "reliable": bool(stats and stats.reliable) and not snap.stale,
        "group": stats.group if stats else None, "timing": stats.timing if stats else None,
        "stale": snap.stale, "entry_low": None, "entry_high": None, "no_chase_above": None,
        "stop": None, "stop_in_noise": False, "reduce_low": None, "reduce_high": None,
        "typical_low": _r(ref * (1 - typ)), "typical_high": _r(ref * (1 + typ)),
    }
    if direction == "positive":
        techo = ref * (1 + typ)
        if p >= techo:
            out["action"] = "ya_descontado"
            out["no_chase_above"] = _r(techo)
            return out
        out["action"] = "zona_compra"
        out["entry_low"] = _r(p * (1 - BUY_BELOW_VOL * vol))
        out["entry_high"] = _r(min(p * (1 + BUY_ABOVE_VOL * vol), techo))
        out["no_chase_above"] = _r(techo)
        out["stop"] = _r(p * (1 - stop_pct))
        out["stop_in_noise"] = stop_pct < STOP_NOISE_X * vol
        return out
    if direction == "negative":
        if not held:   # cortos bloqueados: sin posición no hay nada que hacer
            out["action"] = "sin_accion"
            return out
        out["action"] = "zona_reducir"
        out["reduce_low"] = _r(p * (1 - REDUCE_BELOW_VOL * vol))
        out["reduce_high"] = _r(p * (1 + REDUCE_ABOVE_VOL * vol))
        return out
    out["action"] = "info"
    return out


def _pct(x: float, signo: bool = False) -> str:
    s = f"{x * 100:+.1f}%" if signo else f"{x * 100:.1f}%"
    return s.replace(".", ",")


def _px(x: float) -> str:
    return f"{x:.2f}".replace(".", ",")


def format_range(rng: dict, min_n: int) -> list[str]:
    """Líneas en español para el aviso. Siempre con N y la marca de fiabilidad."""
    lines = []
    if rng["typical_from"] == "historico":
        momento = f", {rng['timing']}" if rng["timing"] else ""
        fiable = "" if rng["n"] >= min_n else " (poco fiable)"
        p90 = f", p90 ±{_pct(rng['p90'])}" if rng["p90"] is not None else ""
        lines.append(f"Reacción típica de «{rng['group']}»{momento}: ±{_pct(rng['typical'])}{p90} "
                     f"frente al índice · N={rng['n']}{fiable}")
    else:
        lines.append(f"Sin histórico de este tipo: se usa la volatilidad diaria ±{_pct(rng['vol_daily'])} "
                     "· N=0 (poco fiable)")
    lines.append(f"Precio {_px(rng['price'])} · cierre anterior {_px(rng['ref_close'])} "
                 f"({_pct(rng['moved'], True)}) · rango típico {_px(rng['typical_low'])}–"
                 f"{_px(rng['typical_high'])}")
    a = rng["action"]
    if a == "zona_compra":
        lines.append(f"Zona orientativa de compra: {_px(rng['entry_low'])}–{_px(rng['entry_high'])} · "
                     f"no perseguir sobre {_px(rng['no_chase_above'])} · stop sugerido {_px(rng['stop'])}")
        if rng["stop_in_noise"]:
            lines.append("Ojo: el stop está dentro del movimiento normal de un día o dos.")
    elif a == "ya_descontado":
        lines.append(f"Ya se movió más que la reacción típica: no perseguir sobre "
                     f"{_px(rng['no_chase_above'])}.")
    elif a == "zona_reducir":
        lines.append(f"Si quieres reducir tu posición, zona orientativa: {_px(rng['reduce_low'])}–"
                     f"{_px(rng['reduce_high'])}.")
    elif a == "sin_accion":
        lines.append("Noticia negativa y sin posición: nada que hacer (cortos bloqueados).")
    if rng["stale"]:
        lines.append("Precio desfasado: compruébalo en tu bróker antes de decidir.")
    lines.append("Orientativo, calculado en código. La decisión es tuya.")
    return lines

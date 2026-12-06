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
import re
import statistics
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from twn.backtest.reaction import event_groups, percentile
from twn.prices import Snapshot

# Tipo de evento del clasificador -> item de 8-K cuya reacción histórica sirve de referencia.
# Solo donde el item cuenta el mismo tipo de hecho. Para gobierno, regulación, demandas y "otro"
# no hay un item equivalente (el 8.01 mezcla de todo y casi no mueve), así que se usa la
# volatilidad del propio valor escalada por cuánto mueven las noticias (ver ratio_stats).
EVENT_TYPE_TO_ITEM = {
    "resultados": "2.02",
    "acuerdo": "1.01",
    "directivos": "5.02",
}
# "resultados" del clasificador solo se trata como el 2.02 si el titular habla de resultados
# trimestrales o previsiones; ventas, entregas o matriculaciones no son un 8-K de resultados.
EARNINGS_RE = re.compile(
    r"\b(earnings|quarterly results|q[1-4]\b|quarter|fiscal|eps|per share|revenue|guidance|"
    r"outlook|forecast|beats?|miss(es|ed)?|resultados|trimestr|beneficio)", re.I)
# Si no hay histórico de noticias, cuánto más se mueve un día con noticia que uno normal.
DEFAULT_NEWS_RATIO = 2.0
# Sin grupo comparable, factor por tipo de noticia sobre el ratio de un día con noticia.
# Son supuestos (no salen del backtest: la SEC no tiene presentaciones de estos tipos), por eso
# el aviso los muestra. Gobierno y regulación (aranceles, exportación, investigaciones) suelen
# mover más que una noticia corriente; "otro" menos.
EVENT_TYPE_NEWS_MULT = {
    "gobierno": 1.5,
    "regulacion": 1.5,
    "demanda": 1.25,
    "resultados": 1.0,   # ventas, entregas, matriculaciones: datos operativos sin 8-K de resultados
    "acuerdo": 1.0,
    "directivos": 1.0,
    "otro": 0.75,
}

# Anchura de las zonas en fracciones de la volatilidad diaria (mediana de |rent. diaria|).
# Zonas en fracciones de la reacción típica del evento: salen del rango de la noticia, no de la
# volatilidad diaria (que es igual para todas las noticias de un valor).
BUY_BELOW = 0.5         # la zona de compra baja media reacción típica
BUY_ABOVE = 0.25        # y sube un cuarto (sin pasar del "no perseguir")
REDUCE_BELOW = 0.25
REDUCE_ABOVE = 0.5
MIN_BAND_VOL = 0.25     # suelo mínimo de media zona, solo para reacciones minúsculas
STOP_BUFFER_VOL = 0.5   # el stop va medio día normal por debajo del suelo del rango típico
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
            ratio = r.get("ratio")
            out.append({"t_utc": datetime.fromisoformat(r["t_utc"]), "ticker": r["ticker"],
                        "timing": r["timing"], "abn_d0": float(r["abn_d0"]),
                        "ratio": float(ratio) if ratio else None,
                        "groups": event_groups(r["form"], items)})
    return out


def group_for(event_type: str | None = None, form: str | None = None,
              items: list[str] | None = None, title: str = "") -> str | None:
    """Grupo del backtest para una presentación (form + items) o un tipo de evento del LLM.

    None si no hay un grupo comparable: entonces se usa la volatilidad del valor (ratio_stats).
    """
    if form:
        return event_groups(form, items or [])[0]
    if event_type == "resultados" and not EARNINGS_RE.search(title or ""):
        return None
    item = EVENT_TYPE_TO_ITEM.get(event_type or "")
    return event_groups("8-K", [item])[0] if item else None


@dataclass(frozen=True)
class RatioStats:
    """Cuántas veces lo normal se mueve un valor el día de una noticia (|anormal d0| / normal)."""
    scope: str          # el ticker, o "todas" si el ticker no llega a min_n
    n: int
    median: float
    p90: float
    reliable: bool


def ratio_stats(events: list[dict], before: datetime, min_n: int,
                ticker: str | None = None) -> RatioStats | None:
    """Ratio de las presentaciones anteriores a `before`: del ticker si llega a min_n, si no de todas."""
    if before.tzinfo is None:
        raise ValueError("before debe llevar zona horaria")
    pool = [e for e in events if e.get("ratio") is not None and e["t_utc"] < before]
    own = [e for e in pool if e["ticker"] == ticker] if ticker else []
    scope = ticker if ticker and len(own) >= min_n else "todas"
    if scope != "todas":
        pool = own
    if not pool:
        return None
    xs = [e["ratio"] for e in pool]
    return RatioStats(scope=scope, n=len(xs), median=statistics.median(xs),
                      p90=percentile(xs, 0.90), reliable=len(xs) >= min_n)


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


def news_factor(base_ratio: float, event_type: str | None, confidence: float | None) -> float:
    """Veces lo normal que se espera que mueva esta noticia, sin grupo comparable.

    Parte del ratio de un día con noticia, lo ajusta por el tipo (EVENT_TYPE_NEWS_MULT) y lo
    acerca a un día normal (1×) cuanto menor es la confianza del clasificador: con confianza 0,5
    solo cuenta la mitad del movimiento extra. Nunca baja de 1× (un día normal).
    """
    mult = EVENT_TYPE_NEWS_MULT.get(event_type or "", 1.0)
    conf = 1.0 if confidence is None else min(max(confidence, 0.0), 1.0)
    return max(1.0, 1.0 + (base_ratio * mult - 1.0) * conf)


def compute_range(snap: Snapshot, direction: str, stats: ReactionStats | None, *,
                  stop_pct: float, held: bool = False, ratio: RatioStats | None = None,
                  event_type: str | None = None, confidence: float | None = None) -> dict:
    """Rango orientativo. Devuelve un dict con 'action' y los niveles (o None).

    action: 'zona_compra' | 'ya_descontado' | 'zona_reducir' | 'sin_accion' | 'info'.
    La reacción típica es la del grupo (`stats`) si es fiable y no menor que la de la
    volatilidad del valor × ratio de día con noticia (`ratio`, tipo y confianza); si no, esta.
    La zona y el stop salen de esa reacción típica. `stop_pct` (risk.suggested_stop_pct) es la
    distancia máxima del stop: aquí no se cambia y el stop nunca queda más lejos.
    """
    if direction not in ("positive", "negative", "neutral"):
        raise ValueError(f"dirección desconocida: {direction}")
    p, ref, vol = snap.price, snap.ref_close, snap.vol_daily
    moved = snap.move_since_ref
    # Reacción esperada sin grupo: volatilidad del propio valor × día con noticia (tipo, confianza).
    r_base = ratio.median if ratio else DEFAULT_NEWS_RATIO
    fb_typ = vol * news_factor(r_base, event_type, confidence)
    fb_p90 = vol * news_factor(ratio.p90, event_type, confidence) if ratio else None
    # Con grupo, solo se usa si es fiable y no da menos que la volatilidad del valor: así una
    # etiqueta del LLM con un grupo "estrecho" (p. ej. directivos) no encoge el rango.
    use_group = bool(stats and stats.reliable and stats.median_abs >= fb_typ)
    if use_group:
        typ, p90, n, reliable, origen = stats.median_abs, stats.p90_abs, stats.n, True, "historico"
    else:
        typ, p90 = fb_typ, fb_p90
        n, reliable, origen = (ratio.n if ratio else 0), bool(ratio and ratio.reliable), "volatilidad"
    half = MIN_BAND_VOL * vol   # suelo de media zona
    typical_low, typical_high = ref * (1 - typ), ref * (1 + typ)
    out = {
        "direction": direction, "price": _r(p), "ref_close": _r(ref), "moved": moved,
        "vol_daily": vol, "typical": typ, "typical_from": origen, "p90": p90, "n": n,
        "reliable": reliable and not snap.stale,
        "group": stats.group if stats else None,
        "timing": stats.timing if use_group else None,
        "group_typical": stats.median_abs if stats else None,
        "group_n": stats.n if stats else None,
        "ratio_scope": ratio.scope if (not use_group and ratio) else None,
        "ratio_median": (ratio.median if ratio else DEFAULT_NEWS_RATIO) if not use_group else None,
        "ratio_effective": typ / vol if (not use_group and vol) else None,
        "event_type": event_type, "confidence": confidence,
        "stale": snap.stale, "entry_low": None, "entry_high": None, "no_chase_above": None,
        "stop": None, "stop_pct": stop_pct, "stop_capped": False, "stop_in_noise": False, "reduce_low": None, "reduce_high": None,
        "typical_low": _r(typical_low), "typical_high": _r(typical_high),
    }
    if direction == "positive":
        techo = typical_high
        if p >= techo:
            out["action"] = "ya_descontado"
            out["no_chase_above"] = _r(techo)
            return out
        out["action"] = "zona_compra"
        entry_low = p * (1 - max(BUY_BELOW * typ, half))
        out["entry_low"] = _r(entry_low)
        out["entry_high"] = _r(min(p * (1 + max(BUY_ABOVE * typ, half)), techo))
        out["no_chase_above"] = _r(techo)
        # Stop justo por debajo del suelo del rango típico de la noticia (y de la zona), pero
        # nunca más lejos que risk.suggested_stop_pct: el tope de pérdida sigue en settings.
        stop = max(min(typical_low, entry_low) * (1 - STOP_BUFFER_VOL * vol), p * (1 - stop_pct))
        out["stop"] = _r(stop)
        out["stop_capped"] = stop <= p * (1 - stop_pct) + 1e-9
        # El stop está en el ruido si una reacción típica a la baja o un par de días normales
        # lo pueden saltar sin que la noticia haya fallado.
        out["stop_in_noise"] = stop >= typical_low or stop_pct < STOP_NOISE_X * vol
        return out
    if direction == "negative":
        if not held:   # cortos bloqueados: sin posición no hay nada que hacer
            out["action"] = "sin_accion"
            return out
        out["action"] = "zona_reducir"
        out["reduce_low"] = _r(p * (1 - max(REDUCE_BELOW * typ, half)))
        out["reduce_high"] = _r(p * (1 + max(REDUCE_ABOVE * typ, half)))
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
        fiable = "" if rng["n"] >= min_n else " (poco fiable)"
        quien = {None: "sin histórico, se supone", "todas": "de toda la lista"}.get(
            rng.get("ratio_scope"), f"de {rng.get('ratio_scope')}")
        def _x(v: float) -> str:
            return f"{v:.1f}".replace(".", ",")
        base = rng.get("ratio_median") or DEFAULT_NEWS_RATIO
        ajustes = []
        mult = EVENT_TYPE_NEWS_MULT.get(rng.get("event_type") or "", 1.0)
        if mult != 1.0:
            ajustes.append(f"×{_x(mult)} por ser «{rng['event_type']}», supuesto")
        if rng.get("confidence") is not None and rng["confidence"] < 1.0:
            ajustes.append(f"confianza {rng['confidence']:.2f}".replace(".", ","))
        extra = f"; {', '.join(ajustes)}" if ajustes else ""
        if rng.get("group"):
            gn = rng.get("group_n") or 0
            gfiable = "" if gn >= min_n else ", poco fiable"
            lines.append(f"«{rng['group']}» daría ±{_pct(rng['group_typical'])} (N={gn}{gfiable}): "
                         "se usa la reacción del propio valor, que es mayor o más fiable.")
        efectivo = rng.get("ratio_effective") or base
        cabeza = ("Reacción del propio valor" if rng.get("group")
                  else "Sin histórico comparable para este tipo de noticia")
        lines.append(f"{cabeza}: volatilidad diaria "
                     f"±{_pct(rng['vol_daily'])} × {_x(efectivo)} (día con noticia {_x(base)}×, "
                     f"{quien}{extra}) = ±{_pct(rng['typical'])} · N={rng['n']}{fiable}")
    lines.append(f"Precio {_px(rng['price'])} · cierre anterior {_px(rng['ref_close'])} "
                 f"({_pct(rng['moved'], True)}) · rango típico {_px(rng['typical_low'])}–"
                 f"{_px(rng['typical_high'])}")
    a = rng["action"]
    if a == "zona_compra":
        lines.append(f"Zona orientativa de compra: {_px(rng['entry_low'])}–{_px(rng['entry_high'])} · "
                     f"no perseguir sobre {_px(rng['no_chase_above'])} · stop sugerido {_px(rng['stop'])}")
        if rng.get("stop_capped"):
            lines.append(f"El stop está en el máximo de tu configuración ({_pct(rng['stop_pct'])}).")
        if rng["stop_in_noise"]:
            lines.append(f"Ojo: el stop {_px(rng['stop'])} está dentro del rango típico de esta noticia "
                         "o del movimiento de un par de días normales: una reacción corriente "
                         "puede saltarlo.")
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

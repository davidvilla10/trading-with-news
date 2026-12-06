"""Reacción del precio tras presentaciones 8-K/6-K de la SEC (lógica pura, sin red).

Definiciones (todas sin look-ahead: solo se usa lo conocido en el momento t de la presentación):
- Sesión de referencia: la última sesión regular que ya había cerrado en t. P0 = su cierre.
- Sesión de reacción (d0): la primera sesión cuyo cierre es posterior a t.
  * "pre":   presentada antes de la apertura del mismo día de Nueva York.
  * "intra": presentada con el mercado abierto. Ojo: el cierre de d0 también incluye lo que
             se movió esa mañana antes de la noticia (con datos diarios no se puede separar).
  * "post":  presentada tras el cierre o en día sin sesión; reacciona en la sesión siguiente.
- Rentabilidades frente a P0: gap (apertura de d0, solo pre/post), d0, d1 y d5 (cierres
  0, 1 y 5 sesiones después). "Anormal" = rentabilidad de la acción menos la del índice
  de referencia (QQQ por defecto) en la misma ventana.
- Movimiento normal: mediana de |rentabilidad diaria| en las `baseline_n` sesiones que terminan
  en la de referencia. "ratio" = |anormal d0| / ese normal (1 = día corriente).

Las horas de apertura y cierre salen de twn.market_hours (13:00 en cierres anticipados).
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from datetime import date, datetime, timezone

from twn.ingest.edgar import ITEM_LABELS
from twn.market_hours import EARLY_CLOSE, NY_TZ, NYSE_EARLY_CLOSES, REGULAR_CLOSE, REGULAR_OPEN

HORIZONS = ("gap", "d0", "d1", "d5")


@dataclass(frozen=True)
class Bar:
    day: date
    open: float
    close: float

    @property
    def open_utc(self) -> datetime:
        return datetime.combine(self.day, REGULAR_OPEN, tzinfo=NY_TZ).astimezone(timezone.utc)

    @property
    def close_utc(self) -> datetime:
        hora = EARLY_CLOSE if self.day in NYSE_EARLY_CLOSES else REGULAR_CLOSE
        return datetime.combine(self.day, hora, tzinfo=NY_TZ).astimezone(timezone.utc)


def _ret(a: float, b: float) -> float:
    return b / a - 1.0


def reference_index(t_utc: datetime, bars: list[Bar]) -> int | None:
    """Índice de la última sesión cerrada en t (o None si no hay ninguna)."""
    ref = None
    for i, b in enumerate(bars):
        if b.close_utc <= t_utc:
            ref = i
        else:
            break
    return ref


def analyze_event(t_utc: datetime, bars: list[Bar], bench: dict[date, Bar] | None = None,
                  baseline_n: int = 60) -> dict | None:
    """Mide la reacción a una presentación hecha en t_utc. None si faltan datos.

    `bars` debe estar ordenado por fecha (solo días con sesión). `bench`: barras del índice
    de referencia por fecha; si falta alguna fecha, las rentabilidades anormales quedan en None.
    """
    if t_utc.tzinfo is None:
        raise ValueError("t_utc debe llevar zona horaria")
    i_ref = reference_index(t_utc, bars)
    if i_ref is None or i_ref < baseline_n or i_ref + 1 >= len(bars):
        return None
    i0 = i_ref + 1
    ref, d0 = bars[i_ref], bars[i0]

    if t_utc >= d0.open_utc:
        timing = "intra"
    elif t_utc.astimezone(NY_TZ).date() == d0.day:
        timing = "pre"
    else:
        timing = "post"

    raw: dict[str, float | None] = {
        "gap": None if timing == "intra" else _ret(ref.close, d0.open),
        "d0": _ret(ref.close, d0.close),
        "d1": _ret(ref.close, bars[i0 + 1].close) if i0 + 1 < len(bars) else None,
        "d5": _ret(ref.close, bars[i0 + 5].close) if i0 + 5 < len(bars) else None,
    }
    end_bar = {"gap": d0, "d0": d0,
               "d1": bars[i0 + 1] if i0 + 1 < len(bars) else None,
               "d5": bars[i0 + 5] if i0 + 5 < len(bars) else None}

    abn: dict[str, float | None] = {}
    for h in HORIZONS:
        abn[h] = None
        if raw[h] is None or bench is None:
            continue
        b_ref, b_end = bench.get(ref.day), bench.get(end_bar[h].day)
        if b_ref is None or b_end is None:
            continue
        b_val = b_end.open if h == "gap" else b_end.close
        abn[h] = raw[h] - _ret(b_ref.close, b_val)

    # Movimiento normal: solo sesiones hasta la de referencia (incluida). Nada posterior a t.
    window = bars[i_ref - baseline_n: i_ref + 1]
    daily = [abs(_ret(a.close, b.close)) for a, b in zip(window, window[1:])]
    normal = statistics.median(daily) if daily else None
    ratio = (abs(abn["d0"]) / normal) if (abn["d0"] is not None and normal) else None

    return {"timing": timing, "ref_day": ref.day.isoformat(), "d0_day": d0.day.isoformat(),
            "raw": raw, "abn": abn, "normal_abs": normal, "ratio": ratio}


def event_groups(form: str, items: list[str]) -> list[str]:
    """Grupos a los que pertenece una presentación. Un 8-K con varios items cuenta en cada uno."""
    if form.startswith("6-K"):
        return ["6-K (sin items)"]
    useful = [i for i in items if i != "9.01"]
    if not useful:
        return ["8-K sin items útiles"]
    return [f"{i} {ITEM_LABELS.get(i, '')}".strip() for i in useful]


def percentile(xs: list[float], q: float) -> float:
    """Percentil con interpolación lineal (q entre 0 y 1)."""
    s = sorted(xs)
    if not s:
        raise ValueError("lista vacía")
    pos = (len(s) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def summarize(xs: list[float], min_n_reliable: int) -> dict:
    """N, media, mediana, media de |x|, desviación, % al alza, p10 y p90."""
    xs = [x for x in xs if x is not None]
    n = len(xs)
    if n == 0:
        return {"n": 0, "fiable": False}
    return {
        "n": n,
        "media": statistics.fmean(xs),
        "mediana": statistics.median(xs),
        "media_abs": statistics.fmean(abs(x) for x in xs),
        "desv": statistics.stdev(xs) if n > 1 else 0.0,
        "pct_sube": sum(x > 0 for x in xs) / n,
        "p10": percentile(xs, 0.10),
        "p90": percentile(xs, 0.90),
        "fiable": n >= min_n_reliable,
    }


def split_train_test(events: list[dict], train_frac: float = 0.7) -> tuple[list[dict], list[dict]]:
    """Separación cronológica: las primeras `train_frac` presentaciones son train, el resto test."""
    ordered = sorted(events, key=lambda e: e["t_utc"])
    k = int(len(ordered) * train_frac)
    return ordered[:k], ordered[k:]

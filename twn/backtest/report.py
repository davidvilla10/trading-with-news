"""Construcción del informe del backtest (Markdown) a partir de eventos ya medidos."""
from __future__ import annotations

from collections import defaultdict

from twn.backtest.reaction import split_train_test, summarize

TIMING_LABEL = {"pre": "antes de apertura", "intra": "con mercado abierto",
                "post": "tras cierre / día sin sesión"}


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x * 100:+.2f}%"


def _row(name: str, s: dict) -> str:
    if s["n"] == 0:
        return f"| {name} | 0 | — | — | — | — | — | — | — | sin datos |"
    marca = "" if s["fiable"] else "poco fiable"
    return (f"| {name} | {s['n']} | {_pct(s['media'])} | {_pct(s['mediana'])} | "
            f"{s['media_abs'] * 100:.2f}% | {s['desv'] * 100:.2f}% | {s['pct_sube'] * 100:.0f}% | "
            f"{_pct(s['p10'])} | {_pct(s['p90'])} | {marca} |")


HEADER = ("| Grupo | N | Media | Mediana | Media abs. | Desv. | % sube | p10 | p90 | Nota |\n"
          "|---|---|---|---|---|---|---|---|---|---|")


def by_group(events: list[dict]) -> dict[str, list[dict]]:
    g: dict[str, list[dict]] = defaultdict(list)
    for e in events:
        for name in e["groups"]:
            g[name].append(e)
    return dict(sorted(g.items()))


def metric_table(groups: dict[str, list[dict]], kind: str, horizon: str, min_n: int) -> str:
    lines = [HEADER]
    for name, evs in groups.items():
        lines.append(_row(name, summarize([e[kind][horizon] for e in evs], min_n)))
    return "\n".join(lines)


def ratio_table(groups: dict[str, list[dict]], min_n: int) -> str:
    lines = ["| Grupo | N | Mediana del ratio | p90 del ratio | % días > 2× lo normal | Nota |",
             "|---|---|---|---|---|---|"]
    for name, evs in groups.items():
        xs = [e["ratio"] for e in evs if e["ratio"] is not None]
        s = summarize(xs, min_n)
        if s["n"] == 0:
            lines.append(f"| {name} | 0 | — | — | — | sin datos |")
            continue
        big = sum(x > 2 for x in xs) / len(xs)
        lines.append(f"| {name} | {s['n']} | {s['mediana']:.2f}× | {s['p90']:.2f}× | {big * 100:.0f}% | "
                     f"{'' if s['fiable'] else 'poco fiable'} |")
    return "\n".join(lines)


def train_test_table(events: list[dict], min_n: int, train_frac: float) -> str:
    train, test = split_train_test(events, train_frac)
    gtr, gte = by_group(train), by_group(test)
    lines = [f"Train: {len(train)} presentaciones (hasta {train[-1]['t_utc'][:10] if train else '—'}); "
             f"test: {len(test)} (desde {test[0]['t_utc'][:10] if test else '—'}).", "",
             "| Grupo | N train | Media abs. anormal d0 train | N test | Media abs. anormal d0 test | Nota |",
             "|---|---|---|---|---|---|"]
    for name in sorted(set(gtr) | set(gte)):
        a = summarize([e["abn"]["d0"] for e in gtr.get(name, [])], min_n)
        b = summarize([e["abn"]["d0"] for e in gte.get(name, [])], min_n)
        fa = f"{a['media_abs'] * 100:.2f}%" if a["n"] else "—"
        fb = f"{b['media_abs'] * 100:.2f}%" if b["n"] else "—"
        nota = "" if (a["fiable"] and b["fiable"]) else "poco fiable"
        lines.append(f"| {name} | {a['n']} | {fa} | {b['n']} | {fb} | {nota} |")
    return "\n".join(lines)


def build_report(events: list[dict], *, start: str, end: str, bench: str, min_n: int,
                 train_frac: float, skipped: list[str]) -> str:
    groups = by_group(events)
    timing_groups: dict[str, list[dict]] = defaultdict(list)
    for e in events:
        timing_groups[TIMING_LABEL[e["timing"]]].append(e)
    timing_groups = dict(sorted(timing_groups.items()))
    gap_events = [e for e in events if e["timing"] != "intra"]

    parts = [
        "# Reacción del precio tras presentaciones 8-K / 6-K",
        "",
        f"Periodo: {start} a {end}. Presentaciones medidas: {len(events)}. Índice de referencia: {bench}.",
        f"Con N < {min_n} (min_n_reliable) el grupo se marca **poco fiable**.",
        "",
        "Esto mide **actividad y reacción histórica**, no recomienda comprar ni vender. "
        "Un 8-K con varios items cuenta en cada grupo, así que los grupos se solapan.",
        "",
        "Rentabilidad **anormal** = acción − índice en la misma ventana, frente al último cierre "
        "anterior a la presentación (sin look-ahead). d0 = primera sesión que cierra tras la "
        "presentación; d1 y d5 = una y cinco sesiones después.",
        "",
        "## Anormal en d0 por tipo de item", "", metric_table(groups, "abn", "d0", min_n), "",
        "## Anormal en d1 por tipo de item", "", metric_table(groups, "abn", "d1", min_n), "",
        "## Anormal en d5 por tipo de item", "", metric_table(groups, "abn", "d5", min_n), "",
        "## Gap de apertura anormal (solo presentadas fuera de mercado)", "",
        metric_table(by_group(gap_events), "abn", "gap", min_n), "",
        "## Tamaño del movimiento frente a lo normal (|anormal d0| / mediana de |rent. diaria| "
        "de las 60 sesiones previas)", "", ratio_table(groups, min_n), "",
        "## Por momento de la presentación (anormal d0, todos los tipos)", "",
        metric_table(timing_groups, "abn", "d0", min_n), "",
        "Nota: en las presentadas con mercado abierto, d0 incluye también lo que se movió esa "
        "mañana antes de la noticia (con precios diarios no se puede separar).", "",
        "## Estabilidad: train frente a test (separación cronológica)", "",
        train_test_table(events, min_n, train_frac), "",
    ]
    if skipped:
        parts += ["## Sin medir", "", *[f"- {s}" for s in skipped], ""]
    return "\n".join(parts)

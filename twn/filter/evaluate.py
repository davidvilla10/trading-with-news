"""Comparar configuraciones del filtro (calidad frente a coste) sobre el mismo conjunto de titulares.

La referencia es la primera configuración (por defecto, todo con Opus). No es la verdad absoluta:
sirve para ver cuánto se pierde al abaratar. Las métricas comparan, titular a titular, si cada
configuración lo marca como relevante (confianza >= umbral) igual que la referencia.
"""
from __future__ import annotations
import json
from dataclasses import dataclass, field

from twn.filter.llm import DEFAULT_MODEL, ESCALATE_BELOW, FIRST_PASS_MODEL, LLMError, Usage
from twn.filter.pipeline import classify_cached, screen


@dataclass(frozen=True)
class Config:
    name: str
    model: str
    first_pass_model: str | None = None
    summary_chars: int = 500
    escalate_below: float = ESCALATE_BELOW


CONFIGS = {
    "opus": Config("opus", DEFAULT_MODEL),
    "haiku_opus": Config("haiku_opus", DEFAULT_MODEL, FIRST_PASS_MODEL),
    "haiku_opus_07": Config("haiku_opus_07", DEFAULT_MODEL, FIRST_PASS_MODEL, escalate_below=0.7),
    "haiku": Config("haiku", FIRST_PASS_MODEL),
    "haiku_titulos": Config("haiku_titulos", FIRST_PASS_MODEL, summary_chars=0),
}


@dataclass
class Run:
    config: Config
    relevant: dict = field(default_factory=dict)   # (ticker, titular) -> dirección
    classified: int = 0
    errors: list = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)


def load_fixture(path: str) -> dict[str, list[dict]]:
    """JSON {ticker: [noticias de Finnhub]} (formato de --save-fixture) o lista (se asume NVDA)."""
    from twn.ingest.finnhub import parse_news
    data = json.loads(open(path, encoding="utf-8").read())
    raw = data if isinstance(data, dict) else {"NVDA": data}
    return {t: parse_news(json.dumps(v)) for t, v in raw.items()}


def run_config(cfg: Config, news: dict[str, list[dict]], tickers: list[str], *, client,
               effort: str, min_confidence: float, cache=None) -> Run:
    run = Run(cfg)
    for ticker, items in news.items():
        kept, _ = screen(items, ticker)
        batch = [{**it, "id": str(i)} for i, it in enumerate(kept)]
        if not batch:
            continue
        try:
            res, _, _ = classify_cached(batch, ticker, tickers, client=client, model=cfg.model,
                                        effort=effort, first_pass_model=cfg.first_pass_model,
                                        cache=cache, usage=run.usage,
                                        summary_chars=cfg.summary_chars,
                                        escalate_below=cfg.escalate_below)
        except LLMError as e:
            run.errors.append(f"{ticker}: {e}")
            continue
        run.classified += len(res)
        for it in batch:
            c = res.get(it["id"])
            if c and c.relevant and c.confidence >= min_confidence:
                run.relevant[(ticker, it["title"])] = c.direction
    return run


def compare(ref: Run, other: Run) -> dict:
    """Precisión y cobertura de other frente a ref, y acuerdo en la dirección."""
    r, o = set(ref.relevant), set(other.relevant)
    both = r & o
    return {
        "relevantes": len(o),
        "precision": len(both) / len(o) if o else 1.0,
        "cobertura": len(both) / len(r) if r else 1.0,
        "direccion": (sum(ref.relevant[k] == other.relevant[k] for k in both) / len(both)
                      if both else 1.0),
        "perdidos": sorted(r - o),
        "sobrantes": sorted(o - r),
    }


def report(runs: list[Run], costs: dict[str, float | None]) -> list[str]:
    ref = runs[0]
    lines = [f"Referencia: {ref.config.name} ({len(ref.relevant)} titulares relevantes)", "",
             "| config | clasificados | relevantes | precisión | cobertura | dirección | coste/ejecución |",
             "|---|---|---|---|---|---|---|"]
    for run in runs:
        m = compare(ref, run)
        c = costs.get(run.config.name)
        coste = f"{c:.3f} $" if c is not None else "?"
        lines.append(f"| {run.config.name} | {run.classified} | {m['relevantes']} | "
                     f"{m['precision']:.0%} | {m['cobertura']:.0%} | {m['direccion']:.0%} | {coste} |")
    for run in runs[1:]:
        m = compare(ref, run)
        if m["perdidos"] or m["sobrantes"]:
            lines += ["", f"{run.config.name} frente a {ref.config.name}:"]
            lines += [f"  - pierde  [{t}] {h[:90]}" for t, h in m["perdidos"]]
            lines += [f"  + añade   [{t}] {h[:90]}" for t, h in m["sobrantes"]]
        if run.errors:
            lines += [f"  ! error {e}" for e in run.errors]
    return lines

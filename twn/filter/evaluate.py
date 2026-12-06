"""Comparar configuraciones del filtro (calidad frente a coste) sobre el mismo conjunto de titulares.

La referencia es la primera configuración (por defecto, todo con Opus). No es la verdad absoluta:
sirve para ver cuánto se pierde al abaratar. Las métricas comparan, titular a titular, si cada
configuración lo marca como relevante (confianza >= umbral) igual que la referencia.
"""
from __future__ import annotations
import json
import time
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
    effort: str | None = None          # None = el de settings.yaml


SONNET = "claude-sonnet-5-5"

CONFIGS = {
    "opus": Config("opus", DEFAULT_MODEL),
    "haiku_opus": Config("haiku_opus", DEFAULT_MODEL, FIRST_PASS_MODEL),
    "haiku_opus_07": Config("haiku_opus_07", DEFAULT_MODEL, FIRST_PASS_MODEL, escalate_below=0.7),
    "sonnet": Config("sonnet", SONNET),
    "haiku_sonnet": Config("haiku_sonnet", SONNET, FIRST_PASS_MODEL),
    "haiku": Config("haiku", FIRST_PASS_MODEL),
    "haiku_medium": Config("haiku_medium", FIRST_PASS_MODEL, effort="medium"),
    "haiku_titulos": Config("haiku_titulos", FIRST_PASS_MODEL, summary_chars=0),
}


def get_config(name: str) -> Config:
    """Configuración por nombre. "ollama:modelo" crea una al vuelo (gratis, local)."""
    if name in CONFIGS:
        return CONFIGS[name]
    if name.startswith("ollama:"):
        return Config(name, name)
    raise KeyError(name)


@dataclass
class Run:
    config: Config
    relevant: dict = field(default_factory=dict)   # (ticker, titular) -> dirección
    classified: int = 0
    errors: list = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    seconds: float = 0.0     # tiempo real de las llamadas (0 si todo salió de la caché)


def load_fixture(path: str) -> dict[str, list[dict]]:
    """JSON {ticker: [noticias de Finnhub]} (formato de --save-fixture) o lista (se asume NVDA)."""
    from twn.ingest.finnhub import parse_news
    data = json.loads(open(path, encoding="utf-8").read())
    raw = data if isinstance(data, dict) else {"NVDA": data}
    return {t: parse_news(json.dumps(v)) for t, v in raw.items()}


def run_config(cfg: Config, news: dict[str, list[dict]], tickers: list[str], *, client,
               effort: str, min_confidence: float, cache=None) -> Run:
    run = Run(cfg)
    t0 = time.monotonic()
    for ticker, items in news.items():
        kept, _ = screen(items, ticker)
        batch = [{**it, "id": str(i)} for i, it in enumerate(kept)]
        if not batch:
            continue
        try:
            res, _, _ = classify_cached(batch, ticker, tickers, client=client, model=cfg.model,
                                        effort=cfg.effort or effort, first_pass_model=cfg.first_pass_model,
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
    run.seconds = time.monotonic() - t0 if run.usage.calls else 0.0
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


def report(runs: list[Run], costs: dict[str, float | None], per_day: int | None = None,
           seconds: dict[str, float] | None = None) -> list[str]:
    """Tabla comparativa. per_day: titulares nuevos al día que pasan el prefiltro (estimación
    del coste diario del ciclo automático, que con la caché solo paga lo nuevo)."""
    ref = runs[0]
    lines = [f"Referencia: {ref.config.name} ({len(ref.relevant)} titulares relevantes)", "",
             "| config | clasificados | relevantes | precisión | cobertura | dirección | "
             "coste/ejecución | coste/titular | coste/día | coste/mes | s/titular |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    seconds = seconds or {}
    for run in runs:
        m = compare(ref, run)
        c = costs.get(run.config.name)
        coste = f"{c:.3f} $" if c is not None else "?"
        unit = c / run.classified if c is not None and run.classified else None
        dia = unit * (per_day or run.classified) if unit is not None else None
        lines.append(f"| {run.config.name} | {run.classified} | {m['relevantes']} | "
                     f"{m['precision']:.0%} | {m['cobertura']:.0%} | {m['direccion']:.0%} | {coste} | "
                     + (f"{unit * 1000:.2f} $/1000 | {dia:.2f} $ | {dia * 30:.1f} $ |" if unit is not None
                        else "? | ? | ? |")
                     + (f" {seconds[run.config.name] / run.classified:.1f} |"
                        if seconds.get(run.config.name) and run.classified else " ? |"))
    lines += ["", f"coste/día: con {per_day or 'tantos'} titulares nuevos al día tras el prefiltro "
                  "(por defecto, los de este conjunto); la caché evita pagar los repetidos."]
    for run in runs[1:]:
        m = compare(ref, run)
        if m["perdidos"] or m["sobrantes"]:
            lines += ["", f"{run.config.name} frente a {ref.config.name}:"]
            lines += [f"  - pierde  [{t}] {h[:90]}" for t, h in m["perdidos"]]
            lines += [f"  + añade   [{t}] {h[:90]}" for t, h in m["sobrantes"]]
        if run.errors:
            lines += [f"  ! error {e}" for e in run.errors]
    return lines

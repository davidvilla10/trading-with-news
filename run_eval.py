"""Compara configuraciones del filtro LLM (calidad frente a coste) sobre titulares guardados.

Uso:  python run_ingest.py --dry-run --save-fixture data/eval/hoy.json   (guarda los titulares)
      python run_eval.py data/eval/hoy.json                               (todas las configuraciones)
      python run_eval.py data/eval/hoy.json --configs opus,sonnet,haiku   (solo algunas)
      python run_eval.py data/eval/hoy.json --per-day 200                 (coste diario estimado)
      python run_eval.py data/eval/hoy.json --configs opus,haiku,ollama:qwen3:8b   (modelo local)

Gasta API la primera vez que ve cada titular con cada configuración (unos 0,5 $ la de Opus).
Repetirlo es gratis: los resultados quedan en data/eval/cache.db y el coste en data/eval/costs.json.
No envía nada a Telegram ni toca la base de noticias. Las configuraciones de Claude necesitan
ANTHROPIC_API_KEY en .env; las ollama:<modelo> son gratis y necesitan Ollama en marcha
(llm.ollama_host en settings.yaml u OLLAMA_HOST; por defecto http://localhost:11434).
"""
import argparse
import json

from twn.config import ROOT, load_env, load_settings
from twn.filter.cache import LLMCache
from twn.filter.evaluate import CONFIGS, get_config, load_fixture, report, run_config
from twn.filter.llm import DEFAULT_EFFORT, make_client

p = argparse.ArgumentParser()
p.add_argument("fixture")
p.add_argument("--configs", default=",".join(CONFIGS))
p.add_argument("--per-day", type=int, default=None,
               help="titulares nuevos al día tras el prefiltro, para estimar el coste diario")
args = p.parse_args()

cfg, env = load_settings(), load_env()
lcfg = cfg.get("llm", {})
names = [n.strip() for n in args.configs.split(",") if n.strip()]
unknown = [n for n in names if n not in CONFIGS and not n.startswith("ollama:")]
if unknown:
    raise SystemExit(f"Configuraciones desconocidas: {unknown}. Hay: {list(CONFIGS)} u ollama:<modelo>")
if any(not n.startswith("ollama:") for n in names) and not env.get("ANTHROPIC_API_KEY"):
    raise SystemExit("Falta ANTHROPIC_API_KEY en .env (o usa solo configuraciones ollama:<modelo>)")

out = ROOT / "data" / "eval"
out.mkdir(parents=True, exist_ok=True)
cache = LLMCache(out / "cache.db")
costs_path = out / "costs.json"
costs = json.loads(costs_path.read_text(encoding="utf-8")) if costs_path.exists() else {}
fx_key = str(args.fixture)

news = load_fixture(args.fixture)
client = make_client(env.get("ANTHROPIC_API_KEY"), ollama_host=lcfg.get("ollama_host"))
runs = []
for name in names:
    run = run_config(get_config(name), news, list(cfg["watchlist"]), client=client,
                     effort=lcfg.get("effort", DEFAULT_EFFORT),
                     min_confidence=lcfg.get("min_confidence", 0.6), cache=cache)
    if run.usage.calls:   # primera vez con este conjunto: se guarda el coste real estimado
        costs.setdefault(fx_key, {})[name] = run.usage.cost_usd()
        costs.setdefault("_segundos", {}).setdefault(fx_key, {})[name] = run.seconds
    runs.append(run)
costs_path.write_text(json.dumps(costs, indent=1), encoding="utf-8")

lines = report(runs, costs.get(fx_key, {}), per_day=args.per_day,
               seconds=costs.get("_segundos", {}).get(fx_key, {}))
(out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
print("\n".join(lines))
print(f"\nInforme: {out / 'report.md'}")

"""Carga de configuración y variables de entorno."""
from __future__ import annotations
import os
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parent.parent


# Variables de entorno que pueden cambiar el modelo del clasificador sin tocar settings.yaml
# (p. ej. en el servidor, desde /etc/twn/twn.env). Solo afectan a la sección llm.
LLM_ENV_OVERRIDES = {"TWN_LLM_MODEL": "model", "TWN_LLM_FIRST_PASS_MODEL": "first_pass_model"}


def load_settings(path: str | Path | None = None, environ: dict | None = None) -> dict:
    p = Path(path) if path else ROOT / "config" / "settings.yaml"
    with open(p, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    environ = os.environ if environ is None else environ
    for var, key in LLM_ENV_OVERRIDES.items():
        if var in environ:
            cfg.setdefault("llm", {})[key] = environ[var].strip()
    return cfg


def load_env(path: str | Path | None = None) -> dict:
    """Lee .env simple (CLAVE=valor). Las variables del sistema tienen prioridad."""
    p = Path(path) if path else ROOT / ".env"
    env: dict[str, str] = {}
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    for k, v in os.environ.items():
        if k.startswith(("TELEGRAM_", "SEC_", "FINNHUB_", "ANTHROPIC_")):
            env[k] = v
    return env

"""Carga de configuración y variables de entorno."""
from __future__ import annotations
import os
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parent.parent


def load_settings(path: str | Path | None = None) -> dict:
    p = Path(path) if path else ROOT / "config" / "settings.yaml"
    with open(p, encoding="utf-8") as f:
        return yaml.safe_load(f)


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

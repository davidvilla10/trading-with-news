"""Ventana de ejecución del servidor (modo sombra) y comandos que se lanzan.

El temporizador del servidor dispara cada pocos minutos todos los días; aquí se
decide en código si toca trabajar, con el calendario de `twn.market_hours`
(sesión en Nueva York, festivos y cierres anticipados de NYSE). Así el horario
de verano y los festivos salen solos, sin tocar el temporizador.

El ciclo de ingesta lleva siempre `--dry-run`: no envía avisos a Telegram ni escribe en
la base de noticias. La única excepción, pedida por David, es el resumen diario del cierre
(`run_daily_summary.py`), marcado como PRUEBA y solo al chat autorizado.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta

from twn.market_hours import NY_TZ, regular_session

# Margen alrededor de la sesión regular: antes de la apertura salen muchas
# noticias (resultados, 8-K) y tras el cierre llegan los resultados de la tarde.
PRE_OPEN_MIN = 30
POST_CLOSE_MIN = 30

INGEST_ARGS = ("run_ingest.py", "--dry-run", "--llm", "--shadow")
EVALUATE_ARGS = ("run_shadow.py",)
SUMMARY_ARGS = ("run_daily_summary.py",)


def in_window(now_utc: datetime, pre_open_min: int = PRE_OPEN_MIN,
              post_close_min: int = POST_CLOSE_MIN) -> bool:
    """True si `now_utc` cae en la sesión regular del día (en Nueva York) con sus márgenes.

    Días sin sesión (fin de semana o festivo de NYSE) devuelven False.
    """
    if now_utc.tzinfo is None:
        raise ValueError("now_utc debe llevar zona horaria (UTC)")
    session = regular_session(now_utc.astimezone(NY_TZ).date())
    if session is None:
        return False
    open_ny, close_ny = session
    return (open_ny - timedelta(minutes=pre_open_min) <= now_utc
            <= close_ny + timedelta(minutes=post_close_min))


def had_session(now_utc: datetime) -> bool:
    """True si el día de Nueva York de `now_utc` tuvo sesión (para la evaluación diaria)."""
    if now_utc.tzinfo is None:
        raise ValueError("now_utc debe llevar zona horaria (UTC)")
    return regular_session(now_utc.astimezone(NY_TZ).date()) is not None


def ingest_command(python: str = sys.executable) -> list[str]:
    """Ciclo de ingesta en modo sombra. Siempre con --dry-run (nunca envía ni guarda en BD)."""
    cmd = [python, *INGEST_ARGS]
    assert "--dry-run" in cmd   # salvaguarda: el servidor nunca envía mensajes reales
    return cmd


def evaluate_command(python: str = sys.executable) -> list[str]:
    """Evaluación de los avisos sombra (solo lee precios de Yahoo; no envía nada)."""
    return [python, *EVALUATE_ARGS]


def summary_command(python: str = sys.executable) -> list[str]:
    """Resumen del cierre (🧪 PRUEBA) al chat autorizado. El periodo activo se decide en
    run_daily_summary.py con la sección daily_summary de settings.yaml."""
    return [python, *SUMMARY_ARGS]

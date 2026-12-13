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
LEARN_ARGS = ("run_learn.py",)
REPORT_WEEKDAY = 4   # viernes (en Nueva York): informe semanal de aprendizaje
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


def ingest_command(python: str = sys.executable, live: bool = False) -> list[str]:
    """Ciclo de ingesta en modo sombra. Siempre con --dry-run (nunca guarda en la BD de noticias).

    Con `live`, añade --live: los avisos sombra nuevos con dirección se envían al chat
    autorizado (twn/live.py), solo si live_alerts está activo ese día.
    """
    cmd = [python, *INGEST_ARGS] + (["--live"] if live else [])
    assert "--dry-run" in cmd   # salvaguarda: el servidor nunca usa el envío antiguo ni la BD
    return cmd


def ingest_plan(now_utc: datetime, cfg: dict) -> tuple[bool, bool]:
    """(toca trabajar, en tiempo real). Con live_alerts activo, la ventana se amplía a
    premercado y tras el cierre (live_alerts.pre_open_min / post_close_min)."""
    from twn.live import live_active
    live = live_active(now_utc.astimezone(NY_TZ).date(), cfg)
    if not live:
        return in_window(now_utc), False
    lc = cfg.get("live_alerts") or {}
    return in_window(now_utc, int(lc.get("pre_open_min", PRE_OPEN_MIN)),
                     int(lc.get("post_close_min", POST_CLOSE_MIN))), True


def evaluate_command(python: str = sys.executable) -> list[str]:
    """Evaluación de los avisos sombra (solo lee precios de Yahoo; no envía nada)."""
    return [python, *EVALUATE_ARGS]


def summary_command(python: str = sys.executable) -> list[str]:
    """Resumen del cierre (🧪 PRUEBA) al chat autorizado. El periodo activo se decide en
    run_daily_summary.py con la sección daily_summary de settings.yaml."""
    return [python, *SUMMARY_ARGS]


def learn_command(now_utc: datetime, cfg: dict, python: str = sys.executable) -> list[str]:
    """Aprendizaje diario tras la evaluación (twn.learning). Los viernes de Nueva York, con
    learning.weekly_report activo, añade --send: informe semanal al chat autorizado."""
    lc = cfg.get("learning") or {}
    cmd = [python, *LEARN_ARGS]
    if lc.get("weekly_report", True) and now_utc.astimezone(NY_TZ).weekday() == REPORT_WEEKDAY:
        cmd.append("--send")
    return cmd

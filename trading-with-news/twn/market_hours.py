"""Horario de mercado en hora de Madrid (15:30-22:00 L-V).

AVISO: no conoce festivos de EE. UU. ni cambios de horario desfasados entre
EE. UU. y Europa (unas semanas al año el cierre es 21:00). TODO: calendario real.
"""
from __future__ import annotations
from datetime import datetime, time
from zoneinfo import ZoneInfo


def _parse(hhmm: str) -> time:
    h, m = hhmm.split(":")
    return time(int(h), int(m))


def is_market_open(now_utc: datetime, tz: str = "Europe/Madrid",
                   open_: str = "15:30", close: str = "22:00") -> bool:
    local = now_utc.astimezone(ZoneInfo(tz))
    if local.weekday() >= 5:
        return False
    return _parse(open_) <= local.time() < _parse(close)

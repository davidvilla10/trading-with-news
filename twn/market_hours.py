"""Horario de la sesión regular de NYSE/Nasdaq.

La sesión se define en hora de Nueva York (9:30-16:00, America/New_York) y se
convierte con zoneinfo. Así el desfase de los cambios de hora entre EE. UU. y
Europa (unas semanas en marzo y en octubre/noviembre, con apertura 14:30 y
cierre 21:00 en Madrid) sale solo, sin tablas de excepciones.

Festivos y cierres anticipados (13:00 en Nueva York) según el calendario
oficial de NYSE: https://www.nyse.com/markets/hours-calendars
(comunicado de NYSE Group del 23-dic-2025 con los calendarios 2026-2028).

Solo cubre sesión regular: ni preapertura ni after-hours.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

NY_TZ = ZoneInfo("America/New_York")
MADRID_TZ = ZoneInfo("Europe/Madrid")

REGULAR_OPEN = time(9, 30)
REGULAR_CLOSE = time(16, 0)
EARLY_CLOSE = time(13, 0)

# Días con el mercado cerrado (fecha en Nueva York -> motivo).
NYSE_HOLIDAYS: dict[date, str] = {
    # 2026
    date(2026, 1, 1): "Año Nuevo",
    date(2026, 1, 19): "Martin Luther King Jr. Day",
    date(2026, 2, 16): "Washington's Birthday",
    date(2026, 4, 3): "Viernes Santo",
    date(2026, 5, 25): "Memorial Day",
    date(2026, 6, 19): "Juneteenth",
    date(2026, 7, 3): "Independence Day (observado)",
    date(2026, 9, 7): "Labor Day",
    date(2026, 11, 26): "Acción de Gracias",
    date(2026, 12, 25): "Navidad",
    # 2027
    date(2027, 1, 1): "Año Nuevo",
    date(2027, 1, 18): "Martin Luther King Jr. Day",
    date(2027, 2, 15): "Washington's Birthday",
    date(2027, 3, 26): "Viernes Santo",
    date(2027, 5, 31): "Memorial Day",
    date(2027, 6, 18): "Juneteenth (observado)",
    date(2027, 7, 5): "Independence Day (observado)",
    date(2027, 9, 6): "Labor Day",
    date(2027, 11, 25): "Acción de Gracias",
    date(2027, 12, 24): "Navidad (observado)",
}

# Días con cierre anticipado a las 13:00 de Nueva York.
NYSE_EARLY_CLOSES: dict[date, str] = {
    date(2026, 11, 27): "día después de Acción de Gracias",
    date(2026, 12, 24): "Nochebuena",
    date(2027, 11, 26): "día después de Acción de Gracias",
}

# Años con calendario verificado. Fuera de ellos solo se aplican fines de semana.
KNOWN_YEARS = frozenset({2026, 2027})

_warned_years: set[int] = set()


def _check_year(day: date) -> None:
    if day.year not in KNOWN_YEARS and day.year not in _warned_years:
        _warned_years.add(day.year)
        log.warning("Sin calendario de festivos NYSE para %s: solo se excluyen "
                    "fines de semana. Actualiza twn/market_hours.py.", day.year)


def regular_session(day: date) -> tuple[datetime, datetime] | None:
    """Apertura y cierre (con zona America/New_York) del día de Nueva York `day`.

    Devuelve None si ese día no hay sesión (fin de semana o festivo).
    """
    if day.weekday() >= 5:
        return None
    _check_year(day)
    if day in NYSE_HOLIDAYS:
        return None
    close = EARLY_CLOSE if day in NYSE_EARLY_CLOSES else REGULAR_CLOSE
    return (datetime.combine(day, REGULAR_OPEN, tzinfo=NY_TZ),
            datetime.combine(day, close, tzinfo=NY_TZ))


def regular_session_madrid(day: date) -> tuple[datetime, datetime] | None:
    """La sesión de `day` (día de Nueva York) expresada en hora de Madrid, para mostrar."""
    session = regular_session(day)
    if session is None:
        return None
    open_ny, close_ny = session
    return open_ny.astimezone(MADRID_TZ), close_ny.astimezone(MADRID_TZ)


def is_market_open(now_utc: datetime) -> bool:
    """True si la sesión regular está abierta en el instante `now_utc` (con zona)."""
    if now_utc.tzinfo is None:
        raise ValueError("now_utc debe llevar zona horaria (UTC)")
    now_ny = now_utc.astimezone(NY_TZ)
    session = regular_session(now_ny.date())
    if session is None:
        return False
    open_ny, close_ny = session
    return open_ny <= now_ny < close_ny

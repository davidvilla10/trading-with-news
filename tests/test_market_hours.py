import logging
from datetime import date, datetime, timezone

import pytest

from twn.market_hours import is_market_open, regular_session, regular_session_madrid


def utc(y, m, d, h, mi):
    return datetime(y, m, d, h, mi, tzinfo=timezone.utc)


def test_open_midweek():
    # miércoles 2 dic 2026, 15:30 Madrid (UTC+1) = 14:30 UTC
    assert is_market_open(utc(2026, 12, 2, 14, 30))
    assert not is_market_open(utc(2026, 12, 2, 14, 29))


def test_close_and_weekend():
    assert not is_market_open(utc(2026, 12, 2, 21, 0))   # 22:00 Madrid
    assert is_market_open(utc(2026, 12, 2, 20, 59))
    assert not is_market_open(utc(2026, 12, 5, 16, 0))   # sábado


# --- Festivos y cierres anticipados (calendario oficial NYSE) ---

def test_holiday_closed_all_day():
    # Acción de Gracias, jueves 26 nov 2026: a las 16:00 Madrid estaría abierto
    assert not is_market_open(utc(2026, 11, 26, 15, 0))
    # Viernes Santo 2026 (3 abr) y 4 de julio observado (viernes 3 jul 2026)
    assert not is_market_open(utc(2026, 4, 3, 15, 0))
    assert not is_market_open(utc(2026, 7, 3, 15, 0))
    # Navidad observada 2027: viernes 24 dic
    assert not is_market_open(utc(2027, 12, 24, 15, 0))
    assert regular_session(date(2026, 11, 26)) is None


def test_day_before_holiday_is_normal():
    # miércoles 25 nov 2026: sesión completa
    assert is_market_open(utc(2026, 11, 25, 20, 59))   # 21:59 Madrid


def test_early_close_day_after_thanksgiving():
    # viernes 27 nov 2026: cierre 13:00 NY = 18:00 UTC = 19:00 Madrid
    assert is_market_open(utc(2026, 11, 27, 14, 30))
    assert is_market_open(utc(2026, 11, 27, 17, 59))
    assert not is_market_open(utc(2026, 11, 27, 18, 0))
    _, close = regular_session_madrid(date(2026, 11, 27))
    assert (close.hour, close.minute) == (19, 0)


def test_early_close_christmas_eve_2026():
    assert is_market_open(utc(2026, 12, 24, 17, 59))
    assert not is_market_open(utc(2026, 12, 24, 18, 0))


# --- Semanas de desfase de horario de verano ---

def test_spring_mismatch_week():
    # EE. UU. adelanta el 8 mar 2026, Europa el 29 mar.
    # Martes 10 mar: 9:30 EDT = 13:30 UTC = 14:30 Madrid; 16:00 EDT = 21:00 Madrid
    assert not is_market_open(utc(2026, 3, 10, 13, 29))
    assert is_market_open(utc(2026, 3, 10, 13, 30))
    assert is_market_open(utc(2026, 3, 10, 19, 59))
    assert not is_market_open(utc(2026, 3, 10, 20, 0))
    open_, close = regular_session_madrid(date(2026, 3, 10))
    assert (open_.hour, open_.minute) == (14, 30)
    assert (close.hour, close.minute) == (21, 0)


def test_autumn_mismatch_week():
    # Europa atrasa el 25 oct 2026, EE. UU. el 1 nov. Martes 27 oct: 14:30-21:00 Madrid
    open_, close = regular_session_madrid(date(2026, 10, 27))
    assert (open_.hour, open_.minute) == (14, 30)
    assert (close.hour, close.minute) == (21, 0)
    assert not is_market_open(utc(2026, 10, 27, 20, 0))


def test_summer_aligned():
    # julio: ambos en verano, 15:30-22:00 Madrid
    open_, close = regular_session_madrid(date(2026, 7, 7))
    assert (open_.hour, open_.minute) == (15, 30)
    assert (close.hour, close.minute) == (22, 0)


def test_weekend_both_days():
    assert not is_market_open(utc(2026, 12, 5, 16, 0))   # sábado
    assert not is_market_open(utc(2026, 12, 6, 16, 0))   # domingo
    assert regular_session(date(2026, 12, 6)) is None


def test_late_utc_uses_new_york_date():
    # viernes 4 dic 2026, 15:59 NY = 20:59 UTC = 21:59 Madrid (mismo día en NY)
    assert is_market_open(utc(2026, 12, 4, 20, 59))
    # lunes 7 dic 2026 a las 00:30 Madrid sigue siendo domingo en NY
    assert not is_market_open(utc(2026, 12, 6, 23, 30))


def test_naive_datetime_rejected():
    with pytest.raises(ValueError):
        is_market_open(datetime(2026, 12, 2, 15, 0))


def test_unknown_year_warns_and_uses_weekdays(caplog):
    with caplog.at_level(logging.WARNING, logger="twn.market_hours"):
        assert is_market_open(utc(2030, 1, 8, 15, 0))     # martes
    assert "2030" in caplog.text

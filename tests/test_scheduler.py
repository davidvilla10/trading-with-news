from datetime import datetime, timezone

import pytest

from twn.scheduler import evaluate_command, had_session, in_window, ingest_command


def utc(y, m, d, h, mi):
    return datetime(y, m, d, h, mi, tzinfo=timezone.utc)


def test_window_normal_day_with_margins():
    # miércoles 2 dic 2026: sesión 14:30-21:00 UTC; margen de 30 min a cada lado
    assert in_window(utc(2026, 12, 2, 14, 0))
    assert not in_window(utc(2026, 12, 2, 13, 59))
    assert in_window(utc(2026, 12, 2, 21, 30))
    assert not in_window(utc(2026, 12, 2, 21, 31))


def test_window_weekend_and_holiday():
    assert not in_window(utc(2026, 12, 5, 16, 0))    # sábado
    assert not in_window(utc(2026, 12, 25, 16, 0))   # Navidad
    assert not had_session(utc(2026, 12, 25, 22, 0))
    assert had_session(utc(2026, 12, 24, 22, 0))


def test_window_early_close():
    # Nochebuena 2026: cierre 13:00 NY = 18:00 UTC; con margen hasta 18:30
    assert in_window(utc(2026, 12, 24, 18, 30))
    assert not in_window(utc(2026, 12, 24, 18, 31))


def test_window_dst_mismatch_week():
    # 16 mar 2027: EE. UU. ya en horario de verano, Europa no -> apertura 13:30 UTC (14:30 Madrid)
    assert in_window(utc(2027, 3, 16, 13, 0))
    assert not in_window(utc(2027, 3, 16, 12, 59))


def test_evening_in_utc_belongs_to_new_york_day():
    # viernes 4 dic 2026 21:15 UTC = 16:15 NY del viernes: aún dentro del margen
    assert in_window(utc(2026, 12, 4, 21, 15))
    # sábado 01:00 UTC = viernes 20:00 NY: fuera
    assert not in_window(utc(2026, 12, 5, 1, 0))


def test_naive_datetime_rejected():
    with pytest.raises(ValueError):
        in_window(datetime(2026, 12, 2, 15, 0))


def test_commands_never_send():
    cmd = ingest_command("python")
    assert cmd == ["python", "run_ingest.py", "--dry-run", "--llm", "--shadow"]
    assert evaluate_command("python") == ["python", "run_shadow.py"]
    assert "send_test.py" not in " ".join(cmd + evaluate_command("python"))

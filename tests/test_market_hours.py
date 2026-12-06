from datetime import datetime, timezone
from twn.market_hours import is_market_open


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

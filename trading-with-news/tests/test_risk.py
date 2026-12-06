from twn.risk import performance_index, current_drawdown, is_frozen, max_position_size, suggested_levels


def test_contribution_not_counted_as_gain():
    # 1000 -> 900 (-10%) y el día siguiente aportas 500: valor 1400 = 900 + 500, rentab. 0%
    rows = [(1000, 0), (900, 0), (1400, 500)]
    assert abs(current_drawdown(rows) - (-0.10)) < 1e-9


def test_contribution_does_not_hide_drawdown():
    rows = [(1000, 0), (800, 0), (1300, 500)]  # sin aporte: 1300 parecería +30%
    assert abs(current_drawdown(rows) - (-0.20)) < 1e-9
    assert is_frozen(rows, 0.20)


def test_not_frozen_above_limit():
    assert not is_frozen([(1000, 0), (850, 0)], 0.20)


def test_empty_and_single():
    assert current_drawdown([]) == 0.0
    assert current_drawdown([(1000, 0)]) == 0.0


def test_max_position_size():
    assert max_position_size(1000, 0, 1000, 0.20) == 200
    assert max_position_size(1000, 150, 1000, 0.20) == 50
    assert max_position_size(1000, 250, 1000, 0.20) == 0
    assert max_position_size(1000, 0, 80, 0.20) == 80


def test_levels():
    lv = suggested_levels(100, 0.05)
    assert lv["stop"] == 95.0 and lv["entry_low"] < 100 < lv["entry_high"] < lv["no_chase_above"]

from twn.config import load_settings
from twn.priority import NewsContext, classify_priority

CFG = load_settings()


def ctx(**kw):
    base = dict(ticker_in_watchlist=True, event_type="acuerdo", sentiment="positive",
                is_new=True, age_seconds=60, market_open=True, price_move_pct=-1.8)
    base.update(kw)
    return NewsContext(**base)


def test_urgent():
    assert classify_priority(ctx(), CFG) == "urgent"


def test_late_downgraded():
    assert classify_priority(ctx(age_seconds=400), CFG) == "relevant"


def test_cap_downgrades():
    assert classify_priority(ctx(), CFG, urgent_today=10) == "relevant"


def test_market_closed_is_digest():
    assert classify_priority(ctx(market_open=False), CFG) == "digest"


def test_not_in_watchlist_or_old_or_neutral():
    assert classify_priority(ctx(ticker_in_watchlist=False), CFG) == "digest"
    assert classify_priority(ctx(is_new=False), CFG) == "digest"
    assert classify_priority(ctx(sentiment="neutral"), CFG) == "digest"


def test_small_move_is_relevant():
    assert classify_priority(ctx(price_move_pct=0.3), CFG) == "relevant"


def test_frozen_suppresses_buys_keeps_negative_on_held():
    assert classify_priority(ctx(), CFG, frozen=True) == "suppressed"
    neg = ctx(sentiment="negative", held=True, event_type="otro")
    assert classify_priority(neg, CFG, frozen=True) == "urgent"
    assert classify_priority(ctx(sentiment="negative"), CFG, frozen=True) == "digest"

"""Backtest de reacción a 8-K/6-K: datos sintéticos, sin red."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from twn.backtest import data as bdata
from twn.backtest.reaction import (Bar, analyze_event, event_groups, percentile,
                                   reference_index, split_train_test, summarize)
from twn.backtest.report import build_report

UTC = timezone.utc


def trading_days(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def make_bars(n=80, start=date(2026, 8, 3), price=100.0, step=0.01):
    """Precio que alterna +1% / -1%: movimiento normal diario = 1%."""
    bars, p = [], price
    for i, d in enumerate(trading_days(start, n)):
        nxt = p * (1 + (step if i % 2 == 0 else -step))
        bars.append(Bar(d, p, nxt))
        p = nxt
    return bars


BARS = make_bars()
DAY = BARS[70].day  # día con sesión con 70 sesiones previas


def at_ny(day: date, hh: int, mm: int) -> datetime:
    from twn.market_hours import NY_TZ
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=NY_TZ).astimezone(UTC)


def test_pre_intra_post_timing():
    pre = analyze_event(at_ny(DAY, 8, 0), BARS)
    intra = analyze_event(at_ny(DAY, 11, 0), BARS)
    post = analyze_event(at_ny(DAY, 16, 30), BARS)
    assert pre["timing"] == "pre" and pre["d0_day"] == DAY.isoformat()
    assert intra["timing"] == "intra" and intra["d0_day"] == DAY.isoformat()
    assert intra["raw"]["gap"] is None
    assert post["timing"] == "post" and post["d0_day"] == BARS[71].day.isoformat()
    # Referencia: último cierre conocido
    assert pre["ref_day"] == BARS[69].day.isoformat()
    assert post["ref_day"] == DAY.isoformat()


def test_weekend_filing_reacts_monday():
    fri = next(b.day for b in BARS[60:] if b.day.weekday() == 4)
    sat = fri + timedelta(days=1)
    r = analyze_event(at_ny(sat, 10, 0), BARS)
    assert r["timing"] == "post"
    assert r["ref_day"] == fri.isoformat()
    assert date.fromisoformat(r["d0_day"]).weekday() == 0


def test_returns_and_horizons():
    r = analyze_event(at_ny(DAY, 8, 0), BARS)
    ref, d0 = BARS[69], BARS[70]
    assert r["raw"]["gap"] == pytest.approx(d0.open / ref.close - 1)
    assert r["raw"]["d0"] == pytest.approx(d0.close / ref.close - 1)
    assert r["raw"]["d1"] == pytest.approx(BARS[71].close / ref.close - 1)
    assert r["raw"]["d5"] == pytest.approx(BARS[75].close / ref.close - 1)


def test_d5_missing_at_end_of_data():
    r = analyze_event(at_ny(BARS[77].day, 8, 0), BARS)
    assert r["raw"]["d1"] is not None and r["raw"]["d5"] is None


def test_abnormal_subtracts_benchmark():
    bench = {b.day: b for b in make_bars(step=0.005)}
    r = analyze_event(at_ny(DAY, 8, 0), BARS, bench)
    bref, bd0 = bench[BARS[69].day], bench[DAY]
    assert r["abn"]["d0"] == pytest.approx(r["raw"]["d0"] - (bd0.close / bref.close - 1))
    assert r["abn"]["gap"] == pytest.approx(r["raw"]["gap"] - (bd0.open / bref.close - 1))


def test_no_lookahead_future_prices_do_not_change_reference_or_baseline():
    t = at_ny(DAY, 8, 0)
    base = analyze_event(t, BARS)
    altered = BARS[:70] + [Bar(b.day, b.open * 3, b.close * 3) for b in BARS[70:]]
    r = analyze_event(t, altered)
    assert r["ref_day"] == base["ref_day"]
    assert r["normal_abs"] == pytest.approx(base["normal_abs"])
    assert r["normal_abs"] == pytest.approx(0.01)


def test_insufficient_history_returns_none():
    assert analyze_event(at_ny(BARS[10].day, 8, 0), BARS) is None
    assert analyze_event(at_ny(BARS[-1].day, 17, 0), BARS) is None


def test_early_close_session_time():
    # 27-nov-2026 cierra a las 13:00 NY: una presentación a las 14:00 ya es "tras cierre".
    days = trading_days(date(2026, 8, 3), 200)
    days = [d for d in days if d != date(2026, 11, 26)]  # Acción de Gracias
    bars = [Bar(d, 100, 100) for d in days]
    i = reference_index(at_ny(date(2026, 11, 27), 14, 0), bars)
    assert bars[i].day == date(2026, 11, 27)


def test_naive_datetime_rejected():
    with pytest.raises(ValueError):
        analyze_event(datetime(2026, 11, 2, 12, 0), BARS)


def test_event_groups():
    assert event_groups("8-K", ["2.02", "9.01"]) == ["2.02 resultados"]
    assert event_groups("8-K", ["1.01", "8.01"]) == ["1.01 acuerdo material", "8.01 otros eventos"]
    assert event_groups("8-K", ["9.01"]) == ["8-K sin items útiles"]
    assert event_groups("6-K", []) == ["6-K (sin items)"]


def test_summarize_and_reliability():
    s = summarize([0.01, -0.02, 0.03, None], min_n_reliable=20)
    assert s["n"] == 3 and not s["fiable"]
    assert s["media_abs"] == pytest.approx(0.02)
    assert s["pct_sube"] == pytest.approx(2 / 3)
    assert summarize([0.0] * 20, 20)["fiable"]
    assert summarize([], 20) == {"n": 0, "fiable": False}
    assert percentile([1, 2, 3, 4, 5], 0.5) == 3
    assert percentile([0, 10], 0.1) == pytest.approx(1)


def test_split_is_chronological():
    evs = [{"t_utc": f"2026-0{m}-01T00:00:00+00:00"} for m in (5, 1, 3, 2, 4)]
    tr, te = split_train_test(evs, 0.6)
    assert [e["t_utc"][:7] for e in tr] == ["2026-01", "2026-02", "2026-03"]
    assert max(e["t_utc"] for e in tr) < min(e["t_utc"] for e in te)


def test_report_shows_n_and_marks_unreliable():
    evs = []
    for k, day in enumerate(b.day for b in BARS[61:66]):
        r = analyze_event(at_ny(day, 8, 0), BARS, {b.day: b for b in BARS})
        evs.append({**r, "t_utc": at_ny(day, 8, 0).isoformat(), "groups": ["2.02 resultados"]})
    rep = build_report(evs, start="2026-01-01", end="2026-12-01", bench="QQQ", min_n=20,
                       train_frac=0.7, skipped=[])
    assert "| 2.02 resultados | 5 |" in rep
    assert "poco fiable" in rep
    assert "mejor" not in rep.lower()


def test_parse_yahoo_chart_uses_ny_date_and_skips_nulls():
    ts1 = int(datetime(2026, 11, 2, 14, 30, tzinfo=UTC).timestamp())  # 9:30 NY
    ts2 = int(datetime(2026, 11, 3, 14, 30, tzinfo=UTC).timestamp())
    payload = json.dumps({"chart": {"result": [{"timestamp": [ts1, ts2],
                          "indicators": {"quote": [{"open": [10.0, None], "close": [11.0, 12.0]}]}}]}})
    bars = bdata.parse_yahoo_chart(payload)
    assert bars == [Bar(date(2026, 11, 2), 10.0, 11.0)]


def test_parse_yahoo_error():
    with pytest.raises(ValueError):
        bdata.parse_yahoo_chart(json.dumps({"chart": {"result": None, "error": {"code": "Not Found"}}}))


def test_csv_roundtrip_and_offline_cache(tmp_path):
    bdata.write_bars_csv(tmp_path / "prices" / "NVDA.csv", BARS[:3])
    assert bdata.load_prices("NVDA", tmp_path, offline=True) == [
        Bar(b.day, round(b.open, 6), round(b.close, 6)) for b in BARS[:3]]
    with pytest.raises(FileNotFoundError):
        bdata.load_prices("AMD", tmp_path, offline=True)


def test_fetch_filings_survives_errors_and_filters_forms(monkeypatch):
    feed = """<feed xmlns="http://www.w3.org/2005/Atom">
      <entry><title>8-K - x</title><link href="u1"/><updated>2026-11-17T16:20:51-05:00</updated>
        <id>id1</id><summary>Item 2.02 Item 9.01</summary></entry>
      <entry><title>4 - y</title><link href="u2"/><updated>2026-11-18T10:00:00-05:00</updated>
        <id>id2</id><summary></summary></entry></feed>"""
    calls = []

    def fake_fetch(url, ua):
        calls.append(url)
        if "CIK0000002488" in url:
            raise TimeoutError("timed out")
        return feed

    monkeypatch.setattr(bdata, "sec_fetch", fake_fetch)
    out = bdata.fetch_filings({"NVDA": {"cik": 1045810}, "AMD": {"cik": 2488}}, ["8-K", "6-K"], "ua")
    assert len(calls) == 4
    assert out == [{"ticker": "NVDA", "form": "8-K", "items": ["2.02", "9.01"],
                    "published_at": "2026-11-17T21:20:51+00:00", "url": "u1"}]


def test_yahoo_url_follows_days_with_warmup():
    from urllib.parse import parse_qs, urlsplit
    q = parse_qs(urlsplit(bdata.yahoo_url("NVDA", date(2023, 12, 7), date(2026, 12, 6))).query)
    p1 = datetime.fromtimestamp(int(q["period1"][0]), UTC).date()
    p2 = datetime.fromtimestamp(int(q["period2"][0]), UTC).date()
    assert p1 == date(2023, 12, 7) - bdata.timedelta(days=bdata.WARMUP_DAYS)
    assert p2 == date(2026, 12, 7)
    assert "range=" not in bdata.yahoo_url("NVDA", date(2026, 1, 1), date(2026, 2, 1))


def test_load_prices_refetches_when_cache_too_short(tmp_path, monkeypatch):
    corta = [Bar(date(2025, 3, 3), 1.0, 1.0), Bar(date(2025, 3, 4), 1.0, 1.0)]
    bdata.write_bars_csv(tmp_path / "prices" / "NVDA.csv", corta)
    pedidas = []
    larga = [Bar(date(2023, 8, 1), 2.0, 2.0)] + corta

    def fake_fetch(ticker, start, end, **kw):
        pedidas.append((ticker, start, end))
        return larga

    monkeypatch.setattr(bdata, "fetch_yahoo", fake_fetch)
    # cubre el último año: no descarga
    assert bdata.load_prices("NVDA", tmp_path, start=date(2025, 7, 1), end=date(2026, 1, 1)) == corta
    assert pedidas == []
    # 3 años: la caché empieza tarde → descarga y la sustituye
    got = bdata.load_prices("NVDA", tmp_path, start=date(2023, 12, 7), end=date(2026, 12, 6))
    assert pedidas == [("NVDA", date(2023, 12, 7), date(2026, 12, 6))] and got[0].day == date(2023, 8, 1)
    assert bdata.read_bars_csv(tmp_path / "prices" / "NVDA.csv")[0].day == date(2023, 8, 1)
    # offline: usa la caché aunque sea corta, sin red
    bdata.write_bars_csv(tmp_path / "prices" / "AMD.csv", corta)
    assert bdata.load_prices("AMD", tmp_path, offline=True, start=date(2023, 12, 7)) == corta

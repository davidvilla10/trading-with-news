from twn.ingest.edgar import parse_feed, feed_url
from twn.db import connect, insert_news
from twn.formatting import format_alert
from twn.telegram_bot import is_authorized

XML = """<?xml version="1.0" encoding="ISO-8859-1"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>8-K - NVIDIA CORP (0001045810) (Filer)</title>
<link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/x-index.htm"/>
<updated>2026-12-02T15:31:05-05:00</updated>
<id>urn:tag:sec.gov,2008:accession-number=0001045810-26-000001</id></entry>
</feed>"""


def test_parse_feed():
    items = parse_feed(XML)
    assert len(items) == 1
    it = items[0]
    assert it["form"] == "8-K" and it["published_at"].startswith("2026-12-02T20:31:05")
    assert it["external_id"].endswith("0001045810-26-000001")


def test_feed_url_zero_padded():
    assert "CIK=0000002488" in feed_url(2488)


def test_news_dedup():
    conn = connect(":memory:")
    kw = dict(source="edgar", external_id="a1", ticker="NVDA", title="t", url=None,
              published_at=None, received_at="2026-12-02T20:00:00+00:00")
    assert insert_news(conn, **kw) is not None
    assert insert_news(conn, **kw) is None
    assert conn.execute("SELECT COUNT(*) FROM news").fetchone()[0] == 1


def test_format_alert_flags_low_n():
    txt = format_alert(priority="urgent", ticker="NVDA", age_seconds=180, source="8-K",
                       summary="Acuerdo de suministro.", move_pct=-1.8, hist_n=6, hist_mean_pct=1.1,
                       levels={"entry_low": 118, "entry_high": 119.5, "no_chase_above": 121, "stop": 113.5},
                       max_size_eur=200, related=["AMD", "TSM"])
    assert "hace 3 min" in txt and "poco fiable" in txt and "-1,8%" in txt and "AMD, TSM" in txt


def test_only_authorized_chat():
    assert is_authorized({"message": {"chat": {"id": 42}}}, "42")
    assert not is_authorized({"message": {"chat": {"id": 7}}}, "42")
    assert not is_authorized({}, "42")

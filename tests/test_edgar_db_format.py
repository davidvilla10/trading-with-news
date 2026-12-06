from twn.ingest.edgar import parse_feed, feed_url, extract_items, label_items, is_relevant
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


def test_filter_only_news_forms():
    allowed = ["8-K", "8-K/A", "6-K"]
    assert is_relevant("8-K", allowed) and is_relevant("6-K", allowed)
    for noise in ["4", "144", "DEFA14A", "13F-HR", "S-3ASR", "SCHEDULE 13G/A"]:
        assert not is_relevant(noise, allowed)


def test_extract_items_and_labels():
    html = "<b>Filed:</b> 2026-12-04 Item 2.02: Results of Operations Item 9.01: Financial Statements"
    items = extract_items(html)
    assert items == ["2.02", "9.01"]
    assert label_items(items) == "resultados"      # 9.01 (anexos) no aporta
    assert extract_items("") == [] and extract_items(None) == []


def test_parse_feed_items_default_empty():
    assert parse_feed(XML)[0]["items"] == []


def test_insert_news_stores_form_and_items():
    conn = connect(":memory:")
    insert_news(conn, source="edgar", external_id="z", ticker="AMD", title="t", url=None,
                published_at=None, received_at="2026-12-02T20:00:00+00:00", form="8-K", items="2.02")
    row = conn.execute("SELECT form, items FROM news").fetchone()
    assert (row["form"], row["items"]) == ("8-K", "2.02")

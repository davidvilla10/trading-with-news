import json
import sqlite3
from twn.db import connect, insert_news, is_duplicate_title, normalize_title, mark_notified, notified_today
from twn.ingest.finnhub import parse_news, keyword_hits, news_url, redact

SAMPLE = json.dumps([
    {"category": "company", "datetime": 1796569192, "headline": "NVIDIA signs supply agreement with X",
     "id": 123, "source": "Reuters", "summary": "A big deal.", "url": "https://x/1", "related": "NVDA"},
    {"datetime": 0, "headline": "Sin fecha", "id": 124, "source": "Y", "url": "https://x/2"},
    {"headline": "", "id": 125},
])


def test_parse_news():
    items = parse_news(SAMPLE)
    assert len(items) == 2                       # el titular vacío se descarta
    assert items[0]["published_at"].startswith("2026-12-") and items[0]["publisher"] == "Reuters"
    assert items[1]["published_at"] is None
    assert parse_news("{}") == [] and parse_news("[]") == []


def test_keyword_hits_whole_words():
    kws = ["deal", "ban", "agreement", "ceo", "jensen huang"]
    assert keyword_hits("Government signs agreements; CEO Jensen Huang comments", kws) == ["agreement", "ceo", "jensen huang"]
    assert keyword_hits("Bank of America downgrades; banner ad", kws) == []   # 'ban' no casa con bank/banner
    assert keyword_hits("US plans chip ban on exports", kws) == ["ban"]


def test_url_and_redaction():
    url = news_url("NVDA", "SECRET")
    assert "symbol=NVDA" in url and "token=SECRET" in url
    assert "SECRET" not in redact(f"fallo en {url}", "SECRET")


def test_dedupe_title():
    conn = connect(":memory:")
    now = "2026-12-06T10:00:00+00:00"
    insert_news(conn, source="finnhub", external_id="a", ticker="NVDA", title="NVIDIA Signs Deal!", url=None,
                published_at=None, received_at=now)
    # received_at fijo en el pasado: lo reescribimos para que caiga dentro de la ventana
    conn.execute("UPDATE news SET received_at=datetime('now')")
    assert is_duplicate_title(conn, "NVDA", "nvidia signs deal")
    assert not is_duplicate_title(conn, "AMD", "nvidia signs deal")
    assert not is_duplicate_title(conn, "NVDA", "otro titular distinto")
    assert normalize_title("  A,  B!! ") == "a b"


def test_notified_counter_and_migration():
    conn = connect(":memory:")
    insert_news(conn, source="finnhub", external_id="a", ticker="NVDA", title="t", url=None,
                published_at=None, received_at="x")
    conn.execute("UPDATE news SET received_at=datetime('now')")
    assert notified_today(conn, "finnhub") == 0
    mark_notified(conn, 1)
    assert notified_today(conn, "finnhub") == 1


def test_migration_on_old_db(tmp_path):
    p = str(tmp_path / "old.db")
    old = sqlite3.connect(p)
    old.executescript("""CREATE TABLE news (id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL,
        external_id TEXT NOT NULL, ticker TEXT, title TEXT NOT NULL, form TEXT, items TEXT, url TEXT,
        published_at TEXT, received_at TEXT NOT NULL, UNIQUE(source, external_id));""")
    old.commit(); old.close()
    conn = connect(p)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(news)")}
    assert {"summary", "publisher", "notified"} <= cols


def test_load_env_reads_finnhub_from_system(monkeypatch, tmp_path):
    from twn.config import load_env
    monkeypatch.setenv("FINNHUB_API_KEY", "abc")
    assert load_env(tmp_path / "no_existe.env")["FINNHUB_API_KEY"] == "abc"

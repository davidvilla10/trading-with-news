"""SQLite: noticias, alertas, decisiones, resultados y aportaciones."""
from __future__ import annotations
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS news (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT NOT NULL,
  external_id TEXT NOT NULL,
  ticker TEXT,
  title TEXT NOT NULL,
  form TEXT,
  items TEXT,
  url TEXT,
  published_at TEXT,
  received_at TEXT NOT NULL,
  UNIQUE(source, external_id)
);
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  news_id INTEGER REFERENCES news(id),
  ticker TEXT NOT NULL,
  priority TEXT NOT NULL,
  event_type TEXT,
  sentiment TEXT,
  age_seconds REAL,
  price_at_alert REAL,
  entry_low REAL, entry_high REAL, no_chase_above REAL, stop REAL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  alert_id INTEGER NOT NULL REFERENCES alerts(id),
  decision TEXT NOT NULL CHECK(decision IN ('opere','ignore','seguir')),
  decided_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outcomes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  alert_id INTEGER NOT NULL REFERENCES alerts(id),
  horizon TEXT NOT NULL,
  price REAL,
  move_pct REAL,
  entry_filled INTEGER,
  UNIQUE(alert_id, horizon)
);
CREATE TABLE IF NOT EXISTS equity (
  date TEXT PRIMARY KEY,
  value REAL NOT NULL,
  contribution REAL NOT NULL DEFAULT 0
);
"""


def connect(path: str = "logs/twn.db") -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    return conn


def insert_news(conn, *, source, external_id, ticker, title, url, published_at, received_at,
                form=None, items=None):
    """Inserta una noticia. Devuelve su id, o None si ya existía (deduplicación)."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO news(source,external_id,ticker,title,form,items,url,published_at,received_at)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (source, external_id, ticker, title, form, items, url, published_at, received_at),
    )
    conn.commit()
    return cur.lastrowid if cur.rowcount else None

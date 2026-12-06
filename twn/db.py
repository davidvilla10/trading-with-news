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


# Columnas añadidas después del primer esquema: se migran en bases ya existentes.
MIGRATIONS = {"news": [("summary", "TEXT"), ("publisher", "TEXT"), ("notified", "INTEGER DEFAULT 0")]}


def _migrate(conn) -> None:
    for table, cols in MIGRATIONS.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        for name, decl in cols:
            if name not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
    conn.commit()


def connect(path: str = "logs/twn.db") -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def insert_news(conn, *, source, external_id, ticker, title, url, published_at, received_at,
                form=None, items=None, summary=None, publisher=None):
    """Inserta una noticia. Devuelve su id, o None si ya existía (deduplicación)."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO news(source,external_id,ticker,title,form,items,url,published_at,received_at,"
        "summary,publisher) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (source, external_id, ticker, title, form, items, url, published_at, received_at, summary, publisher),
    )
    conn.commit()
    return cur.lastrowid if cur.rowcount else None


def normalize_title(title: str) -> str:
    """Minúsculas, sin puntuación ni espacios repetidos: para detectar titulares duplicados."""
    import re
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", (title or "").lower())).strip()


def is_duplicate_title(conn, ticker: str, title: str, hours: int = 24) -> bool:
    """True si ya hay una noticia con el mismo titular (normalizado) para ese valor en las últimas horas."""
    norm = normalize_title(title)
    rows = conn.execute(
        "SELECT title FROM news WHERE ticker=? AND received_at >= datetime('now', ?)",
        (ticker, f"-{int(hours)} hours"),
    ).fetchall()
    return any(normalize_title(r["title"]) == norm for r in rows)


def mark_notified(conn, news_id: int) -> None:
    conn.execute("UPDATE news SET notified=1 WHERE id=?", (news_id,))
    conn.commit()


def notified_today(conn, source: str) -> int:
    """Avisos enviados hoy (día UTC) de una fuente, para aplicar el tope diario."""
    return conn.execute(
        "SELECT COUNT(*) FROM news WHERE source=? AND notified=1 AND date(received_at)=date('now')",
        (source,),
    ).fetchone()[0]

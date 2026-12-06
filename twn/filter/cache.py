"""Caché de clasificaciones del LLM: un titular ya visto no se vuelve a pagar.

SQLite aparte (data/llm_cache.db, ignorado por Git), no la base de noticias: así el --dry-run
sigue sin tocar la base de datos. La clave es el contenido (ticker, titular, resumen) más el
modelo final, para que cambiar de modelo vuelva a clasificar.
"""
from __future__ import annotations
import hashlib
import json
import sqlite3
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from twn.filter.llm import Classification

SCHEMA = """
CREATE TABLE IF NOT EXISTS llm_cache (
  key TEXT PRIMARY KEY,
  kind TEXT NOT NULL,          -- 'class' (clasificación) o 'groups' (agrupación)
  value TEXT NOT NULL,
  created_at TEXT NOT NULL
);
"""


def item_key(ticker: str, title: str, summary: str, model: str) -> str:
    raw = "\x1f".join([ticker, title.strip(), (summary or "").strip()[:500], model])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def groups_key(ticker: str, item_keys: list[str], model: str) -> str:
    raw = "\x1f".join([ticker, model, *sorted(item_keys)])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class LLMCache:
    def __init__(self, path: str | Path = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path))
        self.conn.executescript(SCHEMA)

    def _get(self, key: str, kind: str):
        row = self.conn.execute("SELECT value FROM llm_cache WHERE key=? AND kind=?",
                                (key, kind)).fetchone()
        return json.loads(row[0]) if row else None

    def _put(self, key: str, kind: str, value) -> None:
        self.conn.execute("INSERT OR REPLACE INTO llm_cache VALUES (?,?,?,?)",
                          (key, kind, json.dumps(value, ensure_ascii=False),
                           datetime.now(timezone.utc).isoformat()))
        self.conn.commit()

    def get_class(self, key: str) -> Classification | None:
        v = self._get(key, "class")
        return Classification(**v) if v else None

    def put_class(self, key: str, c: Classification) -> None:
        self._put(key, "class", asdict(c))

    def get_groups(self, key: str) -> list[tuple[str, list[str]]] | None:
        v = self._get(key, "groups")
        return [(lab, ks) for lab, ks in v] if v is not None else None

    def put_groups(self, key: str, groups: list[tuple[str, list[str]]]) -> None:
        self._put(key, "groups", [[lab, ks] for lab, ks in groups])

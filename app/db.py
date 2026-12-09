"""Database storage. Replit PostgreSQL is used when DATABASE_URL is present;
SQLite remains available for local development and isolated tests.

- articles: everything fetched, with a content hash so we never re-draft the
  same story in a later week.
- digests:  one per run (week), status draft -> pushed -> published.
- items:    candidates for a digest; `status` is candidate | kept | dropped.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .config import settings

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  status TEXT NOT NULL DEFAULT 'running',   -- running | ok | error
  log TEXT NOT NULL DEFAULT '',
  stats TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS articles (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER,
  source_id TEXT NOT NULL,
  source_name TEXT NOT NULL,
  source_tier TEXT NOT NULL DEFAULT 'trade',
  url TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  published_at TEXT,
  fetched_at TEXT NOT NULL,
  text TEXT NOT NULL DEFAULT '',
  text_status TEXT NOT NULL DEFAULT 'pending', -- pending | ok | thin | failed
  matched_keywords TEXT NOT NULL DEFAULT '[]',
  used_in_item INTEGER
);

CREATE TABLE IF NOT EXISTS digests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER,
  week_label TEXT NOT NULL,          -- e.g. 2026-week-46
  title TEXT NOT NULL DEFAULT '',
  intro TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'draft', -- draft | pushed | published
  webflow_item_id TEXT,
  created_at TEXT NOT NULL,
  pushed_at TEXT,
  published_at TEXT
);

CREATE TABLE IF NOT EXISTS items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  digest_id INTEGER NOT NULL,
  position INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'candidate', -- candidate | kept | dropped
  headline TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  take TEXT NOT NULL DEFAULT '',
  source_name TEXT NOT NULL DEFAULT '',
  source_url TEXT NOT NULL DEFAULT '',
  source_date TEXT,
  primary_source TEXT,
  category_slug TEXT NOT NULL DEFAULT '',
  related_page_url TEXT NOT NULL DEFAULT '',
  region TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT '',
  confidence TEXT NOT NULL DEFAULT 'medium',
  flags TEXT NOT NULL DEFAULT '[]',
  check_result TEXT NOT NULL DEFAULT '{}',
  article_ids TEXT NOT NULL DEFAULT '[]',
  webflow_item_id TEXT,
  updated_at TEXT NOT NULL
);
"""


class PostgresConnection:
    """Small DB-API adapter so the existing queries work with psycopg."""

    def __init__(self, connection):
        self._connection = connection

    def execute(self, query: str, params=()):
        return self._connection.execute(query.replace("?", "%s"), params)

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def close(self) -> None:
        self._connection.close()

    def ensure_ready(self) -> bool:
        """Prepare a long-lived connection for the next request.

        Ends any read transaction left open by an earlier request (the server
        may terminate connections that sit "idle in transaction"), then checks
        the connection still works. Returns False when it must be replaced.
        """
        import psycopg

        c = self._connection
        if c.closed or c.broken:
            return False
        try:
            if c.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                c.rollback()
            c.execute("SELECT 1")
            c.rollback()
            return True
        except psycopg.Error:
            try:
                c.close()
            except psycopg.Error:
                pass
            return False


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect(path: Path | None = None):
    """Connect to Replit PostgreSQL, or SQLite for local/test use.

    Passing a path explicitly always selects SQLite. PostgreSQL schema is
    managed by migrations/ and is deliberately not changed at app startup.
    """
    if path is None and settings.database_url:
        import psycopg
        from psycopg.rows import dict_row

        raw = psycopg.connect(settings.database_url, row_factory=dict_row)
        return PostgresConnection(raw)

    p = path or settings.db_path
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SQLITE_SCHEMA)
    return conn


@contextmanager
def tx(conn):
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


# ---- runs -------------------------------------------------------------------

def start_run(conn) -> int:
    cur = conn.execute("INSERT INTO runs (started_at) VALUES (?) RETURNING id", (now_iso(),))
    run_id = cur.fetchone()["id"]
    conn.commit()
    return run_id


def log_run(conn, run_id: int, line: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
    conn.execute("UPDATE runs SET log = log || ? WHERE id = ?", (f"[{stamp}] {line}\n", run_id))
    conn.commit()


def finish_run(conn, run_id: int, status: str, stats: dict) -> None:
    conn.execute(
        "UPDATE runs SET finished_at = ?, status = ?, stats = ? WHERE id = ?",
        (now_iso(), status, json.dumps(stats), run_id),
    )
    conn.commit()


def list_runs(conn, limit: int = 20):
    return conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def get_run(conn, run_id: int):
    return conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()


# ---- articles ---------------------------------------------------------------

def upsert_article(conn, run_id: int, a: dict) -> tuple[int, bool]:
    """Insert an article if its URL is new. Returns (id, is_new)."""
    row = conn.execute("SELECT id FROM articles WHERE url = ?", (a["url"],)).fetchone()
    if row:
        return row["id"], False
    cur = conn.execute(
        """INSERT INTO articles (run_id, source_id, source_name, source_tier, url, title, summary,
           published_at, fetched_at, matched_keywords)
           VALUES (?,?,?,?,?,?,?,?,?,?) RETURNING id""",
        (
            run_id, a["source_id"], a["source_name"], a.get("source_tier", "trade"), a["url"],
            a["title"], a.get("summary", ""), a.get("published_at"), now_iso(),
            json.dumps(a.get("matched_keywords", [])),
        ),
    )
    return cur.fetchone()["id"], True


def set_article_text(conn, article_id: int, text: str, status: str) -> None:
    conn.execute("UPDATE articles SET text = ?, text_status = ? WHERE id = ?", (text, status, article_id))


def get_articles(conn, ids: list[int]):
    if not ids:
        return []
    q = ",".join("?" * len(ids))
    return conn.execute(f"SELECT * FROM articles WHERE id IN ({q})", ids).fetchall()


def articles_for_run(conn, run_id: int):
    return conn.execute("SELECT * FROM articles WHERE run_id = ? ORDER BY published_at DESC", (run_id,)).fetchall()


def previously_used_urls(conn) -> set[str]:
    rows = conn.execute("SELECT url FROM articles WHERE used_in_item IS NOT NULL").fetchall()
    return {r["url"] for r in rows}


# ---- digests ----------------------------------------------------------------

def create_digest(conn, run_id: int, week_label: str, title: str) -> int:
    cur = conn.execute(
        "INSERT INTO digests (run_id, week_label, title, created_at) VALUES (?,?,?,?) RETURNING id",
        (run_id, week_label, title, now_iso()),
    )
    digest_id = cur.fetchone()["id"]
    conn.commit()
    return digest_id


def get_digest(conn, digest_id: int):
    return conn.execute("SELECT * FROM digests WHERE id = ?", (digest_id,)).fetchone()


def latest_digest(conn):
    return conn.execute("SELECT * FROM digests ORDER BY id DESC LIMIT 1").fetchone()


def list_digests(conn, limit: int = 30):
    return conn.execute("SELECT * FROM digests ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def update_digest(conn, digest_id: int, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE digests SET {cols} WHERE id = ?", (*fields.values(), digest_id))
    conn.commit()


# ---- items ------------------------------------------------------------------

ITEM_EDITABLE = {
    "headline", "summary", "take", "source_name", "source_url", "source_date",
    "primary_source", "category_slug", "related_page_url", "region", "status", "position",
}


def add_item(conn, digest_id: int, position: int, data: dict) -> int:
    cur = conn.execute(
        """INSERT INTO items (digest_id, position, status, headline, summary, take, source_name, source_url,
           source_date, primary_source, category_slug, related_page_url, region, reason, confidence,
           flags, check_result, article_ids, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
        (
            digest_id, position, data.get("status", "candidate"), data["headline"], data.get("summary", ""),
            data.get("take", ""), data.get("source_name", ""), data.get("source_url", ""),
            data.get("source_date"), data.get("primary_source"), data.get("category_slug", ""),
            data.get("related_page_url", ""), data.get("region", ""), data.get("reason", ""),
            data.get("confidence", "medium"), json.dumps(data.get("flags", [])),
            json.dumps(data.get("check_result", {})), json.dumps(data.get("article_ids", [])), now_iso(),
        ),
    )
    item_id = cur.fetchone()["id"]
    for aid in data.get("article_ids", []):
        conn.execute("UPDATE articles SET used_in_item = ? WHERE id = ?", (item_id, aid))
    conn.commit()
    return item_id


def items_for_digest(conn, digest_id: int):
    return conn.execute(
        "SELECT * FROM items WHERE digest_id = ? ORDER BY position, id", (digest_id,)
    ).fetchall()


def kept_items(conn, digest_id: int):
    return conn.execute(
        "SELECT * FROM items WHERE digest_id = ? AND status = 'kept' ORDER BY position, id", (digest_id,)
    ).fetchall()


def get_item(conn, item_id: int):
    return conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()


def update_item(conn, item_id: int, **fields) -> None:
    fields = {k: v for k, v in fields.items() if k in ITEM_EDITABLE or k in {"flags", "check_result", "webflow_item_id", "confidence"}}
    if not fields:
        return
    for k in ("flags", "check_result"):
        if k in fields and not isinstance(fields[k], str):
            fields[k] = json.dumps(fields[k])
    fields["updated_at"] = now_iso()
    cols = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE items SET {cols} WHERE id = ?", (*fields.values(), item_id))
    conn.commit()


def row_to_dict(row) -> dict:
    d = dict(row)
    for k in ("flags", "check_result", "article_ids", "matched_keywords", "stats"):
        if k in d and isinstance(d[k], str):
            try:
                d[k] = json.loads(d[k])
            except json.JSONDecodeError:
                pass
    return d

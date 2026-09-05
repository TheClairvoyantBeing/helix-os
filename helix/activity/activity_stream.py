"""Temporal Activity Stream Indexer for Personal Digital Footprint."""
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "db" / "activity_stream.db"

def get_connection():
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn

def init_activity_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = get_connection()
    with conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS activities (
                id TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                action TEXT NOT NULL,
                title TEXT,
                url TEXT,
                content TEXT,
                timestamp TEXT NOT NULL
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_activity_time ON activities(timestamp);")
    conn.close()

init_activity_db()

def log_activity(source: str, action: str, title: str, url: str = "", content: str = "") -> dict:
    act_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection()
    with conn:
        conn.execute(
            "INSERT INTO activities (id, source, action, title, url, content, timestamp) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (act_id, source, action, title, url, content[:2000], now)
        )
    conn.close()
    return {"id": act_id, "source": source, "title": title, "timestamp": now}

def query_timeline(limit: int = 50) -> list:
    conn = get_connection()
    rows = conn.execute("SELECT * FROM activities ORDER BY timestamp DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]

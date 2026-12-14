"""SQLite persistence for campaigns, their deliverables and settings."""
from __future__ import annotations

import json
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS campaigns (
    id             TEXT PRIMARY KEY,
    title          TEXT NOT NULL,
    brief          TEXT NOT NULL,
    channels       TEXT NOT NULL,
    status         TEXT NOT NULL,
    stage          TEXT NOT NULL,
    strategy       TEXT,
    review_summary TEXT,
    error          TEXT,
    created_at     TEXT NOT NULL,
    finished_at    TEXT
);
CREATE TABLE IF NOT EXISTS deliverables (
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    agent       TEXT NOT NULL,
    position    INTEGER NOT NULL,
    assignment  TEXT NOT NULL DEFAULT '',
    content     TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'queued',
    review      TEXT,
    revisions   INTEGER NOT NULL DEFAULT 0,
    approved    INTEGER NOT NULL DEFAULT 0,
    model       TEXT,
    error       TEXT,
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (campaign_id, agent)
);
"""

# Campaign status: running | complete | failed
# Campaign stage:  planning | writing | reviewing | revising | done
# Deliverable status: queued | writing | drafted | revising | ready | failed
CAMPAIGN_COLUMNS = {"title", "status", "stage", "strategy", "review_summary", "error", "finished_at"}
DELIVERABLE_COLUMNS = {"assignment", "content", "status", "review", "revisions", "approved", "model", "error"}
JSON_COLUMNS = {"channels", "strategy", "review"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def provisional_title(brief: str) -> str:
    words = brief.split()
    title = " ".join(words[:7])
    return (title[:1].upper() + title[1:] + ("…" if len(words) > 7 else "")) or "Untitled campaign"


def _decode(row: sqlite3.Row) -> dict:
    data = dict(row)
    for key in JSON_COLUMNS & data.keys():
        data[key] = json.loads(data[key]) if data[key] else None
    if "approved" in data:
        data["approved"] = bool(data["approved"])
    return data


class Store:
    def __init__(self, path):
        self.path = str(path)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    # settings -------------------------------------------------------------

    def get_setting(self, key: str, default=None):
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def set_setting(self, key: str, value) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value)),
            )

    # campaigns ------------------------------------------------------------

    def create_campaign(self, brief: str, channels: list[str]) -> str:
        campaign_id = secrets.token_hex(6)
        stamp = now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO campaigns (id, title, brief, channels, status, stage, created_at) "
                "VALUES (?, ?, ?, ?, 'running', 'planning', ?)",
                (campaign_id, provisional_title(brief), brief, json.dumps(channels), stamp),
            )
            conn.executemany(
                "INSERT INTO deliverables (campaign_id, agent, position, updated_at) VALUES (?, ?, ?, ?)",
                [(campaign_id, agent, i, stamp) for i, agent in enumerate(channels)],
            )
        return campaign_id

    def get_campaign(self, campaign_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
            if row is None:
                return None
            parts = conn.execute(
                "SELECT * FROM deliverables WHERE campaign_id = ? ORDER BY position", (campaign_id,)
            ).fetchall()
        campaign = _decode(row)
        campaign["deliverables"] = [_decode(p) for p in parts]
        return campaign

    def list_campaigns(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM campaigns ORDER BY created_at DESC, rowid DESC").fetchall()
            parts = conn.execute(
                "SELECT campaign_id, agent, status, approved FROM deliverables ORDER BY position"
            ).fetchall()
        by_campaign: dict[str, list[dict]] = {}
        for part in parts:
            by_campaign.setdefault(part["campaign_id"], []).append(_decode(part))
        campaigns = [_decode(row) for row in rows]
        for campaign in campaigns:
            campaign["deliverables"] = by_campaign.get(campaign["id"], [])
        return campaigns

    def update_campaign(self, campaign_id: str, **fields) -> None:
        self._update("campaigns", CAMPAIGN_COLUMNS, "id = ?", [campaign_id], fields)

    def update_deliverable(self, campaign_id: str, agent: str, **fields) -> None:
        fields["updated_at"] = now()
        self._update(
            "deliverables", DELIVERABLE_COLUMNS | {"updated_at"},
            "campaign_id = ? AND agent = ?", [campaign_id, agent], fields,
        )

    def delete_campaign(self, campaign_id: str) -> bool:
        with self._connect() as conn:
            return conn.execute("DELETE FROM campaigns WHERE id = ?", (campaign_id,)).rowcount > 0

    def fail_interrupted(self) -> int:
        """Close out work that was in flight when the server last stopped."""
        stamp = now()
        with self._connect() as conn:
            conn.execute(
                "UPDATE deliverables SET status = 'failed', updated_at = ?, "
                "error = 'Hive was restarted before this piece was finished.' "
                "WHERE status IN ('queued', 'writing')", (stamp,),
            )
            conn.execute(
                "UPDATE deliverables SET status = 'ready', updated_at = ? "
                "WHERE status IN ('drafted', 'revising')", (stamp,),
            )
            return conn.execute(
                "UPDATE campaigns SET status = 'failed', stage = 'done', finished_at = ?, "
                "error = 'Hive was restarted while this campaign was running.' "
                "WHERE status = 'running'", (stamp,),
            ).rowcount

    def _update(self, table: str, allowed: set[str], where: str, where_args: list, fields: dict) -> None:
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"Unknown column(s) for {table}: {sorted(unknown)}")
        if not fields:
            return
        assignments = ", ".join(f"{column} = ?" for column in fields)
        values = [
            json.dumps(value) if column in JSON_COLUMNS and value is not None else value
            for column, value in fields.items()
        ]
        with self._connect() as conn:
            conn.execute(f"UPDATE {table} SET {assignments} WHERE {where}", values + where_args)

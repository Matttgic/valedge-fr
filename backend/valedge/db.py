"""Couche de persistance SQLite en mode WAL pour ValEdge FR."""
from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from valedge.config import DEFAULT_BANKROLL, DEFAULT_KELLY_FRACTION


class Database:
    """Gestionnaire thread-safe SQLite WAL avec schéma initialisé automatiquement."""

    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=15000;")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS cycles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    duration_s REAL DEFAULT 0,
                    sharp_quotes INTEGER DEFAULT 0,
                    book_quotes INTEGER DEFAULT 0,
                    matched_matches INTEGER DEFAULT 0,
                    opportunities_count INTEGER DEFAULT 0,
                    sniper_refreshed INTEGER DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'running'
                );

                CREATE TABLE IF NOT EXISTS quote_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    selection_key TEXT NOT NULL,
                    bookmaker TEXT NOT NULL,
                    odds REAL NOT NULL,
                    ts TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_qh_sel_ts ON quote_history(selection_key, bookmaker, ts);

                CREATE TABLE IF NOT EXISTS current_opportunities (
                    id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS paper_bets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bet_key TEXT NOT NULL UNIQUE,
                    match_key TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    kickoff TEXT NOT NULL,
                    sport TEXT NOT NULL,
                    league TEXT NOT NULL,
                    home TEXT NOT NULL,
                    away TEXT NOT NULL,
                    bookmaker TEXT NOT NULL,
                    bookmaker_label TEXT NOT NULL,
                    market TEXT NOT NULL,
                    period TEXT NOT NULL,
                    line REAL,
                    outcome TEXT NOT NULL,
                    book_odds REAL NOT NULL,
                    fair_prob REAL NOT NULL,
                    raw_edge REAL NOT NULL,
                    eff_edge REAL NOT NULL,
                    verdict TEXT NOT NULL,
                    sharp_sources TEXT NOT NULL,
                    primary_sharp TEXT NOT NULL,
                    sharp_age_s INTEGER,
                    freshness_tier TEXT NOT NULL,
                    steam_warning INTEGER NOT NULL DEFAULT 0,
                    kelly_stake_pct REAL NOT NULL,
                    min_odds REAL NOT NULL,
                    url TEXT NOT NULL,
                    secondary_url TEXT,
                    playable_odds REAL,
                    playable_checked_at TEXT,
                    closing_fair_prob REAL,
                    closing_ts TEXT,
                    closing_source TEXT,
                    closing_frozen INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending',
                    score_text TEXT,
                    result_source TEXT,
                    profit_units REAL,
                    settled_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_pb_status ON paper_bets(status, kickoff);
                CREATE INDEX IF NOT EXISTS idx_pb_verdict ON paper_bets(verdict, created_at);

                CREATE TABLE IF NOT EXISTS user_bets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    sport TEXT NOT NULL,
                    match_label TEXT NOT NULL,
                    bookmaker TEXT NOT NULL,
                    selection TEXT NOT NULL,
                    odds REAL NOT NULL,
                    stake_eur REAL NOT NULL,
                    fair_prob REAL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    profit_eur REAL,
                    notes TEXT NOT NULL DEFAULT '',
                    url TEXT NOT NULL DEFAULT '',
                    settled_at TEXT
                );

                CREATE TABLE IF NOT EXISTS source_health (
                    source_name TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    role TEXT NOT NULL,
                    ok INTEGER NOT NULL DEFAULT 0,
                    quotes_count INTEGER NOT NULL DEFAULT 0,
                    matches_count INTEGER NOT NULL DEFAULT 0,
                    latency_ms INTEGER NOT NULL DEFAULT 0,
                    last_ok_at TEXT,
                    last_error TEXT,
                    age_median_s INTEGER,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS alert_log (
                    dedup_key TEXT PRIMARY KEY,
                    sent_at TEXT NOT NULL
                );
                """
            )
            # Defaults for settings
            existing = conn.execute("SELECT key FROM settings WHERE key='app_config'").fetchone()
            if not existing:
                default_cfg = {
                    "bankroll": DEFAULT_BANKROLL,
                    "kelly_fraction": DEFAULT_KELLY_FRACTION,
                    "min_edge_alert": 0.035,
                    "discord_webhook_url": "",
                    "telegram_bot_token": "",
                    "telegram_chat_id": "",
                    "pushover_user": "",
                    "pushover_token": "",
                    "alerts_enabled": False,
                }
                conn.execute(
                    "INSERT INTO settings(key, value_json) VALUES (?, ?)",
                    ("app_config", json.dumps(default_cfg)),
                )

    def get_settings(self) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("SELECT value_json FROM settings WHERE key='app_config'").fetchone()
            if not row:
                return {"bankroll": DEFAULT_BANKROLL, "kelly_fraction": DEFAULT_KELLY_FRACTION}
            return json.loads(row["value_json"])

    def update_settings(self, data: dict[str, Any]) -> dict[str, Any]:
        current = self.get_settings()
        current.update(data)
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO settings(key, value_json) VALUES ('app_config', ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
                (json.dumps(current),),
            )
        return current

    def record_quotes_history(self, rows: list[tuple[str, str, float, str]]) -> None:
        if not rows:
            return
        cutoff = (datetime.now(UTC) - timedelta(hours=24)).isoformat()
        with self.connect() as conn:
            conn.executemany(
                "INSERT INTO quote_history(selection_key, bookmaker, odds, ts) VALUES (?, ?, ?, ?)",
                rows,
            )
            conn.execute("DELETE FROM quote_history WHERE ts < ?", (cutoff,))

    def get_recent_quote_series(
        self, selection_keys: list[str], since_iso: str
    ) -> dict[tuple[str, str], list[tuple[str, float]]]:
        if not selection_keys:
            return {}
        out: dict[tuple[str, str], list[tuple[str, float]]] = {}
        with self.connect() as conn:
            # Query in chunks to respect SQLite variable limit
            for i in range(0, len(selection_keys), 400):
                chunk = selection_keys[i : i + 400]
                placeholders = ",".join("?" * len(chunk))
                rows = conn.execute(
                    f"SELECT selection_key, bookmaker, odds, ts FROM quote_history "
                    f"WHERE selection_key IN ({placeholders}) AND ts >= ? ORDER BY ts ASC",
                    (*chunk, since_iso),
                ).fetchall()
                for r in rows:
                    out.setdefault((r["selection_key"], r["bookmaker"]), []).append(
                        (r["ts"], float(r["odds"]))
                    )
        return out

    def upsert_source_health(self, item: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO source_health(
                    source_name, display_name, role, ok, quotes_count, matches_count,
                    latency_ms, last_ok_at, last_error, age_median_s, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_name) DO UPDATE SET
                    display_name=excluded.display_name,
                    role=excluded.role,
                    ok=excluded.ok,
                    quotes_count=excluded.quotes_count,
                    matches_count=excluded.matches_count,
                    latency_ms=excluded.latency_ms,
                    last_ok_at=COALESCE(excluded.last_ok_at, source_health.last_ok_at),
                    last_error=excluded.last_error,
                    age_median_s=excluded.age_median_s,
                    updated_at=excluded.updated_at
                """,
                (
                    item["source_name"],
                    item["display_name"],
                    item["role"],
                    1 if item["ok"] else 0,
                    item.get("quotes_count", 0),
                    item.get("matches_count", 0),
                    item.get("latency_ms", 0),
                    item.get("last_ok_at"),
                    item.get("last_error"),
                    item.get("age_median_s"),
                    item["updated_at"],
                ),
            )

    def list_source_health(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM source_health ORDER BY role DESC, source_name ASC").fetchall()
            return [dict(r) for r in rows]

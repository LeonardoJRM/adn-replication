"""
Caché local en SQLite para snapshots de hashes y estado de cadencia por tabla.
Permite detección autónoma SIN triggers ni sobrecarga en MariaDB `adn`.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from worker.metadata import MASTER_TABLES


VALID_DELETE_POLICIES = ("QUARANTINE", "ALLOW_DELETE", "IGNORE")


@dataclass
class TableSnapshotState:
    table_name: str
    last_checksum: Optional[str]
    baseline_done: bool
    row_count: int
    last_scan_ts: float
    last_change_ts: float
    interval_sec: int
    enabled: bool
    tier: str
    delete_policy: str = "QUARANTINE"


@dataclass
class DiffItem:
    pk_hash: str
    pk_json: str
    row_hash: str


@dataclass
class DiffResult:
    table_name: str
    inserts: List[DiffItem]
    updates: List[DiffItem]
    deletes: List[DiffItem]

    @property
    def total_changes(self) -> int:
        return len(self.inserts) + len(self.updates) + len(self.deletes)


class SnapshotStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()
        self.seed_defaults()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS table_state (
                    table_name      TEXT PRIMARY KEY,
                    last_checksum   TEXT,
                    baseline_done   INTEGER NOT NULL DEFAULT 0,
                    row_count       INTEGER NOT NULL DEFAULT 0,
                    last_scan_ts    REAL NOT NULL DEFAULT 0,
                    last_change_ts  REAL NOT NULL DEFAULT 0,
                    interval_sec    INTEGER NOT NULL DEFAULT 5,
                    enabled         INTEGER NOT NULL DEFAULT 1,
                    tier            TEXT NOT NULL DEFAULT 'critical',
                    delete_policy   TEXT NOT NULL DEFAULT 'QUARANTINE'
                );

                CREATE TABLE IF NOT EXISTS row_snapshots (
                    table_name  TEXT NOT NULL,
                    pk_hash     TEXT NOT NULL,
                    pk_json     TEXT NOT NULL,
                    row_hash    TEXT NOT NULL,
                    updated_ts  REAL NOT NULL,
                    PRIMARY KEY (table_name, pk_hash)
                );

                CREATE INDEX IF NOT EXISTS idx_row_snap_table
                    ON row_snapshots (table_name);
                """
            )
            # Migración segura para bases SQLite existentes sin columna delete_policy
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(table_state)").fetchall()}
            if "delete_policy" not in cols:
                conn.execute(
                    "ALTER TABLE table_state ADD COLUMN delete_policy TEXT NOT NULL DEFAULT 'QUARANTINE'"
                )
                conn.commit()

    def seed_defaults(self) -> None:
        with self._lock, self._connect() as conn:
            for spec in MASTER_TABLES:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO table_state
                      (table_name, interval_sec, enabled, tier)
                    VALUES (?, ?, 1, ?)
                    """,
                    (spec.name, spec.default_interval_sec, spec.tier),
                )
            conn.commit()

    def get_all_table_states(self) -> List[TableSnapshotState]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM table_state ORDER BY table_name"
            ).fetchall()
        order_map = {t.name: t.order for t in MASTER_TABLES}
        states = [
            TableSnapshotState(
                table_name=r["table_name"],
                last_checksum=r["last_checksum"],
                baseline_done=bool(r["baseline_done"]),
                row_count=int(r["row_count"]),
                last_scan_ts=float(r["last_scan_ts"]),
                last_change_ts=float(r["last_change_ts"]),
                interval_sec=int(r["interval_sec"]),
                enabled=bool(r["enabled"]),
                tier=str(r["tier"]),
                delete_policy=str(r["delete_policy"] or "QUARANTINE").upper(),
            )
            for r in rows
        ]
        states.sort(key=lambda s: order_map.get(s.table_name, 999))
        return states

    def get_table_state(self, table_name: str) -> Optional[TableSnapshotState]:
        with self._lock, self._connect() as conn:
            r = conn.execute(
                "SELECT * FROM table_state WHERE table_name = ?", (table_name.lower(),)
            ).fetchone()
        if r is None:
            return None
        return TableSnapshotState(
            table_name=r["table_name"],
            last_checksum=r["last_checksum"],
            baseline_done=bool(r["baseline_done"]),
            row_count=int(r["row_count"]),
            last_scan_ts=float(r["last_scan_ts"]),
            last_change_ts=float(r["last_change_ts"]),
            interval_sec=int(r["interval_sec"]),
            enabled=bool(r["enabled"]),
            tier=str(r["tier"]),
            delete_policy=str(r["delete_policy"] or "QUARANTINE").upper(),
        )

    def set_table_delete_policy(self, table_name: str, policy: str) -> None:
        norm = policy.strip().upper()
        if norm not in VALID_DELETE_POLICIES:
            raise ValueError(f"Política DELETE inválida: {policy}. Use {VALID_DELETE_POLICIES}.")
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE table_state SET delete_policy = ? WHERE table_name = ?",
                (norm, table_name.lower()),
            )
            conn.commit()

    def ensure_table_registered(self, table_name: str, interval_sec: int = 10, tier: str = "custom") -> None:
        tbl = table_name.lower()
        safe = max(1, min(int(interval_sec), 3600))
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO table_state
                  (table_name, interval_sec, enabled, tier)
                VALUES (?, ?, 1, ?)
                """,
                (tbl, safe, tier),
            )
            conn.commit()

    def set_table_interval(self, table_name: str, interval_sec: int) -> None:
        safe = max(1, min(int(interval_sec), 3600))
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE table_state SET interval_sec = ? WHERE table_name = ?",
                (safe, table_name.lower()),
            )
            conn.commit()

    def set_table_enabled(self, table_name: str, enabled: bool) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE table_state SET enabled = ? WHERE table_name = ?",
                (1 if enabled else 0, table_name.lower()),
            )
            conn.commit()

    def reset_baseline(self, table_name: Optional[str] = None) -> None:
        with self._lock, self._connect() as conn:
            if table_name:
                tbl = table_name.lower()
                conn.execute("DELETE FROM row_snapshots WHERE table_name = ?", (tbl,))
                conn.execute(
                    "UPDATE table_state SET baseline_done = 0, last_checksum = NULL, row_count = 0, last_scan_ts = 0 WHERE table_name = ?",
                    (tbl,),
                )
            else:
                conn.execute("DELETE FROM row_snapshots")
                conn.execute(
                    "UPDATE table_state SET baseline_done = 0, last_checksum = NULL, row_count = 0, last_scan_ts = 0"
                )
            conn.commit()

    def touch_scan_ts(self, table_name: str, checksum: Optional[str] = None) -> None:
        now = time.time()
        with self._lock, self._connect() as conn:
            if checksum is not None:
                conn.execute(
                    "UPDATE table_state SET last_scan_ts = ?, last_checksum = ? WHERE table_name = ?",
                    (now, checksum, table_name.lower()),
                )
            else:
                conn.execute(
                    "UPDATE table_state SET last_scan_ts = ? WHERE table_name = ?",
                    (now, table_name.lower()),
                )
            conn.commit()

    def save_baseline(
        self,
        table_name: str,
        checksum: Optional[str],
        rows: Dict[str, Tuple[str, str]],
    ) -> int:
        """
        Guarda snapshot inicial completo (silent baseline) para una tabla.
        rows: {pk_hash: (pk_json, row_hash)}
        """
        tbl = table_name.lower()
        now = time.time()
        payload = [(tbl, pk_h, pk_j, r_h, now) for pk_h, (pk_j, r_h) in rows.items()]
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM row_snapshots WHERE table_name = ?", (tbl,))
            if payload:
                conn.executemany(
                    """
                    INSERT INTO row_snapshots (table_name, pk_hash, pk_json, row_hash, updated_ts)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    payload,
                )
            conn.execute(
                """
                UPDATE table_state
                SET baseline_done = 1,
                    last_checksum = ?,
                    row_count = ?,
                    last_scan_ts = ?,
                    last_change_ts = ?
                WHERE table_name = ?
                """,
                (checksum, len(payload), now, now, tbl),
            )
            conn.commit()
        return len(payload)

    def compute_diff_and_update(
        self,
        table_name: str,
        checksum: Optional[str],
        current_rows: Dict[str, Tuple[str, str]],
    ) -> DiffResult:
        """
        Compara current_rows contra el snapshot guardado en SQLite,
        devuelve INSERT / UPDATE / DELETE detectados y actualiza el snapshot.
        """
        tbl = table_name.lower()
        now = time.time()

        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT pk_hash, pk_json, row_hash FROM row_snapshots WHERE table_name = ?",
                (tbl,),
            ).fetchall()
            prev_map: Dict[str, Tuple[str, str]] = {
                r["pk_hash"]: (r["pk_json"], r["row_hash"]) for r in existing
            }

            inserts: List[DiffItem] = []
            updates: List[DiffItem] = []
            deletes: List[DiffItem] = []

            for pk_h, (pk_j, r_h) in current_rows.items():
                prev = prev_map.get(pk_h)
                if prev is None:
                    inserts.append(DiffItem(pk_h, pk_j, r_h))
                elif prev[1] != r_h:
                    updates.append(DiffItem(pk_h, pk_j, r_h))

            for pk_h, (pk_j, r_h) in prev_map.items():
                if pk_h not in current_rows:
                    deletes.append(DiffItem(pk_h, pk_j, r_h))

            if inserts:
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO row_snapshots (table_name, pk_hash, pk_json, row_hash, updated_ts)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    [(tbl, it.pk_hash, it.pk_json, it.row_hash, now) for it in inserts],
                )
            if updates:
                conn.executemany(
                    """
                    UPDATE row_snapshots
                    SET pk_json = ?, row_hash = ?, updated_ts = ?
                    WHERE table_name = ? AND pk_hash = ?
                    """,
                    [(it.pk_json, it.row_hash, now, tbl, it.pk_hash) for it in updates],
                )
            if deletes:
                conn.executemany(
                    "DELETE FROM row_snapshots WHERE table_name = ? AND pk_hash = ?",
                    [(tbl, it.pk_hash) for it in deletes],
                )

            change_ts = now if (inserts or updates or deletes) else None
            if change_ts is not None:
                conn.execute(
                    """
                    UPDATE table_state
                    SET last_checksum = ?, row_count = ?, last_scan_ts = ?, last_change_ts = ?
                    WHERE table_name = ?
                    """,
                    (checksum, len(current_rows), now, change_ts, tbl),
                )
            else:
                conn.execute(
                    """
                    UPDATE table_state
                    SET last_checksum = ?, row_count = ?, last_scan_ts = ?
                    WHERE table_name = ?
                    """,
                    (checksum, len(current_rows), now, tbl),
                )
            conn.commit()

        return DiffResult(table_name=tbl, inserts=inserts, updates=updates, deletes=deletes)

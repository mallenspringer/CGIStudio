"""SQLite-backed asynchronous job queue with strict per-target FIFO and single GPU render lock."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .contracts import JobKind, JobRecord, JobStatus


GPU_JOB_KINDS: frozenset[str] = frozenset({"build_asset", "render_shot"})


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class JobQueueStore:
    """Thread-safe WAL SQLite store for CGIStudio jobs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    target_key TEXT NOT NULL,
                    status TEXT NOT NULL,
                    priority INTEGER NOT NULL DEFAULT 100,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    result_json TEXT,
                    log_path TEXT,
                    progress REAL NOT NULL DEFAULT 0.0,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT
                );
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_jobs_status_priority_created
                ON jobs (status, priority, created_at);
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_jobs_target_status
                ON jobs (target_key, status);
                """
            )

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> JobRecord:
        return JobRecord(
            id=row["id"],
            kind=row["kind"],
            target_key=row["target_key"],
            status=row["status"],
            priority=row["priority"],
            payload_json=row["payload_json"],
            result_json=row["result_json"],
            log_path=row["log_path"],
            progress=row["progress"],
            created_at=row["created_at"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
        )

    def enqueue(
        self,
        kind: JobKind,
        target_key: str,
        payload: dict[str, Any] | None = None,
        priority: int = 100,
        log_path: str | None = None,
        job_id: str | None = None,
    ) -> JobRecord:
        jid = job_id or f"job_{uuid.uuid4().hex[:12]}"
        created_at = _utc_now_iso()
        payload_json = json.dumps(payload or {}, separators=(",", ":"))
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (id, kind, target_key, status, priority, payload_json, log_path, progress, created_at)
                VALUES (?, ?, ?, 'queued', ?, ?, ?, 0.0, ?)
                """,
                (jid, kind, target_key, priority, payload_json, log_path, created_at),
            )
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (jid,)).fetchone()
        assert row is not None
        return self._row_to_record(row)

    def get(self, job_id: str) -> JobRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_record(row) if row is not None else None

    def list_jobs(self, status: JobStatus | None = None) -> list[JobRecord]:
        with self._connect() as conn:
            if status is None:
                rows = conn.execute(
                    "SELECT * FROM jobs ORDER BY priority ASC, created_at ASC, rowid ASC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE status = ? ORDER BY priority ASC, created_at ASC, rowid ASC",
                    (status,),
                ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def clear_finished(self) -> int:
        """Delete succeeded, failed, and canceled jobs while preserving queued and running jobs."""
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM jobs WHERE status IN ('succeeded', 'failed', 'canceled')"
            )
            return int(cur.rowcount or 0)

    def acquire_next_runnable(
        self,
        active_target_keys: set[str],
        gpu_busy: bool,
    ) -> JobRecord | None:
        """Atomically claim the highest-priority runnable job.

        Invariants:
        - Strict FIFO per target_key: a queued job cannot start if an earlier queued/running
          job exists for the same target_key (or target_key is in active_target_keys).
        - Single GPU render slot: when gpu_busy is True, jobs in GPU_JOB_KINDS wait.
        """
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            try:
                running_targets = {
                    r["target_key"]
                    for r in conn.execute(
                        "SELECT DISTINCT target_key FROM jobs WHERE status = 'running'"
                    ).fetchall()
                }
                blocked_targets = running_targets | set(active_target_keys)

                candidates = conn.execute(
                    """
                    SELECT rowid, * FROM jobs
                    WHERE status = 'queued'
                    ORDER BY priority ASC, created_at ASC, rowid ASC
                    """
                ).fetchall()

                # Track the earliest queued job rowid per target_key so priority cannot jump FIFO.
                earliest_queued_by_target: dict[str, int] = {}
                for row in conn.execute(
                    "SELECT target_key, MIN(rowid) AS min_rid FROM jobs WHERE status = 'queued' GROUP BY target_key"
                ).fetchall():
                    earliest_queued_by_target[row["target_key"]] = int(row["min_rid"])

                chosen = None
                for row in candidates:
                    tkey = row["target_key"]
                    if tkey in blocked_targets:
                        continue
                    if int(row["rowid"]) != earliest_queued_by_target.get(tkey):
                        continue
                    if gpu_busy and row["kind"] in GPU_JOB_KINDS:
                        continue
                    chosen = row
                    break

                if chosen is None:
                    conn.execute("COMMIT;")
                    return None

                now = _utc_now_iso()
                conn.execute(
                    "UPDATE jobs SET status = 'running', started_at = ? WHERE id = ?",
                    (now, chosen["id"]),
                )
                updated = conn.execute("SELECT * FROM jobs WHERE id = ?", (chosen["id"],)).fetchone()
                conn.execute("COMMIT;")
                assert updated is not None
                return self._row_to_record(updated)
            except Exception:
                conn.execute("ROLLBACK;")
                raise

    def update_progress(self, job_id: str, progress: float) -> None:
        clamped = max(0.0, min(1.0, float(progress)))
        with self._connect() as conn:
            conn.execute("UPDATE jobs SET progress = ? WHERE id = ?", (clamped, job_id))

    def mark_finished(
        self,
        job_id: str,
        status: JobStatus,
        result: dict[str, Any] | None = None,
    ) -> JobRecord | None:
        now = _utc_now_iso()
        result_json = json.dumps(result, separators=(",", ":")) if result is not None else None
        progress = 1.0 if status == "succeeded" else None
        with self._connect() as conn:
            if progress is not None:
                conn.execute(
                    "UPDATE jobs SET status = ?, result_json = ?, progress = ?, finished_at = ? WHERE id = ?",
                    (status, result_json, progress, now, job_id),
                )
            else:
                conn.execute(
                    "UPDATE jobs SET status = ?, result_json = ?, finished_at = ? WHERE id = ?",
                    (status, result_json, now, job_id),
                )
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_record(row) if row is not None else None

    def cancel(self, job_id: str) -> bool:
        now = _utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE jobs
                SET status = 'canceled', finished_at = ?
                WHERE id = ? AND status IN ('queued', 'running')
                """,
                (now, job_id),
            )
            return cur.rowcount > 0

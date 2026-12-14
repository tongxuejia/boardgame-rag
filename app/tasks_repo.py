"""上传任务记录（SQLite）。"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

TERMINAL_STATUSES = {"success", "failed"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    checksum TEXT NOT NULL,
    original_name TEXT NOT NULL,
    temp_path TEXT,
    status TEXT NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0,
    error_code TEXT,
    error_message TEXT,
    document_id TEXT,
    duplicate INTEGER NOT NULL DEFAULT 0,
    originals_dir TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class TaskRecord:
    task_id: str
    game_id: str
    checksum: str
    original_name: str
    temp_path: str | None
    status: str
    progress: int
    error_code: str | None
    error_message: str | None
    document_id: str | None
    duplicate: int
    originals_dir: str | None
    created_at: str
    updated_at: str


class TaskRepository:
    """任务状态存取。每次操作独立连接，可在工作线程使用。"""

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(_SCHEMA)
            columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(tasks)").fetchall()
            }
            if "document_id" not in columns:
                conn.execute("ALTER TABLE tasks ADD COLUMN document_id TEXT")
            if "duplicate" not in columns:
                conn.execute(
                    "ALTER TABLE tasks ADD COLUMN duplicate INTEGER NOT NULL DEFAULT 0"
                )
            if "originals_dir" not in columns:
                conn.execute("ALTER TABLE tasks ADD COLUMN originals_dir TEXT")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def create(
        self,
        *,
        task_id: str,
        game_id: str,
        checksum: str,
        original_name: str,
        temp_path: str | None,
        document_id: str | None = None,
        originals_dir: str | None = None,
    ) -> TaskRecord:
        now = _now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO tasks (task_id, game_id, checksum, original_name, temp_path,"
                " status, progress, document_id, originals_dir, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, 'pending', 0, ?, ?, ?, ?)",
                (
                    task_id,
                    game_id,
                    checksum,
                    original_name,
                    temp_path,
                    document_id,
                    originals_dir,
                    now,
                    now,
                ),
            )
        record = self.get(task_id)
        assert record is not None
        return record

    def get(self, task_id: str) -> TaskRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
        return TaskRecord(**dict(row)) if row else None

    def update(
        self,
        task_id: str,
        *,
        status: str,
        progress: int,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE tasks SET status = ?, progress = ?, error_code = ?,"
                " error_message = ?, updated_at = ? WHERE task_id = ?",
                (status, progress, error_code, error_message, _now(), task_id),
            )

    def mark_duplicate(self, task_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE tasks SET duplicate = 1, updated_at = ? WHERE task_id = ?",
                (_now(), task_id),
            )

    def mark_interrupted_failed(self) -> int:
        """服务启动时把上次未完成的任务标记为失败。"""
        now = _now()
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE tasks SET status = 'failed', progress = 100,"
                " error_code = 'INTERNAL_ERROR',"
                " error_message = '服务重启导致任务中断，请重新上传',"
                " updated_at = ? WHERE status IN ('pending', 'processing')",
                (now,),
            )
            return int(cursor.rowcount)

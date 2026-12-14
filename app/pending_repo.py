"""页序待确认上传的暂存记录（SQLite）。"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS pending_uploads (
    token TEXT PRIMARY KEY,
    game_id TEXT,
    game_name TEXT,
    files_json TEXT NOT NULL,
    suggested_order_json TEXT NOT NULL,
    anchors_json TEXT NOT NULL,
    checksum TEXT NOT NULL,
    task_id TEXT,
    document_id TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
)
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class PendingUpload:
    token: str
    game_id: str | None
    game_name: str | None
    files: list[dict[str, Any]]
    suggested_order: list[int]
    anchors: list[dict[str, Any]]
    checksum: str
    task_id: str | None
    document_id: str | None
    created_at: str
    expires_at: str


class PendingUploadRepository:
    """待确认上传的令牌与文件清单。每次操作独立连接，可在请求线程使用。"""

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _record(row: sqlite3.Row) -> PendingUpload:
        return PendingUpload(
            token=row["token"],
            game_id=row["game_id"],
            game_name=row["game_name"],
            files=json.loads(row["files_json"]),
            suggested_order=json.loads(row["suggested_order_json"]),
            anchors=json.loads(row["anchors_json"]),
            checksum=row["checksum"],
            task_id=row["task_id"],
            document_id=row["document_id"],
            created_at=row["created_at"],
            expires_at=row["expires_at"],
        )

    def create(
        self,
        *,
        token: str,
        game_id: str | None,
        game_name: str | None,
        files: list[dict[str, Any]],
        suggested_order: list[int],
        anchors: list[dict[str, Any]],
        checksum: str,
        expires_at: str,
    ) -> PendingUpload:
        now = _now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO pending_uploads (token, game_id, game_name, files_json,"
                " suggested_order_json, anchors_json, checksum, task_id, document_id,"
                " created_at, expires_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?)",
                (
                    token,
                    game_id,
                    game_name,
                    json.dumps(files, ensure_ascii=False),
                    json.dumps(suggested_order),
                    json.dumps(anchors, ensure_ascii=False),
                    checksum,
                    now,
                    expires_at,
                ),
            )
        record = self.get(token)
        assert record is not None
        return record

    def get(self, token: str) -> PendingUpload | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM pending_uploads WHERE token = ?", (token,)
            ).fetchone()
        return self._record(row) if row is not None else None

    def claim(self, token: str, *, task_id: str, document_id: str | None) -> bool:
        """条件更新串行化并发确认：只有第一个请求能把 task_id 从 NULL 写入。"""
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE pending_uploads SET task_id = ?, document_id = ?"
                " WHERE token = ? AND task_id IS NULL",
                (task_id, document_id, token),
            )
            return cursor.rowcount == 1

    def release(self, token: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE pending_uploads SET task_id = NULL, document_id = NULL WHERE token = ?",
                (token,),
            )

    def delete(self, token: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM pending_uploads WHERE token = ?", (token,))

    def cleanup_expired(self, now: str | None = None) -> list[PendingUpload]:
        moment = now or _now()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM pending_uploads WHERE expires_at < ?", (moment,)
            ).fetchall()
            records = [self._record(row) for row in rows]
            if records:
                conn.execute("DELETE FROM pending_uploads WHERE expires_at < ?", (moment,))
        return records

    def list_all(self) -> list[PendingUpload]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM pending_uploads ORDER BY created_at"
            ).fetchall()
        return [self._record(row) for row in rows]

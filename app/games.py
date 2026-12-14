"""游戏目录、别名与资料元数据（SQLite）。"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from app.errors import AppError, ErrorCode

DOCUMENT_NAMESPACE = uuid.NAMESPACE_URL

_SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    game_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS game_aliases (
    alias_key TEXT PRIMARY KEY,
    alias TEXT NOT NULL,
    game_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
    document_id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    checksum TEXT NOT NULL,
    original_name TEXT NOT NULL,
    source_file TEXT NOT NULL,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE (game_id, checksum)
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_name(text: str) -> str:
    """名称与别名共用的归一化：NFKC、去掉全部空白、大小写折叠。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).casefold()


def document_id_for(game_id: str, checksum: str) -> str:
    """同一游戏同一文件产生稳定资料标识，保证任务、资料、切块一致。"""
    return str(uuid.uuid5(DOCUMENT_NAMESPACE, f"document|{game_id}|{checksum}"))


@dataclass(frozen=True)
class Game:
    game_id: str
    name: str
    aliases: tuple[str, ...] = ()
    document_count: int = 0


@dataclass(frozen=True)
class GameCreateResult:
    game: Game
    created: bool


@dataclass(frozen=True)
class DocumentRecord:
    document_id: str
    game_id: str
    checksum: str
    original_name: str
    source_file: str
    chunk_count: int
    created_at: str


@dataclass(frozen=True)
class Resolution:
    """游戏解析结果：resolved / ambiguous / empty。"""

    status: str
    game: Game | None = None
    candidates: tuple[Game, ...] = ()


def _occurrences(haystack: str, needle: str) -> list[tuple[int, int]]:
    found: list[tuple[int, int]] = []
    start = haystack.find(needle)
    while start != -1:
        found.append((start, start + len(needle)))
        start = haystack.find(needle, start + 1)
    return found


def _contains(outer: tuple[int, int], inner: tuple[int, int]) -> bool:
    return outer[0] <= inner[0] and inner[1] <= outer[1]


class GameRepository:
    """游戏、别名与资料记录。每次操作独立连接，可在工作线程使用。"""

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    # ---- 游戏目录 ----

    def list_games(self) -> list[Game]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT g.game_id, g.name,"
                " (SELECT COUNT(*) FROM documents d WHERE d.game_id = g.game_id) AS document_count"
                " FROM games g ORDER BY g.created_at, g.name"
            ).fetchall()
            aliases = self._alias_map(conn)
        return [
            Game(
                game_id=row["game_id"],
                name=row["name"],
                aliases=tuple(aliases.get(row["game_id"], ())),
                document_count=int(row["document_count"]),
            )
            for row in rows
        ]

    def get(self, game_id: str) -> Game | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT game_id, name FROM games WHERE game_id = ?", (game_id,)
            ).fetchone()
            if row is None:
                return None
            return Game(
                game_id=row["game_id"],
                name=row["name"],
                aliases=tuple(self._alias_map(conn).get(game_id, ())),
                document_count=int(
                    conn.execute(
                        "SELECT COUNT(*) AS total FROM documents WHERE game_id = ?",
                        (game_id,),
                    ).fetchone()["total"]
                ),
            )

    def find(self, text: str) -> Game | None:
        """按名称或别名查找游戏。"""
        key = normalize_name(text)
        if not key:
            return None
        with self._connect() as conn:
            game_id = self._owner_of_key(conn, key)
        return self.get(game_id) if game_id else None

    def create_game(self, name: str, aliases: Iterable[str] = ()) -> GameCreateResult:
        """按名称新建或复用游戏；别名全部校验通过后才写入。"""
        display = name.strip()
        name_key = normalize_name(display)
        if not name_key:
            raise AppError(ErrorCode.INVALID_PARAMETER, "游戏名称不能为空")

        aliases_by_key: dict[str, str] = {}
        for alias in aliases:
            alias_display = alias.strip()
            alias_key = normalize_name(alias_display)
            if alias_key and alias_key != name_key:
                aliases_by_key.setdefault(alias_key, alias_display)

        with self._connect() as conn:
            owner = self._owner_of_key(conn, name_key)
            created = owner is None
            game_id = owner or uuid.uuid4().hex

            pending: dict[str, str] = {}
            for alias_key, alias_display in aliases_by_key.items():
                existing = self._owner_of_key(conn, alias_key)
                if existing is not None and existing != game_id:
                    raise AppError(
                        ErrorCode.ALIAS_CONFLICT, f"别名已被其他游戏使用：{alias_display}"
                    )
                if existing is None:
                    pending[alias_key] = alias_display

            now = _now()
            if created:
                conn.execute(
                    "INSERT INTO games (game_id, name, name_key, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (game_id, display, name_key, now, now),
                )
            else:
                conn.execute(
                    "UPDATE games SET updated_at = ? WHERE game_id = ?", (now, game_id)
                )
            for alias_key, alias_display in pending.items():
                conn.execute(
                    "INSERT INTO game_aliases (alias_key, alias, game_id, created_at)"
                    " VALUES (?, ?, ?, ?)",
                    (alias_key, alias_display, game_id, now),
                )

        game = self.get(game_id)
        assert game is not None
        return GameCreateResult(game=game, created=created)

    def add_alias(self, game_id: str, alias: str) -> Game:
        display = alias.strip()
        alias_key = normalize_name(display)
        if not alias_key:
            raise AppError(ErrorCode.INVALID_PARAMETER, "别名不能为空")

        with self._connect() as conn:
            row = conn.execute(
                "SELECT name_key FROM games WHERE game_id = ?", (game_id,)
            ).fetchone()
            if row is None:
                raise AppError(ErrorCode.GAME_NOT_FOUND, "游戏不存在", status_code=404)
            owner = self._owner_of_key(conn, alias_key)
            if owner is not None and owner != game_id:
                raise AppError(
                    ErrorCode.ALIAS_CONFLICT, f"别名已被其他游戏使用：{display}"
                )
            if owner is None:
                conn.execute(
                    "INSERT INTO game_aliases (alias_key, alias, game_id, created_at)"
                    " VALUES (?, ?, ?, ?)",
                    (alias_key, display, game_id, _now()),
                )
                conn.execute(
                    "UPDATE games SET updated_at = ? WHERE game_id = ?", (_now(), game_id)
                )

        game = self.get(game_id)
        assert game is not None
        return game

    def delete_alias(self, game_id: str, alias: str) -> None:
        alias_key = normalize_name(alias)
        with self._connect() as conn:
            if conn.execute(
                "SELECT 1 FROM games WHERE game_id = ?", (game_id,)
            ).fetchone() is None:
                raise AppError(ErrorCode.GAME_NOT_FOUND, "游戏不存在", status_code=404)
            row = conn.execute(
                "SELECT 1 FROM game_aliases WHERE game_id = ? AND alias_key = ?",
                (game_id, alias_key),
            ).fetchone()
            if row is None:
                raise AppError(ErrorCode.ALIAS_NOT_FOUND, "别名不存在", status_code=404)
            conn.execute(
                "DELETE FROM game_aliases WHERE game_id = ? AND alias_key = ?",
                (game_id, alias_key),
            )
            conn.execute(
                "UPDATE games SET updated_at = ? WHERE game_id = ?", (_now(), game_id)
            )

    def resolve(self, question: str, explicit_game_id: str | None = None) -> Resolution:
        """从问题文本解析目标游戏；无法唯一确定时返回候选。"""
        if explicit_game_id:
            game = self.get(explicit_game_id)
            if game is None:
                raise AppError(ErrorCode.GAME_NOT_FOUND, "游戏不存在", status_code=404)
            return Resolution(status="resolved", game=game)

        games = self.list_games()
        if not games:
            return Resolution(status="empty")
        if len(games) == 1:
            return Resolution(status="resolved", game=games[0])

        normalized = normalize_name(question)
        hits: dict[str, list[tuple[int, int]]] = {}
        for game in games:
            for value in (game.name, *game.aliases):
                key = normalize_name(value)
                if not key:
                    continue
                for interval in _occurrences(normalized, key):
                    hits.setdefault(game.game_id, []).append(interval)

        if not hits:
            return Resolution(status="ambiguous", candidates=tuple(games))
        if len(hits) == 1:
            game_id = next(iter(hits))
            return Resolution(status="resolved", game=self.get(game_id))

        for game_id, intervals in hits.items():
            if all(
                any(_contains(outer, inner) for outer in intervals)
                for other_id, other_intervals in hits.items()
                if other_id != game_id
                for inner in other_intervals
            ):
                return Resolution(status="resolved", game=self.get(game_id))

        candidates = tuple(game for game in games if game.game_id in hits)
        return Resolution(status="ambiguous", candidates=candidates)

    # ---- 资料记录 ----

    def upsert_document(
        self,
        *,
        document_id: str,
        game_id: str,
        checksum: str,
        original_name: str,
        source_file: str,
        chunk_count: int,
    ) -> DocumentRecord:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO documents (document_id, game_id, checksum, original_name,"
                " source_file, chunk_count, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(game_id, checksum) DO UPDATE SET"
                " original_name = excluded.original_name,"
                " source_file = excluded.source_file,"
                " chunk_count = excluded.chunk_count",
                (
                    document_id,
                    game_id,
                    checksum,
                    original_name,
                    source_file,
                    chunk_count,
                    _now(),
                ),
            )
            row = conn.execute(
                "SELECT * FROM documents WHERE game_id = ? AND checksum = ?",
                (game_id, checksum),
            ).fetchone()
        return DocumentRecord(**dict(row))

    def list_documents(self, game_id: str) -> list[DocumentRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM documents WHERE game_id = ? ORDER BY created_at, document_id",
                (game_id,),
            ).fetchall()
        return [DocumentRecord(**dict(row)) for row in rows]

    def count_documents_by_checksum(self, checksum: str) -> int:
        """统计仍引用同一校验和的资料数量，用于旧版共享归档的引用计数。"""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS total FROM documents WHERE checksum = ?", (checksum,)
            ).fetchone()
        return int(row["total"])

    def get_document(self, document_id: str) -> DocumentRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM documents WHERE document_id = ?", (document_id,)
            ).fetchone()
        return DocumentRecord(**dict(row)) if row else None

    def delete_document(self, document_id: str) -> DocumentRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM documents WHERE document_id = ?", (document_id,)
            ).fetchone()
            if row is None:
                return None
            conn.execute("DELETE FROM documents WHERE document_id = ?", (document_id,))
        return DocumentRecord(**dict(row))

    # ---- 内部 ----

    def _alias_map(self, conn: sqlite3.Connection) -> dict[str, list[str]]:
        rows = conn.execute(
            "SELECT game_id, alias FROM game_aliases ORDER BY created_at, alias_key"
        ).fetchall()
        mapping: dict[str, list[str]] = {}
        for row in rows:
            mapping.setdefault(row["game_id"], []).append(row["alias"])
        return mapping

    def _owner_of_key(self, conn: sqlite3.Connection, key: str) -> str | None:
        row = conn.execute("SELECT game_id FROM games WHERE name_key = ?", (key,)).fetchone()
        if row is not None:
            return row["game_id"]
        row = conn.execute(
            "SELECT game_id FROM game_aliases WHERE alias_key = ?", (key,)
        ).fetchone()
        return row["game_id"] if row is not None else None

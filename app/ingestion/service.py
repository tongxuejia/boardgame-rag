"""入库任务执行：状态流转、原文件归档、幂等与资料记录。"""

from __future__ import annotations

import logging
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.config import Settings
from app.errors import ErrorCode, IngestionError
from app.games import GameRepository, document_id_for
from app.ingestion.indexer import Indexer
from app.logging_setup import request_id_ctx
from app.storage.qdrant_store import QdrantStore
from app.tasks_repo import TaskRecord, TaskRepository

logger = logging.getLogger("app.ingestion")


class IngestionService:
    def __init__(
        self,
        settings: Settings,
        tasks: TaskRepository,
        store: QdrantStore,
        indexer: Indexer,
        executor: ThreadPoolExecutor,
        games: GameRepository,
    ) -> None:
        self._settings = settings
        self._tasks = tasks
        self._store = store
        self._indexer = indexer
        self._executor = executor
        self._games = games

    def submit(self, task_id: str) -> None:
        self._executor.submit(self.process, task_id, request_id_ctx.get())

    def process(self, task_id: str, request_id: str | None = None) -> None:
        if request_id:
            request_id_ctx.set(request_id)
        record = self._tasks.get(task_id)
        if record is None or record.status != "pending":
            return
        logger.info(
            "task_started",
            extra={"event": "task_started", "task_id": task_id, "checksum": record.checksum},
        )
        try:
            self._tasks.update(task_id, status="processing", progress=10)
            archived, source_file = self._archive(record)
            logger.info(
                "document_archived",
                extra={"event": "document_archived", "task_id": task_id},
            )
            self._tasks.update(task_id, status="processing", progress=30)

            document_id = record.document_id or document_id_for(
                record.game_id, record.checksum
            )

            if self._store.count_matching(game_id=record.game_id, checksum=record.checksum) > 0:
                self._games.upsert_document(
                    document_id=document_id,
                    game_id=record.game_id,
                    checksum=record.checksum,
                    original_name=record.original_name,
                    source_file=source_file,
                    chunk_count=self._store.count_matching(
                        game_id=record.game_id, checksum=record.checksum
                    ),
                )
                logger.info(
                    "task_skipped_duplicate",
                    extra={"event": "task_skipped_duplicate", "task_id": task_id},
                )
                self._tasks.update(task_id, status="success", progress=100)
                return

            chunks = self._indexer.build(archived, record.checksum, record.game_id)
            if not chunks:
                raise IngestionError(ErrorCode.EXTRACT_FAILED, "未能从资料中提取可入库的文本")

            self._tasks.update(task_id, status="processing", progress=70)
            count = self._indexer.write(
                chunks, record.checksum, source_file, record.game_id, document_id
            )
            self._games.upsert_document(
                document_id=document_id,
                game_id=record.game_id,
                checksum=record.checksum,
                original_name=record.original_name,
                source_file=source_file,
                chunk_count=count,
            )
            logger.info(
                "chunks_indexed",
                extra={"event": "chunks_indexed", "task_id": task_id, "chunks": count},
            )
            self._tasks.update(task_id, status="success", progress=100)
        except IngestionError as exc:
            logger.error(
                "task_failed",
                extra={
                    "event": "task_failed",
                    "task_id": task_id,
                    "error_code": exc.code.value,
                },
            )
            self._tasks.update(
                task_id,
                status="failed",
                progress=100,
                error_code=exc.code.value,
                error_message=exc.message,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception(
                "task_failed",
                extra={
                    "event": "task_failed",
                    "task_id": task_id,
                    "error_code": ErrorCode.INTERNAL_ERROR.value,
                },
            )
            self._tasks.update(
                task_id,
                status="failed",
                progress=100,
                error_code=ErrorCode.INTERNAL_ERROR.value,
                error_message=f"{type(exc).__name__}: {exc}",
            )

    def _archive(self, record: TaskRecord) -> tuple[Path, str]:
        if not record.temp_path:
            raise IngestionError(ErrorCode.UPLOAD_FAILED, "上传文件已丢失，请重新上传")
        temp = Path(record.temp_path)
        if not temp.exists():
            raise IngestionError(ErrorCode.UPLOAD_FAILED, "上传文件已丢失，请重新上传")
        suffix = Path(record.original_name).suffix.lower()
        target = self._settings.origins_dir / f"{record.checksum}{suffix}"
        self._settings.origins_dir.mkdir(parents=True, exist_ok=True)
        if target.exists():
            temp.unlink(missing_ok=True)
        else:
            shutil.move(str(temp), str(target))
        return target, f"origins/{target.name}"

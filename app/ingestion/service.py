"""入库任务执行：状态流转、原文件归档、幂等与资料记录。"""

from __future__ import annotations

import json
import logging
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from app.config import Settings
from app.errors import ErrorCode, IngestionError
from app.games import GameRepository, document_id_for
from app.ingestion.indexer import Indexer
from app.logging_setup import request_id_ctx
from app.storage.qdrant_store import QdrantStore
from app.tasks_repo import TaskRecord, TaskRepository

logger = logging.getLogger("app.ingestion")

# 匹配引号包裹的绝对路径、裸写的盘符路径与 POSIX 绝对路径，用于对外信息脱敏。
_ABSOLUTE_PATH = re.compile(
    r"""(['"])(?:[A-Za-z]:[\\/]|\\\\|/)[^'"]*\1"""
    r"""|(?:[A-Za-z]:[\\/]|\\\\)[^\s'\"]*"""
    r"""|/(?:[^\s'\"]+/)+[^\s'\"]+"""
)


def _public_message(message: str) -> str:
    """对外错误信息抹掉本机绝对路径；完整异常仍写入日志。"""
    cleaned = _ABSOLUTE_PATH.sub("<文件>", message).strip()
    return cleaned or "处理失败"


class IngestionService:
    def __init__(
        self,
        settings: Settings,
        tasks: TaskRepository,
        store: QdrantStore,
        indexer: Indexer,
        executor: ThreadPoolExecutor,
        games: GameRepository,
        rebuild_hook: Callable[[], None] | None = None,
    ) -> None:
        self._settings = settings
        self._tasks = tasks
        self._store = store
        self._indexer = indexer
        self._executor = executor
        self._games = games
        # 提交成功后的词法索引重建钩子；钩子异常不得改变入库任务状态。
        self._rebuild_hook = rebuild_hook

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
        archived: Path | None = None
        try:
            self._tasks.update(task_id, status="processing", progress=10)
            document_id = record.document_id or document_id_for(
                record.game_id, record.checksum
            )

            if (
                self._store.count_matching(
                    game_id=record.game_id, checksum=record.checksum
                )
                > 0
            ):
                self._tasks.mark_duplicate(task_id)
                self._discard_task_files(record)
                logger.info(
                    "task_skipped_duplicate",
                    extra={"event": "task_skipped_duplicate", "task_id": task_id},
                )
                self._tasks.update(task_id, status="success", progress=100)
                return

            archived, source_file = self._archive(record)
            logger.info(
                "document_archived",
                extra={"event": "document_archived", "task_id": task_id},
            )
            self._tasks.update(task_id, status="processing", progress=30)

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
            self._invoke_rebuild_hook(task_id)
        except IngestionError as exc:
            logger.error(
                "task_failed",
                exc_info=exc,
                extra={
                    "event": "task_failed",
                    "task_id": task_id,
                    "error_code": exc.code.value,
                },
            )
            self._cleanup_task_files(record, archived)
            self._tasks.update(
                task_id,
                status="failed",
                progress=100,
                error_code=exc.code.value,
                error_message=_public_message(exc.message),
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
            self._cleanup_task_files(record, archived)
            self._tasks.update(
                task_id,
                status="failed",
                progress=100,
                error_code=ErrorCode.INTERNAL_ERROR.value,
                error_message=f"{type(exc).__name__}: {_public_message(str(exc))}",
            )

    def _invoke_rebuild_hook(self, task_id: str) -> None:
        if self._rebuild_hook is None:
            return
        try:
            self._rebuild_hook()
        except Exception:  # noqa: BLE001
            logger.exception(
                "lexical_rebuild_hook_failed",
                extra={
                    "event": "lexical_rebuild_hook_failed",
                    "task_id": task_id,
                },
            )

    def _archive(self, record: TaskRecord) -> tuple[Path, str]:
        if not record.temp_path:
            raise IngestionError(ErrorCode.UPLOAD_FAILED, "上传文件已丢失，请重新上传")
        temp = Path(record.temp_path)
        if not temp.exists():
            raise IngestionError(ErrorCode.UPLOAD_FAILED, "上传文件已丢失，请重新上传")
        suffix = temp.suffix.lower()
        game_dir = self._settings.origins_dir / record.game_id
        game_dir.mkdir(parents=True, exist_ok=True)
        target = game_dir / f"{record.checksum}{suffix}"
        if target.exists():
            target.unlink()
        shutil.move(str(temp), str(target))
        source_file = f"origins/{record.game_id}/{record.checksum}{suffix}"
        if record.originals_dir:
            self._archive_originals(Path(record.originals_dir), game_dir, record.checksum)
        return target, source_file

    def _archive_originals(self, staging: Path, game_dir: Path, checksum: str) -> None:
        """把暂存原图按最终页序归档到 origins/{game_id}/{checksum}/ 并写 manifest。"""
        if not staging.exists():
            return
        manifest_path = staging / "manifest.json"
        entries: list[dict] = []
        if manifest_path.exists():
            try:
                entries = json.loads(manifest_path.read_text(encoding="utf-8")).get(
                    "files", []
                )
            except (ValueError, OSError):
                entries = []
        dest = game_dir / checksum
        if dest.exists():
            shutil.rmtree(dest)
        dest.mkdir(parents=True, exist_ok=True)
        for entry in entries:
            source = staging / str(entry.get("stored", ""))
            if not source.exists():
                continue
            archived_name = f"{int(entry.get('page', 0)):04d}{source.suffix.lower()}"
            shutil.move(str(source), str(dest / archived_name))
            entry["archived"] = archived_name
        (dest / "manifest.json").write_text(
            json.dumps({"checksum": checksum, "files": entries}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        shutil.rmtree(staging, ignore_errors=True)

    def _discard_task_files(self, record: TaskRecord) -> None:
        """重复命中时删除本次临时合并 PDF 与暂存，不动已有归档。"""
        if record.temp_path:
            Path(record.temp_path).unlink(missing_ok=True)
        if record.originals_dir:
            shutil.rmtree(record.originals_dir, ignore_errors=True)

    def _cleanup_task_files(
        self, record: TaskRecord, archived: Path | None = None
    ) -> None:
        """任务未写入切块时清理归档与暂存，避免旧页序被后续上传复用。"""
        if (
            self._store.count_matching(game_id=record.game_id, checksum=record.checksum)
            > 0
        ):
            return
        if record.temp_path:
            Path(record.temp_path).unlink(missing_ok=True)
        if archived is not None:
            archived.unlink(missing_ok=True)
        originals = self._settings.origins_dir / record.game_id / record.checksum
        if originals.exists():
            shutil.rmtree(originals, ignore_errors=True)
        if record.originals_dir:
            shutil.rmtree(record.originals_dir, ignore_errors=True)

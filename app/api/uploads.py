"""上传与任务状态接口。"""

from __future__ import annotations

import hashlib
import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, Request, UploadFile

from app.errors import AppError, ErrorCode
from app.games import Game, document_id_for
from app.services import Services

router = APIRouter(prefix="/api", tags=["上传与任务"])
logger = logging.getLogger("app.uploads")

ALLOWED_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg"}
_MAGIC_PREFIXES = {
    ".pdf": (b"%PDF",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
}


def _magic_ok(suffix: str, head: bytes) -> bool:
    return any(head.startswith(prefix) for prefix in _MAGIC_PREFIXES[suffix])


def _resolve_upload_game(
    services: Services, game_id: str | None, game_name: str | None
) -> Game:
    """按 game_id 绑定或按 game_name 复用/新建游戏，两者都给时校验一致。"""
    game_id = (game_id or "").strip() or None
    game_name = (game_name or "").strip() or None
    if not game_id and not game_name:
        raise AppError(
            ErrorCode.GAME_REQUIRED, "上传需要指定游戏：提供 game_id 或 game_name"
        )

    game: Game | None = None
    if game_id:
        game = services.games.get(game_id)
        if game is None:
            raise AppError(ErrorCode.GAME_NOT_FOUND, "游戏不存在", status_code=404)
    if game_name:
        created = services.games.create_game(game_name)
        if game is not None and created.game.game_id != game.game_id:
            raise AppError(
                ErrorCode.INVALID_PARAMETER, "game_id 与 game_name 指向不同游戏"
            )
        game = created.game
    assert game is not None
    return game


@router.post("/uploads", status_code=202)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    game_id: str | None = Form(None),
    game_name: str | None = Form(None),
) -> dict[str, str]:
    settings = request.app.state.settings
    services = request.app.state.services

    original_name = file.filename or ""
    suffix = Path(original_name).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise AppError(
            ErrorCode.INVALID_FILE_TYPE,
            f"不支持的文件类型：{suffix or '未知'}，仅支持 PDF、PNG、JPG",
        )

    task_id = str(uuid.uuid4())
    uploads_dir = settings.data_dir / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    temp_path = uploads_dir / f"{task_id}{suffix}"
    max_bytes = settings.max_upload_mb * 1024 * 1024

    hasher = hashlib.sha256()
    size = 0
    head = b""
    try:
        with temp_path.open("wb") as output:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                if not head:
                    head = chunk[:8]
                size += len(chunk)
                if size > max_bytes:
                    raise AppError(
                        ErrorCode.FILE_TOO_LARGE,
                        f"文件超过大小上限 {settings.max_upload_mb}MB",
                        status_code=413,
                    )
                hasher.update(chunk)
                output.write(chunk)
    except AppError:
        temp_path.unlink(missing_ok=True)
        raise
    except Exception as exc:  # noqa: BLE001
        temp_path.unlink(missing_ok=True)
        raise AppError(ErrorCode.UPLOAD_FAILED, f"文件保存失败: {exc}", 500) from exc

    if size == 0:
        temp_path.unlink(missing_ok=True)
        raise AppError(ErrorCode.INVALID_PARAMETER, "上传文件为空")

    if not _magic_ok(suffix, head):
        temp_path.unlink(missing_ok=True)
        raise AppError(ErrorCode.INVALID_FILE_TYPE, "文件内容与扩展名不匹配")

    checksum = hasher.hexdigest()
    try:
        game = _resolve_upload_game(services, game_id, game_name)
    except AppError:
        temp_path.unlink(missing_ok=True)
        raise

    document_id = document_id_for(game.game_id, checksum)
    services.tasks.create(
        task_id=task_id,
        game_id=game.game_id,
        checksum=checksum,
        original_name=original_name,
        temp_path=str(temp_path),
        document_id=document_id,
    )
    logger.info(
        "upload_accepted",
        extra={
            "event": "upload_accepted",
            "task_id": task_id,
            "checksum": checksum,
            "game_id": game.game_id,
        },
    )
    services.ingestion.submit(task_id)
    return {
        "task_id": task_id,
        "status": "pending",
        "checksum": checksum,
        "game_id": game.game_id,
        "document_id": document_id,
    }


@router.get("/tasks/{task_id}")
def get_task(request: Request, task_id: str) -> dict[str, object]:
    record = request.app.state.services.tasks.get(task_id)
    if record is None:
        raise AppError(ErrorCode.TASK_NOT_FOUND, "任务不存在", status_code=404)
    return {
        "task_id": record.task_id,
        "game_id": record.game_id,
        "document_id": record.document_id,
        "checksum": record.checksum,
        "status": record.status,
        "progress": record.progress,
        "error_code": record.error_code,
        "error_message": record.error_message,
        "created_at": record.created_at,
        "updated_at": record.updated_at,
    }

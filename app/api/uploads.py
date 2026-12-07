"""上传与任务状态接口。"""

from __future__ import annotations

import hashlib
import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Request, UploadFile

from app.errors import AppError, ErrorCode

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


@router.post("/uploads", status_code=202)
async def upload_document(request: Request, file: UploadFile = File(...)) -> dict[str, str]:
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
    services.tasks.create(
        task_id=task_id,
        game_id=settings.game_id,
        checksum=checksum,
        original_name=original_name,
        temp_path=str(temp_path),
    )
    logger.info(
        "upload_accepted",
        extra={
            "event": "upload_accepted",
            "task_id": task_id,
            "checksum": checksum,
        },
    )
    services.ingestion.submit(task_id)
    return {"task_id": task_id, "status": "pending", "checksum": checksum}


@router.get("/tasks/{task_id}")
def get_task(request: Request, task_id: str) -> dict[str, object]:
    record = request.app.state.services.tasks.get(task_id)
    if record is None:
        raise AppError(ErrorCode.TASK_NOT_FOUND, "任务不存在", status_code=404)
    return {
        "task_id": record.task_id,
        "game_id": record.game_id,
        "checksum": record.checksum,
        "status": record.status,
        "progress": record.progress,
        "error_code": record.error_code,
        "error_message": record.error_message,
        "created_at": record.created_at,
        "updated_at": record.updated_at,
    }

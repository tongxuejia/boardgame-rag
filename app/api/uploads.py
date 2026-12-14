"""上传与任务状态接口。"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, File, Form, Request, Response, UploadFile
from PIL import Image

from app.config import Settings
from app.errors import AppError, ErrorCode
from app.games import Game, document_id_for
from app.ingestion.ordering import (
    ORDER_SOURCE_FORCED,
    ORDER_SOURCE_SINGLE,
    filename_order,
    multi_image_checksum,
    plan_order,
)
from app.ingestion.pdf_builder import build_pdf
from app.pending_repo import PendingUpload
from app.services import Services

router = APIRouter(prefix="/api", tags=["上传与任务"])
logger = logging.getLogger("app.uploads")

ALLOWED_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}
_MAGIC_PREFIXES = {
    ".pdf": (b"%PDF",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
}


def _magic_ok(suffix: str, head: bytes) -> bool:
    return any(head.startswith(prefix) for prefix in _MAGIC_PREFIXES[suffix])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stored_name(index: int, suffix: str) -> str:
    return f"{index + 1:04d}{suffix}"


def _remaining_seconds(settings: Settings) -> tuple[str, int]:
    expires = _now() + timedelta(minutes=settings.pending_upload_ttl_minutes)
    return expires.isoformat(), settings.pending_upload_ttl_minutes * 60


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


def _resolve_intent(
    services: Services, game_id: str | None, game_name: str | None
) -> tuple[Game | None, str | None, str | None]:
    """只校验游戏意图，不创建游戏；返回 (已有游戏, game_id, game_name)。"""
    game_id = (game_id or "").strip() or None
    game_name = (game_name or "").strip() or None
    if not game_id and not game_name:
        raise AppError(
            ErrorCode.GAME_REQUIRED, "上传需要指定游戏：提供 game_id 或 game_name"
        )

    existing: Game | None = None
    if game_id:
        existing = services.games.get(game_id)
        if existing is None:
            raise AppError(ErrorCode.GAME_NOT_FOUND, "游戏不存在", status_code=404)
    if game_name:
        by_name = services.games.find(game_name)
        if existing is not None and by_name is not None and by_name.game_id != existing.game_id:
            raise AppError(
                ErrorCode.INVALID_PARAMETER, "game_id 与 game_name 指向不同游戏"
            )
        existing = existing or by_name
    return existing, game_id, game_name


def _cleanup_pending(settings: Settings, services: Services) -> None:
    """清理过期记录、暂存目录与无记录的孤儿目录。"""
    for record in services.pending.cleanup_expired():
        if record.task_id:
            task = services.tasks.get(record.task_id)
            if task is not None and task.status in {"pending", "processing"}:
                continue
        shutil.rmtree(settings.pending_uploads_dir / record.token, ignore_errors=True)

    root = settings.pending_uploads_dir
    if not root.exists():
        return
    known = {record.token for record in services.pending.list_all()}
    threshold = time.time() - settings.pending_upload_ttl_minutes * 60
    for child in root.iterdir():
        if not child.is_dir() or child.name in known:
            continue
        try:
            if child.stat().st_mtime < threshold:
                shutil.rmtree(child, ignore_errors=True)
        except OSError:
            continue


def _discard_staging(settings: Settings, services: Services, token: str) -> None:
    services.pending.delete(token)
    shutil.rmtree(settings.pending_uploads_dir / token, ignore_errors=True)


def _duplicate_payload(
    services: Services, game: Game, checksum: str, image_count: int
) -> dict[str, object]:
    return {
        "status": "success",
        "duplicate": True,
        "checksum": checksum,
        "game_id": game.game_id,
        "document_id": document_id_for(game.game_id, checksum),
        "image_count": image_count,
    }


def _write_manifest(
    staging: Path, names: list[str], suffixes: list[str], order: list[int]
) -> None:
    files = [
        {
            "index": index,
            "name": names[index],
            "stored": _stored_name(index, suffixes[index]),
            "page": page,
        }
        for page, index in enumerate(order, start=1)
    ]
    (staging / "manifest.json").write_text(
        json.dumps({"files": files}, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _anchors(names: list[str], candidates: list[list[int]]) -> list[dict[str, object]]:
    result: list[dict[str, object]] = []
    for index, page_candidates in enumerate(candidates):
        distinct = sorted({int(value) for value in page_candidates})
        if len(distinct) == 1:
            result.append({"index": index, "name": names[index], "page": distinct[0]})
    return result


def _plan_payload(
    plan,
    names: list[str],
    precheck_status: str,
    image_count: int,
) -> dict[str, object]:
    return {
        "image_count": image_count,
        "order": [{"index": index, "name": names[index]} for index in plan.order],
        "page_numbers": plan.page_numbers,
        "order_source": plan.source,
        "filename_conflict": plan.filename_conflict,
        "content_conflict": plan.content_conflict,
        "precheck_status": precheck_status,
        "precheck_incomplete": plan.precheck_incomplete,
        "duplicate": False,
    }


def _create_task(
    settings: Settings,
    services: Services,
    *,
    game: Game,
    staging: Path,
    names: list[str],
    suffixes: list[str],
    order: list[int],
    checksum: str,
    document_id: str,
) -> str:
    task_id = str(uuid.uuid4())
    merged = settings.data_dir / "uploads" / f"{task_id}.pdf"
    ordered_paths = [
        staging / _stored_name(index, suffixes[index]) for index in order
    ]
    try:
        build_pdf(ordered_paths, merged)
        _write_manifest(staging, names, suffixes, order)
    except Exception as exc:  # noqa: BLE001
        merged.unlink(missing_ok=True)
        raise AppError(ErrorCode.UPLOAD_FAILED, f"合并图片失败: {exc}", 500) from exc

    services.tasks.create(
        task_id=task_id,
        game_id=game.game_id,
        checksum=checksum,
        original_name="、".join(names),
        temp_path=str(merged),
        document_id=document_id,
        originals_dir=str(staging),
    )
    logger.info(
        "upload_accepted",
        extra={
            "event": "upload_accepted",
            "task_id": task_id,
            "checksum": checksum,
            "game_id": game.game_id,
            "image_count": len(names),
        },
    )
    services.ingestion.submit(task_id)
    return task_id


def _task_payload(
    services: Services, task_id: str, document_id: str | None
) -> dict[str, object]:
    record = services.tasks.get(task_id)
    if record is None:
        return {
            "task_id": task_id,
            "status": "pending",
            "document_id": document_id,
            "duplicate": False,
        }
    return {
        "task_id": record.task_id,
        "status": record.status,
        "checksum": record.checksum,
        "game_id": record.game_id,
        "document_id": record.document_id,
        "duplicate": bool(record.duplicate),
    }


async def _upload_single(
    settings: Settings,
    services: Services,
    file: UploadFile,
    original_name: str,
    suffix: str,
    game_id: str | None,
    game_name: str | None,
) -> dict[str, object]:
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
            "image_count": 1,
        },
    )
    services.ingestion.submit(task_id)
    return {
        "task_id": task_id,
        "status": "pending",
        "checksum": checksum,
        "game_id": game.game_id,
        "document_id": document_id,
        "image_count": 1,
        "order_source": ORDER_SOURCE_SINGLE,
        "duplicate": False,
    }


async def _stage_images(
    settings: Settings,
    files: list[UploadFile],
    names: list[str],
    suffixes: list[str],
    staging: Path,
) -> list[bytes]:
    max_bytes = settings.max_upload_mb * 1024 * 1024
    total = 0
    digests: list[bytes] = []
    for index, item in enumerate(files):
        suffix = suffixes[index]
        path = staging / _stored_name(index, suffix)
        hasher = hashlib.sha256()
        head = b""
        with path.open("wb") as output:
            while True:
                chunk = await item.read(1024 * 1024)
                if not chunk:
                    break
                if not head:
                    head = chunk[:8]
                total += len(chunk)
                if total > max_bytes:
                    raise AppError(
                        ErrorCode.FILE_TOO_LARGE,
                        f"文件合计超过大小上限 {settings.max_upload_mb}MB",
                        status_code=413,
                    )
                hasher.update(chunk)
                output.write(chunk)
        if path.stat().st_size == 0:
            raise AppError(ErrorCode.INVALID_PARAMETER, "上传文件为空")
        if not _magic_ok(suffix, head):
            raise AppError(
                ErrorCode.INVALID_FILE_TYPE, f"文件内容与扩展名不匹配：{names[index]}"
            )
        try:
            with Image.open(path) as image:
                image.verify()
        except Exception as exc:  # noqa: BLE001
            raise AppError(
                ErrorCode.INVALID_FILE_TYPE, f"图片无法解码：{names[index]}"
            ) from exc
        digests.append(hasher.digest())
    return digests


async def _upload_multi(
    settings: Settings,
    services: Services,
    files: list[UploadFile],
    names: list[str],
    suffixes: list[str],
    game_id: str | None,
    game_name: str | None,
) -> dict[str, object]:
    image_count = len(files)
    if image_count > settings.max_upload_images:
        raise AppError(
            ErrorCode.INVALID_PARAMETER,
            f"一次最多上传 {settings.max_upload_images} 张图片",
        )
    if any(suffix not in IMAGE_SUFFIXES for suffix in suffixes):
        raise AppError(
            ErrorCode.INVALID_FILE_TYPE,
            "多文件上传只支持图片，不支持 PDF 或混合提交",
        )

    existing_game, game_id, game_name = _resolve_intent(services, game_id, game_name)

    _cleanup_pending(settings, services)
    token = uuid.uuid4().hex
    staging = settings.pending_uploads_dir / token
    staging.mkdir(parents=True, exist_ok=False)

    try:
        digests = await _stage_images(settings, files, names, suffixes, staging)
        checksum = multi_image_checksum(digests)
    except AppError:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    except Exception as exc:  # noqa: BLE001
        shutil.rmtree(staging, ignore_errors=True)
        raise AppError(ErrorCode.UPLOAD_FAILED, f"文件保存失败: {exc}", 500) from exc

    if existing_game is not None and (
        services.store.count_matching(game_id=existing_game.game_id, checksum=checksum) > 0
    ):
        shutil.rmtree(staging, ignore_errors=True)
        return _duplicate_payload(services, existing_game, checksum, image_count)

    paths = [staging / _stored_name(index, suffixes[index]) for index in range(image_count)]
    precheck_started = time.perf_counter()
    precheck = services.page_number_reader.read(
        paths, deadline_seconds=settings.page_precheck_deadline_seconds
    )
    precheck_duration_ms = int((time.perf_counter() - precheck_started) * 1000)
    plan = plan_order(names, precheck.candidates, precheck_incomplete=precheck.incomplete)
    logger.info(
        "page_precheck_done",
        extra={
            "event": "page_precheck_done",
            "image_count": image_count,
            "precheck_status": precheck.status,
            "precheck_incomplete": precheck.incomplete,
            "precheck_duration_ms": precheck_duration_ms,
            "anchor_count": sum(
                1 for candidate in precheck.candidates if len(candidate) == 1
            ),
            "order_source": plan.source if plan is not None else "ambiguous",
        },
    )

    if plan is not None:
        if existing_game is None:
            if game_name is None:
                raise AppError(ErrorCode.GAME_REQUIRED, "上传需要指定游戏")
            existing_game = services.games.create_game(game_name).game
        if services.store.count_matching(
            game_id=existing_game.game_id, checksum=checksum
        ) > 0:
            shutil.rmtree(staging, ignore_errors=True)
            return _duplicate_payload(services, existing_game, checksum, image_count)

        document_id = document_id_for(existing_game.game_id, checksum)
        try:
            task_id = _create_task(
                settings,
                services,
                game=existing_game,
                staging=staging,
                names=names,
                suffixes=suffixes,
                order=plan.order,
                checksum=checksum,
                document_id=document_id,
            )
        except AppError:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        payload = {
            "task_id": task_id,
            "status": "pending",
            "checksum": checksum,
            "game_id": existing_game.game_id,
            "document_id": document_id,
        }
        payload.update(_plan_payload(plan, names, precheck.status, image_count))
        return payload

    expires_at, expires_in = _remaining_seconds(settings)
    anchors = _anchors(names, precheck.candidates)
    suggested = filename_order(names)
    services.pending.create(
        token=token,
        game_id=existing_game.game_id if existing_game is not None else None,
        game_name=game_name,
        files=[
            {"index": index, "name": names[index], "stored": _stored_name(index, suffixes[index])}
            for index in range(image_count)
        ],
        suggested_order=suggested,
        anchors=anchors,
        checksum=checksum,
        expires_at=expires_at,
    )
    raise AppError(
        ErrorCode.ORDER_AMBIGUOUS,
        "无法确定页序，建议按顺序命名后重传",
        status_code=409,
        details={
            "upload_token": token,
            "suggested_order": [
                {"index": index, "name": names[index]} for index in suggested
            ],
            "anchors": anchors,
            "expires_at": expires_at,
            "expires_in": expires_in,
        },
    )


@router.post("/uploads", status_code=202)
async def upload_document(
    request: Request,
    file: list[UploadFile] | None = File(None),
    game_id: str | None = Form(None),
    game_name: str | None = Form(None),
) -> dict[str, object]:
    settings = request.app.state.settings
    services = request.app.state.services

    files = [item for item in (file or []) if item is not None]
    if not files:
        raise AppError(ErrorCode.INVALID_PARAMETER, "请至少选择一个文件")

    names = [item.filename or "" for item in files]
    suffixes = [Path(name).suffix.lower() for name in names]

    if len(files) == 1:
        return await _upload_single(
            settings, services, files[0], names[0], suffixes[0], game_id, game_name
        )
    return await _upload_multi(settings, services, files, names, suffixes, game_id, game_name)


@router.post("/uploads/{token}/continue", status_code=202)
def continue_upload(request: Request, token: str) -> dict[str, object]:
    settings = request.app.state.settings
    services = request.app.state.services

    record = services.pending.get(token)
    if record is None:
        raise AppError(
            ErrorCode.PENDING_UPLOAD_NOT_FOUND, "暂存上传不存在", status_code=404
        )
    if record.expires_at < _now().isoformat():
        _discard_staging(settings, services, token)
        raise AppError(
            ErrorCode.PENDING_UPLOAD_NOT_FOUND, "暂存上传已过期", status_code=404
        )
    if record.task_id:
        return _task_payload(services, record.task_id, record.document_id)

    game: Game | None = None
    if record.game_id:
        game = services.games.get(record.game_id)
        if game is None:
            raise AppError(ErrorCode.GAME_NOT_FOUND, "游戏不存在", status_code=404)
    elif record.game_name:
        game = services.games.find(record.game_name)
        if game is None:
            game = services.games.create_game(record.game_name).game

    if game is None:
        raise AppError(ErrorCode.GAME_REQUIRED, "暂存上传缺少游戏归属")

    staging = settings.pending_uploads_dir / token
    suffixes = [Path(item["stored"]).suffix.lower() for item in record.files]
    names = [item["name"] for item in record.files]
    paths = [staging / item["stored"] for item in record.files]
    if not staging.exists() or any(not path.exists() for path in paths):
        _discard_staging(settings, services, token)
        raise AppError(
            ErrorCode.PENDING_UPLOAD_NOT_FOUND, "暂存文件已丢失", status_code=404
        )

    if services.store.count_matching(game_id=game.game_id, checksum=record.checksum) > 0:
        _discard_staging(settings, services, token)
        return _duplicate_payload(services, game, record.checksum, len(names))

    task_id = str(uuid.uuid4())
    document_id = document_id_for(game.game_id, record.checksum)
    if not services.pending.claim(token, task_id=task_id, document_id=document_id):
        latest = services.pending.get(token)
        if latest is None:
            raise AppError(
                ErrorCode.PENDING_UPLOAD_NOT_FOUND, "暂存上传不存在", status_code=404
            )
        if latest.task_id:
            return _task_payload(services, latest.task_id, latest.document_id)
        raise AppError(ErrorCode.UPLOAD_FAILED, "暂存上传状态异常", status_code=500)

    merged = settings.data_dir / "uploads" / f"{task_id}.pdf"
    ordered_paths = [paths[index] for index in record.suggested_order]
    try:
        build_pdf(ordered_paths, merged)
        _write_manifest(staging, names, suffixes, record.suggested_order)
        services.tasks.create(
            task_id=task_id,
            game_id=game.game_id,
            checksum=record.checksum,
            original_name="、".join(names),
            temp_path=str(merged),
            document_id=document_id,
            originals_dir=str(staging),
        )
    except Exception as exc:  # noqa: BLE001
        merged.unlink(missing_ok=True)
        services.pending.release(token)
        logger.exception(
            "continue_merge_failed", extra={"event": "continue_merge_failed", "token": token}
        )
        raise AppError(ErrorCode.UPLOAD_FAILED, f"合并图片失败: {exc}", 500) from exc

    logger.info(
        "upload_accepted",
        extra={
            "event": "upload_accepted",
            "task_id": task_id,
            "checksum": record.checksum,
            "game_id": game.game_id,
            "image_count": len(names),
        },
    )
    services.ingestion.submit(task_id)
    return {
        "task_id": task_id,
        "status": "pending",
        "checksum": record.checksum,
        "game_id": game.game_id,
        "document_id": document_id,
        "image_count": len(names),
        "order": [
            {"index": index, "name": names[index]} for index in record.suggested_order
        ],
        "page_numbers": [None] * len(names),
        "order_source": ORDER_SOURCE_FORCED,
        "filename_conflict": False,
        "content_conflict": False,
        "precheck_status": "forced",
        "precheck_incomplete": False,
        "duplicate": False,
    }


@router.delete("/uploads/{token}", status_code=204)
def cancel_upload(request: Request, token: str) -> Response:
    settings = request.app.state.settings
    services = request.app.state.services

    record = services.pending.get(token)
    if record is None or record.expires_at < _now().isoformat():
        if record is not None:
            _discard_staging(settings, services, token)
        raise AppError(
            ErrorCode.PENDING_UPLOAD_NOT_FOUND, "暂存上传不存在或已过期", status_code=404
        )
    if record.task_id:
        raise AppError(
            ErrorCode.INVALID_PARAMETER, "已确认的上传不能取消", status_code=409
        )
    _discard_staging(settings, services, token)
    return Response(status_code=204)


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
        "duplicate": bool(record.duplicate),
        "created_at": record.created_at,
        "updated_at": record.updated_at,
    }

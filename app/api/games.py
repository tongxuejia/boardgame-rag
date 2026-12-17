"""游戏目录、别名与资料管理接口。"""

from __future__ import annotations

import logging
import shutil

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.errors import AppError, ErrorCode
from app.games import DocumentRecord, Game
from app.retrieval.hybrid import rebuild_lexical_index
from app.services import Services

router = APIRouter(prefix="/api", tags=["游戏与资料"])
logger = logging.getLogger("app.games")

ARCHIVE_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg")


class GameCreateRequest(BaseModel):
    name: str = Field(..., min_length=1)
    aliases: list[str] = Field(default_factory=list)


class AliasRequest(BaseModel):
    alias: str = Field(..., min_length=1)


def _game_payload(game: Game) -> dict[str, object]:
    return {
        "game_id": game.game_id,
        "name": game.name,
        "aliases": list(game.aliases),
        "document_count": game.document_count,
    }


def _document_payload(document: DocumentRecord) -> dict[str, object]:
    return {
        "document_id": document.document_id,
        "game_id": document.game_id,
        "checksum": document.checksum,
        "original_name": document.original_name,
        "source_file": document.source_file,
        "chunk_count": document.chunk_count,
        "created_at": document.created_at,
    }


@router.get("/games")
def list_games(request: Request) -> dict[str, object]:
    games = request.app.state.services.games.list_games()
    return {"games": [_game_payload(game) for game in games]}


@router.post("/games", status_code=201)
def create_game(request: Request, payload: GameCreateRequest) -> dict[str, object]:
    result = request.app.state.services.games.create_game(payload.name, payload.aliases)
    body = _game_payload(result.game)
    body["created"] = result.created
    return body


@router.post("/games/{game_id}/aliases")
def add_alias(request: Request, game_id: str, payload: AliasRequest) -> dict[str, object]:
    game = request.app.state.services.games.add_alias(game_id, payload.alias)
    return _game_payload(game)


@router.delete("/games/{game_id}/aliases/{alias}", status_code=204)
def delete_alias(request: Request, game_id: str, alias: str) -> None:
    request.app.state.services.games.delete_alias(game_id, alias)


@router.get("/games/{game_id}/documents")
def list_documents(request: Request, game_id: str) -> dict[str, object]:
    services = request.app.state.services
    if services.games.get(game_id) is None:
        raise AppError(ErrorCode.GAME_NOT_FOUND, "游戏不存在", status_code=404)
    documents = services.games.list_documents(game_id)
    return {"documents": [_document_payload(document) for document in documents]}


def _remove_document_archives(services: Services, document: DocumentRecord) -> None:
    """删除该游戏归档；旧版共享归档按引用计数决定是否删除。失败只记日志。"""
    origins = services.settings.origins_dir
    game_dir = origins / document.game_id

    for suffix in ARCHIVE_SUFFIXES:
        try:
            (game_dir / f"{document.checksum}{suffix}").unlink(missing_ok=True)
        except OSError:
            logger.warning(
                "archive_removal_failed",
                extra={
                    "event": "archive_removal_failed",
                    "game_id": document.game_id,
                    "checksum": document.checksum,
                },
            )
    shutil.rmtree(game_dir / document.checksum, ignore_errors=True)

    if services.games.count_documents_by_checksum(document.checksum) > 0:
        return
    for suffix in ARCHIVE_SUFFIXES:
        try:
            (origins / f"{document.checksum}{suffix}").unlink(missing_ok=True)
        except OSError:
            logger.warning(
                "legacy_archive_removal_failed",
                extra={
                    "event": "legacy_archive_removal_failed",
                    "checksum": document.checksum,
                },
            )
    shutil.rmtree(origins / document.checksum, ignore_errors=True)


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(request: Request, document_id: str) -> None:
    services = request.app.state.services
    document = services.games.get_document(document_id)
    if document is None:
        raise AppError(ErrorCode.DOCUMENT_NOT_FOUND, "资料不存在", status_code=404)
    services.store.delete_by_game_checksum(document.game_id, document.checksum)
    services.games.delete_document(document_id)
    _remove_document_archives(services, document)
    # 删除主操作已提交；词法索引重建失败只记录日志，不回滚删除。
    rebuild_lexical_index(services.retriever)

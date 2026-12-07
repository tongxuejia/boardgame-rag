"""问答接口（SSE 流式）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.answer import stream_answer
from app.errors import AppError, ErrorCode

router = APIRouter(prefix="/api", tags=["问答"])


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=1)
    request_id: str | None = None
    game_id: str | None = None


@router.post("/query")
async def query(request: Request, payload: QueryRequest) -> StreamingResponse:
    services = request.app.state.services
    if payload.game_id and services.games.get(payload.game_id) is None:
        raise AppError(ErrorCode.GAME_NOT_FOUND, "游戏不存在", status_code=404)

    request_id = payload.request_id or getattr(request.state, "request_id", None) or str(uuid.uuid4())
    return StreamingResponse(
        stream_answer(services, payload.question, request_id, payload.game_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

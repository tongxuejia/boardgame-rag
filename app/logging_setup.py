"""JSON lines 日志与 request_id 贯穿。"""

from __future__ import annotations

import json
import logging
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)

_EXTRA_FIELDS = (
    "event",
    "task_id",
    "checksum",
    "status",
    "chunks",
    "best_score",
    "route_counts",
    "top_chunks",
    "status_code",
    "duration_ms",
    "error_code",
    "method",
    "path",
    "game_id",
    "image_count",
    "anchor_count",
    "order_source",
    "precheck_status",
    "precheck_incomplete",
    "precheck_duration_ms",
)

_log_path: Path | None = None
_handler: logging.Handler | None = None


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", None) or request_id_ctx.get(),
        }
        for field in _EXTRA_FIELDS:
            if hasattr(record, field):
                payload[field] = getattr(record, field)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(log_dir: str | Path) -> Path:
    """把应用日志写入 JSON lines 文件；重复调用时切换目标文件。"""
    global _log_path, _handler
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / "app.jsonl"
    if _log_path == path and _handler is not None:
        return path

    root = logging.getLogger()
    if _handler is not None:
        root.removeHandler(_handler)
        _handler.close()

    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(JsonFormatter())
    handler.setLevel(logging.INFO)
    root.addHandler(handler)
    root.setLevel(logging.INFO)

    _log_path = path
    _handler = handler
    return path

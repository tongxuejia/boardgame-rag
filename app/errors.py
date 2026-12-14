"""错误码与业务异常。"""

from __future__ import annotations

from enum import Enum


class ErrorCode(str, Enum):
    INVALID_PARAMETER = "INVALID_PARAMETER"
    INVALID_FILE_TYPE = "INVALID_FILE_TYPE"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    UPLOAD_FAILED = "UPLOAD_FAILED"
    EXTRACT_FAILED = "EXTRACT_FAILED"
    OCR_FAILED = "OCR_FAILED"
    INDEX_FAILED = "INDEX_FAILED"
    TASK_NOT_FOUND = "TASK_NOT_FOUND"
    GAME_REQUIRED = "GAME_REQUIRED"
    GAME_NOT_FOUND = "GAME_NOT_FOUND"
    ALIAS_CONFLICT = "ALIAS_CONFLICT"
    ALIAS_NOT_FOUND = "ALIAS_NOT_FOUND"
    DOCUMENT_NOT_FOUND = "DOCUMENT_NOT_FOUND"
    ORDER_AMBIGUOUS = "ORDER_AMBIGUOUS"
    PENDING_UPLOAD_NOT_FOUND = "PENDING_UPLOAD_NOT_FOUND"
    VECTOR_STORE_UNAVAILABLE = "VECTOR_STORE_UNAVAILABLE"
    QUERY_TIMEOUT = "QUERY_TIMEOUT"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class AppError(Exception):
    """可直接映射为 HTTP 响应的业务异常。"""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        status_code: int = 400,
        details: dict | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


class IngestionError(Exception):
    """入库流程中的可归类失败，写入任务记录。"""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

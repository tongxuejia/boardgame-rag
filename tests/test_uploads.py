"""上传接口与任务状态测试。"""

from __future__ import annotations

import time
from pathlib import Path

from app.errors import ErrorCode, IngestionError
from app.tasks_repo import TaskRepository
from tests.conftest import FakeIndexer, make_services, make_settings


def _pdf_bytes(content: str = "规则") -> bytes:
    return b"%PDF-1.4\n%" + content.encode("utf-8")


def _wait_for_status(client, task_id: str, timeout: float = 10.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        payload = client.get(f"/api/tasks/{task_id}").json()
        if payload["status"] in {"success", "failed"}:
            return payload
        time.sleep(0.05)
    raise AssertionError(f"任务未在 {timeout}s 内结束: {payload}")


def _upload(client, name: str, data: bytes):
    return client.post("/api/uploads", files={"file": (name, data, "application/pdf")})


def test_upload_pdf_returns_202_and_completes(client, services) -> None:
    response = _upload(client, "rules.pdf", _pdf_bytes())
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "pending"
    assert len(body["checksum"]) == 64

    task = _wait_for_status(client, body["task_id"])
    assert task["status"] == "success"
    assert task["progress"] == 100
    assert services.store.count() == 1

    archived = services.settings.origins_dir / f"{body['checksum']}.pdf"
    assert archived.exists()
    assert archived.read_bytes() == _pdf_bytes()


def test_upload_rejects_unsupported_file_type(client) -> None:
    response = _upload(client, "rules.txt", b"plain text")
    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.INVALID_FILE_TYPE.value


def test_upload_rejects_content_mismatch(client) -> None:
    response = _upload(client, "rules.pdf", b"not a pdf")
    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.INVALID_FILE_TYPE.value


def test_task_not_found(client) -> None:
    response = client.get("/api/tasks/not-exists")
    assert response.status_code == 404
    assert response.json()["code"] == ErrorCode.TASK_NOT_FOUND.value


def test_repeated_upload_is_idempotent(client, services) -> None:
    data = _pdf_bytes("同一份规则")
    first = _upload(client, "rules.pdf", data).json()
    _wait_for_status(client, first["task_id"])
    count_after_first = services.store.count()

    second = _upload(client, "rules.pdf", data).json()
    task = _wait_for_status(client, second["task_id"])
    assert task["status"] == "success"
    assert services.store.count() == count_after_first == 1


def test_failed_task_reports_error_code(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from app.main import create_app
    from tests.conftest import make_settings

    settings = make_settings(data_dir=tmp_path / "data")
    services = make_services(tmp_path)
    services.ingestion._indexer = FakeIndexer(
        services.store,
        settings.game_id,
        fail=IngestionError(ErrorCode.OCR_FAILED, "样本过于模糊"),
    )
    with TestClient(create_app(settings, services)) as client:
        body = _upload(client, "rules.pdf", _pdf_bytes()).json()
        task = _wait_for_status(client, body["task_id"])
        assert services.store.count() == 0
    assert task["status"] == "failed"
    assert task["error_code"] == ErrorCode.OCR_FAILED.value
    assert "模糊" in task["error_message"]


def test_new_document_replaces_old_chunks(client, services) -> None:
    old = _upload(client, "rules.pdf", _pdf_bytes("旧规则")).json()
    _wait_for_status(client, old["task_id"])
    assert services.store.count() == 1

    new = _upload(client, "rules-v2.pdf", _pdf_bytes("新规则")).json()
    _wait_for_status(client, new["task_id"])

    hits = services.store.query([1.0, 0.0, 0.0], game_id=services.settings.game_id, limit=10)
    assert services.store.count() == 1
    assert hits[0].payload["checksum"] == new["checksum"]
    assert hits[0].payload["text"] == "测试规则正文"


def test_startup_marks_interrupted_tasks_failed(tmp_path: Path) -> None:
    settings = make_settings(data_dir=tmp_path / "data")
    settings.data_dir.mkdir(parents=True)
    tasks = TaskRepository(settings.sqlite_path)
    tasks.create(
        task_id="pending-task",
        game_id=settings.game_id,
        checksum="a" * 64,
        original_name="a.pdf",
        temp_path=None,
    )
    assert tasks.mark_interrupted_failed() == 1
    record = tasks.get("pending-task")
    assert record is not None
    assert record.status == "failed"
    assert record.error_code == ErrorCode.INTERNAL_ERROR.value

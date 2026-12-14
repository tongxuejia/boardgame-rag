"""上传接口与任务状态测试。"""

from __future__ import annotations

import time
from pathlib import Path

from app.errors import ErrorCode, IngestionError
from app.games import document_id_for
from app.tasks_repo import TaskRepository
from tests.conftest import FakeIndexer, default_game, make_services, make_settings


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


def _upload(client, name: str, data: bytes, **fields):
    form = {key: value for key, value in fields.items() if value is not None}
    return client.post(
        "/api/uploads", files={"file": (name, data, "application/pdf")}, data=form
    )


def test_upload_pdf_returns_202_and_completes(client, services) -> None:
    game = default_game(services)
    response = _upload(client, "rules.pdf", _pdf_bytes(), game_id=game.game_id)
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "pending"
    assert len(body["checksum"]) == 64
    assert body["game_id"] == game.game_id
    assert body["document_id"] == document_id_for(game.game_id, body["checksum"])

    task = _wait_for_status(client, body["task_id"])
    assert task["status"] == "success"
    assert task["progress"] == 100
    assert task["document_id"] == body["document_id"]
    assert services.store.count() == 1

    documents = services.games.list_documents(game.game_id)
    assert [document.document_id for document in documents] == [body["document_id"]]

    archived = services.settings.origins_dir / game.game_id / f"{body['checksum']}.pdf"
    assert archived.exists()
    assert archived.read_bytes() == _pdf_bytes()


def test_upload_requires_game(client) -> None:
    response = _upload(client, "rules.pdf", _pdf_bytes())
    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.GAME_REQUIRED.value


def test_upload_rejects_unknown_game(client) -> None:
    response = _upload(client, "rules.pdf", _pdf_bytes(), game_id="not-exists")
    assert response.status_code == 404
    assert response.json()["code"] == ErrorCode.GAME_NOT_FOUND.value


def test_upload_with_game_name_creates_game(client, services) -> None:
    response = _upload(client, "rules.pdf", _pdf_bytes(), game_name="卡坦岛")
    assert response.status_code == 202
    body = response.json()
    game = services.games.find("卡坦岛")
    assert game is not None
    assert body["game_id"] == game.game_id
    _wait_for_status(client, body["task_id"])


def test_upload_with_mismatched_game_fields_is_rejected(client, services) -> None:
    game = default_game(services)
    response = _upload(
        client, "rules.pdf", _pdf_bytes(), game_id=game.game_id, game_name="另一款"
    )
    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.INVALID_PARAMETER.value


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
    game = default_game(services)
    data = _pdf_bytes("同一份规则")
    first = _upload(client, "rules.pdf", data, game_id=game.game_id).json()
    _wait_for_status(client, first["task_id"])
    count_after_first = services.store.count()

    second = _upload(client, "rules.pdf", data, game_id=game.game_id).json()
    task = _wait_for_status(client, second["task_id"])
    assert task["status"] == "success"
    assert second["document_id"] == first["document_id"]
    assert task["document_id"] == first["document_id"]
    assert services.store.count() == count_after_first == 1
    assert len(services.games.list_documents(game.game_id)) == 1


def test_second_document_accumulates_in_same_game(client, services) -> None:
    game = default_game(services)
    first = _upload(client, "base.pdf", _pdf_bytes("基础规则"), game_id=game.game_id).json()
    _wait_for_status(client, first["task_id"])
    second = _upload(client, "expansion.pdf", _pdf_bytes("扩展规则"), game_id=game.game_id).json()
    _wait_for_status(client, second["task_id"])

    assert services.store.count() == 2
    documents = services.games.list_documents(game.game_id)
    assert {document.document_id for document in documents} == {
        first["document_id"],
        second["document_id"],
    }

    hits = services.retriever.retrieve("规则", 5, game_id=game.game_id)
    chunks = [chunk for route in hits.routes.values() for chunk in route]
    assert {chunk.checksum for chunk in chunks} == {first["checksum"], second["checksum"]}


def test_same_file_to_two_games_is_isolated(client, services) -> None:
    first_game = default_game(services)
    second_game = services.games.create_game("第二款桌游").game
    data = _pdf_bytes("共享规则")

    first = _upload(client, "rules.pdf", data, game_id=first_game.game_id).json()
    _wait_for_status(client, first["task_id"])
    second = _upload(client, "rules.pdf", data, game_id=second_game.game_id).json()
    _wait_for_status(client, second["task_id"])

    assert first["document_id"] != second["document_id"]
    assert services.store.count_matching(game_id=first_game.game_id) == 1
    assert services.store.count_matching(game_id=second_game.game_id) == 1
    assert services.store.count() == 2
    assert [
        document.document_id
        for document in services.games.list_documents(first_game.game_id)
    ] == [first["document_id"]]


def test_failed_task_reports_error_code(client, services) -> None:
    game = default_game(services)
    services.ingestion._indexer = FakeIndexer(
        services.store, fail=IngestionError(ErrorCode.OCR_FAILED, "样本过于模糊")
    )
    body = _upload(client, "rules.pdf", _pdf_bytes(), game_id=game.game_id).json()
    task = _wait_for_status(client, body["task_id"])

    assert task["status"] == "failed"
    assert task["error_code"] == ErrorCode.OCR_FAILED.value
    assert "模糊" in task["error_message"]
    assert services.store.count() == 0


def test_failed_message_does_not_leak_local_paths(client, services, tmp_path) -> None:
    game = default_game(services)
    leaked = tmp_path / "origins" / "broken.png"
    services.ingestion._indexer = FakeIndexer(
        services.store,
        fail=IngestionError(
            ErrorCode.EXTRACT_FAILED,
            f"无法读取图片: cannot identify image file '{leaked}'",
        ),
    )
    body = _upload(client, "rules.pdf", _pdf_bytes(), game_id=game.game_id).json()
    task = _wait_for_status(client, body["task_id"])

    assert task["status"] == "failed"
    assert task["error_code"] == ErrorCode.EXTRACT_FAILED.value
    assert "无法读取图片" in task["error_message"]
    assert "<文件>" in task["error_message"]
    assert str(tmp_path) not in task["error_message"]


def test_startup_marks_interrupted_tasks_failed(tmp_path: Path) -> None:
    settings = make_settings(data_dir=tmp_path / "data")
    settings.data_dir.mkdir(parents=True)
    tasks = TaskRepository(settings.sqlite_path)
    tasks.create(
        task_id="pending-task",
        game_id="test-game",
        checksum="a" * 64,
        original_name="a.pdf",
        temp_path=None,
    )
    assert tasks.mark_interrupted_failed() == 1
    record = tasks.get("pending-task")
    assert record is not None
    assert record.status == "failed"
    assert record.error_code == ErrorCode.INTERNAL_ERROR.value

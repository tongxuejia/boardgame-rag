"""多图上传、页序确认与归档删除的接口测试。"""

from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from app.errors import ErrorCode, IngestionError
from app.games import document_id_for
from app.ingestion.precheck import PrecheckResult
from app.pending_repo import PendingUploadRepository
from app.tasks_repo import TaskRepository
from tests.conftest import FakeIndexer, default_game, make_services


class FakePageNumberReader:
    def __init__(self, pages=None, status: str = "ok", incomplete: bool = False) -> None:
        self._pages = pages or []
        self._status = status
        self._incomplete = incomplete
        self.calls = 0

    def read(self, paths, *, deadline_seconds: float) -> PrecheckResult:
        self.calls += 1
        candidates = [list(page) for page in self._pages]
        while len(candidates) < len(paths):
            candidates.append([])
        return PrecheckResult(
            candidates=candidates[: len(paths)],
            status=self._status,
            incomplete=self._incomplete,
        )


def _attach(services, pages, **kwargs) -> None:
    services.page_number_reader = FakePageNumberReader(pages, **kwargs)
    services.pending = PendingUploadRepository(services.settings.sqlite_path)


def _png(size=(60, 90), color=(255, 255, 255)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def _pdf(content: str = "规则") -> bytes:
    return b"%PDF-1.4\n%" + content.encode("utf-8")


def _upload(client, items, **fields):
    files = [("file", (name, data, "application/octet-stream")) for name, data in items]
    data = {key: value for key, value in fields.items() if value is not None}
    return client.post("/api/uploads", files=files, data=data)


def _wait_for_status(client, task_id: str, timeout: float = 10.0) -> dict:
    deadline = time.time() + timeout
    payload: dict = {}
    while time.time() < deadline:
        payload = client.get(f"/api/tasks/{task_id}").json()
        if payload["status"] in {"success", "failed"}:
            return payload
        time.sleep(0.05)
    raise AssertionError(f"任务未在 {timeout}s 内结束: {payload}")


def _future() -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()


def test_upload_multiple_images_creates_one_document(client, services) -> None:
    game = default_game(services)
    _attach(services, [[3], [1], [2]])

    response = _upload(
        client,
        [("page3.png", _png()), ("page1.png", _png()), ("page2.png", _png())],
        game_id=game.game_id,
    )

    assert response.status_code == 202
    body = response.json()
    assert body["image_count"] == 3
    assert body["order_source"] == "content"
    assert body["page_numbers"] == [1, 2, 3]
    assert [item["name"] for item in body["order"]] == ["page1.png", "page2.png", "page3.png"]
    assert body["duplicate"] is False

    task = _wait_for_status(client, body["task_id"])
    assert task["status"] == "success"
    assert services.store.count() == 1
    documents = services.games.list_documents(game.game_id)
    assert [document.document_id for document in documents] == [body["document_id"]]


def test_upload_uses_filename_order_without_prompt(client, services) -> None:
    game = default_game(services)
    _attach(services, [[], [], []])

    response = _upload(
        client,
        [("page1.png", _png()), ("page2.png", _png()), ("page3.png", _png())],
        game_id=game.game_id,
    )

    assert response.status_code == 202
    body = response.json()
    assert body["order_source"] == "filename"
    assert [item["name"] for item in body["order"]] == ["page1.png", "page2.png", "page3.png"]


def test_ambiguous_order_stages_upload_and_returns_token(client, services) -> None:
    game = default_game(services)
    _attach(services, [[], []])

    response = _upload(
        client,
        [("cover.png", _png()), ("back.png", _png())],
        game_id=game.game_id,
    )

    assert response.status_code == 409
    body = response.json()
    assert body["code"] == ErrorCode.ORDER_AMBIGUOUS.value
    assert body["upload_token"]
    assert body["suggested_order"]
    assert "expires_at" in body
    assert services.store.count() == 0
    with sqlite3.connect(services.settings.sqlite_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 0

    staging = services.settings.data_dir / "uploads" / "pending" / body["upload_token"]
    assert staging.exists()


def test_continue_with_token_creates_task_without_reupload(client, services) -> None:
    game = default_game(services)
    _attach(services, [[], []])
    token = _upload(
        client, [("cover.png", _png()), ("back.png", _png())], game_id=game.game_id
    ).json()["upload_token"]

    response = client.post(f"/api/uploads/{token}/continue")

    assert response.status_code == 202
    body = response.json()
    assert body["order_source"] == "forced"
    task = _wait_for_status(client, body["task_id"])
    assert task["status"] == "success"
    assert services.store.count() == 1


def test_repeated_continue_returns_same_task(client, services) -> None:
    game = default_game(services)
    _attach(services, [[], []])
    token = _upload(
        client, [("cover.png", _png()), ("back.png", _png())], game_id=game.game_id
    ).json()["upload_token"]

    first = client.post(f"/api/uploads/{token}/continue").json()
    second = client.post(f"/api/uploads/{token}/continue").json()

    assert first["task_id"] == second["task_id"]


def test_concurrent_continue_creates_one_task(client, services) -> None:
    from types import SimpleNamespace

    from app.api.uploads import continue_upload

    game = default_game(services)
    _attach(services, [[], []])
    token = _upload(
        client, [("cover.png", _png()), ("back.png", _png())], game_id=game.game_id
    ).json()["upload_token"]
    services.ingestion.submit = lambda task_id: None
    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(settings=services.settings, services=services)
        )
    )

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: continue_upload(request, token), range(4)))

    assert len({result["task_id"] for result in results}) == 1
    with sqlite3.connect(services.settings.sqlite_path) as conn:
        total = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    assert total == 1


def test_cancel_pending_upload_removes_files(client, services) -> None:
    game = default_game(services)
    _attach(services, [[], []])
    token = _upload(
        client, [("cover.png", _png()), ("back.png", _png())], game_id=game.game_id
    ).json()["upload_token"]

    assert client.delete(f"/api/uploads/{token}").status_code == 204
    assert not (services.settings.data_dir / "uploads" / "pending" / token).exists()
    assert client.post(f"/api/uploads/{token}/continue").status_code == 404


def test_cancel_confirmed_token_rejected(client, services) -> None:
    game = default_game(services)
    _attach(services, [[], []])
    token = _upload(
        client, [("cover.png", _png()), ("back.png", _png())], game_id=game.game_id
    ).json()["upload_token"]
    client.post(f"/api/uploads/{token}/continue")

    response = client.delete(f"/api/uploads/{token}")

    assert response.status_code == 409
    assert response.json()["code"] == ErrorCode.INVALID_PARAMETER.value


def test_expired_token_rejected(client, services) -> None:
    game = default_game(services)
    _attach(services, [[], []])
    token = _upload(
        client, [("cover.png", _png()), ("back.png", _png())], game_id=game.game_id
    ).json()["upload_token"]
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    with sqlite3.connect(services.settings.sqlite_path) as conn:
        conn.execute("UPDATE pending_uploads SET expires_at = ? WHERE token = ?", (past, token))

    response = client.post(f"/api/uploads/{token}/continue")

    assert response.status_code == 404
    assert response.json()["code"] == ErrorCode.PENDING_UPLOAD_NOT_FOUND.value
    assert not (services.settings.pending_uploads_dir / token).exists()


def test_continue_missing_game_rejected(client, services, tmp_path) -> None:
    services.pending = PendingUploadRepository(services.settings.sqlite_path)
    staging = services.settings.data_dir / "uploads" / "pending" / "tok-missing-game"
    staging.mkdir(parents=True)
    (staging / "0001.png").write_bytes(_png())
    services.pending.create(
        token="tok-missing-game",
        game_id="not-exists",
        game_name=None,
        files=[{"index": 0, "name": "a.png", "stored": "0001.png"}],
        suggested_order=[0],
        anchors=[],
        checksum="a" * 64,
        expires_at=_future(),
    )

    response = client.post("/api/uploads/tok-missing-game/continue")

    assert response.status_code == 404
    assert response.json()["code"] == ErrorCode.GAME_NOT_FOUND.value
    assert services.pending.get("tok-missing-game") is not None


def test_continue_creates_game_by_name(client, services) -> None:
    _attach(services, [[], []])
    token = _upload(
        client, [("cover.png", _png()), ("back.png", _png())], game_name="新桌游"
    ).json()["upload_token"]
    assert services.games.find("新桌游") is None

    assert client.post(f"/api/uploads/{token}/continue").status_code == 202

    assert services.games.find("新桌游") is not None


def test_continue_reuses_alias(client, services) -> None:
    existing = services.games.create_game("卡坦岛", ["卡坦"]).game
    game_count = len(services.games.list_games())
    _attach(services, [[], []])
    token = _upload(
        client, [("cover.png", _png()), ("back.png", _png())], game_name="卡坦"
    ).json()["upload_token"]

    body = client.post(f"/api/uploads/{token}/continue").json()

    assert body["game_id"] == existing.game_id
    assert len(services.games.list_games()) == game_count


def test_continue_missing_staged_files_rejected(client, services) -> None:
    services.pending = PendingUploadRepository(services.settings.sqlite_path)
    services.pending.create(
        token="tok-no-files",
        game_id=None,
        game_name="临时游戏",
        files=[{"index": 0, "name": "a.png", "stored": "0001.png"}],
        suggested_order=[0],
        anchors=[],
        checksum="b" * 64,
        expires_at=_future(),
    )

    response = client.post("/api/uploads/tok-no-files/continue")

    assert response.status_code == 404
    assert response.json()["code"] == ErrorCode.PENDING_UPLOAD_NOT_FOUND.value
    assert services.pending.get("tok-no-files") is None


def test_continue_merge_failure_keeps_token(client, services, monkeypatch) -> None:
    game = default_game(services)
    _attach(services, [[], []])
    token = _upload(
        client, [("cover.png", _png()), ("back.png", _png())], game_id=game.game_id
    ).json()["upload_token"]

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("app.api.uploads.build_pdf", boom, raising=False)

    response = client.post(f"/api/uploads/{token}/continue")

    assert response.status_code == 500
    assert response.json()["code"] == ErrorCode.UPLOAD_FAILED.value
    record = services.pending.get(token)
    assert record is not None
    assert record.task_id is None


def test_duplicate_multi_upload_short_circuits(client, services) -> None:
    game = default_game(services)
    _attach(services, [[1], [2], [3]])
    items = [("page1.png", _png()), ("page2.png", _png()), ("page3.png", _png())]
    first = _upload(client, items, game_id=game.game_id).json()
    _wait_for_status(client, first["task_id"])
    count = services.store.count()

    _attach(services, [[1], [2], [3]])
    second = _upload(
        client,
        [("c.png", _png()), ("a.png", _png()), ("b.png", _png())],
        game_id=game.game_id,
    )

    assert second.status_code == 202
    body = second.json()
    assert body["duplicate"] is True
    assert body["document_id"] == first["document_id"]
    assert "task_id" not in body
    assert services.store.count() == count


def test_duplicate_does_not_overwrite_metadata(client, services) -> None:
    game = default_game(services)
    _attach(services, [[1], [2]])
    first = _upload(client, [("page1.png", _png()), ("page2.png", _png())], game_id=game.game_id).json()
    _wait_for_status(client, first["task_id"])
    original = services.games.get_document(first["document_id"])
    assert original is not None

    _attach(services, [[1], [2]])
    _upload(client, [("other.png", _png()), ("another.png", _png())], game_id=game.game_id)

    after = services.games.get_document(first["document_id"])
    assert after is not None
    assert after.original_name == original.original_name


def test_empty_upload_rejected(client, services) -> None:
    game = default_game(services)
    response = client.post("/api/uploads", data={"game_id": game.game_id})

    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.INVALID_PARAMETER.value


def test_too_many_images_rejected(client, services) -> None:
    game = default_game(services)
    _attach(services, [[] for _ in range(51)])
    items = [(f"page{index}.png", _png()) for index in range(51)]

    response = _upload(client, items, game_id=game.game_id)

    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.INVALID_PARAMETER.value


def test_multiple_pdfs_rejected(client, services) -> None:
    game = default_game(services)
    response = _upload(client, [("a.pdf", _pdf()), ("b.pdf", _pdf())], game_id=game.game_id)

    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.INVALID_FILE_TYPE.value


def test_mixed_file_types_rejected(client, services) -> None:
    game = default_game(services)
    response = _upload(client, [("a.pdf", _pdf()), ("b.png", _png())], game_id=game.game_id)

    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.INVALID_FILE_TYPE.value


def test_corrupt_image_rejects_whole_upload(client, services) -> None:
    game = default_game(services)
    _attach(services, [[1], [2]])
    response = _upload(
        client,
        [("a.png", _png()), ("b.png", b"\x89PNG\r\n\x1a\n" + b"broken")],
        game_id=game.game_id,
    )

    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.INVALID_FILE_TYPE.value
    assert services.store.count() == 0
    assert list((services.settings.data_dir / "uploads" / "pending").glob("*")) == []


def test_truncated_image_rejects_whole_upload(client, services) -> None:
    game = default_game(services)
    _attach(services, [[1], [2]])
    data = _png(size=(400, 400))
    response = _upload(client, [("a.png", _png()), ("b.png", data[: len(data) // 2])], game_id=game.game_id)

    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.INVALID_FILE_TYPE.value


def test_total_size_limit_returns_413(client, services) -> None:
    game = default_game(services)
    services.settings.max_upload_mb = 1
    _attach(services, [[1], [2]])
    noise = Image.frombytes("RGB", (700, 700), os.urandom(700 * 700 * 3))
    buffer = io.BytesIO()
    noise.save(buffer, format="PNG")
    data = buffer.getvalue()
    response = _upload(client, [("a.png", data), ("b.png", data)], game_id=game.game_id)

    assert response.status_code == 413
    assert response.json()["code"] == ErrorCode.FILE_TOO_LARGE.value


def test_single_upload_marks_single_source(client, services) -> None:
    game = default_game(services)
    response = _upload(client, [("page.png", _png())], game_id=game.game_id)

    assert response.status_code == 202
    body = response.json()
    assert body["order_source"] == "single"
    assert "order" not in body
    assert "page_numbers" not in body


def test_multi_image_archived_as_pdf(client, services) -> None:
    game = default_game(services)
    _attach(services, [[1], [2]])
    body = _upload(client, [("page1.png", _png()), ("page2.png", _png())], game_id=game.game_id).json()
    _wait_for_status(client, body["task_id"])

    archived = services.settings.origins_dir / game.game_id / f"{body['checksum']}.pdf"
    assert archived.exists()


def test_multi_image_originals_are_archived(client, services) -> None:
    game = default_game(services)
    _attach(services, [[1], [2]])
    body = _upload(client, [("page1.png", _png()), ("page2.png", _png())], game_id=game.game_id).json()
    _wait_for_status(client, body["task_id"])

    originals = services.settings.origins_dir / game.game_id / body["checksum"]
    assert (originals / "0001.png").exists()
    assert (originals / "0002.png").exists()
    assert (originals / "manifest.json").exists()


def test_same_checksum_in_two_games_has_separate_archives(client, services) -> None:
    first_game = default_game(services)
    second_game = services.games.create_game("第二款桌游").game
    items = [("page1.png", _png()), ("page2.png", _png())]
    _attach(services, [[1], [2]])
    first = _upload(client, items, game_id=first_game.game_id).json()
    _wait_for_status(client, first["task_id"])
    _attach(services, [[1], [2]])
    second = _upload(client, items, game_id=second_game.game_id).json()
    _wait_for_status(client, second["task_id"])

    assert first["checksum"] == second["checksum"]
    assert (services.settings.origins_dir / first_game.game_id / f"{first['checksum']}.pdf").exists()
    assert (services.settings.origins_dir / second_game.game_id / f"{second['checksum']}.pdf").exists()


def test_delete_document_removes_game_archives(client, services) -> None:
    game = default_game(services)
    _attach(services, [[1], [2]])
    body = _upload(client, [("page1.png", _png()), ("page2.png", _png())], game_id=game.game_id).json()
    _wait_for_status(client, body["task_id"])

    assert client.delete(f"/api/documents/{body['document_id']}").status_code == 204

    assert not (services.settings.origins_dir / game.game_id / f"{body['checksum']}.pdf").exists()
    assert not (services.settings.origins_dir / game.game_id / body["checksum"]).exists()


def test_delete_does_not_remove_other_game_archive(client, services) -> None:
    first_game = default_game(services)
    second_game = services.games.create_game("第二款桌游").game
    items = [("page1.png", _png()), ("page2.png", _png())]
    _attach(services, [[1], [2]])
    first = _upload(client, items, game_id=first_game.game_id).json()
    _wait_for_status(client, first["task_id"])
    _attach(services, [[1], [2]])
    second = _upload(client, items, game_id=second_game.game_id).json()
    _wait_for_status(client, second["task_id"])

    client.delete(f"/api/documents/{first['document_id']}")

    assert (services.settings.origins_dir / second_game.game_id / f"{second['checksum']}.pdf").exists()


def test_delete_legacy_archive_respects_reference(client, services) -> None:
    first_game = default_game(services)
    second_game = services.games.create_game("第二款桌游").game
    checksum = "c" * 64
    legacy = services.settings.origins_dir / f"{checksum}.pdf"
    legacy.write_bytes(_pdf("旧归档"))
    for game in (first_game, second_game):
        services.games.upsert_document(
            document_id=document_id_for(game.game_id, checksum),
            game_id=game.game_id,
            checksum=checksum,
            original_name="rules.pdf",
            source_file=f"origins/{checksum}.pdf",
            chunk_count=1,
        )

    client.delete(f"/api/documents/{document_id_for(first_game.game_id, checksum)}")
    assert legacy.exists()

    client.delete(f"/api/documents/{document_id_for(second_game.game_id, checksum)}")
    assert not legacy.exists()


def test_failed_task_cleans_archives(client, services) -> None:
    game = default_game(services)
    _attach(services, [[1], [2]])
    services.ingestion._indexer = FakeIndexer(
        services.store, fail=IngestionError(ErrorCode.OCR_FAILED, "样本过于模糊")
    )
    body = _upload(client, [("page1.png", _png()), ("page2.png", _png())], game_id=game.game_id).json()
    task = _wait_for_status(client, body["task_id"])

    assert task["status"] == "failed"
    assert not (services.settings.origins_dir / game.game_id / f"{body['checksum']}.pdf").exists()
    assert not (services.settings.origins_dir / game.game_id / body["checksum"]).exists()


def test_archive_overwrites_stale_file(client, services) -> None:
    game = default_game(services)
    data = _pdf("覆盖旧归档")
    checksum = hashlib.sha256(data).hexdigest()
    target = services.settings.origins_dir / game.game_id / f"{checksum}.pdf"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"stale")

    body = _upload(client, [("rules.pdf", data)], game_id=game.game_id).json()
    _wait_for_status(client, body["task_id"])

    assert target.read_bytes() == data


def test_existing_tasks_table_gains_new_columns(tmp_path: Path) -> None:
    db_path = tmp_path / "old.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE tasks (task_id TEXT PRIMARY KEY, game_id TEXT NOT NULL,"
            " checksum TEXT NOT NULL, original_name TEXT NOT NULL, temp_path TEXT,"
            " status TEXT NOT NULL, progress INTEGER NOT NULL DEFAULT 0,"
            " error_code TEXT, error_message TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
        )

    TaskRepository(db_path)

    with sqlite3.connect(db_path) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(tasks)").fetchall()}
    assert {"duplicate", "originals_dir"} <= columns


def test_task_payload_includes_duplicate(client, services) -> None:
    game = default_game(services)
    body = _upload(client, [("rules.pdf", _pdf())], game_id=game.game_id).json()
    task = _wait_for_status(client, body["task_id"])

    assert task["duplicate"] is False


def test_pdf_builder_streams_images(tmp_path: Path, monkeypatch) -> None:
    from app.ingestion import pdf_builder

    paths = []
    for index in range(3):
        path = tmp_path / f"{index}.png"
        Image.new("RGB", (100, 140), (index * 60, 0, 0)).save(path)
        paths.append(path)

    real_open = Image.open
    state = {"active": 0, "max": 0}

    class Tracked:
        def __init__(self, image):
            self._image = image

        def __enter__(self):
            self._image.__enter__()
            state["active"] += 1
            state["max"] = max(state["max"], state["active"])
            return self._image

        def __exit__(self, *args):
            state["active"] -= 1
            return self._image.__exit__(*args)

    monkeypatch.setattr("PIL.Image.open", lambda path: Tracked(real_open(path)))

    output = tmp_path / "merged.pdf"
    pdf_builder.build_pdf(paths, output)

    assert output.exists()
    assert state["max"] <= 1


def test_merged_pdf_preserves_scan_resolution(tmp_path: Path) -> None:
    from app.ingestion.pdf_builder import build_pdf

    image_path = tmp_path / "scan.png"
    Image.new("RGB", (300, 400), (255, 255, 255)).save(image_path)
    output = tmp_path / "merged.pdf"

    build_pdf([image_path], output)

    with pymupdf.open(str(output)) as document:
        page = document[0]
        assert abs(page.rect.width - 300 * 72 / 150) < 1
        assert abs(page.rect.height - 400 * 72 / 150) < 1


def test_expired_pending_uploads_are_cleaned(services) -> None:
    from app.api.uploads import _cleanup_pending

    services.pending = PendingUploadRepository(services.settings.sqlite_path)
    staging = services.settings.pending_uploads_dir / "expired-token"
    staging.mkdir(parents=True)
    past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    services.pending.create(
        token="expired-token",
        game_id=None,
        game_name="临时",
        files=[{"index": 0, "name": "a.png", "stored": "0001.png"}],
        suggested_order=[0],
        anchors=[],
        checksum="d" * 64,
        expires_at=past,
    )

    _cleanup_pending(services.settings, services)

    assert services.pending.get("expired-token") is None
    assert not staging.exists()


def test_orphan_pending_directories_are_cleaned(services) -> None:
    from app.api.uploads import _cleanup_pending

    services.pending = PendingUploadRepository(services.settings.sqlite_path)
    orphan = services.settings.pending_uploads_dir / "orphan-dir"
    orphan.mkdir(parents=True)
    old = time.time() - 3600
    os.utime(orphan, (old, old))

    _cleanup_pending(services.settings, services)

    assert not orphan.exists()


def test_cleanup_skips_active_confirmed_uploads(services) -> None:
    from app.api.uploads import _cleanup_pending

    services.pending = PendingUploadRepository(services.settings.sqlite_path)
    staging = services.settings.pending_uploads_dir / "active-token"
    staging.mkdir(parents=True)
    (staging / "0001.png").write_bytes(_png())
    past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    services.pending.create(
        token="active-token",
        game_id=None,
        game_name="临时",
        files=[{"index": 0, "name": "a.png", "stored": "0001.png"}],
        suggested_order=[0],
        anchors=[],
        checksum="e" * 64,
        expires_at=past,
    )
    services.tasks.create(
        task_id="active-task",
        game_id="game",
        checksum="e" * 64,
        original_name="a.png",
        temp_path=None,
    )
    assert services.pending.claim("active-token", task_id="active-task", document_id=None)

    _cleanup_pending(services.settings, services)

    assert staging.exists()


def test_delete_tolerates_archive_removal_failure(client, services) -> None:
    game = default_game(services)
    _attach(services, [[1], [2]])
    body = _upload(client, [("page1.png", _png()), ("page2.png", _png())], game_id=game.game_id).json()
    _wait_for_status(client, body["task_id"])
    archive = services.settings.origins_dir / game.game_id / f"{body['checksum']}.pdf"
    archive.unlink()
    archive.mkdir()

    response = client.delete(f"/api/documents/{body['document_id']}")

    assert response.status_code == 204
    assert services.games.get_document(body["document_id"]) is None


def test_upload_response_includes_order_metadata(client, services) -> None:
    game = default_game(services)
    _attach(services, [[2], [1]])
    body = _upload(
        client, [("page2.png", _png()), ("page1.png", _png())], game_id=game.game_id
    ).json()

    assert {
        "order",
        "page_numbers",
        "order_source",
        "filename_conflict",
        "content_conflict",
        "precheck_status",
        "precheck_incomplete",
        "image_count",
        "duplicate",
    } <= set(body)


def test_error_status_codes(client, services) -> None:
    game = default_game(services)

    assert client.post("/api/uploads", data={"game_id": game.game_id}).status_code == 400
    assert client.post("/api/uploads/not-exists/continue").status_code == 404


def test_pending_upload_round_trip(services) -> None:
    services.pending = PendingUploadRepository(services.settings.sqlite_path)
    record = services.pending.create(
        token="round-trip",
        game_id="game-1",
        game_name=None,
        files=[{"index": 0, "name": "a.png", "stored": "0001.png"}],
        suggested_order=[0],
        anchors=[{"index": 0, "name": "a.png", "page": 1}],
        checksum="f" * 64,
        expires_at=_future(),
    )

    loaded = services.pending.get("round-trip")
    assert loaded == record
    assert loaded.suggested_order == [0]
    assert services.pending.claim("round-trip", task_id="task-1", document_id="doc-1") is True
    assert services.pending.claim("round-trip", task_id="task-2", document_id="doc-2") is False
    services.pending.release("round-trip")
    assert services.pending.get("round-trip").task_id is None


def test_staged_files_use_generated_names(client, services) -> None:
    game = default_game(services)
    _attach(services, [[], []])
    token = _upload(
        client, [("封面.png", _png()), ("封底.png", _png())], game_id=game.game_id
    ).json()["upload_token"]

    staging = services.settings.pending_uploads_dir / token
    assert (staging / "0001.png").exists()
    assert (staging / "0002.png").exists()
    assert not (staging / "封面.png").exists()


def test_delete_then_reupload_uses_new_order(client, services) -> None:
    game = default_game(services)
    items = [("page1.png", _png()), ("page2.png", _png())]
    _attach(services, [[1], [2]])
    first = _upload(client, items, game_id=game.game_id).json()
    _wait_for_status(client, first["task_id"])
    assert client.delete(f"/api/documents/{first['document_id']}").status_code == 204

    _attach(services, [[2], [1]])
    second = _upload(
        client, [("page2.png", items[1][1]), ("page1.png", items[0][1])], game_id=game.game_id
    )
    assert second.status_code == 202
    task = _wait_for_status(client, second.json()["task_id"])
    assert task["status"] == "success"
    assert services.store.count() == 1


def test_app_error_details_are_returned(client, services) -> None:
    game = default_game(services)
    _attach(services, [[], []])
    response = _upload(
        client, [("cover.png", _png()), ("back.png", _png())], game_id=game.game_id
    )

    assert response.status_code == 409
    body = response.json()
    assert {"upload_token", "suggested_order", "anchors", "expires_at"} <= set(body)


def test_precheck_and_request_logs_are_safe(client, services) -> None:
    game = default_game(services)
    _attach(services, [[], []])
    token = _upload(
        client, [("cover.png", _png()), ("back.png", _png())], game_id=game.game_id
    ).json()["upload_token"]
    client.post(f"/api/uploads/{token}/continue")

    log_path = services.settings.logs_dir / "app.jsonl"
    records = [
        json.loads(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    precheck = [record for record in records if record.get("event") == "page_precheck_done"]
    assert precheck
    assert {
        "image_count",
        "anchor_count",
        "precheck_status",
        "precheck_duration_ms",
        "order_source",
    } <= set(precheck[0])
    http_records = [
        record
        for record in records
        if record.get("event") in {"http_request", "http_request_failed"}
    ]
    assert all(token not in str(record.get("path", "")) for record in http_records)
    assert any(record.get("path") == "/api/uploads/{token}/continue" for record in http_records)


@pytest.mark.parametrize("status", ["not_ready", "busy", "timeout", "error"])
def test_precheck_status_falls_back_to_filename(client, services, status: str) -> None:
    game = default_game(services)
    _attach(services, [[], [], []], status=status)

    response = _upload(
        client,
        [("page1.png", _png()), ("page2.png", _png()), ("page3.png", _png())],
        game_id=game.game_id,
    )

    assert response.status_code == 202
    body = response.json()
    assert body["order_source"] == "filename"
    assert body["precheck_status"] == status


def test_precheck_error_without_filename_goes_to_confirmation(client, services) -> None:
    game = default_game(services)
    _attach(services, [[], []], status="error")

    response = _upload(
        client, [("cover.png", _png()), ("back.png", _png())], game_id=game.game_id
    )

    assert response.status_code == 409
    assert response.json()["code"] == ErrorCode.ORDER_AMBIGUOUS.value


def test_partial_precheck_marks_incomplete_in_response(client, services) -> None:
    game = default_game(services)
    _attach(services, [[1], [2], []], status="timeout", incomplete=True)

    response = _upload(
        client,
        [("page1.png", _png()), ("page2.png", _png()), ("page3.png", _png())],
        game_id=game.game_id,
    )

    assert response.status_code == 202
    body = response.json()
    assert body["precheck_status"] == "timeout"
    assert body["precheck_incomplete"] is True
    assert body["order_source"] == "content"


def test_multi_upload_with_game_name_creates_game(client, services) -> None:
    _attach(services, [[1], [2]])

    response = _upload(
        client, [("page1.png", _png()), ("page2.png", _png())], game_name="多图新游戏"
    )

    assert response.status_code == 202
    game = services.games.find("多图新游戏")
    assert game is not None
    assert response.json()["game_id"] == game.game_id


def test_same_name_files_return_index_and_name(client, services) -> None:
    game = default_game(services)
    _attach(services, [[], []])

    response = _upload(
        client,
        [("page.png", _png(color=(255, 0, 0))), ("page.png", _png(color=(0, 0, 255)))],
        game_id=game.game_id,
    )

    assert response.status_code == 409
    assert response.json()["suggested_order"] == [
        {"index": 0, "name": "page.png"},
        {"index": 1, "name": "page.png"},
    ]


def test_continue_uses_suggested_order(client, services) -> None:
    game = default_game(services)
    _attach(services, [[], []])
    body = _upload(
        client, [("cover.png", _png()), ("back.png", _png())], game_id=game.game_id
    ).json()

    continued = client.post(f"/api/uploads/{body['upload_token']}/continue").json()

    assert continued["order"] == body["suggested_order"]
    assert continued["order_source"] == "forced"


def test_delete_unknown_document_returns_404(client, services) -> None:
    response = client.delete("/api/documents/not-exists")

    assert response.status_code == 404
    assert response.json()["code"] == ErrorCode.DOCUMENT_NOT_FOUND.value


def test_make_services_defaults_page_reader(tmp_path: Path) -> None:
    services = make_services(tmp_path)
    try:
        assert hasattr(services, "page_number_reader")
        assert hasattr(services, "pending")
    finally:
        services.shutdown()

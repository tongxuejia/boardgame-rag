"""游戏目录、别名解析与资料管理测试。"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.errors import AppError, ErrorCode
from app.games import GameRepository
from app.main import create_app
from app.storage.qdrant_store import ChunkPoint
from tests.conftest import default_game, make_services


@pytest.fixture
def repo(tmp_path: Path) -> GameRepository:
    return GameRepository(tmp_path / "games.db")


def test_create_game_and_reuse_by_name_or_alias(repo: GameRepository) -> None:
    created = repo.create_game("卡坦岛", ["Catan"])
    assert created.created is True
    assert created.game.aliases == ("Catan",)

    by_name = repo.create_game("卡坦岛")
    assert by_name.created is False
    assert by_name.game.game_id == created.game.game_id

    by_alias = repo.create_game("catan")
    assert by_alias.created is False
    assert by_alias.game.game_id == created.game.game_id


def test_alias_conflicting_with_other_game_name_is_rejected(repo: GameRepository) -> None:
    repo.create_game("卡坦岛")
    with pytest.raises(AppError) as excinfo:
        repo.create_game("新游戏", ["卡坦岛"])
    assert excinfo.value.code == ErrorCode.ALIAS_CONFLICT
    assert repo.find("新游戏") is None


def test_alias_conflicting_with_other_alias_is_rejected(repo: GameRepository) -> None:
    repo.create_game("卡坦岛", ["Catan"])
    repo.create_game("富饶之城")
    with pytest.raises(AppError) as excinfo:
        repo.add_alias(repo.find("富饶之城").game_id, "Catan")
    assert excinfo.value.code == ErrorCode.ALIAS_CONFLICT


def test_add_and_delete_alias(repo: GameRepository) -> None:
    game = repo.create_game("卡坦岛").game
    updated = repo.add_alias(game.game_id, "Catan")
    assert updated.aliases == ("Catan",)
    assert repo.resolve("Catan 怎么玩").game.game_id == game.game_id

    repo.delete_alias(game.game_id, "Catan")
    assert repo.get(game.game_id).aliases == ()

    with pytest.raises(AppError) as excinfo:
        repo.delete_alias(game.game_id, "Catan")
    assert excinfo.value.code == ErrorCode.ALIAS_NOT_FOUND


def test_deleted_alias_no_longer_identifies_game(repo: GameRepository) -> None:
    catan = repo.create_game("卡坦岛", ["Catan"]).game
    repo.create_game("富饶之城")
    assert repo.resolve("Catan 怎么玩").game.game_id == catan.game_id

    repo.delete_alias(catan.game_id, "Catan")
    resolution = repo.resolve("Catan 怎么玩")
    assert resolution.status == "ambiguous"
    assert {game.game_id for game in resolution.candidates} == {
        game.game_id for game in repo.list_games()
    }


def test_resolve_same_game_multiple_aliases(repo: GameRepository) -> None:
    catan = repo.create_game("卡坦岛", ["Catan", "卡坦"]).game
    repo.create_game("富饶之城")
    resolution = repo.resolve("Catan 和卡坦是同一款吗？")
    assert resolution.status == "resolved"
    assert resolution.game.game_id == catan.game_id


def test_resolve_nested_names_prefers_longer(repo: GameRepository) -> None:
    repo.create_game("花砖物语")
    longer = repo.create_game("花砖物语：夏日行").game
    resolution = repo.resolve("花砖物语：夏日行怎么玩？")
    assert resolution.status == "resolved"
    assert resolution.game.game_id == longer.game_id


def test_resolve_independent_matches_returns_candidates(repo: GameRepository) -> None:
    repo.create_game("卡坦岛")
    repo.create_game("富饶之城")
    resolution = repo.resolve("卡坦岛和富饶之城哪个好玩？")
    assert resolution.status == "ambiguous"
    assert {game.name for game in resolution.candidates} == {"卡坦岛", "富饶之城"}


def test_resolve_without_match_in_multi_game_catalog(repo: GameRepository) -> None:
    repo.create_game("卡坦岛")
    repo.create_game("富饶之城")
    resolution = repo.resolve("起始玩家怎么确定？")
    assert resolution.status == "ambiguous"
    assert len(resolution.candidates) == 2


def test_resolve_single_game_fallback(repo: GameRepository) -> None:
    game = repo.create_game("卡坦岛").game
    resolution = repo.resolve("起始玩家怎么确定？")
    assert resolution.status == "resolved"
    assert resolution.game.game_id == game.game_id


def test_resolve_empty_catalog(repo: GameRepository) -> None:
    resolution = repo.resolve("起始玩家怎么确定？")
    assert resolution.status == "empty"
    assert resolution.candidates == ()


def test_resolve_explicit_game(repo: GameRepository) -> None:
    game = repo.create_game("卡坦岛").game
    repo.create_game("富饶之城")
    resolution = repo.resolve("无关问题", explicit_game_id=game.game_id)
    assert resolution.status == "resolved"
    assert resolution.game.game_id == game.game_id

    with pytest.raises(AppError) as excinfo:
        repo.resolve("无关问题", explicit_game_id="not-exists")
    assert excinfo.value.code == ErrorCode.GAME_NOT_FOUND


def test_document_upsert_is_unique_per_game_checksum(repo: GameRepository) -> None:
    repo.create_game("卡坦岛")
    first = repo.upsert_document(
        document_id="d1",
        game_id="g1",
        checksum="c1",
        original_name="rules.pdf",
        source_file="origins/c1.pdf",
        chunk_count=3,
    )
    second = repo.upsert_document(
        document_id="d1",
        game_id="g1",
        checksum="c1",
        original_name="rules-v2.pdf",
        source_file="origins/c1.pdf",
        chunk_count=5,
    )
    assert first.document_id == second.document_id
    assert second.original_name == "rules-v2.pdf"
    assert second.chunk_count == 5
    assert len(repo.list_documents("g1")) == 1


def test_list_games_reports_document_count(repo: GameRepository) -> None:
    game = repo.create_game("卡坦岛").game
    repo.upsert_document(
        document_id="d1",
        game_id=game.game_id,
        checksum="c1",
        original_name="rules.pdf",
        source_file="origins/c1.pdf",
        chunk_count=1,
    )
    listed = repo.list_games()
    assert len(listed) == 1
    assert listed[0].document_count == 1


def test_games_api_creates_lists_and_manages_aliases(client, services) -> None:
    default = default_game(services)
    listed = client.get("/api/games").json()["games"]
    assert [game["game_id"] for game in listed] == [default.game_id]

    created = client.post("/api/games", json={"name": "卡坦岛", "aliases": ["Catan"]})
    assert created.status_code == 201
    body = created.json()
    assert body["created"] is True
    assert body["aliases"] == ["Catan"]

    reused = client.post("/api/games", json={"name": "catan"})
    assert reused.json()["created"] is False
    assert reused.json()["game_id"] == body["game_id"]

    conflict = client.post("/api/games", json={"name": "富饶之城", "aliases": ["Catan"]})
    assert conflict.status_code == 400
    assert conflict.json()["code"] == ErrorCode.ALIAS_CONFLICT.value

    alias = client.post(f"/api/games/{body['game_id']}/aliases", json={"alias": "卡坦"})
    assert alias.status_code == 200
    assert set(alias.json()["aliases"]) == {"Catan", "卡坦"}

    removed = client.delete(f"/api/games/{body['game_id']}/aliases/Catan")
    assert removed.status_code == 204
    assert "Catan" not in client.get("/api/games").json()["games"][1]["aliases"]

    missing = client.delete(f"/api/games/{body['game_id']}/aliases/Catan")
    assert missing.status_code == 404
    assert missing.json()["code"] == ErrorCode.ALIAS_NOT_FOUND.value


def test_delete_document_removes_only_its_chunks(client, services) -> None:
    game = default_game(services)
    services.store.upsert(
        [
            ChunkPoint(
                id=str(uuid.uuid4()),
                vector=[1.0, 0.0, 0.0],
                payload=_payload(game.game_id, "c1"),
            ),
            ChunkPoint(
                id=str(uuid.uuid4()),
                vector=[1.0, 0.0, 0.0],
                payload=_payload(game.game_id, "c2"),
            ),
        ]
    )
    kept = services.games.upsert_document(
        document_id="d1",
        game_id=game.game_id,
        checksum="c1",
        original_name="base.pdf",
        source_file="origins/c1.pdf",
        chunk_count=1,
    )
    removed = services.games.upsert_document(
        document_id="d2",
        game_id=game.game_id,
        checksum="c2",
        original_name="expansion.pdf",
        source_file="origins/c2.pdf",
        chunk_count=1,
    )

    listed = client.get(f"/api/games/{game.game_id}/documents").json()["documents"]
    assert {document["document_id"] for document in listed} == {kept.document_id, removed.document_id}

    response = client.delete(f"/api/documents/{removed.document_id}")
    assert response.status_code == 204
    assert services.store.count_matching(game_id=game.game_id) == 1
    assert [document.document_id for document in services.games.list_documents(game.game_id)] == [
        kept.document_id
    ]

    missing = client.delete(f"/api/documents/{removed.document_id}")
    assert missing.status_code == 404
    assert missing.json()["code"] == ErrorCode.DOCUMENT_NOT_FOUND.value


def test_document_list_exposes_metadata_and_excludes_other_games(client, services) -> None:
    game = default_game(services)
    other = services.games.create_game("另一款桌游").game
    services.games.upsert_document(
        document_id="d1",
        game_id=game.game_id,
        checksum="c1",
        original_name="base.pdf",
        source_file="origins/c1.pdf",
        chunk_count=3,
    )
    services.games.upsert_document(
        document_id="d2",
        game_id=other.game_id,
        checksum="c2",
        original_name="other.pdf",
        source_file="origins/c2.pdf",
        chunk_count=1,
    )

    listed = client.get(f"/api/games/{game.game_id}/documents").json()["documents"]
    assert [document["document_id"] for document in listed] == ["d1"]
    document = listed[0]
    assert document["original_name"] == "base.pdf"
    assert document["checksum"] == "c1"
    assert document["created_at"]


def test_documents_of_unknown_game_returns_404(client) -> None:
    response = client.get("/api/games/not-exists/documents")
    assert response.status_code == 404
    assert response.json()["code"] == ErrorCode.GAME_NOT_FOUND.value


def test_games_api_is_empty_when_catalog_empty(tmp_path: Path) -> None:
    services = make_services(tmp_path, with_game=False)
    with TestClient(create_app(services.settings, services)) as client:
        assert client.get("/api/games").json() == {"games": []}


def _payload(game_id: str, checksum: str) -> dict:
    return {
        "text": "规则正文",
        "game_id": game_id,
        "section_path": "第一章",
        "page_start": 1,
        "page_end": 1,
        "source_file": f"origins/{checksum}.pdf",
        "checksum": checksum,
        "image_refs": [],
    }

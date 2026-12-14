"""测试公共配置与测试替身。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app.config import Settings, get_settings
from app.games import Game, GameRepository
from app.ingestion.chunker import Chunk, make_chunk_id
from app.ingestion.precheck import PrecheckResult
from app.ingestion.service import IngestionService
from app.pending_repo import PendingUploadRepository
from app.retrieval.base import RouteResults, ScoredChunk
from app.retrieval.qdrant_retriever import QdrantRetriever
from app.services import Services
from app.storage.qdrant_store import ChunkPoint, QdrantStore
from app.tasks_repo import TaskRepository

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEST_GAME_NAME = "测试游戏"


def make_settings(**overrides) -> Settings:
    """构造测试配置，不读取 .env。"""
    values = {
        "model_root": Path("E:/AI/shared-models"),
        "embedding_model_path": Path("E:/AI/shared-models/bge-small-zh-v1.5"),
        "similarity_threshold": 0.45,
        "llm_base_url": "http://localhost:9999/v1",
        "llm_api_key": "test-key",
        "llm_model": "test-model",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


class FakeEmbedder:
    dimension = 3

    def encode_documents(self, texts):
        return [[1.0, 0.0, 0.0] for _ in texts]

    def encode_query(self, text):
        return [1.0, 0.0, 0.0]


class FakeIndexer:
    """不解析真实文件，直接产出/写入固定切块。"""

    def __init__(self, store: QdrantStore, fail: Exception | None = None) -> None:
        self._store = store
        self.fail = fail
        self.build_calls = 0

    def build(self, path, checksum: str, game_id: str) -> list[Chunk]:
        self.build_calls += 1
        if self.fail is not None:
            raise self.fail
        return [
            Chunk(
                chunk_id=make_chunk_id(game_id, checksum, "第一章", 0),
                index=0,
                text="测试规则正文",
                section_path="第一章",
                page_start=1,
                page_end=1,
                image_refs=({"page": 1, "bbox": [0.0, 0.0, 1.0, 1.0], "region_type": "text"},),
            )
        ]

    def write(
        self,
        chunks: list[Chunk],
        checksum: str,
        source_file: str,
        game_id: str,
        document_id: str,
    ) -> int:
        self._store.upsert(
            [
                ChunkPoint(
                    id=chunk.chunk_id,
                    vector=[1.0, 0.0, 0.0],
                    payload={
                        "text": chunk.text,
                        "game_id": game_id,
                        "document_id": document_id,
                        "section_path": chunk.section_path,
                        "page_start": chunk.page_start,
                        "page_end": chunk.page_end,
                        "source_file": source_file,
                        "checksum": checksum,
                        "image_refs": list(chunk.image_refs),
                    },
                )
                for chunk in chunks
            ]
        )
        return len(chunks)


class FakePageNumberReader:
    """默认预检替身：不读页码，直接走文件名兜底。"""

    def __init__(self) -> None:
        self.calls = 0

    def read(self, paths, *, deadline_seconds: float) -> PrecheckResult:
        self.calls += 1
        return PrecheckResult(candidates=[[] for _ in paths], status="ok")


class FakeRetriever:
    def __init__(self, hits: list[ScoredChunk]) -> None:
        self._hits = hits

    def retrieve(self, query: str, limit: int, *, game_id: str) -> RouteResults:
        return RouteResults(routes={"dense": self._hits[:limit]})


class FakeLLM:
    def __init__(self, deltas: list[str] | None = None, error: Exception | None = None) -> None:
        self.deltas = deltas if deltas is not None else ["测试回答"]
        self.error = error
        self.calls: list[list[dict[str, str]]] = []

    async def stream(self, messages):
        self.calls.append(list(messages))
        if self.error is not None:
            raise self.error
        for delta in self.deltas:
            yield delta


def make_services(
    tmp_path: Path,
    indexer: FakeIndexer | None = None,
    llm: FakeLLM | None = None,
    retriever=None,
    with_game: bool = True,
) -> Services:
    settings = make_settings(data_dir=tmp_path / "data")
    for directory in (
        settings.data_dir,
        settings.origins_dir,
        settings.data_dir / "uploads",
        settings.logs_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)
    tasks = TaskRepository(settings.sqlite_path)
    games = GameRepository(settings.sqlite_path)
    if with_game:
        games.create_game(TEST_GAME_NAME)
    store = QdrantStore(settings.qdrant_path)
    store.ensure_collection(3)
    executor = ThreadPoolExecutor(max_workers=1)
    indexer = indexer or FakeIndexer(store)
    ingestion = IngestionService(settings, tasks, store, indexer, executor, games)
    retriever = retriever or QdrantRetriever(store, FakeEmbedder())
    pending = PendingUploadRepository(settings.sqlite_path)
    return Services(
        settings=settings,
        tasks=tasks,
        games=games,
        store=store,
        embedder=FakeEmbedder(),
        retriever=retriever,
        llm=llm or FakeLLM(),
        ingestion=ingestion,
        executor=executor,
        page_number_reader=FakePageNumberReader(),
        pending=pending,
    )


def default_game(services: Services) -> Game:
    games = services.games.list_games()
    assert games, "测试服务应至少包含一款游戏"
    return games[0]


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
def services(tmp_path: Path):
    built = make_services(tmp_path)
    yield built
    built.shutdown()


@pytest.fixture
def client(settings: Settings, services: Services):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app(services.settings, services)) as test_client:
        yield test_client

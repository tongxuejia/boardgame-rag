"""应用级依赖装配。"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable

from app.config import Settings
from app.embedding import LocalEmbedder
from app.games import GameRepository
from app.ingestion.indexer import DocumentIndexer
from app.ingestion.precheck import (
    PageNumberReader,
    PaddleOcrEngine,
    PaddlePageNumberReader,
)
from app.ingestion.service import IngestionService
from app.llm import LLM, OpenAICompatibleLLM
from app.pending_repo import PendingUploadRepository
from app.retrieval.base import Embedder, Retriever
from app.retrieval.qdrant_retriever import QdrantRetriever
from app.storage.qdrant_store import QdrantStore
from app.tasks_repo import TaskRepository


@dataclass
class Services:
    settings: Settings
    tasks: TaskRepository
    games: GameRepository
    store: QdrantStore
    embedder: Embedder
    retriever: Retriever
    llm: LLM
    ingestion: IngestionService
    executor: ThreadPoolExecutor
    page_number_reader: PageNumberReader
    pending: PendingUploadRepository

    def shutdown(self) -> None:
        self.executor.shutdown(wait=False)
        self.store.close()


def build_services(settings: Settings, *, embedder_factory: Callable[[Settings], Embedder] = None) -> Services:
    """按配置装配真实依赖；测试可注入 embedder 工厂或直接传 Services。"""
    for directory in (
        settings.data_dir,
        settings.origins_dir,
        settings.origins_dir.parent / "uploads",
        settings.logs_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)

    tasks = TaskRepository(settings.sqlite_path)
    tasks.mark_interrupted_failed()
    games = GameRepository(settings.sqlite_path)

    store = QdrantStore(settings.qdrant_path)
    embedder = (
        embedder_factory(settings)
        if embedder_factory is not None
        else LocalEmbedder(settings.embedding_model_path)
    )
    store.ensure_collection(embedder.dimension)
    retriever = QdrantRetriever(store, embedder)
    llm = OpenAICompatibleLLM(settings)
    executor = ThreadPoolExecutor(
        max_workers=settings.ingest_workers, thread_name_prefix="ingest"
    )
    indexer = DocumentIndexer(settings, store, embedder)
    ingestion = IngestionService(settings, tasks, store, indexer, executor, games)
    pending = PendingUploadRepository(settings.sqlite_path)
    page_number_reader = PaddlePageNumberReader(
        lambda: PaddleOcrEngine(settings.pdx_cache_home)
    )
    threading.Thread(
        target=page_number_reader.warmup, name="precheck-warmup", daemon=True
    ).start()
    return Services(
        settings=settings,
        tasks=tasks,
        games=games,
        store=store,
        embedder=embedder,
        retriever=retriever,
        llm=llm,
        ingestion=ingestion,
        executor=executor,
        page_number_reader=page_number_reader,
        pending=pending,
    )

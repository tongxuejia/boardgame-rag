"""文档索引：解析 → 章节树 → 切块 → 向量化写入。"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from app.config import Settings
from app.ingestion.chunker import Chunk, split_sections
from app.ingestion.parser import parse_document
from app.ingestion.sections import build_section_tree
from app.retrieval.base import Embedder
from app.storage.qdrant_store import ChunkPoint, QdrantStore


class Indexer(Protocol):
    def build(self, path: str | Path, checksum: str, game_id: str) -> list[Chunk]: ...

    def write(
        self,
        chunks: list[Chunk],
        checksum: str,
        source_file: str,
        game_id: str,
        document_id: str,
    ) -> int: ...


class DocumentIndexer:
    def __init__(self, settings: Settings, store: QdrantStore, embedder: Embedder) -> None:
        self._settings = settings
        self._store = store
        self._embedder = embedder

    def build(self, path: str | Path, checksum: str, game_id: str) -> list[Chunk]:
        document = parse_document(path, cache_home=self._settings.pdx_cache_home)
        tree = build_section_tree(document)
        return split_sections(
            tree,
            game_id=game_id,
            checksum=checksum,
            max_tokens=self._settings.chunk_max_tokens,
            min_tokens=self._settings.chunk_min_tokens,
            target_tokens=self._settings.chunk_target_tokens,
            overlap_ratio=self._settings.chunk_overlap_ratio,
            low_quality_max_han=self._settings.low_quality_max_han,
        )

    def write(
        self,
        chunks: list[Chunk],
        checksum: str,
        source_file: str,
        game_id: str,
        document_id: str,
    ) -> int:
        if not chunks:
            return 0
        embedding_inputs = [f"{chunk.section_path}\n{chunk.text}" for chunk in chunks]
        vectors = self._embedder.encode_documents(embedding_inputs)
        points = [
            ChunkPoint(
                id=chunk.chunk_id,
                vector=vector,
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
                    "low_quality": chunk.low_quality,
                },
            )
            for chunk, vector in zip(chunks, vectors)
        ]
        self._store.upsert(points)
        return len(points)

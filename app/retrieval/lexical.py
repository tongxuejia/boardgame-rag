"""字面关键词路：NFKC 中文 bigram 切词与按游戏隔离的 BM25 索引。

索引为不可变快照：``Bm25Index.rebuild`` 构建完整新实例后由调用方整体替换引用，
读取方要么看到完整旧版本，要么看到完整新版本。
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from typing import Any, Mapping, Sequence

from app.retrieval.base import ScoredChunk

# 基本汉字区（含繁体常用字）；扩展区暂不纳入。
_CJK_RANGE = "一-鿿"
_TOKEN_RE = re.compile(f"[{_CJK_RANGE}]+|[A-Za-z0-9]+")
_ALNUM_RE = re.compile(r"[A-Za-z0-9]+")

BM25_K1 = 1.2
BM25_B = 0.75


def tokenize(text: str) -> list[str]:
    """NFKC 归一化后切词。

    - 字母数字连续串折叠为小写整串；
    - 连续汉字按相邻二字组切分，长度为 1 的片段取单字；
    - 标点、空白与其他符号一律丢弃。
    """
    if not text:
        return []
    normalized = unicodedata.normalize("NFKC", text).lower()
    tokens: list[str] = []
    for match in _TOKEN_RE.finditer(normalized):
        segment = match.group(0)
        if _ALNUM_RE.fullmatch(segment):
            tokens.append(segment)
            continue
        if len(segment) == 1:
            tokens.append(segment)
        else:
            tokens.extend(segment[index : index + 2] for index in range(len(segment) - 1))
    return tokens


class _GameBucket:
    """单个游戏内的 BM25 统计与文档表。"""

    def __init__(self, documents: Sequence[tuple[str, Mapping[str, Any], list[str]]]) -> None:
        self.doc_ids: list[str] = []
        self.rows: dict[str, Mapping[str, Any]] = {}
        self.term_freq: dict[str, Counter[str]] = {}
        self.doc_length: dict[str, int] = {}
        document_frequency: Counter[str] = Counter()
        total_length = 0

        for chunk_id, row, tokens in documents:
            counts = Counter(tokens)
            self.doc_ids.append(chunk_id)
            self.rows[chunk_id] = row
            self.term_freq[chunk_id] = counts
            self.doc_length[chunk_id] = len(tokens)
            total_length += len(tokens)
            document_frequency.update(counts.keys())

        self.document_frequency = document_frequency
        self.doc_count = len(documents)
        self.avgdl = total_length / self.doc_count if self.doc_count else 0.0

    def search(self, query_tokens: Sequence[str], limit: int) -> list[ScoredChunk]:
        if self.doc_count == 0 or not query_tokens or limit <= 0:
            return []

        scores: dict[str, float] = {}
        for term in set(query_tokens):
            df = self.document_frequency.get(term, 0)
            if df == 0:
                continue
            # BM25+ 风格的 IDF，保证非负。
            idf = math.log(1.0 + (self.doc_count - df + 0.5) / (df + 0.5))
            for chunk_id in self.doc_ids:
                frequency = self.term_freq[chunk_id].get(term, 0)
                if frequency == 0:
                    continue
                length_ratio = (
                    self.doc_length[chunk_id] / self.avgdl if self.avgdl > 0 else 0.0
                )
                denominator = frequency + BM25_K1 * (
                    1.0 - BM25_B + BM25_B * length_ratio
                )
                contribution = (
                    idf * (frequency * (BM25_K1 + 1.0)) / denominator
                )
                scores[chunk_id] = scores.get(chunk_id, 0.0) + contribution

        ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:limit]
        return [self._to_chunk(chunk_id, score) for chunk_id, score in ranked]

    def _to_chunk(self, chunk_id: str, score: float) -> ScoredChunk:
        row = self.rows[chunk_id]
        return ScoredChunk(
            chunk_id=chunk_id,
            score=float(score),
            text=str(row.get("text", "")),
            game_id=str(row.get("game_id", "")),
            section_path=str(row.get("section_path", "")),
            page_start=int(row.get("page_start", 0) or 0),
            page_end=int(row.get("page_end", 0) or 0),
            source_file=str(row.get("source_file", "")),
            checksum=str(row.get("checksum", "")),
        )


class Bm25Index:
    """按游戏分桶的不可变 BM25 索引快照。"""

    def __init__(self, buckets: Mapping[str, _GameBucket] | None = None) -> None:
        self._buckets: dict[str, _GameBucket] = dict(buckets or {})

    @classmethod
    def rebuild(cls, rows: Sequence[Mapping[str, Any]]) -> "Bm25Index":
        """从滚动读出的全部切块行构建新索引；硬跳过 low_quality 切块。"""
        grouped: dict[str, list[tuple[str, Mapping[str, Any], list[str]]]] = {}
        for row in rows:
            if bool(row.get("low_quality", False)):
                continue
            game_id = str(row.get("game_id", ""))
            chunk_id = str(row.get("id", ""))
            index_text = f"{row.get('section_path', '')}\n{row.get('text', '')}"
            grouped.setdefault(game_id, []).append((chunk_id, row, tokenize(index_text)))
        return cls({game_id: _GameBucket(documents) for game_id, documents in grouped.items()})

    def search(self, query: str, limit: int, game_id: str) -> list[ScoredChunk]:
        if not game_id:
            raise ValueError("Bm25Index.search 必须提供非空 game_id")
        bucket = self._buckets.get(game_id)
        if bucket is None:
            return []
        return bucket.search(tokenize(query), limit)

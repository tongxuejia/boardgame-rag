"""本地 embedding 模型加载与编码（CPU）。"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

# bge 中文检索模型的查询侧指令，文档侧不加前缀。
QUERY_INSTRUCTION = "为这个句子生成表示以用于检索相关文章："


class LocalEmbedder:
    """bge-small-zh-v1.5 本地封装，离线加载。"""

    def __init__(self, model_path: str | Path, device: str = "cpu") -> None:
        from sentence_transformers import SentenceTransformer

        self._model = SentenceTransformer(str(model_path), device=device)
        get_dimension = getattr(self._model, "get_embedding_dimension", None)
        dimension = (
            get_dimension()
            if get_dimension is not None
            else self._model.get_sentence_embedding_dimension()
        )
        if dimension is None:
            raise RuntimeError(f"无法获取 embedding 维度: {model_path}")
        self.dimension = int(dimension)

    def encode_documents(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = self._model.encode(
            list(texts),
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return [vector.tolist() for vector in vectors]

    def encode_query(self, text: str) -> list[float]:
        return self.encode_documents([QUERY_INSTRUCTION + text])[0]

"""本地 embedding 模型测试：离线加载、编码确定性与维度。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.embedding import LocalEmbedder

MODEL_ROOT = Path(os.environ.get("MODEL_ROOT", r"E:\AI\shared-models"))
MODEL_PATH = MODEL_ROOT / "bge-small-zh-v1.5"

pytestmark = pytest.mark.skipif(
    not MODEL_PATH.exists(), reason=f"embedding 模型不存在: {MODEL_PATH}"
)


def test_offline_load_and_deterministic_encoding(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    embedder = LocalEmbedder(MODEL_PATH)

    first = embedder.encode_documents(["起始玩家为庄家。", "骰子点数决定移动步数。"])
    second = embedder.encode_documents(["起始玩家为庄家。", "骰子点数决定移动步数。"])

    assert embedder.dimension == len(first[0])
    assert embedder.dimension == 512
    assert first == second

    query = embedder.encode_query("谁先开始")
    assert len(query) == embedder.dimension

"""生产装配测试：build_services 装配混合检索与重建钩子。"""

from __future__ import annotations

import app.services as services_module
from app.retrieval.hybrid import HybridRetriever
from app.services import build_services
from tests.conftest import FakeEmbedder, make_settings


class _FakePageReader:
    def __init__(self, *args, **kwargs) -> None:
        pass

    def warmup(self) -> None:
        pass


def test_build_services_wires_hybrid_retriever(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(services_module, "PaddlePageNumberReader", _FakePageReader)
    settings = make_settings(data_dir=tmp_path / "data")

    services = build_services(settings, embedder_factory=lambda _settings: FakeEmbedder())
    try:
        assert isinstance(services.retriever, HybridRetriever)
        assert services.retriever.candidate_limit == settings.retrieval_candidate_limit
        assert services.retriever.dense_weight == settings.rrf_dense_weight
        assert services.retriever.lexical_weight == settings.rrf_lexical_weight
        assert callable(services.ingestion._rebuild_hook)
    finally:
        services.shutdown()

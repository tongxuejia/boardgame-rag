"""配置校验测试。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import ConfigError, Settings, get_settings


def test_missing_required_fields_fail_fast(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    for name in (
        "MODEL_ROOT",
        "EMBEDDING_MODEL_PATH",
        "SIMILARITY_THRESHOLD",
        "LLM_BASE_URL",
        "LLM_API_KEY",
        "LLM_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)

    get_settings.cache_clear()
    with pytest.raises(ConfigError) as excinfo:
        get_settings(env_file=tmp_path / "absent.env")
    message = str(excinfo.value)
    assert "EMBEDDING_MODEL_PATH" in message
    assert "SIMILARITY_THRESHOLD" in message


def test_game_id_is_no_longer_required() -> None:
    assert "game_id" not in Settings.model_fields
    settings = Settings(
        _env_file=None,
        model_root="E:/AI/shared-models",
        embedding_model_path="E:/AI/shared-models/bge-small-zh-v1.5",
        similarity_threshold=0.4,
        llm_base_url="http://localhost/v1",
        llm_api_key="k",
        llm_model="m",
    )
    assert settings.top_k == 5


def _base_settings(**overrides) -> Settings:
    values = {
        "_env_file": None,
        "model_root": "E:/AI/shared-models",
        "embedding_model_path": "E:/AI/shared-models/bge-small-zh-v1.5",
        "similarity_threshold": 0.39,
        "llm_base_url": "http://localhost/v1",
        "llm_api_key": "k",
        "llm_model": "m",
    }
    values.update(overrides)
    return Settings(**values)


def test_low_quality_threshold_default_and_override() -> None:
    assert _base_settings().low_quality_max_han == 20
    assert _base_settings(low_quality_max_han=5).low_quality_max_han == 5


def test_threshold_out_of_range_is_rejected() -> None:
    with pytest.raises(Exception):
        Settings(
            _env_file=None,
            model_root="E:/AI/shared-models",
            embedding_model_path="E:/AI/shared-models/bge-small-zh-v1.5",
            similarity_threshold=1.5,
            llm_base_url="http://localhost/v1",
            llm_api_key="k",
            llm_model="m",
        )


def test_retrieval_config_defaults() -> None:
    settings = _base_settings()
    assert settings.retrieval_candidate_limit == 20
    assert settings.rrf_dense_weight == 1.0
    assert settings.rrf_lexical_weight == 1.0


@pytest.mark.parametrize(
    "field,value",
    [
        ("rrf_dense_weight", -0.1),
        ("rrf_lexical_weight", -1.0),
        ("rrf_dense_weight", float("nan")),
        ("rrf_lexical_weight", float("nan")),
        ("rrf_dense_weight", float("inf")),
        ("rrf_lexical_weight", float("-inf")),
    ],
)
def test_config_rejects_negative_or_nonfinite_weight(field: str, value: float) -> None:
    with pytest.raises(ValidationError) as excinfo:
        _base_settings(**{field: value})
    assert field in str(excinfo.value)


def test_config_rejects_candidate_limit_below_top_k() -> None:
    with pytest.raises(ValidationError) as excinfo:
        _base_settings(top_k=10, retrieval_candidate_limit=5)
    assert "retrieval_candidate_limit" in str(excinfo.value)

    with pytest.raises(ValidationError):
        _base_settings(retrieval_candidate_limit=0)

"""配置校验测试。"""

from __future__ import annotations

import pytest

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

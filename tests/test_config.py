"""配置校验测试。"""

from __future__ import annotations

import pytest

from app.config import ConfigError, Settings, get_settings


def test_missing_required_fields_fail_fast(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    for name in (
        "GAME_ID",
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
    assert "GAME_ID" in message
    assert "EMBEDDING_MODEL_PATH" in message
    assert "SIMILARITY_THRESHOLD" in message


def test_threshold_out_of_range_is_rejected() -> None:
    with pytest.raises(Exception):
        Settings(
            _env_file=None,
            game_id="g",
            model_root="E:/AI/shared-models",
            embedding_model_path="E:/AI/shared-models/bge-small-zh-v1.5",
            similarity_threshold=1.5,
            llm_base_url="http://localhost/v1",
            llm_api_key="k",
            llm_model="m",
        )

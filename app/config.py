"""应用配置：从 .env 读取，缺失必填项时启动失败。"""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

from pydantic import Field, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """运行期配置。字段名与 .env 中的大写变量名一一对应。"""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 必填项
    model_root: Path = Field(..., description="模型根目录")
    embedding_model_path: Path = Field(..., description="本地 embedding 模型目录")
    similarity_threshold: float = Field(..., ge=0.0, le=1.0, description="相关度阈值")
    llm_base_url: str = Field(..., min_length=1, description="OpenAI 兼容接口地址")
    llm_api_key: str = Field(..., min_length=1, description="LLM 密钥")
    llm_model: str = Field(..., min_length=1, description="LLM 模型名")

    # 可选项
    paddle_pdx_cache_home: Path | None = None
    data_dir: Path = PROJECT_ROOT / "data"
    top_k: int = Field(5, ge=1)
    retrieval_candidate_limit: int = Field(20, ge=1)
    rrf_dense_weight: float = Field(1.0, ge=0.0)
    rrf_lexical_weight: float = Field(1.0, ge=0.0)
    retrieval_timeout_seconds: float = Field(15.0, gt=0)
    llm_timeout_seconds: float = Field(120.0, gt=0)
    max_upload_mb: int = Field(50, ge=1)
    max_upload_images: int = Field(50, ge=1)
    pending_upload_ttl_minutes: int = Field(60, ge=1)
    page_precheck_deadline_seconds: float = Field(60.0, gt=0)
    ingest_workers: int = Field(1, ge=1)
    chunk_target_tokens: int = Field(320, ge=1)
    chunk_max_tokens: int = Field(512, ge=1)
    chunk_min_tokens: int = Field(80, ge=1)
    chunk_overlap_ratio: float = Field(0.125, ge=0.0, lt=1.0)
    low_quality_max_han: int = Field(20, ge=1)
    refusal_message: str = "资料库中没有找到相关规则，无法回答这个问题。"

    @model_validator(mode="after")
    def _validate_retrieval_ranges(self) -> "Settings":
        for field_name in ("rrf_dense_weight", "rrf_lexical_weight"):
            value = getattr(self, field_name)
            if not math.isfinite(value):
                raise ValueError(f"{field_name} 必须为有限数值（拒绝 NaN 与无穷值）")
        if self.retrieval_candidate_limit < self.top_k:
            raise ValueError(
                "retrieval_candidate_limit 必须不小于 top_k"
                f"（当前 retrieval_candidate_limit={self.retrieval_candidate_limit}, "
                f"top_k={self.top_k}）"
            )
        return self

    @property
    def pdx_cache_home(self) -> Path:
        return self.paddle_pdx_cache_home or (self.model_root / "paddlex")

    @property
    def qdrant_path(self) -> Path:
        return self.data_dir / "qdrant"

    @property
    def sqlite_path(self) -> Path:
        return self.data_dir / "tasks.db"

    @property
    def origins_dir(self) -> Path:
        return self.data_dir / "origins"

    @property
    def pending_uploads_dir(self) -> Path:
        return self.data_dir / "uploads" / "pending"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"


class ConfigError(RuntimeError):
    """配置校验失败，用于在启动阶段给出可读错误。"""


def _format_validation_error(exc: ValidationError) -> str:
    lines = []
    for err in exc.errors():
        field = ".".join(str(part) for part in err["loc"])
        lines.append(f"- {field.upper()}: {err['msg']}")
    return "配置校验失败，请检查 .env：\n" + "\n".join(lines)


@lru_cache(maxsize=8)
def get_settings(env_file: str | Path | None = None) -> Settings:
    """读取并缓存配置。必填项缺失时抛出 ConfigError。

    env_file 仅供测试注入空配置，正常启动不传参，默认读取项目根目录 .env。
    """
    try:
        if env_file is None:
            return Settings()
        return Settings(_env_file=env_file)
    except ValidationError as exc:
        raise ConfigError(_format_validation_error(exc)) from exc

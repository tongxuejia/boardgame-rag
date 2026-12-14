"""页序预检：轻量 OCR 只读页眉页脚，提取印刷页码候选。"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Protocol, Sequence

import numpy as np
from PIL import Image

from app.ingestion.ordering import extract_page_number

logger = logging.getLogger("app.precheck")

STRIP_RATIO = 0.18
MAX_STRIP_SIDE = 1280
BAND_RATIO = 0.45
BAND_HALF_WIDTH = 0.22
NATIVE_BAND_RATIO = 0.10


@dataclass(frozen=True)
class PrecheckResult:
    candidates: list[list[int]] = field(default_factory=list)
    status: str = "ok"
    incomplete: bool = False


class PageNumberReader(Protocol):
    def read(self, paths: Sequence[Path], *, deadline_seconds: float) -> PrecheckResult: ...


def extract_strip_images(image: Image.Image) -> list[np.ndarray]:
    """裁出顶部与底部条带（各约 18% 高度），最长边缩放到不超过 1280。"""
    width, height = image.size
    band = max(1, int(height * STRIP_RATIO))
    strips = [image.crop((0, 0, width, band)), image.crop((0, height - band, width, height))]
    result: list[np.ndarray] = []
    for strip in strips:
        rgb = strip.convert("RGB")
        longest = max(rgb.size)
        if longest > MAX_STRIP_SIDE:
            ratio = MAX_STRIP_SIDE / longest
            rgb = rgb.resize((max(1, int(rgb.width * ratio)), max(1, int(rgb.height * ratio))))
        result.append(np.array(rgb))
    return result


def _center_band(strip: np.ndarray, *, from_top: bool) -> np.ndarray:
    """取条带中横向居中的窄带，用于排除页眉页脚的正文与侧栏文字。"""
    height, width = strip.shape[:2]
    left = int(width * (0.5 - BAND_HALF_WIDTH))
    right = int(width * (0.5 + BAND_HALF_WIDTH))
    if from_top:
        return strip[: int(height * BAND_RATIO), left:right]
    return strip[int(height * (1 - BAND_RATIO)) :, left:right]


class PaddleOcrEngine:
    """真实的轻量 OCR 引擎；只在预热线程里加载模型。"""

    def __init__(self, cache_home: Path) -> None:
        import os

        os.environ["PADDLE_PDX_CACHE_HOME"] = str(cache_home)
        from paddleocr import PaddleOCR

        self._ocr = PaddleOCR(
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
            text_detection_model_name="PP-OCRv5_mobile_det",
            text_recognition_model_name="PP-OCRv5_mobile_rec",
            device="cpu",
        )

    def recognize(self, image: np.ndarray) -> list[str]:
        results = self._ocr.predict(image[:, :, ::-1])
        texts: list[str] = []
        for result in results:
            data = getattr(result, "json", None)
            if callable(data):
                data = data()
            if isinstance(data, dict) and "res" in data:
                data = data["res"]
            if isinstance(data, dict):
                texts.extend(str(text) for text in data.get("rec_texts", []))
        return texts


class PaddlePageNumberReader:
    """页序预检读取器：单锁串行化推理，未就绪/忙碌/超时/异常都给出明确状态。"""

    def __init__(self, engine_factory=None, *, busy_timeout_seconds: float = 2.0) -> None:
        self._engine_factory = engine_factory
        self._engine = None
        self._lock = threading.Lock()
        self._ready = False
        self._busy_timeout = busy_timeout_seconds

    @property
    def ready(self) -> bool:
        return self._ready

    def warmup(self) -> bool:
        try:
            engine = self._engine_factory() if self._engine_factory is not None else None
            if engine is None:
                raise RuntimeError("未提供 OCR 引擎工厂")
            with self._lock:
                self._engine = engine
                self._ready = True
            logger.info("precheck_warmup_done", extra={"event": "precheck_warmup_done"})
            return True
        except Exception:  # noqa: BLE001
            logger.exception(
                "precheck_warmup_failed", extra={"event": "precheck_warmup_failed"}
            )
            return False

    def _read_native_band(self, image: Image.Image) -> list[int]:
        """四层都读不到时用原始分辨率重读底部居中窄带，避免小页码被缩放丢掉。"""
        width, height = image.size
        band = image.convert("RGB").crop(
            (
                int(width * (0.5 - BAND_HALF_WIDTH)),
                int(height * (1 - NATIVE_BAND_RATIO)),
                int(width * (0.5 + BAND_HALF_WIDTH)),
                height,
            )
        )
        numbers = self._extract(self._engine.recognize(np.array(band)))
        return numbers if len(numbers) == 1 else []

    def _read_page(self, strips: Sequence[np.ndarray]) -> list[int]:
        """底部居中最先取用，逐层兜底；同一层出现多个不同值才算冲突。"""
        top, bottom = strips[0], strips[1]
        layers = [
            _center_band(bottom, from_top=False),
            bottom,
            _center_band(top, from_top=True),
            top,
        ]
        seen: set[int] = set()
        for image in layers:
            numbers = self._extract(self._engine.recognize(image))
            if len(numbers) == 1:
                return numbers
            seen.update(numbers)
        return sorted(seen)

    def _extract(self, texts: Iterable[str]) -> list[int]:
        return sorted(
            {page for page in (extract_page_number(text) for text in texts) if page is not None}
        )

    def read(self, paths: Sequence[Path], *, deadline_seconds: float) -> PrecheckResult:
        count = len(paths)
        if not self._ready or self._engine is None:
            return PrecheckResult(candidates=[[] for _ in range(count)], status="not_ready")
        if not self._lock.acquire(timeout=self._busy_timeout):
            return PrecheckResult(candidates=[[] for _ in range(count)], status="busy")

        candidates: list[list[int]] = [[] for _ in range(count)]
        status = "ok"
        incomplete = False
        started = time.perf_counter()
        try:
            for index, path in enumerate(paths):
                if time.perf_counter() - started > deadline_seconds:
                    status = "timeout"
                    incomplete = True
                    break
                try:
                    with Image.open(path) as image:
                        strips = extract_strip_images(image)
                        candidates[index] = self._read_page(strips)
                        if not candidates[index]:
                            candidates[index] = self._read_native_band(image)
                except Exception:  # noqa: BLE001
                    logger.exception(
                        "precheck_page_failed",
                        extra={"event": "precheck_page_failed", "page_index": index},
                    )
                    status = "error"
                    incomplete = index > 0 or count > 1
                    break
                if time.perf_counter() - started > deadline_seconds:
                    status = "timeout"
                    incomplete = index < count - 1
                    break
        finally:
            self._lock.release()

        return PrecheckResult(candidates=candidates, status=status, incomplete=incomplete)

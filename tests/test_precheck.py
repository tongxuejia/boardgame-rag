"""页序预检测试：用假 OCR 引擎，不加载真实模型。"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image

from app.ingestion.precheck import PaddlePageNumberReader, extract_strip_images


def _write_image(path: Path, width: int = 600, height: int = 900) -> None:
    Image.new("RGB", (width, height), (255, 255, 255)).save(path)


def test_precheck_reads_top_and_bottom_strips(tmp_path: Path) -> None:
    image = Image.new("RGB", (2000, 3000), (255, 255, 255))
    image.paste((255, 0, 0), (0, 0, 2000, 540))
    image.paste((0, 0, 255), (0, 2460, 2000, 3000))

    strips = extract_strip_images(image)

    assert len(strips) == 2
    for strip in strips:
        assert max(strip.shape[:2]) <= 1280
    assert strips[0][:, :, 0].mean() > 200 and strips[0][:, :, 2].mean() < 60
    assert strips[1][:, :, 2].mean() > 200 and strips[1][:, :, 0].mean() < 60


def test_precheck_prefers_bottom_center_band(tmp_path: Path) -> None:
    path = tmp_path / "0001.png"
    _write_image(path, width=600, height=900)

    class BandEngine:
        def recognize(self, image: np.ndarray) -> list[str]:
            if image.shape[1] < 400:
                return ["3"]
            return ["3人遊戲的", "（10）", "23", "版圖設置", "3"]

    reader = PaddlePageNumberReader(lambda: BandEngine())
    assert reader.warmup() is True

    result = reader.read([path], deadline_seconds=5.0)

    assert result.candidates == [[3]]


def test_precheck_falls_back_to_full_strip_when_band_is_empty(tmp_path: Path) -> None:
    path = tmp_path / "0001.png"
    _write_image(path, width=600, height=900)

    class BandEngine:
        def recognize(self, image: np.ndarray) -> list[str]:
            if image.shape[1] < 400:
                return []
            return ["12"]

    reader = PaddlePageNumberReader(lambda: BandEngine())
    assert reader.warmup() is True

    result = reader.read([path], deadline_seconds=5.0)

    assert result.candidates == [[12]]


def test_precheck_keeps_conflict_when_all_layers_are_ambiguous(tmp_path: Path) -> None:
    path = tmp_path / "0001.png"
    _write_image(path, width=600, height=900)

    class BandEngine:
        def recognize(self, image: np.ndarray) -> list[str]:
            return ["2", "23"]

    reader = PaddlePageNumberReader(lambda: BandEngine())
    assert reader.warmup() is True

    result = reader.read([path], deadline_seconds=5.0)

    assert result.candidates == [[2, 23]]


def test_precheck_reads_small_number_at_native_resolution(tmp_path: Path) -> None:
    path = tmp_path / "0001.png"
    _write_image(path, width=2400, height=3200)

    class BandEngine:
        def recognize(self, image: np.ndarray) -> list[str]:
            if 900 <= image.shape[1] <= 1150:
                return ["1"]
            return []

    reader = PaddlePageNumberReader(lambda: BandEngine())
    assert reader.warmup() is True

    result = reader.read([path], deadline_seconds=5.0)

    assert result.candidates == [[1]]


class _FakeEngine:
    def __init__(self, texts: list[list[str]] | None = None, delay: float = 0.0) -> None:
        self.texts = texts or []
        self.delay = delay
        self.calls = 0
        self.active = 0
        self.max_active = 0
        self._guard = threading.Lock()

    def recognize(self, image: np.ndarray) -> list[str]:
        with self._guard:
            self.calls += 1
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            if self.delay:
                time.sleep(self.delay)
            index = min(self.calls - 1, len(self.texts) - 1)
            return self.texts[index] if self.texts else []
        finally:
            with self._guard:
                self.active -= 1


def _reader(engine: _FakeEngine, **kwargs) -> PaddlePageNumberReader:
    reader = PaddlePageNumberReader(lambda: engine, **kwargs)
    assert reader.warmup() is True
    return reader


def test_precheck_calls_are_serialized(tmp_path: Path) -> None:
    path = tmp_path / "0001.png"
    _write_image(path)
    engine = _FakeEngine(delay=0.05)
    reader = _reader(engine)

    threads = [
        threading.Thread(target=reader.read, args=([path],), kwargs={"deadline_seconds": 5.0})
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert engine.max_active == 1


def test_precheck_not_ready_skips_ocr(tmp_path: Path) -> None:
    path = tmp_path / "0001.png"
    _write_image(path)
    engine = _FakeEngine()
    reader = PaddlePageNumberReader(lambda: engine)

    result = reader.read([path], deadline_seconds=5.0)

    assert result.status == "not_ready"
    assert engine.calls == 0


def test_precheck_busy_falls_back_to_filename(tmp_path: Path) -> None:
    path = tmp_path / "0001.png"
    _write_image(path)
    engine = _FakeEngine()
    reader = _reader(engine, busy_timeout_seconds=0.01)

    with reader._lock:  # type: ignore[attr-defined]
        result = reader.read([path], deadline_seconds=5.0)

    assert result.status == "busy"
    assert engine.calls == 0


def test_precheck_timeout_falls_back_to_filename(tmp_path: Path) -> None:
    path = tmp_path / "0001.png"
    _write_image(path)
    engine = _FakeEngine(delay=0.2)
    reader = _reader(engine)

    result = reader.read([path], deadline_seconds=0.05)

    assert result.status == "timeout"


def test_precheck_error_falls_back_to_filename(tmp_path: Path) -> None:
    path = tmp_path / "0001.png"
    _write_image(path)

    class Boom:
        def recognize(self, image: np.ndarray) -> list[str]:
            raise RuntimeError("ocr boom")

    reader = PaddlePageNumberReader(lambda: Boom())
    assert reader.warmup() is True

    result = reader.read([path], deadline_seconds=5.0)

    assert result.status == "error"


def test_partial_precheck_marks_incomplete(tmp_path: Path) -> None:
    paths = []
    for index in range(3):
        path = tmp_path / f"000{index + 1}.png"
        _write_image(path)
        paths.append(path)
    engine = _FakeEngine(texts=[["第 1 页"], ["第 2 页"], ["第 3 页"]], delay=0.1)
    reader = _reader(engine)

    result = reader.read(paths, deadline_seconds=0.05)

    assert result.status == "timeout"
    assert result.incomplete is True
    assert len(result.candidates) == 3


def test_warmup_failure_does_not_block_startup() -> None:
    def boom():
        raise RuntimeError("model missing")

    reader = PaddlePageNumberReader(boom)
    assert reader.warmup() is False
    assert reader.ready is False

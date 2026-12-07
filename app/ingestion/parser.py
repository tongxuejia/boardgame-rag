"""扫描件解析：PyMuPDF 逐页渲染 + PP-StructureV3 版面解析（CPU 轻量配置）。"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from app.errors import ErrorCode, IngestionError

RENDER_DPI = 150
MAX_IMAGE_SIDE = 1600

TITLE_LABELS = {
    "doc_title",
    "paragraph_title",
    "abstract_title",
    "reference_title",
    "content_title",
}
TABLE_LABELS = {"table"}
FIGURE_LABELS = {"image", "figure", "chart", "flowchart"}

_pipeline = None
_pipeline_lock = threading.Lock()


@dataclass(frozen=True)
class LayoutRegion:
    page: int
    region_type: str
    text: str
    bbox: tuple[float, float, float, float]
    label: str = ""


@dataclass
class ParsedDocument:
    page_count: int
    regions: list[LayoutRegion] = field(default_factory=list)
    markdown: str = ""


def _limit_resolution(image: np.ndarray) -> np.ndarray:
    height, width = image.shape[:2]
    longest = max(height, width)
    if longest <= MAX_IMAGE_SIDE:
        return image
    from PIL import Image

    ratio = MAX_IMAGE_SIDE / longest
    resized = Image.fromarray(image).resize((int(width * ratio), int(height * ratio)))
    return np.array(resized)


def render_pages(path: str | Path) -> list[np.ndarray]:
    """把 PDF 或图片渲染为 RGB 页面图像（物理页序，1 起）。"""
    suffix = Path(path).suffix.lower()
    if suffix == ".pdf":
        import pymupdf

        try:
            document = pymupdf.open(str(path))
        except Exception as exc:  # noqa: BLE001
            raise IngestionError(ErrorCode.EXTRACT_FAILED, f"无法打开 PDF: {exc}") from exc
        if document.page_count == 0:
            raise IngestionError(ErrorCode.EXTRACT_FAILED, "PDF 没有可解析的页面")
        pages = []
        for page in document:
            pixmap = page.get_pixmap(dpi=RENDER_DPI, colorspace=pymupdf.csRGB, alpha=False)
            image = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
                pixmap.height, pixmap.width, 3
            )
            pages.append(_limit_resolution(image.copy()))
        document.close()
        return pages

    from PIL import Image

    try:
        with Image.open(path) as image:
            return [_limit_resolution(np.array(image.convert("RGB")))]
    except Exception as exc:  # noqa: BLE001
        raise IngestionError(ErrorCode.EXTRACT_FAILED, f"无法读取图片: {exc}") from exc


def _get_pipeline(cache_home: Path):
    global _pipeline
    with _pipeline_lock:
        if _pipeline is None:
            os.environ["PADDLE_PDX_CACHE_HOME"] = str(cache_home)
            from paddleocr import PPStructureV3

            _pipeline = PPStructureV3(
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
                use_seal_recognition=False,
                use_formula_recognition=False,
                use_chart_recognition=False,
                use_table_recognition=True,
                use_region_detection=False,
                text_detection_model_name="PP-OCRv5_mobile_det",
                text_recognition_model_name="PP-OCRv5_mobile_rec",
                text_det_limit_side_len=960,
                device="cpu",
            )
    return _pipeline


def _classify(label: str) -> str:
    if label in TITLE_LABELS:
        return "title"
    if label in TABLE_LABELS:
        return "table"
    if label in FIGURE_LABELS:
        return "figure"
    return "text"


def _normalize_bbox(
    bbox: list[float], width: float, height: float
) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = (float(value) for value in bbox[:4])
    width = width or 1.0
    height = height or 1.0
    return (
        max(0.0, min(1.0, x0 / width)),
        max(0.0, min(1.0, y0 / height)),
        max(0.0, min(1.0, x1 / width)),
        max(0.0, min(1.0, y1 / height)),
    )


def _result_data(result) -> dict:
    data = getattr(result, "json", None)
    if callable(data):
        data = data()
    if isinstance(data, dict) and "res" in data:
        return data["res"]
    if isinstance(result, dict):
        return result.get("res", result)
    raise IngestionError(ErrorCode.OCR_FAILED, "版面解析返回了无法识别的结果结构")


def _region_markdown(region_type: str, label: str, text: str) -> str:
    if region_type == "title":
        prefix = "# " if label == "doc_title" else "## "
        return prefix + text
    if region_type == "table":
        return text
    return text


def parse_document(path: str | Path, *, cache_home: str | Path) -> ParsedDocument:
    """解析一份扫描件，输出页面数、版面区域与带标题层级的 Markdown。"""
    pages = render_pages(path)
    pipeline = _get_pipeline(Path(cache_home))

    regions: list[LayoutRegion] = []
    markdown_parts: list[str] = []
    try:
        for page_index, image in enumerate(pages, start=1):
            # PaddleOCR 接受 OpenCV 约定的 BGR 数组。
            results = pipeline.predict(image[:, :, ::-1])
            for result in results:
                data = _result_data(result)
                width = float(data.get("width") or image.shape[1])
                height = float(data.get("height") or image.shape[0])
                for block in data.get("parsing_res_list", []):
                    content = str(block.get("block_content") or "").strip()
                    if not content:
                        continue
                    label = str(block.get("block_label") or "text")
                    region_type = _classify(label)
                    bbox = _normalize_bbox(block.get("block_bbox") or [0, 0, 0, 0], width, height)
                    regions.append(
                        LayoutRegion(
                            page=page_index,
                            region_type=region_type,
                            text=content,
                            bbox=bbox,
                            label=label,
                        )
                    )
                    markdown_parts.append(_region_markdown(region_type, label, content))
    except IngestionError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise IngestionError(ErrorCode.OCR_FAILED, f"版面解析失败: {exc}") from exc

    if not regions:
        raise IngestionError(ErrorCode.OCR_FAILED, "未能从资料中识别出有效文本")

    return ParsedDocument(
        page_count=len(pages),
        regions=regions,
        markdown="\n\n".join(markdown_parts),
    )

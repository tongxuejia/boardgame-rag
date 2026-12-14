"""把按页序排好的图片逐页合成为一份多页 PDF。"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Sequence

import pymupdf
from PIL import Image

RENDER_DPI = 150


def _has_alpha(image: Image.Image) -> bool:
    if image.mode in {"RGBA", "LA"}:
        return True
    return image.mode == "P" and "transparency" in image.info


def build_pdf(image_paths: Sequence[Path], output_path: Path) -> None:
    """逐张读取尺寸并按 150 DPI 建页，不在内存中同时保留全部图片。"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    document = pymupdf.open()
    try:
        for path in image_paths:
            with Image.open(path) as image:
                width, height = image.size
                page = document.new_page(
                    width=width * 72 / RENDER_DPI,
                    height=height * 72 / RENDER_DPI,
                )
                if _has_alpha(image):
                    rgba = image.convert("RGBA")
                    background = Image.new("RGB", rgba.size, (255, 255, 255))
                    background.paste(rgba, mask=rgba.split()[-1])
                    buffer = io.BytesIO()
                    background.save(buffer, format="PNG")
                    page.insert_image(page.rect, stream=buffer.getvalue())
                else:
                    page.insert_image(page.rect, filename=str(path))
        document.save(str(output_path))
    finally:
        document.close()

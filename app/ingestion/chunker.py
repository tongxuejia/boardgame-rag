"""分层切块：按章节切分，超长二次切分，过短合并，表格整块保留。"""

from __future__ import annotations

import html
import re
import uuid
from dataclasses import dataclass

from app.ingestion.parser import LayoutRegion
from app.ingestion.sections import Section, flatten

_SENTENCE_SPLIT = re.compile(r"(?<=[。！？；!?;])")


@dataclass(frozen=True)
class Unit:
    text: str
    page: int
    bbox: tuple[float, float, float, float]
    region_type: str
    is_table: bool = False


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    index: int
    text: str
    section_path: str
    page_start: int
    page_end: int
    image_refs: tuple[dict, ...]


def make_chunk_id(game_id: str, checksum: str, section_path: str, chunk_index: int) -> str:
    key = f"{game_id}|{checksum}|{section_path}|{chunk_index}"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, key))


def _table_to_text(raw: str) -> str:
    text = re.sub(r"</t[dh]>", " ", raw, flags=re.IGNORECASE)
    text = re.sub(r"</tr>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text).strip()


def _region_text(region: LayoutRegion) -> str:
    if region.region_type == "table":
        return _table_to_text(region.text)
    return region.text.strip()


def _section_units(section: Section) -> list[Unit]:
    units: list[Unit] = []
    for region in section.regions:
        text = _region_text(region)
        if not text:
            continue
        units.append(
            Unit(
                text=text,
                page=region.page,
                bbox=region.bbox,
                region_type=region.region_type,
                is_table=region.region_type == "table",
            )
        )
    return units


def _tokens(text: str) -> int:
    # 中文按字符近似 token 数，足以支撑切块参数调节。
    return len(text)


def _section_tokens(section: Section) -> int:
    return sum(_tokens(unit.text) for unit in _section_units(section))


def _split_long_text(text: str, max_tokens: int, overlap_tokens: int) -> list[str]:
    sentences = [part.strip() for part in _SENTENCE_SPLIT.split(text) if part.strip()]
    pieces: list[str] = []
    current = ""
    for sentence in sentences:
        if _tokens(sentence) > max_tokens:
            if current:
                pieces.append(current)
                current = ""
            step = max(1, max_tokens - overlap_tokens)
            for start in range(0, len(sentence), step):
                pieces.append(sentence[start : start + max_tokens])
                if start + max_tokens >= len(sentence):
                    break
            continue
        if current and _tokens(current) + _tokens(sentence) > max_tokens:
            pieces.append(current)
            current = (current[-overlap_tokens:] if overlap_tokens else "") + sentence
        else:
            current += sentence
    if current:
        pieces.append(current)
    return pieces


def _pack(
    units: list[Unit], max_tokens: int, min_tokens: int, overlap_tokens: int
) -> list[list[Unit]]:
    groups: list[list[Unit]] = []
    current: list[Unit] = []
    current_tokens = 0
    for unit in units:
        unit_tokens = _tokens(unit.text)
        if unit.is_table:
            if current and current_tokens + unit_tokens > max_tokens:
                if current_tokens < min_tokens:
                    # 只有一个短标题在块首时，与表格并入同一块，避免产生孤立标题块。
                    current.append(unit)
                    groups.append(current)
                    current, current_tokens = [], 0
                    continue
                groups.append(current)
                current, current_tokens = [], 0
            current.append(unit)
            current_tokens += unit_tokens
            if current_tokens >= max_tokens:
                groups.append(current)
                current, current_tokens = [], 0
            continue
        if unit_tokens > max_tokens:
            if current:
                groups.append(current)
                current, current_tokens = [], 0
            for piece in _split_long_text(unit.text, max_tokens, overlap_tokens):
                groups.append([Unit(piece, unit.page, unit.bbox, unit.region_type)])
            continue
        if current and current_tokens + unit_tokens > max_tokens:
            groups.append(current)
            current, current_tokens = [], 0
        current.append(unit)
        current_tokens += unit_tokens
    if current:
        groups.append(current)
    return groups


def _merge_short_sections(sections: list[Section], min_tokens: int) -> list[Section]:
    flat = flatten(sections)
    merged: list[Section] = []
    index = 0
    while index < len(flat):
        section = flat[index]
        if _section_tokens(section) < min_tokens:
            end = index
            group = [section]
            while (
                end + 1 < len(flat)
                and flat[end + 1].parent_path == section.parent_path
                and _section_tokens(flat[end + 1]) < min_tokens
            ):
                end += 1
                group.append(flat[end])
            if len(group) >= 2:
                merged.append(
                    Section(
                        title=section.title,
                        path=section.parent_path or section.path,
                        parent_path=section.parent_path,
                        level=section.level,
                        regions=[region for item in group for region in item.regions],
                    )
                )
                index = end + 1
                continue
        merged.append(section)
        index += 1
    return merged


def split_sections(
    sections: list[Section],
    *,
    game_id: str,
    checksum: str,
    max_tokens: int,
    min_tokens: int,
    target_tokens: int,
    overlap_ratio: float,
) -> list[Chunk]:
    """把章节树切分为切块列表。"""
    overlap_tokens = max(0, int(target_tokens * overlap_ratio))
    chunks: list[Chunk] = []
    for section in _merge_short_sections(sections, min_tokens):
        groups = _pack(_section_units(section), max_tokens, min_tokens, overlap_tokens)
        for group in groups:
            text = "\n".join(unit.text for unit in group)
            if not text.strip():
                continue
            pages = [unit.page for unit in group]
            image_refs = tuple(
                {
                    "page": unit.page,
                    "bbox": list(unit.bbox),
                    "region_type": unit.region_type,
                }
                for unit in group
            )
            index = len(chunks)
            chunks.append(
                Chunk(
                    chunk_id=make_chunk_id(game_id, checksum, section.path, index),
                    index=index,
                    text=text,
                    section_path=section.path,
                    page_start=min(pages),
                    page_end=max(pages),
                    image_refs=image_refs,
                )
            )
    return chunks

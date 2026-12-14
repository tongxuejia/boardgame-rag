"""多图页序判定内核：自然排序、页码提取、锚点规划与多图校验和。"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

ORDER_SOURCE_CONTENT = "content"
ORDER_SOURCE_FILENAME = "filename"
ORDER_SOURCE_FORCED = "forced"
ORDER_SOURCE_SINGLE = "single"

_STANDALONE_NUMBER = re.compile(r"^[-—_－\s]*(\d{1,4})[-—_－\s]*$")
_CN_PAGE = re.compile(r"第\s*(\d{1,4})\s*页")
_EN_PAGE = re.compile(r"[Pp]age\s*(\d{1,4})")
_RATIO_PAGE = re.compile(r"(\d{1,4})\s*/\s*(\d{1,4})")
_DIGIT_GROUP = re.compile(r"\d+")

MAX_PAGE_NUMBER = 999
MAX_FILENAME_STEM_LENGTH = 24
MAX_FILENAME_DIGIT_GROUPS = 2


@dataclass(frozen=True)
class Anchor:
    index: int
    name: str
    page: int


@dataclass(frozen=True)
class OrderPlan:
    order: list[int]
    page_numbers: list[int | None]
    source: str
    anchors: list[Anchor]
    filename_conflict: bool
    content_conflict: bool
    precheck_incomplete: bool = False


def natural_sort_key(name: str, index: int = 0) -> tuple:
    """NFKC、去首尾空白、casefold，数字段按整数比较，同键按提交下标稳定排序。"""
    normalized = unicodedata.normalize("NFKC", name).strip().casefold()
    key: list[tuple[int, object]] = []
    for part in re.split(r"(\d+)", normalized):
        if not part:
            continue
        if part.isdigit():
            key.append((0, int(part)))
        else:
            key.append((1, part))
    key.append((2, index))
    return tuple(key)


def extract_page_number(text: str) -> int | None:
    """从页眉页脚文本提取 1–999 的印刷页码；识别不到或超出范围返回 None。"""
    normalized = unicodedata.normalize("NFKC", text).strip()
    if not normalized:
        return None
    for pattern in (_STANDALONE_NUMBER, _CN_PAGE, _EN_PAGE, _RATIO_PAGE):
        match = pattern.search(normalized)
        if match is None:
            continue
        value = int(match.group(1))
        return value if 1 <= value <= MAX_PAGE_NUMBER else None
    return None


def _last_digit_group(name: str) -> int | None:
    digits = _DIGIT_GROUP.findall(unicodedata.normalize("NFKC", Path(name).stem))
    return int(digits[-1]) if digits else None


def filename_order_determinable(names: Sequence[str]) -> bool:
    """每个文件名都像页序，且最后一段数字互不相同。"""
    if not all(_looks_like_page_name(name) for name in names):
        return False
    values = [_last_digit_group(name) for name in names]
    if any(value is None for value in values):
        return False
    return len(set(values)) == len(values)


def _looks_like_page_name(name: str) -> bool:
    """文件名要短、数字段少，才可能是在表达页序；哈希式长名不算。"""
    stem = unicodedata.normalize("NFKC", Path(name).stem).strip()
    if not stem or len(stem) > MAX_FILENAME_STEM_LENGTH:
        return False
    return 1 <= len(_DIGIT_GROUP.findall(stem)) <= MAX_FILENAME_DIGIT_GROUPS


def filename_order(names: Sequence[str]) -> list[int]:
    return sorted(range(len(names)), key=lambda index: natural_sort_key(names[index], index))


def evaluate_content(candidates: Sequence[Sequence[int]]) -> tuple[bool, bool]:
    """返回 (内容页码是否可用, 是否因冲突而不可用)。"""
    values: list[int] = []
    conflict = False
    for candidate in candidates:
        distinct = sorted({int(value) for value in candidate})
        if len(distinct) > 1:
            conflict = True
        elif len(distinct) == 1:
            values.append(distinct[0])
    if conflict:
        return False, True
    if len(values) != len(set(values)):
        return False, True
    if len(values) < 2:
        return False, bool(values)
    return True, False


def plan_order(
    names: Sequence[str],
    candidates: Sequence[Sequence[int]],
    *,
    precheck_incomplete: bool = False,
) -> OrderPlan | None:
    """三级页序：内容页码 > 文件名 > 无法判定（返回 None）。"""
    count = len(names)
    selected: list[int | None] = []
    for index in range(count):
        candidate = candidates[index] if index < len(candidates) else []
        distinct = sorted({int(value) for value in candidate})
        selected.append(distinct[0] if len(distinct) == 1 else None)

    usable, content_conflict = evaluate_content(candidates)
    anchors = [
        Anchor(index=index, name=names[index], page=selected[index])
        for index in range(count)
        if selected[index] is not None
    ]

    if usable:
        anchor_indices = [index for index in range(count) if selected[index] is not None]
        anchor_indices.sort(key=lambda index: selected[index])
        anchor_set = set(anchor_indices)
        unnumbered = [index for index in range(count) if index not in anchor_set]
        unnumbered.sort(key=lambda index: natural_sort_key(names[index], index))

        printed = {selected[index] for index in anchor_indices}
        missing = [page for page in range(1, max(printed) + 1) if page not in printed]
        if len(missing) == 1 and len(unnumbered) == 1:
            filled = unnumbered.pop()
            selected[filled] = missing[0]
            anchor_indices.append(filled)
            anchor_indices.sort(key=lambda index: selected[index])
            anchors = [
                Anchor(index=index, name=names[index], page=selected[index])
                for index in anchor_indices
            ]

        buckets: list[list[int]] = [[] for _ in range(len(anchor_indices) + 1)]
        for index in unnumbered:
            key = natural_sort_key(names[index], index)
            position = sum(
                1
                for anchor in anchor_indices
                if natural_sort_key(names[anchor], anchor) < key
            )
            buckets[position].append(index)

        order: list[int] = []
        for position, anchor in enumerate(anchor_indices):
            order.extend(buckets[position])
            order.append(anchor)
        order.extend(buckets[len(anchor_indices)])

        page_numbers = [selected[index] for index in order]
        filename_conflict = (
            filename_order_determinable(names) and filename_order(names) != order
        )
        return OrderPlan(
            order=order,
            page_numbers=page_numbers,
            source=ORDER_SOURCE_CONTENT,
            anchors=anchors,
            filename_conflict=filename_conflict,
            content_conflict=False,
            precheck_incomplete=precheck_incomplete,
        )

    if filename_order_determinable(names):
        return OrderPlan(
            order=filename_order(names),
            page_numbers=[None] * count,
            source=ORDER_SOURCE_FILENAME,
            anchors=anchors,
            filename_conflict=False,
            content_conflict=content_conflict,
            precheck_incomplete=precheck_incomplete,
        )

    return None


def multi_image_checksum(digests: Iterable[bytes]) -> str:
    """order-independent checksum：sha256(b"multi-image-v1" + sorted(digests))。"""
    hasher = hashlib.sha256()
    hasher.update(b"multi-image-v1")
    for digest in sorted(bytes(item) for item in digests):
        hasher.update(digest)
    return hasher.hexdigest()

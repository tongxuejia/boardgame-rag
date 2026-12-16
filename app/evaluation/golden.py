"""黄金集：加载、结构校验与证据锚点核对。"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from app.config import PROJECT_ROOT
from app.games import normalize_name

SCHEMA_VERSION = 1
QUESTION_TYPES = ("fact", "count", "procedure", "scoring", "refusal")


class GoldenSetError(ValueError):
    """黄金集内容非法，错误信息需指向具体题目或字段。"""


@dataclass(frozen=True)
class GoldenItem:
    id: str
    question: str
    question_type: str
    should_refuse: bool
    evidence_anchors: tuple[str, ...] = ()
    key_points: tuple[str, ...] = ()


@dataclass(frozen=True)
class GoldenSet:
    path: str
    checksum: str
    schema_version: int
    game_id: str
    game_name: str | None
    items: tuple[GoldenItem, ...]

    @property
    def item_count(self) -> int:
        return len(self.items)

    @property
    def answerable(self) -> int:
        return sum(1 for item in self.items if not item.should_refuse)

    @property
    def refusal(self) -> int:
        return sum(1 for item in self.items if item.should_refuse)


@dataclass(frozen=True)
class AnchorCheck:
    """锚点核对结果：每个 (题目, 锚点) 的命中切块数，以及未命中与不唯一清单。"""

    counts: Mapping[tuple[str, str], int]
    unmatched: tuple[tuple[str, str], ...]
    duplicates: tuple[tuple[str, str], ...]

    @property
    def unmatched_item_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(item_id for item_id, _ in self.unmatched))


def load_golden_set(path: str | Path) -> GoldenSet:
    """读取并校验黄金集；任何结构问题都抛 GoldenSetError，不用空值继续评测。"""
    file_path = Path(path)
    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise GoldenSetError(f"无法读取黄金集：{file_path}（{exc}）") from exc
    except json.JSONDecodeError as exc:
        raise GoldenSetError(f"黄金集不是合法 JSON：{file_path}（{exc}）") from exc

    if not isinstance(payload, dict):
        raise GoldenSetError("黄金集顶层必须是对象，包含 schema_version、game_id 与 items")
    schema_version = payload.get("schema_version")
    if schema_version != SCHEMA_VERSION:
        raise GoldenSetError(
            f"黄金集 schema_version 必须为 {SCHEMA_VERSION}，实际为 {schema_version!r}"
        )
    game_id = str(payload.get("game_id") or "").strip()
    if not game_id:
        raise GoldenSetError("黄金集缺少 game_id")
    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise GoldenSetError("黄金集 items 必须是非空数组")

    items = tuple(_parse_item(raw, index) for index, raw in enumerate(raw_items))
    ids = [item.id for item in items]
    repeated = sorted({item_id for item_id in ids if ids.count(item_id) > 1})
    if repeated:
        raise GoldenSetError(f"题目标识重复：{', '.join(repeated)}")

    game_name = str(payload.get("game_name") or "").strip() or None
    return GoldenSet(
        path=_display_path(file_path),
        checksum=_checksum(payload),
        schema_version=SCHEMA_VERSION,
        game_id=game_id,
        game_name=game_name,
        items=items,
    )


def check_anchors(golden: GoldenSet, chunks: Sequence[Mapping[str, Any]]) -> AnchorCheck:
    """核对每个证据锚点在索引切块中的命中数；归一化后为空白的锚点视为未命中。"""
    normalized_texts = [normalize_name(str(chunk.get("text", ""))) for chunk in chunks]
    counts: dict[tuple[str, str], int] = {}
    unmatched: list[tuple[str, str]] = []
    duplicates: list[tuple[str, str]] = []
    for item in golden.items:
        for anchor in item.evidence_anchors:
            needle = normalize_name(anchor)
            matched = sum(1 for text in normalized_texts if needle and needle in text)
            key = (item.id, anchor)
            counts[key] = matched
            if matched == 0:
                unmatched.append(key)
            elif matched > 1:
                duplicates.append(key)
    return AnchorCheck(counts=counts, unmatched=tuple(unmatched), duplicates=tuple(duplicates))


def _parse_item(raw: Any, index: int) -> GoldenItem:
    if not isinstance(raw, dict):
        raise GoldenSetError(f"第 {index + 1} 条题目必须是对象")
    item_id = str(raw.get("id") or "").strip()
    if not item_id:
        raise GoldenSetError(f"第 {index + 1} 条题目缺少 id")
    question = str(raw.get("question") or "").strip()
    if not question:
        raise GoldenSetError(f"{item_id} 缺少 question")

    question_type = str(raw.get("question_type") or "").strip()
    if question_type not in QUESTION_TYPES:
        raise GoldenSetError(
            f"{item_id} 的 question_type 非法：{question_type!r}，"
            f"允许取值 {', '.join(QUESTION_TYPES)}"
        )
    should_refuse = raw.get("should_refuse")
    if not isinstance(should_refuse, bool):
        raise GoldenSetError(f"{item_id} 的 should_refuse 必须是布尔值")

    anchors = _string_list(raw.get("evidence_anchors"), item_id, "evidence_anchors")
    key_points = _string_list(raw.get("key_points"), item_id, "key_points")

    if should_refuse:
        if question_type != "refusal":
            raise GoldenSetError(f"{item_id} 标记为应拒答，question_type 必须是 refusal")
        if anchors or key_points:
            raise GoldenSetError(f"{item_id} 是应拒答题，不应声明证据锚点或答案要点")
    else:
        if question_type == "refusal":
            raise GoldenSetError(f"{item_id} 的 question_type 是 refusal，但 should_refuse 为 false")
        if not anchors:
            raise GoldenSetError(f"{item_id} 是可回答题，evidence_anchors 不能为空")
        if not key_points:
            raise GoldenSetError(f"{item_id} 是可回答题，key_points 不能为空")

    return GoldenItem(
        id=item_id,
        question=question,
        question_type=question_type,
        should_refuse=should_refuse,
        evidence_anchors=anchors,
        key_points=key_points,
    )


def _string_list(value: Any, item_id: str, field_name: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise GoldenSetError(f"{item_id} 的 {field_name} 必须是字符串数组")
    texts: list[str] = []
    for entry in value:
        text = entry.strip() if isinstance(entry, str) else ""
        if not text:
            raise GoldenSetError(f"{item_id} 的 {field_name} 含空字符串项")
        texts.append(text)
    return tuple(texts)


def _checksum(payload: Mapping[str, Any]) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _display_path(path: Path) -> str:
    """快照里记项目内相对路径，换机器后仍可读。"""
    try:
        return path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return path.as_posix()

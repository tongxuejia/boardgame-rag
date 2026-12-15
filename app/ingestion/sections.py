"""把版面标题区域映射为章、节层级，产出带完整路径的章节树。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.ingestion.parser import LayoutRegion, ParsedDocument

UNKNOWN_SECTION = "未识别章节"

_CHAPTER_PATTERN = re.compile(r"^第[一二三四五六七八九十百千零〇0-9]+[章篇部分]")
_SECTION_PATTERN = re.compile(r"^第[一二三四五六七八九十百千零〇0-9]+节")
_NUMBERED_PATTERN = re.compile(r"^(\d+(?:[.．]\d+)*)[\s、.．:：]?")
_LETTER_PATTERN = re.compile(r"^[A-Za-z][.、．]\s*")
# 数量表达开头（阿拉伯数字 + 物件量词，可带前导加号）：配件清单、效果数值行。
# 不含人、位、名、分、次、回等抽象计数，避免误伤「3人遊戲」这类标题。
_QUANTITY_ITEM_PATTERN = re.compile(
    r"^\s*[+＋]?\s*\d+\s*[張张塊块顆颗個个條条支隻只根粒枚份包副套組组片把本面格]"
)
# 句末标点结尾：整句正文。冒号不在此列，冒号结尾仍视为标题。
_SENTENCE_END_PATTERN = re.compile(r"[。！？!?]$")


def _is_downgraded_title(text: str) -> bool:
    """标题候选是清单项或整句正文时降级为正文，不生成章节。"""
    return bool(_QUANTITY_ITEM_PATTERN.match(text) or _SENTENCE_END_PATTERN.search(text))


@dataclass
class Section:
    title: str
    path: str
    parent_path: str
    level: int
    regions: list[LayoutRegion] = field(default_factory=list)
    children: list["Section"] = field(default_factory=list)


def _heading_level(region: LayoutRegion, has_parent: bool) -> int:
    text = region.text.strip()
    height = region.bbox[3] - region.bbox[1]
    if region.label == "doc_title":
        return 1
    if _CHAPTER_PATTERN.match(text):
        return 1
    if _SECTION_PATTERN.match(text):
        return 2
    numbered = _NUMBERED_PATTERN.match(text)
    if numbered:
        depth = numbered.group(1).replace("．", ".").count(".") + 1
        return min(depth, 4)
    if _LETTER_PATTERN.match(text):
        return 2 if has_parent else 1
    # 无编号标题：字高明显更大或位于页面顶部时视为章级，其余视为节级。
    if height >= 0.026 or region.bbox[1] <= 0.10:
        return 1
    return 2 if has_parent else 1


def build_section_tree(document: ParsedDocument) -> list[Section]:
    """按标题顺序构建章节树；没有标题时返回单个「未识别章节」。"""
    roots: list[Section] = []
    stack: list[Section] = []
    current: Section | None = None

    for region in document.regions:
        if region.region_type != "title" or _is_downgraded_title(region.text.strip()):
            # 被降级的标题区域保留原 region_type，仍计入切块内的标题区域。
            if current is None:
                # 首个标题之前的正文单独成节，不参与标题层级栈。
                current = Section(UNKNOWN_SECTION, UNKNOWN_SECTION, "", 0)
                roots.append(current)
            current.regions.append(region)
            continue

        level = _heading_level(region, has_parent=bool(stack))
        while stack and stack[-1].level >= level:
            stack.pop()

        title = region.text.strip()
        parent_path = " > ".join(section.title for section in stack)
        path = f"{parent_path} > {title}" if parent_path else title
        section = Section(title=title, path=path, parent_path=parent_path, level=level)
        section.regions.append(region)
        if stack:
            stack[-1].children.append(section)
        else:
            roots.append(section)
        stack.append(section)
        current = section

    if not roots:
        return [Section(UNKNOWN_SECTION, UNKNOWN_SECTION, "", 0, list(document.regions))]

    # 去掉没有任何正文的纯标题节点：把其子节点提升到父级。
    def prune(nodes: list[Section]) -> list[Section]:
        kept = []
        for node in nodes:
            node.children = prune(node.children)
            if _has_text(node) or not node.children:
                kept.append(node)
            else:
                kept.extend(node.children)
        return kept

    return prune(roots)


def _has_text(section: Section) -> bool:
    return any(region.text.strip() for region in section.regions if region.region_type != "title")


def flatten(sections: list[Section]) -> list[Section]:
    """按文档顺序展开章节树。"""
    ordered: list[Section] = []
    for section in sections:
        ordered.append(section)
        ordered.extend(flatten(section.children))
    return ordered

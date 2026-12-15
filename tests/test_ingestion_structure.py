"""章节树与切块器测试（不依赖真实扫描件）。"""

from __future__ import annotations

from app.ingestion.chunker import split_sections
from app.ingestion.parser import LayoutRegion, ParsedDocument
from app.ingestion.sections import build_section_tree, flatten


def _title(text: str, page: int, label: str = "paragraph_title") -> LayoutRegion:
    return LayoutRegion(page=page, region_type="title", text=text, bbox=(0.1, 0.1, 0.9, 0.2), label=label)


def _text(text: str, page: int) -> LayoutRegion:
    return LayoutRegion(page=page, region_type="text", text=text, bbox=(0.1, 0.2, 0.9, 0.8))


def _table(text: str, page: int) -> LayoutRegion:
    return LayoutRegion(page=page, region_type="table", text=text, bbox=(0.1, 0.3, 0.9, 0.9))


def _figure(text: str, page: int) -> LayoutRegion:
    return LayoutRegion(page=page, region_type="figure", text=text, bbox=(0.1, 0.3, 0.9, 0.6))


def _low_quality(chunk) -> object:
    """切块的低质量标记；未实现时为 None，便于红灯表现为断言失败。"""
    return getattr(chunk, "low_quality", None)


_LONG_BODY = "起始玩家拿取共8分的分數牌，其餘玩家按順序拿取9、10、11分。" * 12
_NOISE_CAPTION = "韩區範例3人遊戲的6（10)24版圖設置"


class _RecordingStore:
    """记录写入的点，不落盘。"""

    def __init__(self) -> None:
        self.points: list = []

    def upsert(self, points) -> None:
        self.points.extend(points)


def _noise_document() -> ParsedDocument:
    """长正文之后跟一段图注噪声：尾部块不含标题区域、含图片区域、有效汉字不足 20。"""
    return ParsedDocument(
        page_count=1,
        regions=[
            _title("第一章 設置", 1),
            _text(_LONG_BODY, 1),
            _figure(_NOISE_CAPTION, 1),
            _text("圖註", 1),
        ],
    )


def test_section_tree_levels_and_paths() -> None:
    document = ParsedDocument(
        page_count=3,
        regions=[
            _title("第一章 游戏准备", 1),
            _text("将地图铺开。", 1),
            _title("1.1 起始玩家", 2),
            _text("由庄家开始。", 2),
            _title("第二章 回合流程", 3),
            _text("每回合依次行动。", 3),
        ],
    )
    roots = build_section_tree(document)
    assert [root.title for root in roots] == ["第一章 游戏准备", "第二章 回合流程"]
    assert roots[0].children[0].path == "第一章 游戏准备 > 1.1 起始玩家"
    assert roots[0].children[0].level == 2
    assert [section.path for section in flatten(roots)][:2] == [
        "第一章 游戏准备",
        "第一章 游戏准备 > 1.1 起始玩家",
    ]


def test_section_tree_falls_back_to_unknown_section() -> None:
    document = ParsedDocument(page_count=1, regions=[_text("没有任何标题的速查表内容。", 1)])
    roots = build_section_tree(document)
    assert len(roots) == 1
    assert roots[0].path == "未识别章节"


def _split(document: ParsedDocument, **overrides):
    values = {
        "game_id": "test-game",
        "checksum": "a" * 64,
        "max_tokens": 500,
        "min_tokens": 50,
        "target_tokens": 300,
        "overlap_ratio": 0.125,
    }
    values.update(overrides)
    return split_sections(build_section_tree(document), **values)


def test_long_section_is_split_with_same_path() -> None:
    long_text = "这是一段很长的规则说明。" * 40
    document = ParsedDocument(
        page_count=1,
        regions=[_title("第四章 交易", 1), _text(long_text, 1)],
    )
    chunks = _split(document, max_tokens=100, target_tokens=80, min_tokens=10)
    assert len(chunks) > 1
    assert all(chunk.section_path == "第四章 交易" for chunk in chunks)
    assert all(chunk.page_start == 1 and chunk.page_end == 1 for chunk in chunks)


def test_adjacent_short_sections_are_merged() -> None:
    document = ParsedDocument(
        page_count=1,
        regions=[
            _title("第一章 总则", 1),
            _title("1.1 范围", 1),
            _text("很短。", 1),
            _title("1.2 术语", 1),
            _text("也很短。", 1),
        ],
    )
    chunks = _split(document, max_tokens=500, min_tokens=100)
    assert len(chunks) == 1
    assert chunks[0].section_path == "第一章 总则"


def test_table_is_never_split() -> None:
    table_html = "<table><tr><td>" + "格" * 600 + "</td></tr></table>"
    document = ParsedDocument(
        page_count=1,
        regions=[_title("第五章 计分", 1), _table(table_html, 1)],
    )
    chunks = _split(document, max_tokens=100, target_tokens=80, min_tokens=10)
    assert len(chunks) == 1
    assert "格" * 600 in chunks[0].text
    assert any(ref["region_type"] == "table" for ref in chunks[0].image_refs)


def test_chunks_carry_game_id_via_payload() -> None:
    from app.ingestion.chunker import make_chunk_id

    document = ParsedDocument(page_count=1, regions=[_title("第一章", 1), _text("正文。", 1)])
    chunks = _split(document)
    assert chunks[0].chunk_id == make_chunk_id("test-game", "a" * 64, "第一章", 0)
    assert chunks[0].image_refs[0]["page"] == 1


def test_document_indexer_writes_full_payload(tmp_path) -> None:
    from app.ingestion.chunker import Chunk
    from app.ingestion.indexer import DocumentIndexer
    from app.storage.qdrant_store import QdrantStore
    from tests.conftest import FakeEmbedder, make_settings

    settings = make_settings()
    store = QdrantStore(tmp_path / "qdrant")
    store.ensure_collection(3)
    indexer = DocumentIndexer(settings, store, FakeEmbedder())
    chunk = Chunk(
        chunk_id="11111111-1111-5111-8111-111111111111",
        index=0,
        text="正文",
        section_path="遊戲設置",
        page_start=1,
        page_end=2,
        image_refs=({"page": 1, "bbox": [0.1, 0.2, 0.9, 0.8], "region_type": "text"},),
    )
    indexer.write([chunk], "b" * 64, "origins/sample.pdf", "azul", "doc-1")

    hit = store.query([1.0, 0.0, 0.0], game_id="azul", limit=1)[0]
    assert hit.payload["game_id"] == "azul"
    assert hit.payload["document_id"] == "doc-1"
    assert hit.payload["text"] == "正文"
    assert hit.payload["section_path"] == "遊戲設置"
    assert hit.payload["page_start"] == 1
    assert hit.payload["page_end"] == 2
    assert hit.payload["source_file"] == "origins/sample.pdf"
    assert hit.payload["checksum"] == "b" * 64
    assert hit.payload["image_refs"][0]["region_type"] == "text"
    store.close()


def test_figure_caption_noise_chunk_is_marked_low_quality() -> None:
    chunks = _split(_noise_document(), max_tokens=100, target_tokens=80, min_tokens=10)
    noise = chunks[-1]
    assert _low_quality(noise) is True
    assert len(chunks) > 1


def test_body_chunk_with_figure_is_not_low_quality() -> None:
    document = ParsedDocument(
        page_count=1,
        regions=[
            _title("第一章 設置", 1),
            _text(_LONG_BODY, 1),
            _figure("圖", 1),
            _text("每位玩家拿取起始資源後，由起始玩家開始行動，每回合依序進行。", 1),
        ],
    )
    chunks = _split(document, max_tokens=100, target_tokens=80, min_tokens=10)
    body = chunks[-1]
    assert "figure" in {ref["region_type"] for ref in body.image_refs}
    assert _low_quality(body) is False


def test_short_chunk_with_title_is_not_low_quality() -> None:
    document = ParsedDocument(
        page_count=1,
        regions=[_title("別墅", 1), _text("短", 1), _figure("1", 1)],
    )
    chunks = _split(document, max_tokens=500, min_tokens=1)
    assert len(chunks) == 1
    assert _low_quality(chunks[0]) is False


def test_short_chunk_without_title_or_figure_is_not_low_quality() -> None:
    document = ParsedDocument(
        page_count=1,
        regions=[
            _title("第一章 設置", 1),
            _text(_LONG_BODY, 1),
            _text("圖註", 1),
        ],
    )
    chunks = _split(document, max_tokens=100, target_tokens=80, min_tokens=10)
    tail = chunks[-1]
    assert {ref["region_type"] for ref in tail.image_refs} == {"text"}
    assert _low_quality(tail) is False


def test_downgraded_list_item_chunk_is_not_low_quality() -> None:
    document = ParsedDocument(
        page_count=1,
        regions=[
            _title("遊戲配件", 1),
            _text(_LONG_BODY, 1),
            _title("150張牌：", 1),
            _figure("圖", 1),
            _text("·60張 得分牌", 1),
        ],
    )
    chunks = _split(document, max_tokens=100, target_tokens=80, min_tokens=10)
    target = next(chunk for chunk in chunks if "150張牌：" in chunk.text)
    assert any(ref["region_type"] == "figure" for ref in target.image_refs)
    assert _low_quality(target) is False


def test_low_quality_threshold_is_configurable() -> None:
    chunks = _split(_noise_document(), max_tokens=100, target_tokens=80, min_tokens=10)
    assert _low_quality(chunks[-1]) is True

    relaxed = _split(
        _noise_document(),
        max_tokens=100,
        target_tokens=80,
        min_tokens=10,
        low_quality_max_han=5,
    )
    assert _low_quality(relaxed[-1]) is False


def test_document_indexer_writes_low_quality_flag() -> None:
    from app.ingestion.indexer import DocumentIndexer
    from tests.conftest import FakeEmbedder, make_settings

    chunks = _split(_noise_document(), max_tokens=100, target_tokens=80, min_tokens=10)
    recorder = _RecordingStore()
    DocumentIndexer(make_settings(), recorder, FakeEmbedder()).write(
        chunks, "b" * 64, "origins/sample.pdf", "azul", "doc-1"
    )

    assert len(recorder.points) == len(chunks)
    flags = [point.payload.get("low_quality") for point in recorder.points]
    assert flags[-1] is True
    assert all(flag is False for flag in flags[:-1])


def test_isolated_short_section_merges_into_previous_sibling() -> None:
    document = ParsedDocument(
        page_count=1,
        regions=[
            _title("第一章 總則", 1),
            _text(_LONG_BODY, 1),
            _title("1.1 範圍", 1),
            _text(_LONG_BODY, 1),
            _title("1.2 術語", 1),
            _text("很短。", 1),
        ],
    )
    chunks = _split(document, max_tokens=500, min_tokens=100)
    paths = [chunk.section_path for chunk in chunks]
    assert "第一章 總則 > 1.2 術語" not in paths
    merged = next(chunk for chunk in chunks if "很短。" in chunk.text)
    assert merged.section_path == "第一章 總則 > 1.1 範圍"


def test_isolated_short_section_merges_into_parent() -> None:
    document = ParsedDocument(
        page_count=1,
        regions=[
            _title("第一章 總則", 1),
            _text(_LONG_BODY, 1),
            _title("1.1 範圍", 1),
            _text("很短。", 1),
        ],
    )
    chunks = _split(document, max_tokens=500, min_tokens=100)
    paths = [chunk.section_path for chunk in chunks]
    assert "第一章 總則 > 1.1 範圍" not in paths
    merged = next(chunk for chunk in chunks if "很短。" in chunk.text)
    assert merged.section_path == "第一章 總則"


def test_root_short_sections_are_not_merged() -> None:
    document = ParsedDocument(
        page_count=1,
        regions=[
            _title("第一章 總則", 1),
            _text("很短。", 1),
            _title("第二章 流程", 1),
            _text("也很短。", 1),
        ],
    )
    chunks = _split(document, max_tokens=500, min_tokens=100)
    assert [chunk.section_path for chunk in chunks] == ["第一章 總則", "第二章 流程"]


def test_short_section_without_sibling_or_parent_stays_alone() -> None:
    document = ParsedDocument(page_count=1, regions=[_title("第一章 總則", 1), _text("很短。", 1)])
    chunks = _split(document, max_tokens=500, min_tokens=100)
    assert [chunk.section_path for chunk in chunks] == ["第一章 總則"]


def test_quantity_list_item_does_not_create_section() -> None:
    document = ParsedDocument(
        page_count=1,
        regions=[
            _title("遊戲配件", 1),
            _text("配件清單如下。", 1),
            _title("150張牌：", 1),
            _text("·60張 得分牌", 1),
            _title("+2格", 1),
            _text("效果數值。", 1),
        ],
    )
    titles = [section.title for section in flatten(build_section_tree(document))]
    assert "150張牌：" not in titles
    assert "+2格" not in titles

    chunks = _split(document, max_tokens=500, min_tokens=1)
    assert all("150張牌：" not in chunk.section_path for chunk in chunks)
    assert any("150張牌：" in chunk.text for chunk in chunks)


def test_sentence_title_does_not_create_section() -> None:
    document = ParsedDocument(
        page_count=1,
        regions=[
            _title("遊戲概覽", 1),
            _text("玩家是古羅馬富有的建築師。", 1),
            _title("遊戲結束時，最高分的玩家勝出。", 1),
            _text("每輪完結後都有計分階段。", 1),
        ],
    )
    titles = [section.title for section in flatten(build_section_tree(document))]
    assert "遊戲結束時，最高分的玩家勝出。" not in titles

    chunks = _split(document, max_tokens=500, min_tokens=1)
    assert any("遊戲結束時，最高分的玩家勝出。" in chunk.text for chunk in chunks)


def test_halfwidth_sentence_title_does_not_create_section() -> None:
    document = ParsedDocument(
        page_count=1,
        regions=[
            _title("遊戲概覽", 1),
            _text("玩家是古羅馬富有的建築師。", 1),
            _title("遊戲結束時，最高分的玩家勝出!", 1),
            _text("每輪完結後都有計分階段。", 1),
        ],
    )
    titles = [section.title for section in flatten(build_section_tree(document))]
    assert "遊戲結束時，最高分的玩家勝出!" not in titles


def test_numbered_and_colon_titles_still_create_sections() -> None:
    document = ParsedDocument(
        page_count=1,
        regions=[
            _title("第一章 總則", 1),
            _text("本章說明總則。", 1),
            _title("1.1 起始玩家", 1),
            _text("由莊家開始。", 1),
            _title("每位玩家拿取：", 1),
            _text("起始玩家拿取8分。", 1),
        ],
    )
    paths = [section.path for section in flatten(build_section_tree(document))]
    assert "第一章 總則 > 1.1 起始玩家" in paths
    assert "每位玩家拿取：" in paths


def test_abstract_quantifier_title_still_creates_section() -> None:
    document = ParsedDocument(
        page_count=1,
        regions=[
            _title("遊戲概覽", 1),
            _text("玩家是古羅馬富有的建築師。", 1),
            _title("3人遊戲", 1),
            _text("三人局使用較少的配件。", 1),
        ],
    )
    paths = [section.path for section in flatten(build_section_tree(document))]
    assert "3人遊戲" in paths

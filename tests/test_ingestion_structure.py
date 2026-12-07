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

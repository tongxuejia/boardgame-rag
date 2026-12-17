"""字面关键词路：切词器、BM25 索引、游戏隔离与写时复制测试。"""

from __future__ import annotations

import pytest

from app.retrieval.lexical import Bm25Index, tokenize


def _row(
    chunk_id: str,
    text: str,
    *,
    game_id: str = "game-1",
    section_path: str = "第一章",
    low_quality: bool = False,
    checksum: str = "abc",
) -> dict:
    return {
        "id": chunk_id,
        "text": text,
        "section_path": section_path,
        "low_quality": low_quality,
        "checksum": checksum,
        "game_id": game_id,
        "page_start": 1,
        "page_end": 1,
        "source_file": "a.pdf",
        "image_refs": [],
    }


# ---------- 切词器 ----------


def test_tokenize_cjk_bigrams() -> None:
    tokens = tokenize("起始玩家拿取多少分")
    assert {"起始", "玩家", "拿取", "多少", "少分"}.issubset(set(tokens))
    assert all(len(token) <= 2 for token in tokens)


def test_tokenize_single_char_fragment() -> None:
    # 标点把汉字切成长度 1 的片段时，该单字直接作为词元
    assert tokenize("分") == ["分"]
    assert tokenize("分：8") == ["分", "8"]
    # 长度 2 的连续片段只产二字组，不补单字 unigram
    assert tokenize("得分：8") == ["得分", "8"]


def test_tokenize_alnum_folds_case() -> None:
    assert tokenize("BM25") == ["bm25"]
    assert tokenize("Case42") == ["case42"]


def test_tokenize_nfkc_width() -> None:
    assert tokenize("ＢＭ２５") == ["bm25"]
    assert tokenize("８分") == ["8", "分"]


def test_tokenize_punctuation_only_returns_empty() -> None:
    assert tokenize("，。！？、,.!?;；:：\"'（）()") == []
    assert tokenize("   \n\t  ") == []


# ---------- rebuild / 过滤 ----------


def test_rebuild_skips_low_quality() -> None:
    index = Bm25Index.rebuild(
        [
            _row("low-only", "起始玩家拿取八分解", low_quality=True),
            _row("normal", "完全無關的內容"),
        ]
    )
    assert index.search("起始玩家", 10, "game-1") == []
    assert [hit.chunk_id for hit in index.search("無關", 10, "game-1")] == ["normal"]


def test_rebuild_keeps_games_separate() -> None:
    index = Bm25Index.rebuild(
        [
            _row("a1", "起始玩家規則", game_id="game-a"),
            _row("b1", "起始玩家規則", game_id="game-b"),
        ]
    )
    assert [hit.chunk_id for hit in index.search("起始", 10, "game-a")] == ["a1"]
    assert [hit.chunk_id for hit in index.search("起始", 10, "game-b")] == ["b1"]
    assert index.search("起始", 10, "game-missing") == []


def test_rebuild_indexes_section_path_with_body() -> None:
    index = Bm25Index.rebuild([_row("a1", "正文裡沒有計分相關字", section_path="第八章 計分")])
    hits = index.search("計分", 10, "game-1")
    assert [hit.chunk_id for hit in hits] == ["a1"]


# ---------- search ----------


def test_search_filters_by_game() -> None:
    index = Bm25Index.rebuild(
        [
            _row("a1", "琥珀分數牌規則", game_id="game-a"),
            _row("b1", "琥珀分數牌規則", game_id="game-b"),
        ]
    )
    hits = index.search("琥珀", 10, "game-a")
    assert [hit.chunk_id for hit in hits] == ["a1"]
    assert all(hit.game_id == "game-a" for hit in hits)


def test_search_respects_limit() -> None:
    index = Bm25Index.rebuild(
        [_row(f"d{index}", f"規則文本內容 {index}") for index in range(5)]
    )
    assert len(index.search("規則", 2, "game-1")) == 2


def test_search_returns_empty_on_no_match() -> None:
    index = Bm25Index.rebuild([_row("a1", "起始玩家規則")])
    assert index.search("琥珀分數", 10, "game-1") == []


def test_search_prefers_rare_word_over_common_word() -> None:
    rows = [_row("target", "規則 琥珀分數牌")]
    rows.extend(_row(f"d{index}", f"普通規則文本內容 {index}") for index in range(8))
    index = Bm25Index.rebuild(rows)

    hits = index.search("規則 琥珀", 10, "game-1")
    assert hits
    assert hits[0].chunk_id == "target"


def test_search_tie_break_by_chunk_id() -> None:
    index = Bm25Index.rebuild(
        [
            _row("chunk-b", "完全相同的規則文本"),
            _row("chunk-a", "完全相同的規則文本"),
        ]
    )
    hits = index.search("規則", 10, "game-1")
    assert [hit.chunk_id for hit in hits] == ["chunk-a", "chunk-b"]


def test_search_empty_index_and_empty_tokens_return_empty() -> None:
    empty_index = Bm25Index.rebuild([])
    assert empty_index.search("規則", 5, "game-1") == []

    index = Bm25Index.rebuild([_row("a1", "規則文本")])
    assert index.search("，。！？", 5, "game-1") == []


def test_search_requires_non_empty_game_id() -> None:
    index = Bm25Index.rebuild([_row("a1", "規則文本")])
    with pytest.raises(ValueError):
        index.search("規則", 5, "")


# ---------- 写时复制 ----------


def test_rebuild_returns_new_snapshot_without_mutating_old() -> None:
    old = Bm25Index.rebuild([_row("old", "舊版本起始規則")])
    new = Bm25Index.rebuild([_row("new", "新版本計分規則")])

    assert [hit.chunk_id for hit in old.search("起始", 10, "game-1")] == ["old"]
    assert old.search("計分", 10, "game-1") == []
    assert [hit.chunk_id for hit in new.search("計分", 10, "game-1")] == ["new"]
    assert new.search("起始", 10, "game-1") == []


def test_search_during_rebuild_sees_consistent_snapshot() -> None:
    # 写时复制：新索引局部构建期间，读方永远看到完整旧版本；引用替换后看到完整新版本。
    current = Bm25Index.rebuild([_row("old", "舊版本起始規則")])
    in_progress = Bm25Index.rebuild(
        [_row("old", "舊版本起始規則"), _row("new", "新版本計分規則")]
    )

    assert [hit.chunk_id for hit in current.search("起始", 10, "game-1")] == ["old"]
    assert current.search("計分", 10, "game-1") == []

    current = in_progress  # 整体引用替换
    assert [hit.chunk_id for hit in current.search("計分", 10, "game-1")] == ["new"]
    assert [hit.chunk_id for hit in current.search("起始", 10, "game-1")] == ["old"]

"""评测批跑、存档快照与报告渲染测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app.evaluation.golden import load_golden_set
from app.evaluation.runner import (
    EvaluationError,
    comparable_key,
    evaluate,
    isolated_index_copy,
    render_report,
)
from app.retrieval.base import RouteResults, ScoredChunk
from tests.conftest import make_settings


def _chunk(chunk_id: str, text: str, score: float = 0.9) -> ScoredChunk:
    return ScoredChunk(
        chunk_id=chunk_id,
        score=score,
        text=text,
        game_id="game-1",
        section_path="第一章",
        page_start=1,
        page_end=1,
        source_file="a.pdf",
    )


def _scroll(chunk_id: str, text: str, low_quality: bool = False, checksum: str = "abc") -> dict:
    return {
        "id": chunk_id,
        "text": text,
        "low_quality": low_quality,
        "checksum": checksum,
        "game_id": "game-1",
    }


def _answerable(
    item_id: str,
    question: str,
    anchors: list[str],
    *,
    question_type: str = "fact",
    key_points: list[str] | None = None,
) -> dict:
    return {
        "id": item_id,
        "question": question,
        "question_type": question_type,
        "should_refuse": False,
        "evidence_anchors": anchors,
        "key_points": key_points if key_points is not None else ["要點"],
    }


def _refusal(item_id: str, question: str) -> dict:
    return {
        "id": item_id,
        "question": question,
        "question_type": "refusal",
        "should_refuse": True,
        "evidence_anchors": [],
        "key_points": [],
    }


class ScriptedRetriever:
    """按问题返回预设命中，模拟线上单路检索。"""

    def __init__(self, table: dict[str, list[ScoredChunk]]) -> None:
        self.table = table
        self.calls: list[tuple[str, int]] = []

    def retrieve(self, query: str, limit: int, *, game_id: str) -> RouteResults:
        self.calls.append((query, limit))
        return RouteResults(routes={"dense": list(self.table.get(query, []))[:limit]})


def _load(tmp_path: Path, items: list[dict]):
    path = tmp_path / "golden.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "game_id": "game-1",
                "game_name": "測試遊戲",
                "items": items,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return load_golden_set(path)


def _run(
    tmp_path: Path,
    items: list[dict],
    table: dict[str, list[ScoredChunk]],
    chunks: list[dict],
    *,
    settings=None,
    **kwargs,
):
    golden = _load(tmp_path, items)
    retriever = ScriptedRetriever(table)
    document = evaluate(
        golden,
        retriever,
        settings or make_settings(),
        chunks,
        available_game_ids=["game-1"],
        code_version={"revision": "abc1234", "dirty": False},
        generated_at="2026-12-16T00:00:00+00:00",
        **kwargs,
    )
    return document, retriever


def _three_question_case(tmp_path: Path):
    items = [
        _answerable("q01", "問題一", ["證據一"]),
        _answerable("q02", "問題二", ["證據二"]),
        _answerable("q03", "問題三", ["證據三"]),
        _refusal("q09", "問題九"),
    ]
    table = {
        "問題一": [_chunk("a1", "證據一 是答案", 0.9), _chunk("a2", "無關 1", 0.8)],
        "問題二": [
            _chunk("b1", "無關 2", 0.9),
            _chunk("b2", "無關 3", 0.8),
            _chunk("b3", "證據二 是答案", 0.7),
        ],
        "問題三": [
            *[_chunk(f"c{index}", f"無關 4{index}", 0.9 - index * 0.01) for index in range(1, 8)],
            _chunk("c8", "證據三 是答案", 0.1),
        ],
        "問題九": [_chunk("z1", "無關 5", 0.1)],
    }
    chunks = [
        _scroll("a1", "證據一 是答案"),
        _scroll("b3", "證據二 是答案"),
        _scroll("c8", "證據三 是答案"),
        _scroll("a2", "無關 1"),
        _scroll("z1", "無關 5", low_quality=True, checksum="def"),
    ]
    return items, table, chunks


def test_summary_matches_expected(tmp_path: Path) -> None:
    items, table, chunks = _three_question_case(tmp_path)

    document, _ = _run(tmp_path, items, table, chunks)

    summary = document["summary"]
    assert summary["items"] == 3
    assert summary["recall@1"] == pytest.approx(1 / 3)
    assert summary["recall@3"] == pytest.approx(2 / 3)
    assert summary["recall@5"] == pytest.approx(2 / 3)
    assert summary["mrr@5"] == pytest.approx((1 + 1 / 3 + 0) / 3)
    assert summary["refusal"]["correct_refusal"] == 1
    assert summary["refusal"]["correct_pass"] == 3
    assert summary["key_point_coverage"] is None
    assert summary["answered"] == 0
    assert summary["anchor_missing"] == 0


def test_details_record_rank_and_anchor_counts(tmp_path: Path) -> None:
    items = [_answerable("q01", "問題一", ["證據乙", "證據丁"])]
    table = {
        "問題一": [
            _chunk("n1", "無關甲", 0.9),
            _chunk("e1", "證據乙 在這裡", 0.8),
            _chunk("n2", "無關丙", 0.7),
            _chunk("e2", "證據丁 在這裡", 0.6),
        ]
    }
    chunks = [
        _scroll("e1", "證據乙 在這裡"),
        _scroll("e2", "證據丁 在這裡"),
        _scroll("n1", "無關甲"),
    ]

    document, _ = _run(tmp_path, items, table, chunks)

    detail = document["details"][0]
    assert detail["first_evidence_rank"] == 2
    assert detail["anchors_matched"] == 2
    assert detail["anchors_total"] == 2
    assert detail["best_score"] == pytest.approx(0.9)
    assert detail["predicted_refuse"] is False
    assert detail["top_hits"][0]["chunk_id"] == "n1"


def test_empty_retrieval_marks_zero(tmp_path: Path) -> None:
    items = [_answerable("q01", "問題一", ["證據一"])]
    chunks = [_scroll("a1", "證據一 是答案")]

    document, _ = _run(tmp_path, items, {"問題一": []}, chunks)

    detail = document["details"][0]
    assert detail["first_evidence_rank"] is None
    assert detail["top_hits"] == []
    assert document["summary"]["recall@5"] == 0.0
    assert document["summary"]["mrr@5"] == 0.0


def test_unmatched_anchors_abort_run(tmp_path: Path) -> None:
    items = [_answerable("q01", "問題一", ["索引裡沒有的句子"])]
    chunks = [_scroll("a1", "無關正文")]

    with pytest.raises(EvaluationError) as excinfo:
        _run(tmp_path, items, {}, chunks)

    assert "q01" in str(excinfo.value)


def test_allow_unmatched_excludes_from_denominator(tmp_path: Path) -> None:
    items = [
        _answerable("q01", "問題一", ["證據一"]),
        _answerable("q02", "問題二", ["索引裡沒有的句子"]),
    ]
    table = {"問題一": [_chunk("a1", "證據一 是答案", 0.9)], "問題二": [_chunk("b1", "無關", 0.9)]}
    chunks = [_scroll("a1", "證據一 是答案")]

    document, _ = _run(tmp_path, items, table, chunks, allow_unmatched=True)

    assert document["summary"]["items"] == 1
    assert document["summary"]["anchor_missing"] == 1
    assert document["details"][1]["anchor_missing"] is True
    assert document["details"][1]["first_evidence_rank"] is None


def test_missing_game_chunks_error_lists_available_ids(tmp_path: Path) -> None:
    items = [_answerable("q01", "問題一", ["證據一"])]
    golden = _load(tmp_path, items)

    with pytest.raises(EvaluationError) as excinfo:
        evaluate(
            golden,
            ScriptedRetriever({}),
            make_settings(),
            [],
            available_game_ids=["game-a", "game-b"],
        )

    message = str(excinfo.value)
    assert "game-a" in message and "game-b" in message


def _make_source(root: Path) -> Path:
    source = root / "data" / "qdrant"
    source.mkdir(parents=True)
    (source / "storage.sqlite").write_bytes(b"chunk-data")
    (source / "meta.json").write_text('{"count": 2}', encoding="utf-8")
    (source / ".lock").write_text("lock", encoding="utf-8")
    return source


def _digest(directory: Path) -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(directory.iterdir())
    }


def test_source_data_unmodified(tmp_path: Path) -> None:
    source = _make_source(tmp_path)
    before = _digest(source)

    with isolated_index_copy(source) as copy:
        assert (copy / "storage.sqlite").read_bytes() == b"chunk-data"
        assert not (copy / ".lock").exists()

    assert _digest(source) == before


def test_temp_dir_removed(tmp_path: Path) -> None:
    source = _make_source(tmp_path)

    with isolated_index_copy(source) as copy:
        temp_root = copy.parent
        assert copy.exists()

    assert not temp_root.exists()


def test_copy_failure_gives_readable_error(tmp_path: Path, monkeypatch) -> None:
    source = _make_source(tmp_path)

    def boom(*args, **kwargs):
        raise PermissionError("file is locked")

    monkeypatch.setattr("app.evaluation.runner.shutil.copytree", boom)

    with pytest.raises(EvaluationError) as excinfo:
        with isolated_index_copy(source):
            pass

    assert "停止服务" in str(excinfo.value)


def test_snapshot_fields_present(tmp_path: Path) -> None:
    items, table, chunks = _three_question_case(tmp_path)

    document, _ = _run(tmp_path, items, table, chunks)

    assert set(document) == {
        "snapshot",
        "comparable_key",
        "summary",
        "by_question_type",
        "details",
    }
    snapshot = document["snapshot"]
    assert set(snapshot["golden"]) == {
        "path",
        "checksum",
        "item_count",
        "answerable",
        "refusal",
        "schema_version",
    }
    assert set(snapshot["game"]) == {"game_id", "name"}
    assert set(snapshot["index"]) == {
        "source",
        "collection",
        "game_chunk_count",
        "low_quality_chunk_count",
        "document_checksums",
        "chunk_params",
        "chunk_params_source",
    }
    assert snapshot["index"]["game_chunk_count"] == len(chunks)
    assert snapshot["index"]["low_quality_chunk_count"] == 1
    assert snapshot["index"]["document_checksums"] == ["abc", "def"]
    assert set(snapshot["retrieval"]) == {
        "top_k",
        "candidate_limit",
        "similarity_threshold",
        "embedding_model",
        "routes",
        "rrf_dense_weight",
        "rrf_lexical_weight",
    }
    assert set(snapshot["code"]) == {"revision", "dirty"}
    assert snapshot["generated_at"] == "2026-12-16T00:00:00+00:00"
    assert document["comparable_key"]


def test_comparable_key_stable_across_runs(tmp_path: Path) -> None:
    items, table, chunks = _three_question_case(tmp_path)
    first, _ = _run(tmp_path, items, table, chunks)

    golden = _load(tmp_path, items)
    second = evaluate(
        golden,
        ScriptedRetriever(table),
        make_settings(),
        chunks,
        available_game_ids=["game-1"],
        code_version={"revision": "fff9999", "dirty": True},
        generated_at="2027-01-01T00:00:00+00:00",
    )

    assert comparable_key(first) == comparable_key(second)
    assert first["snapshot"]["generated_at"] != second["snapshot"]["generated_at"]


def test_comparable_key_changes_with_top_k(tmp_path: Path) -> None:
    items, table, chunks = _three_question_case(tmp_path)
    first, _ = _run(tmp_path, items, table, chunks)
    second, _ = _run(tmp_path, items, table, chunks, settings=make_settings(top_k=3))

    assert comparable_key(first) != comparable_key(second)


def test_code_revision_warns_without_changing_key(tmp_path: Path) -> None:
    items, table, chunks = _three_question_case(tmp_path)
    first, _ = _run(tmp_path, items, table, chunks)

    golden = _load(tmp_path, items)
    second = evaluate(
        golden,
        ScriptedRetriever(table),
        make_settings(),
        chunks,
        available_game_ids=["game-1"],
        code_version={"revision": "9999bbb", "dirty": False},
        generated_at="2026-12-16T00:00:00+00:00",
    )

    assert comparable_key(first) == comparable_key(second)
    report = render_report(second)
    assert "代码版本" in report
    assert "9999bbb" in report


def test_repeat_run_summary_identical(tmp_path: Path) -> None:
    items, table, chunks = _three_question_case(tmp_path)

    first, _ = _run(tmp_path, items, table, chunks)
    second, _ = _run(tmp_path, items, table, chunks)

    assert first["summary"] == second["summary"]
    assert [detail["first_evidence_rank"] for detail in first["details"]] == [
        detail["first_evidence_rank"] for detail in second["details"]
    ]


def test_report_contains_metric_table_and_misses(tmp_path: Path) -> None:
    items = [_answerable("q01", "問題一", ["證據一"]), _answerable("q02", "問題二", ["證據二"])]
    table = {
        "問題一": [_chunk("a1", "證據一 是答案", 0.9)],
        "問題二": [
            *[_chunk(f"b{index}", f"無關 {index}", 0.8 - index * 0.01) for index in range(1, 8)],
            _chunk("b8", "證據二 是答案", 0.2),
        ],
    }
    chunks = [_scroll("a1", "證據一 是答案"), _scroll("b8", "證據二 是答案")]

    document, _ = _run(tmp_path, items, table, chunks)

    report = render_report(document)
    assert "Recall@1" in report
    assert "未命中清单" in report
    assert "首条证据排名" in report
    assert "q02" in report
    assert "8" in report


def test_report_marks_missing_answers(tmp_path: Path) -> None:
    items = [_answerable("q01", "問題一", ["證據一"])]
    table = {"問題一": [_chunk("a1", "證據一 是答案", 0.9)]}
    chunks = [_scroll("a1", "證據一 是答案")]

    document, _ = _run(tmp_path, items, table, chunks)

    report = render_report(document)
    assert "要点覆盖率" in report
    assert "未采集" in report
    assert "不随代码变化" in report


def test_report_lists_unmatched_anchors(tmp_path: Path) -> None:
    items = [
        _answerable("q01", "問題一", ["證據一"]),
        _answerable("q02", "問題二", ["索引裡沒有的句子"]),
    ]
    table = {"問題一": [_chunk("a1", "證據一 是答案", 0.9)]}
    chunks = [_scroll("a1", "證據一 是答案")]

    document, _ = _run(tmp_path, items, table, chunks, allow_unmatched=True)

    report = render_report(document)
    assert "锚点未命中" in report
    assert "q02" in report


def test_report_group_metrics_mark_sample_size(tmp_path: Path) -> None:
    items = [
        _answerable("q01", "問題一", ["證據一"], question_type="count"),
        _answerable("q02", "問題二", ["證據二"], question_type="count"),
    ]
    table = {
        "問題一": [_chunk("a1", "證據一 是答案", 0.9)],
        "問題二": [_chunk("b1", "證據二 是答案", 0.9)],
    }
    chunks = [_scroll("a1", "證據一 是答案"), _scroll("b1", "證據二 是答案")]

    document, _ = _run(tmp_path, items, table, chunks)

    assert document["by_question_type"]["count"]["items"] == 2
    report = render_report(document)
    assert "题数" in report
    assert "仅供参考" in report


# ---------- retrieval-recall-uplift：路由/权重快照、dense 判定窗口、融合排名 ----------


class TwoRouteRetriever:
    """按问题返回 dense + lexical 两路预设命中。"""

    def __init__(
        self,
        dense_table: dict[str, list[ScoredChunk]],
        lexical_table: dict[str, list[ScoredChunk]] | None = None,
    ) -> None:
        self.dense_table = dense_table
        self.lexical_table = lexical_table or {}

    def retrieve(self, query: str, limit: int, *, game_id: str) -> RouteResults:
        return RouteResults(
            routes={
                "dense": list(self.dense_table.get(query, []))[:limit],
                "lexical": list(self.lexical_table.get(query, []))[:limit],
            }
        )


def _evaluate_with(tmp_path, items, retriever, chunks, *, settings=None, **kwargs):
    golden = _load(tmp_path, items)
    return evaluate(
        golden,
        retriever,
        settings or make_settings(),
        chunks,
        available_game_ids=["game-1"],
        code_version={"revision": "abc1234", "dirty": False},
        generated_at="2026-12-16T00:00:00+00:00",
        **kwargs,
    )


def test_snapshot_records_routes_and_weights(tmp_path: Path) -> None:
    items, table, chunks = _three_question_case(tmp_path)
    document, _ = _run(tmp_path, items, table, chunks)

    retrieval = document["snapshot"]["retrieval"]
    assert retrieval["routes"] == ["dense"]
    assert retrieval["rrf_dense_weight"] == 1.0
    assert retrieval["rrf_lexical_weight"] == 1.0

    two_route = TwoRouteRetriever(
        {"問題一": [_chunk("a1", "證據一 是答案", 0.9)]},
        {"問題一": [_chunk("l1", "字面命中", 2.0)]},
    )
    mixed = _evaluate_with(
        tmp_path,
        [_answerable("q01", "問題一", ["證據一"])],
        two_route,
        [_scroll("a1", "證據一 是答案"), _scroll("l1", "字面命中")],
    )
    assert mixed["snapshot"]["retrieval"]["routes"] == ["dense", "lexical"]


def test_refusal_uses_dense_raw_score(tmp_path: Path) -> None:
    items = [_refusal("q12", "無關問題")]
    dense = [
        _chunk("d0", "無關甲", 0.30),
        _chunk("d1", "無關乙", 0.29),
        _chunk("d2", "無關丙", 0.28),
        _chunk("d3", "無關丁", 0.27),
        _chunk("d4", "無關戊", 0.26),
        _chunk("d5", "窗外高分", 0.99),
    ]
    lexical = [_chunk("l1", "字面高分", 5.0)]
    retriever = TwoRouteRetriever({"無關問題": dense}, {"無關問題": lexical})
    settings = make_settings(similarity_threshold=0.39)

    document = _evaluate_with(tmp_path, items, retriever, [_scroll("l1", "字面高分")], settings=settings)

    detail = document["details"][0]
    assert detail["best_score"] == pytest.approx(0.30)
    assert detail["predicted_refuse"] is True
    assert document["summary"]["refusal"]["correct_refusal"] == 1


def test_rank_computed_on_fused_candidate_list(tmp_path: Path) -> None:
    # 证据块 e4 只在 lexical 路；RRF 同分按 chunk_id 排序后位于融合列表第 4。
    items = [_answerable("q01", "問題一", ["證據詞"])]
    dense = [_chunk("a1", "無關甲", 0.9), _chunk("d2", "無關乙", 0.8)]
    lexical = [
        _chunk("b1", "無關丙", 2.0),
        _chunk("e4", "證據詞 在這裡", 1.5),
    ]
    retriever = TwoRouteRetriever({"問題一": dense}, {"問題一": lexical})
    chunks = [
        _scroll("a1", "無關甲"),
        _scroll("d2", "無關乙"),
        _scroll("b1", "無關丙"),
        _scroll("e4", "證據詞 在這裡"),
    ]

    document = _evaluate_with(tmp_path, items, retriever, chunks)

    detail = document["details"][0]
    assert detail["first_evidence_rank"] == 4
    assert [hit["chunk_id"] for hit in detail["top_hits"]] == ["a1", "b1", "d2", "e4"]
    assert "e4" not in [hit.chunk_id for hit in dense]


def test_report_renders_routes_and_weights(tmp_path: Path) -> None:
    items = [_answerable("q01", "問題一", ["證據一"])]
    retriever = TwoRouteRetriever(
        {"問題一": [_chunk("a1", "證據一 是答案", 0.9)]},
        {"問題一": [_chunk("l1", "字面命中", 2.0)]},
    )
    document = _evaluate_with(
        tmp_path,
        items,
        retriever,
        [_scroll("a1", "證據一 是答案"), _scroll("l1", "字面命中")],
    )

    report = render_report(document)
    assert "lexical" in report
    assert "rrf_dense_weight" in report
    assert "rrf_lexical_weight" in report
    assert "1.0" in report


def test_comparable_key_changes_with_routes_and_weights(tmp_path: Path) -> None:
    items, table, chunks = _three_question_case(tmp_path)
    baseline, _ = _run(tmp_path, items, table, chunks)

    reweighted, _ = _run(
        tmp_path,
        items,
        table,
        chunks,
        settings=make_settings(rrf_lexical_weight=0.5),
    )
    assert comparable_key(baseline) != comparable_key(reweighted)

    golden = _load(tmp_path, [_answerable("q01", "問題一", ["證據一"])])
    dense_only = evaluate(
        golden,
        TwoRouteRetriever({"問題一": [_chunk("a1", "證據一 是答案", 0.9)]}),
        make_settings(),
        [_scroll("a1", "證據一 是答案")],
        available_game_ids=["game-1"],
        code_version={"revision": "abc1234", "dirty": False},
        generated_at="2026-12-16T00:00:00+00:00",
    )
    mixed = evaluate(
        golden,
        TwoRouteRetriever(
            {"問題一": [_chunk("a1", "證據一 是答案", 0.9)]},
            {"問題一": [_chunk("l1", "字面命中", 2.0)]},
        ),
        make_settings(),
        [_scroll("a1", "證據一 是答案"), _scroll("l1", "字面命中")],
        available_game_ids=["game-1"],
        code_version={"revision": "abc1234", "dirty": False},
        generated_at="2026-12-16T00:00:00+00:00",
    )
    assert comparable_key(dense_only) != comparable_key(mixed)

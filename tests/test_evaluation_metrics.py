"""检索、拒答与要点覆盖率指标测试。"""

from __future__ import annotations

import pytest

from app.evaluation.metrics import (
    best_score_within,
    first_evidence_rank,
    key_point_coverage,
    matched_anchors,
    mrr_at,
    predict_refuse,
    recall_at,
    refusal_confusion,
    retrieval_scores,
)
from tests.conftest import make_settings


def test_rank_one_scores() -> None:
    texts = ["證據甲在這裡", "無關正文"]

    assert first_evidence_rank(texts, ["證據甲"]) == 1
    assert recall_at(1, 1) == 1.0
    assert recall_at(1, 3) == 1.0
    assert recall_at(1, 5) == 1.0
    assert mrr_at(1, 5) == 1.0


def test_rank_three_scores() -> None:
    texts = ["無關甲", "無關乙", "證據丙在這裡"]

    assert first_evidence_rank(texts, ["證據丙"]) == 3
    assert recall_at(3, 1) == 0.0
    assert recall_at(3, 3) == 1.0
    assert recall_at(3, 5) == 1.0
    assert mrr_at(3, 5) == pytest.approx(1 / 3)


def test_rank_beyond_five_keeps_rank() -> None:
    texts = [f"無關 {index}" for index in range(1, 8)] + ["證據辛在這裡"]

    assert first_evidence_rank(texts, ["證據辛"]) == 8
    assert recall_at(8, 1) == 0.0
    assert recall_at(8, 3) == 0.0
    assert recall_at(8, 5) == 0.0
    assert mrr_at(8, 5) == 0.0


def test_multiple_anchors_take_best_rank_and_count() -> None:
    texts = ["無關甲", "證據乙在這裡", "無關丙", "證據丁在這裡"]

    assert first_evidence_rank(texts, ["證據丁", "證據乙"]) == 2
    assert matched_anchors(texts, ["證據丁", "證據乙"]) == 2
    assert recall_at(2, 3) == 1.0


def test_summary_is_arithmetic_mean() -> None:
    rows = [
        {"id": "q01", "first_evidence_rank": 1},
        {"id": "q02", "first_evidence_rank": 3},
        {"id": "q03", "first_evidence_rank": 6},
    ]

    scores = retrieval_scores(rows)

    assert scores["items"] == 3
    assert scores["recall@1"] == pytest.approx(1 / 3)
    assert scores["recall@3"] == pytest.approx(2 / 3)
    assert scores["recall@5"] == pytest.approx(2 / 3)
    assert scores["mrr@5"] == pytest.approx((1 + 1 / 3 + 0) / 3)


def test_empty_answerable_set_returns_null() -> None:
    scores = retrieval_scores([])

    assert scores["items"] == 0
    assert scores["recall@1"] is None
    assert scores["recall@3"] is None
    assert scores["recall@5"] is None
    assert scores["mrr@5"] is None


def test_confusion_all_correct() -> None:
    rows = [
        {"should_refuse": True, "best_score": 0.2},
        {"should_refuse": True, "best_score": 0.3},
        {"should_refuse": False, "best_score": 0.8},
        {"should_refuse": False, "best_score": 0.9},
    ]

    confusion = refusal_confusion(rows, threshold=0.45)

    assert confusion["correct_refusal"] == 2
    assert confusion["correct_pass"] == 2
    assert confusion["missed_refusal"] == 0
    assert confusion["false_refusal"] == 0
    assert confusion["missed_rate"] == 0.0
    assert confusion["false_rate"] == 0.0


def test_confusion_counts_missed_and_false_refusal_rates() -> None:
    rows = [
        {"should_refuse": True, "best_score": 0.2},
        {"should_refuse": True, "best_score": 0.6},
        {"should_refuse": False, "best_score": 0.7},
        {"should_refuse": False, "best_score": 0.1},
    ]

    confusion = refusal_confusion(rows, threshold=0.45)

    assert confusion["correct_refusal"] == 1
    assert confusion["missed_refusal"] == 1
    assert confusion["false_refusal"] == 1
    assert confusion["correct_pass"] == 1
    assert confusion["missed_rate"] == pytest.approx(0.5)
    assert confusion["false_rate"] == pytest.approx(0.5)


def test_confusion_threshold_from_settings() -> None:
    rows = [{"should_refuse": True, "best_score": 0.5}]
    low = make_settings(similarity_threshold=0.4)
    high = make_settings(similarity_threshold=0.6)

    assert predict_refuse(0.5, low.similarity_threshold) is False
    assert predict_refuse(0.5, high.similarity_threshold) is True
    assert refusal_confusion(rows, threshold=low.similarity_threshold)["missed_refusal"] == 1
    assert refusal_confusion(rows, threshold=high.similarity_threshold)["correct_refusal"] == 1


def test_refusal_uses_only_top_k() -> None:
    scores = [0.50, 0.40, 0.30, 0.20, 0.10, 0.05, 0.04, 0.99]

    best = best_score_within(scores, top_k=5)

    assert best == 0.50
    assert predict_refuse(best, threshold=0.60) is True


def test_coverage_all_points() -> None:
    coverage, missing = key_point_coverage(
        ["5 个工厂展示板块", "起始玩家标记"],
        "2 位玩家时放置 5 个工厂展示板块，并由起始玩家标记持有者先手。",
    )

    assert coverage == 1.0
    assert missing == []


def test_coverage_partial_points_lists_missing() -> None:
    coverage, missing = key_point_coverage(
        ["放置 5 个工厂展示板块", "起始玩家拿取标记"],
        "2 位玩家时放置 5 个工厂展示板块。",
    )

    assert coverage == 0.5
    assert missing == ["起始玩家拿取标记"]


def test_coverage_none_when_answer_missing() -> None:
    coverage, missing = key_point_coverage(["放置 5 个工厂展示板块"], None)

    assert coverage is None
    assert missing == []


def test_coverage_ignores_width_whitespace_and_case() -> None:
    coverage, missing = key_point_coverage(["ABC 磁磚"], "ａｂｃ磁磚")

    assert coverage == 1.0
    assert missing == []

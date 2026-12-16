"""评测指标：纯函数，不依赖 Qdrant 与模型。"""

from __future__ import annotations

from typing import Mapping, Sequence

from app.games import normalize_name


def first_evidence_rank(texts: Sequence[str], anchors: Sequence[str]) -> int | None:
    """按排序取回的切块文本，返回首条包含任一锚点的 1 起排名；无命中返回 None。"""
    needles = [needle for needle in (normalize_name(anchor) for anchor in anchors) if needle]
    if not needles:
        return None
    for rank, text in enumerate(texts, start=1):
        normalized = normalize_name(text)
        if any(needle in normalized for needle in needles):
            return rank
    return None


def matched_anchors(texts: Sequence[str], anchors: Sequence[str]) -> int:
    """返回在取回文本中出现过的锚点数量。"""
    normalized_texts = [normalize_name(text) for text in texts]
    matched = 0
    for anchor in anchors:
        needle = normalize_name(anchor)
        if needle and any(needle in text for text in normalized_texts):
            matched += 1
    return matched


def recall_at(rank: int | None, k: int) -> float:
    if rank is None or rank > k:
        return 0.0
    return 1.0


def mrr_at(rank: int | None, k: int) -> float:
    if rank is None or rank > k:
        return 0.0
    return 1.0 / rank


def retrieval_scores(rows: Sequence[Mapping[str, object]]) -> dict:
    """汇总检索指标；参与统计的题目为 0 时返回 None，不记为 0。"""
    ranks = [row.get("first_evidence_rank") for row in rows]
    count = len(ranks)
    if count == 0:
        return {"items": 0, "recall@1": None, "recall@3": None, "recall@5": None, "mrr@5": None}
    normalized = [rank if isinstance(rank, int) else None for rank in ranks]
    return {
        "items": count,
        "recall@1": sum(recall_at(rank, 1) for rank in normalized) / count,
        "recall@3": sum(recall_at(rank, 3) for rank in normalized) / count,
        "recall@5": sum(recall_at(rank, 5) for rank in normalized) / count,
        "mrr@5": sum(mrr_at(rank, 5) for rank in normalized) / count,
    }


def best_score_within(scores: Sequence[float], top_k: int) -> float:
    """只用前 top_k 条结果的最高分，与线上拒答判定口径一致。"""
    window = list(scores)[:top_k]
    return max(window) if window else 0.0


def predict_refuse(best_score: float, threshold: float) -> bool:
    return best_score < threshold


def refusal_confusion(
    rows: Sequence[Mapping[str, object]], threshold: float
) -> dict:
    """按检索层阈值判定统计四项计数与两个分类率。"""
    correct_refusal = missed_refusal = false_refusal = correct_pass = 0
    for row in rows:
        should_refuse = bool(row.get("should_refuse"))
        score = row.get("best_score")
        predicted = predict_refuse(float(score) if score is not None else 0.0, threshold)
        if should_refuse and predicted:
            correct_refusal += 1
        elif should_refuse:
            missed_refusal += 1
        elif predicted:
            false_refusal += 1
        else:
            correct_pass += 1

    refusal_total = correct_refusal + missed_refusal
    answerable_total = false_refusal + correct_pass
    total = refusal_total + answerable_total
    return {
        "correct_refusal": correct_refusal,
        "missed_refusal": missed_refusal,
        "false_refusal": false_refusal,
        "correct_pass": correct_pass,
        "missed_rate": missed_refusal / refusal_total if refusal_total else None,
        "false_rate": false_refusal / answerable_total if answerable_total else None,
        "accuracy": (correct_refusal + correct_pass) / total if total else None,
    }


def key_point_coverage(
    key_points: Sequence[str], answer: str | None
) -> tuple[float | None, list[str]]:
    """答案要点覆盖率；未提供答案返回 None 与空缺失清单，不以 0 代替。"""
    if answer is None:
        return None, []
    normalized_answer = normalize_name(answer)
    missing = [point for point in key_points if normalize_name(point) not in normalized_answer]
    return (len(key_points) - len(missing)) / len(key_points), missing

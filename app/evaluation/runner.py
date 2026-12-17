"""评测批跑编排：候选检索、指标汇总、存档快照与报告。"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from app.config import PROJECT_ROOT, Settings
from app.evaluation.golden import GoldenSet, check_anchors
from app.evaluation.metrics import (
    first_evidence_rank,
    key_point_coverage,
    matched_anchors,
    predict_refuse,
    refusal_confusion,
    retrieval_scores,
)
from app.retrieval.base import Retriever
from app.retrieval.fusion import fuse


class EvaluationError(RuntimeError):
    """评测无法继续，错误信息需可直接呈现给维护者。"""


@contextmanager
def isolated_index_copy(source: Path) -> Iterator[Path]:
    """把向量索引复制到临时目录后只读使用；结束后删除临时目录。"""
    source = Path(source)
    workdir = Path(tempfile.mkdtemp(prefix="bg-eval-"))
    target = workdir / "qdrant"
    try:
        shutil.copytree(source, target, ignore=shutil.ignore_patterns(".lock"))
    except OSError as exc:
        shutil.rmtree(workdir, ignore_errors=True)
        raise EvaluationError(
            f"复制向量索引失败：{source}（{exc}）。评测不直接读取项目 data/，"
            "请停止服务后重试。"
        ) from exc
    try:
        yield target
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def read_code_version(root: Path = PROJECT_ROOT) -> dict:
    """用 git 读取代码版本；不在仓库或 git 不可用时两字段均记 None，不失败。"""

    def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(args, cwd=root, capture_output=True, text=True, check=False)

    try:
        revision = _run(["git", "rev-parse", "--short", "HEAD"])
        status = _run(["git", "status", "--porcelain"])
    except OSError:
        return {"revision": None, "dirty": None}
    if revision.returncode != 0:
        return {"revision": None, "dirty": None}
    dirty = bool(status.stdout.strip()) if status.returncode == 0 else None
    return {"revision": revision.stdout.strip() or None, "dirty": dirty}


def evaluate(
    golden: GoldenSet,
    retriever: Retriever,
    settings: Settings,
    chunks: Sequence[Mapping[str, Any]],
    *,
    game_id: str | None = None,
    available_game_ids: Sequence[str] = (),
    answers: Mapping[str, str] | None = None,
    answers_path: str | None = None,
    candidate_limit: int = 20,
    allow_unmatched: bool = False,
    index_source: str = "data/qdrant",
    collection: str = "rule_chunks",
    code_version: Mapping[str, Any] | None = None,
    generated_at: str | None = None,
) -> dict:
    """按黄金集批跑：先核对锚点（未命中默认终止），再逐题检索并汇总。"""
    target_game_id = game_id or golden.game_id
    if not chunks:
        available = "、".join(sorted(set(available_game_ids))) or "（索引为空）"
        raise EvaluationError(
            f"索引中不存在游戏 {target_game_id} 的切块；库内实际存在的 game_id：{available}。"
            "请确认 --game-id 或先完成入库。"
        )

    anchor_check = check_anchors(golden, chunks)
    unmatched_ids = set(anchor_check.unmatched_item_ids)
    if unmatched_ids and not allow_unmatched:
        lines = [f"- {item_id}：{anchor}" for item_id, anchor in anchor_check.unmatched]
        raise EvaluationError(
            "以下证据锚点在索引中找不到，评测已终止"
            "（修正黄金集或改用 --allow-unmatched 放行）：\n" + "\n".join(lines)
        )

    low_quality_ids = {
        str(chunk.get("id", "")) for chunk in chunks if chunk.get("low_quality")
    }

    details: list[dict[str, Any]] = []
    observed_routes: set[str] = set()
    for item in golden.items:
        route_results = retriever.retrieve(
            item.question, candidate_limit, game_id=target_game_id
        )
        observed_routes.update(route_results.routes.keys())
        hits = fuse(
            route_results,
            candidate_limit,
            dense_weight=settings.rrf_dense_weight,
            lexical_weight=settings.rrf_lexical_weight,
        )
        texts = [hit.text for hit in hits]
        # 拒答判定只使用 dense 路自身排序前 top_k 的原始分窗口。
        best_score = route_results.dense_best(settings.top_k)
        excluded = item.id in unmatched_ids

        rank: int | None = None
        anchors_matched = 0
        coverage: float | None = None
        missing_points: list[str] = []
        if not item.should_refuse:
            if not excluded:
                rank = first_evidence_rank(texts, item.evidence_anchors)
                anchors_matched = matched_anchors(texts, item.evidence_anchors)
            answer = answers.get(item.id) if answers else None
            coverage, missing_points = key_point_coverage(item.key_points, answer)

        details.append(
            {
                "id": item.id,
                "question": item.question,
                "question_type": item.question_type,
                "should_refuse": item.should_refuse,
                "first_evidence_rank": rank,
                "anchors_matched": anchors_matched,
                "anchors_total": len(item.evidence_anchors),
                "anchor_missing": excluded,
                "best_score": round(best_score, 4),
                "predicted_refuse": predict_refuse(best_score, settings.similarity_threshold),
                "fallback_used": bool(hits)
                and all(hit.chunk_id in low_quality_ids for hit in hits),
                "key_point_coverage": coverage,
                "missing_key_points": missing_points,
                "top_hits": [
                    {
                        "chunk_id": hit.chunk_id,
                        "score": round(hit.score, 4),
                        "section_path": hit.section_path,
                        "page_start": hit.page_start,
                        "page_end": hit.page_end,
                    }
                    for hit in hits[: settings.top_k]
                ],
            }
        )

    counted = [
        detail
        for detail in details
        if not detail["should_refuse"] and not detail["anchor_missing"]
    ]
    summary: dict[str, Any] = dict(retrieval_scores(counted))
    summary["refusal"] = refusal_confusion(details, settings.similarity_threshold)
    covered = [
        detail["key_point_coverage"]
        for detail in details
        if not detail["should_refuse"] and detail["key_point_coverage"] is not None
    ]
    summary["key_point_coverage"] = sum(covered) / len(covered) if covered else None
    summary["answered"] = len(covered)
    summary["anchor_missing"] = len(unmatched_ids)

    by_question_type = {
        question_type: retrieval_scores(
            [detail for detail in counted if detail["question_type"] == question_type]
        )
        for question_type in sorted({detail["question_type"] for detail in counted})
    }

    snapshot = {
        "golden": {
            "path": golden.path,
            "checksum": golden.checksum,
            "item_count": golden.item_count,
            "answerable": golden.answerable,
            "refusal": golden.refusal,
            "schema_version": golden.schema_version,
        },
        "game": {
            "game_id": target_game_id,
            "name": golden.game_name if target_game_id == golden.game_id else None,
        },
        "index": {
            "source": index_source,
            "collection": collection,
            "game_chunk_count": len(chunks),
            "low_quality_chunk_count": len(low_quality_ids),
            "document_checksums": sorted(
                {str(chunk.get("checksum", "")) for chunk in chunks if chunk.get("checksum")}
            ),
            "chunk_params": {
                "chunk_target_tokens": settings.chunk_target_tokens,
                "chunk_max_tokens": settings.chunk_max_tokens,
                "chunk_min_tokens": settings.chunk_min_tokens,
                "chunk_overlap_ratio": settings.chunk_overlap_ratio,
                "low_quality_max_han": settings.low_quality_max_han,
            },
            "chunk_params_source": "current_settings",
        },
        "anchor_check": {
            "unmatched": [list(pair) for pair in anchor_check.unmatched],
            "duplicates": [list(pair) for pair in anchor_check.duplicates],
        },
        "retrieval": {
            "top_k": settings.top_k,
            "candidate_limit": candidate_limit,
            "similarity_threshold": settings.similarity_threshold,
            "embedding_model": Path(settings.embedding_model_path).name,
            "routes": sorted(observed_routes),
            "rrf_dense_weight": settings.rrf_dense_weight,
            "rrf_lexical_weight": settings.rrf_lexical_weight,
        },
        "answers": {
            "path": answers_path,
            "checksum": _file_checksum(answers_path),
            "answered_items": len(answers) if answers else 0,
            "collected_at": _file_mtime(answers_path),
        },
        "code": dict(code_version) if code_version is not None else read_code_version(),
        "generated_at": generated_at or datetime.now(timezone.utc).isoformat(),
    }

    document: dict[str, Any] = {
        "snapshot": snapshot,
        "comparable_key": "",
        "summary": summary,
        "by_question_type": by_question_type,
        "details": details,
    }
    document["comparable_key"] = comparable_key(document)
    return document


def comparable_key(document: Mapping[str, Any]) -> str:
    """快照去掉生成时间与代码版本后的规范化摘要，用于判断两份存档能否直接比较。"""
    snapshot = dict(document["snapshot"])
    snapshot.pop("generated_at", None)
    snapshot.pop("code", None)
    canonical = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:8]


def render_report(document: Mapping[str, Any]) -> str:
    """把存档渲染成 markdown 报告。"""
    snapshot = document["snapshot"]
    summary = document["summary"]
    golden = snapshot["golden"]
    index = snapshot["index"]
    retrieval = snapshot["retrieval"]
    answers = snapshot["answers"]
    code = snapshot["code"]
    refusal = summary["refusal"]
    params = index["chunk_params"]
    title = snapshot["game"]["name"] or snapshot["game"]["game_id"]

    lines = [
        f"# 检索评测报告：{title}",
        "",
        f"- 生成时间：{snapshot['generated_at']}",
        f"- 代码版本：{code.get('revision') or '未知'}（{_dirty_label(code.get('dirty'))}）",
        f"- 可比标识：`{document['comparable_key']}`",
        f"- 黄金集：{golden['path']}（{golden['checksum']}，{golden['item_count']} 题："
        f"可回答 {golden['answerable']} / 应拒答 {golden['refusal']}）",
        f"- 索引：{index['source']} / {index['collection']}，"
        f"切块 {index['game_chunk_count']}（低质量 {index['low_quality_chunk_count']}），"
        f"资料校验和 {'、'.join(index['document_checksums']) or '无'}",
        f"- 切块参数（来源：{index['chunk_params_source']}）："
        f"target {params['chunk_target_tokens']} / max {params['chunk_max_tokens']} / "
        f"min {params['chunk_min_tokens']} / overlap {params['chunk_overlap_ratio']} / "
        f"low_quality_max_han {params['low_quality_max_han']}",
        f"- 检索参数：top_k {retrieval['top_k']}，candidate_limit {retrieval['candidate_limit']}，"
        f"similarity_threshold {retrieval['similarity_threshold']}，"
        f"embedding {retrieval['embedding_model']}，routes {'/'.join(retrieval['routes'])}，"
        f"rrf_dense_weight {retrieval['rrf_dense_weight']}，"
        f"rrf_lexical_weight {retrieval['rrf_lexical_weight']}",
    ]
    if answers["path"]:
        lines.append(
            f"- 答案存档：{answers['path']}（{answers['answered_items']} 题，"
            f"采集时间 {answers['collected_at']}）"
        )
    else:
        lines.append("- 答案存档：未提供")
    lines.extend(
        [
            "",
            "> 代码版本不参与可比标识：与历史存档对比时若代码版本不同，需人工确认差异来源。",
            "",
            "## 总体指标（检索层）",
            "",
            "| 指标 | 数值 | 参与统计 |",
            "| --- | --- | --- |",
            f"| Recall@1 | {_fmt(summary['recall@1'])} | {summary['items']} 题 |",
            f"| Recall@3 | {_fmt(summary['recall@3'])} | {summary['items']} 题 |",
            f"| Recall@5 | {_fmt(summary['recall@5'])} | {summary['items']} 题 |",
            f"| MRR@5 | {_fmt(summary['mrr@5'])} | {summary['items']} 题 |",
            "",
            "## 答案要点覆盖率",
            "",
            "| 指标 | 数值 | 说明 |",
            "| --- | --- | --- |",
            f"| 要点覆盖率 | {_coverage_label(summary)} | "
            "答案来自固定存档，不随代码变化自动更新 |",
            f"| 已采集题数 | {summary['answered']} | 未采集的题目不计入平均，也不记为 0 |",
            "",
            "## 拒答判定（检索层）",
            "",
            "| 项 | 数量 |",
            "| --- | --- |",
            f"| 正确拒答 | {refusal['correct_refusal']} |",
            f"| 漏拒 | {refusal['missed_refusal']} |",
            f"| 误拒 | {refusal['false_refusal']} |",
            f"| 正确放行 | {refusal['correct_pass']} |",
            f"| 漏拒率 | {_fmt_rate(refusal['missed_rate'])} |",
            f"| 误拒率 | {_fmt_rate(refusal['false_rate'])} |",
            f"| 判定准确率 | {_fmt_rate(refusal['accuracy'])} |",
            "",
            f"> 判定规则：只用 dense 路自身前 {retrieval['top_k']} 条原始分的最高分与 "
            "similarity_threshold 比较，融合分与字面路分数不参与判定；"
            "生成层拒答（system prompt 兜底）不在本表内。",
            "",
            "## 按问法分组",
            "",
            "| 问法 | 题数 | Recall@1 | Recall@3 | Recall@5 | MRR@5 |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
    )
    for question_type, scores in document["by_question_type"].items():
        lines.append(
            f"| {question_type} | {scores['items']} | {_fmt(scores['recall@1'])} | "
            f"{_fmt(scores['recall@3'])} | {_fmt(scores['recall@5'])} | "
            f"{_fmt(scores['mrr@5'])} |"
        )
    if not document["by_question_type"]:
        lines.append("| 无有效样本 | 0 | - | - | - | - |")
    lines.extend(["", "样本量小，仅供参考。", ""])

    lines.extend(
        [
            "## 未命中清单（可回答题，证据未进入前 5）",
            "",
            "| 题目 | 问题 | 首条证据排名 | 命中锚点数 |",
            "| --- | --- | --- | --- |",
        ]
    )
    misses = [
        detail
        for detail in document["details"]
        if not detail["should_refuse"]
        and not detail["anchor_missing"]
        and (detail["first_evidence_rank"] is None or detail["first_evidence_rank"] > 5)
    ]
    for detail in misses:
        rank = detail["first_evidence_rank"]
        lines.append(
            f"| {detail['id']} | {detail['question']} | "
            f"{'未召回' if rank is None else rank} | "
            f"{detail['anchors_matched']}/{detail['anchors_total']} |"
        )
    if not misses:
        lines.append("| 无 | - | - | - |")
    lines.append("")

    lines.extend(
        [
            "## 要点未覆盖清单",
            "",
            "| 题目 | 未覆盖要点 |",
            "| --- | --- |",
        ]
    )
    uncovered = [detail for detail in document["details"] if detail["missing_key_points"]]
    for detail in uncovered:
        lines.append(f"| {detail['id']} | {'；'.join(detail['missing_key_points'])} |")
    if not uncovered:
        lines.append("| 无 | - |")
    lines.append("")

    lines.extend(["## 锚点未命中清单", "", "| 题目 | 锚点 |", "| --- | --- |"])
    for item_id, anchor in snapshot["anchor_check"]["unmatched"]:
        lines.append(f"| {item_id} | {anchor} |")
    if not snapshot["anchor_check"]["unmatched"]:
        lines.append("| 无 | - |")
    lines.append("")

    lines.extend(["## 锚点不唯一告警", "", "| 题目 | 锚点 |", "| --- | --- |"])
    for item_id, anchor in snapshot["anchor_check"]["duplicates"]:
        lines.append(f"| {item_id} | {anchor} |")
    if not snapshot["anchor_check"]["duplicates"]:
        lines.append("| 无 | - |")
    lines.append("")
    return "\n".join(lines)


def _fmt(value: float | None) -> str:
    return "无有效样本" if value is None else f"{value:.4f}"


def _fmt_rate(value: float | None) -> str:
    return "无有效样本" if value is None else f"{value:.1%}"


def _coverage_label(summary: Mapping[str, Any]) -> str:
    if summary["key_point_coverage"] is None:
        return "未采集"
    return f"{summary['key_point_coverage']:.4f}"


def _dirty_label(dirty: Any) -> str:
    if dirty is True:
        return "工作区有未提交改动"
    if dirty is False:
        return "工作区干净"
    return "工作区状态未知"


def _file_checksum(path: str | None) -> str | None:
    if not path:
        return None
    file_path = Path(path)
    if not file_path.is_file():
        return None
    return "sha256:" + hashlib.sha256(file_path.read_bytes()).hexdigest()


def _file_mtime(path: str | None) -> str | None:
    if not path:
        return None
    file_path = Path(path)
    if not file_path.is_file():
        return None
    return datetime.fromtimestamp(file_path.stat().st_mtime, tz=timezone.utc).isoformat()

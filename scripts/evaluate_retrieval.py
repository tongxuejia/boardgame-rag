"""按黄金集评测检索指标、拒答矩阵与答案要点覆盖。

把 `data/qdrant` 复制到临时目录后只读批跑，不改项目数据；运行前 MUST 无入库写入，
服务占用索引文件时复制会失败并提示停止服务后重试。

示例：

```powershell
# 只做锚点核对
.\.venv\Scripts\python.exe scripts\evaluate_retrieval.py --check-golden

# 完整批跑并落存档与报告
.\.venv\Scripts\python.exe scripts\evaluate_retrieval.py `
  --golden eval\golden\retrieval.json `
  --json eval\results\2026-12-16-carpe-diem.json `
  --report eval\evaluation-baseline.md
```
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import get_settings
from app.embedding import LocalEmbedder
from app.evaluation.golden import GoldenSetError, check_anchors, load_golden_set
from app.evaluation.runner import (
    EvaluationError,
    evaluate,
    isolated_index_copy,
    render_report,
)
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.lexical import Bm25Index
from app.storage.qdrant_store import COLLECTION_NAME, QdrantStore


def _resolve(path_value: str) -> Path:
    path = Path(path_value)
    return path if path.is_absolute() else ROOT / path


def _print_anchor_check(check, title: str) -> None:
    print(
        f"锚点核对（{title}）：未命中：{len(check.unmatched)}；"
        f"锚点不唯一：{len(check.duplicates)}"
    )
    for item_id, anchor in check.unmatched:
        print(f"  未命中 {item_id}：{anchor}")
    for item_id, anchor in check.duplicates:
        print(
            f"  告警「锚点不唯一」{item_id}：{anchor}"
            f"（命中 {check.counts[(item_id, anchor)]} 个切块）"
        )


def _fmt(value) -> str:
    return "无有效样本" if value is None else f"{value:.4f}"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="按黄金集评测检索指标、拒答矩阵与答案要点覆盖"
    )
    parser.add_argument("--golden", default="eval/golden/retrieval.json", help="黄金集 JSON 路径")
    parser.add_argument("--json", default=None, help="存档输出路径")
    parser.add_argument("--report", default=None, help="markdown 报告输出路径")
    parser.add_argument(
        "--answers", default=None, help="系统真实回答存档 JSON（题目 id -> 回答文本）"
    )
    parser.add_argument(
        "--candidate-limit",
        type=int,
        default=None,
        help="检索候选深度；缺省取配置 RETRIEVAL_CANDIDATE_LIMIT（默认 20），显式传参优先",
    )
    parser.add_argument("--game-id", default=None, help="覆盖黄金集里的 game_id")
    parser.add_argument(
        "--check-golden", action="store_true", help="只做锚点核对，不跑指标"
    )
    parser.add_argument(
        "--allow-unmatched",
        action="store_true",
        help="放行锚点未命中的题目，并从检索指标分母中剔除",
    )
    args = parser.parse_args()

    settings = get_settings()
    candidate_limit = (
        args.candidate_limit
        if args.candidate_limit is not None
        else settings.retrieval_candidate_limit
    )
    try:
        golden = load_golden_set(_resolve(args.golden))
    except GoldenSetError as exc:
        print(f"黄金集加载失败：{exc}")
        return 1

    answers = None
    if args.answers:
        answers_path = _resolve(args.answers)
        if not answers_path.is_file():
            print(f"答案存档不存在：{answers_path}")
            return 1
        answers = json.loads(answers_path.read_text(encoding="utf-8"))
        if not isinstance(answers, dict):
            print(f"答案存档必须是「题目 id -> 回答文本」对象：{answers_path}")
            return 1

    source = settings.qdrant_path
    if not source.is_dir():
        print(f"索引目录不存在：{source}，请先完成入库。")
        return 1
    try:
        index_source = source.relative_to(ROOT).as_posix()
    except ValueError:
        index_source = source.as_posix()

    try:
        with isolated_index_copy(source) as isolated:
            store = QdrantStore(isolated)
            try:
                everything = store.scroll_chunks(None)
                game_id = args.game_id or golden.game_id
                chunks = [row for row in everything if row["game_id"] == game_id]
                available = sorted({row["game_id"] for row in everything})

                if not chunks:
                    listed = "、".join(available) or "（索引为空）"
                    print(
                        f"索引中不存在游戏 {game_id} 的切块；库内实际存在的 game_id：{listed}。"
                    )
                    return 1

                if args.check_golden:
                    check = check_anchors(golden, chunks)
                    _print_anchor_check(check, f"{game_id}，{len(chunks)} 个切块")
                    return 0 if not check.unmatched else 1

                embedder = LocalEmbedder(settings.embedding_model_path)
                lexical_index = Bm25Index.rebuild(everything)
                retriever = HybridRetriever(
                    store,
                    embedder,
                    lexical_index,
                    candidate_limit=candidate_limit,
                    dense_weight=settings.rrf_dense_weight,
                    lexical_weight=settings.rrf_lexical_weight,
                )
                document = evaluate(
                    golden,
                    retriever,
                    settings,
                    chunks,
                    game_id=game_id,
                    available_game_ids=available,
                    answers=answers,
                    answers_path=args.answers,
                    candidate_limit=candidate_limit,
                    allow_unmatched=args.allow_unmatched,
                    index_source=index_source,
                    collection=COLLECTION_NAME,
                )
            finally:
                store.close()
    except EvaluationError as exc:
        print(f"评测终止：{exc}")
        return 1

    summary = document["summary"]
    refusal = summary["refusal"]
    print(f"黄金集：{document['snapshot']['golden']['path']}（{golden.item_count} 题）")
    print(f"可比标识：{document['comparable_key']}")
    print(
        f"可回答题 {summary['items']} 题：Recall@1={_fmt(summary['recall@1'])} "
        f"Recall@3={_fmt(summary['recall@3'])} Recall@5={_fmt(summary['recall@5'])} "
        f"MRR@5={_fmt(summary['mrr@5'])}"
    )
    print(
        f"拒答：正确拒答 {refusal['correct_refusal']}、漏拒 {refusal['missed_refusal']}、"
        f"误拒 {refusal['false_refusal']}、正确放行 {refusal['correct_pass']}"
    )
    print(
        f"要点覆盖率：{_fmt(summary['key_point_coverage']) if summary['answered'] else '未采集'}"
        f"（已采集 {summary['answered']} 题）；锚点未命中 {summary['anchor_missing']} 题"
    )

    if args.json:
        output = _resolve(args.json)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"存档已写入：{output}")
    if args.report:
        output = _resolve(args.report)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(render_report(document), encoding="utf-8")
        print(f"报告已写入：{output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

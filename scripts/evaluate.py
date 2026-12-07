"""小型评测：前 5 命中率、拒答准确率、页码准确率。

要求已完成真实入库（data/qdrant 中存在该游戏切块），且运行前停止服务，
因为 Qdrant 本地模式同一时间只允许一个进程访问。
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
from app.games import GameRepository
from app.retrieval.fusion import fuse
from app.retrieval.qdrant_retriever import QdrantRetriever
from app.storage.qdrant_store import QdrantStore


def _covers(chunk, page: int) -> bool:
    return chunk.page_start <= page <= chunk.page_end


def main() -> int:
    parser = argparse.ArgumentParser(description="按游戏评测检索命中与拒答")
    parser.add_argument("--game-id", default=None, help="要评测的游戏标识；仅一款游戏时可省略")
    args = parser.parse_args()

    settings = get_settings()
    dataset_path = ROOT / "eval" / "azul_eval.json"
    items = json.loads(dataset_path.read_text(encoding="utf-8"))

    game_id = args.game_id
    if not game_id:
        games = GameRepository(settings.sqlite_path).list_games()
        if len(games) != 1:
            print("存在多款游戏或目录为空，请使用 --game-id 指定要评测的游戏。")
            return 1
        game_id = games[0].game_id

    store = QdrantStore(settings.qdrant_path)
    embedder = LocalEmbedder(settings.embedding_model_path)
    retriever = QdrantRetriever(store, embedder)

    rows = []
    for item in items:
        route_results = retriever.retrieve(item["question"], settings.top_k, game_id=game_id)
        chunks = fuse(route_results, settings.top_k)
        best = max((chunk.score for chunk in chunks), default=0.0)
        predicted_refuse = best < settings.similarity_threshold
        refusal_ok = predicted_refuse == bool(item["should_refuse"])

        hit5 = None
        top1_page_ok = None
        if not item["should_refuse"]:
            hit5 = any(
                _covers(chunk, page) for chunk in chunks for page in item["evidence_pages"]
            )
            top1_page_ok = bool(chunks) and any(
                _covers(chunks[0], page) for page in item["evidence_pages"]
            )

        rows.append(
            {
                "id": item["id"],
                "question": item["question"],
                "should_refuse": item["should_refuse"],
                "predicted_refuse": predicted_refuse,
                "best_score": round(best, 4),
                "hit5": hit5,
                "top1_page_ok": top1_page_ok,
                "top1": {
                    "section_path": chunks[0].section_path,
                    "page_start": chunks[0].page_start,
                    "page_end": chunks[0].page_end,
                }
                if chunks
                else None,
            }
        )

    answerable = [row for row in rows if not row["should_refuse"]]
    summary = {
        "total": len(rows),
        "answerable": len(answerable),
        "hit5": round(sum(bool(row["hit5"]) for row in answerable) / len(answerable), 4)
        if answerable
        else 0.0,
        "refusal_accuracy": round(sum(bool(row["predicted_refuse"]) == row["should_refuse"] for row in rows) / len(rows), 4)
        if rows
        else 0.0,
        "page_accuracy": round(sum(bool(row["top1_page_ok"]) for row in answerable) / len(answerable), 4)
        if answerable
        else 0.0,
        "similarity_threshold": settings.similarity_threshold,
        "top_k": settings.top_k,
    }

    print(f"{'ID':<5}{'拒答':<6}{'最优分':<8}{'Top5命中':<9}{'页码命中':<9}问题")
    for row in rows:
        print(
            f"{row['id']:<5}"
            f"{('是' if row['predicted_refuse'] else '否'):<6}"
            f"{row['best_score']:<8}"
            f"{('-' if row['hit5'] is None else ('✓' if row['hit5'] else '✗')):<9}"
            f"{('-' if row['top1_page_ok'] is None else ('✓' if row['top1_page_ok'] else '✗')):<9}"
            f"{row['question']}"
        )

    print("\n汇总：")
    print(f"  题数：{summary['total']}（可回答 {summary['answerable']}）")
    print(f"  前 5 命中率：{summary['hit5']:.1%}")
    print(f"  拒答准确率：{summary['refusal_accuracy']:.1%}")
    print(f"  页码准确率：{summary['page_accuracy']:.1%}")

    output = ROOT / "eval" / "results.json"
    output.write_text(
        json.dumps({"summary": summary, "details": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\n明细已写入：{output}")
    store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

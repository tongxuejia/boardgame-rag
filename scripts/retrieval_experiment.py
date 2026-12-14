"""离线检索对比实验：原始查询 / 归一化查询 / 双路融合。

复制 `data/qdrant` 到临时目录后独立建服务，避免与运行中的服务争用本地锁。
不修改项目数据，只读取。

示例：

```powershell
.\.venv\Scripts\python.exe scripts\retrieval_experiment.py `
  --game-id 37d613f8caa94543946ee33038739bbb `
  --raw "如果有4个玩家，每个玩家的起始资源是什么" `
  --top-k 5 8 `
  --json eval\retrieval-experiment.json
```
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import Settings
from app.retrieval.base import RouteResults, ScoredChunk
from app.retrieval.fusion import fuse
from app.services import build_services


def normalize_query(text: str) -> str:
    """把「N个/位/名玩家」统一成「N人」。"""
    return re.sub(r"(\d+)\s*[个位名]\s*玩家", r"\1人", text)


def _describe(chunk: ScoredChunk, needle: str) -> dict:
    return {
        "chunk_id": chunk.chunk_id,
        "score": round(chunk.score, 4),
        "pages": [chunk.page_start, chunk.page_end],
        "section_path": chunk.section_path,
        "hit": needle in chunk.text,
    }


def _run(label: str, route_results: RouteResults, limit: int, needle: str) -> dict:
    chunks = fuse(route_results, limit)
    rows = [_describe(chunk, needle) for chunk in chunks]
    best_dense = max(
        (hit.score for hits in route_results.routes.values() for hit in hits), default=0.0
    )
    hit_rank = next((rank for rank, row in enumerate(rows, start=1) if row["hit"]), None)
    return {
        "group": label,
        "top_k": limit,
        "best_dense_score": round(best_dense, 4),
        "hit_rank": hit_rank,
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="离线检索三组输入对比")
    parser.add_argument("--game-id", required=True)
    parser.add_argument("--raw", required=True, help="原始查询")
    parser.add_argument("--top-k", type=int, nargs="+", default=[5, 8])
    parser.add_argument("--needle", default="分數牌", help="用于判定目标切块的关键词")
    parser.add_argument("--drop-chunk", nargs="*", default=[], help="模拟切块质量过滤：删掉这些切块")
    parser.add_argument("--json", default=None, help="把明细写入该 JSON 文件")
    parser.add_argument("--keep-temp", action="store_true")
    args = parser.parse_args()

    workdir = Path(tempfile.mkdtemp(prefix="bg-experiment-"))
    shutil.copytree(
        ROOT / "data" / "qdrant", workdir / "qdrant", ignore=shutil.ignore_patterns(".lock")
    )

    settings = Settings(data_dir=workdir)
    services = build_services(settings)
    retriever = services.retriever
    store = retriever._store

    if args.drop_chunk:
        store._client.delete(
            collection_name=store._collection, points_selector=list(args.drop_chunk), wait=True
        )

    normalized = normalize_query(args.raw)
    records = []
    for limit in args.top_k:
        raw_routes = retriever.retrieve(args.raw, limit, game_id=args.game_id)
        norm_routes = retriever.retrieve(normalized, limit, game_id=args.game_id)
        for record in (
            _run("G1_raw", raw_routes, limit, args.needle),
            _run("G2_normalized", norm_routes, limit, args.needle),
            _run(
                "G3_fused_rrf",
                RouteResults(
                    routes={
                        "dense_raw": raw_routes.routes["dense"],
                        "dense_normalized": norm_routes.routes["dense"],
                    }
                ),
                limit,
                args.needle,
            ),
        ):
            records.append(
                {
                    "raw": args.raw,
                    "normalized": normalized,
                    "normalization_applied": normalized != args.raw,
                    "dropped_chunks": list(args.drop_chunk),
                    **record,
                }
            )

    print(f"raw={args.raw!r} normalized={normalized!r} needle={args.needle!r}")
    if args.drop_chunk:
        print(f"dropped={args.drop_chunk}")
    for record in records:
        print(
            f"\n=== {record['group']} top_k={record['top_k']} "
            f"best_dense={record['best_dense_score']} 目标切块排名={record['hit_rank']}"
        )
        for rank, row in enumerate(record["rows"], start=1):
            mark = " <== 目标" if row["hit"] else ""
            print(
                f"  {rank}. {row['score']:.4f} p{row['pages'][0]}-{row['pages'][1]} "
                f"{row['section_path'][:28]!r}{mark}"
            )

    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n明细已写入：{out}")

    store.close()
    if not args.keep_temp:
        shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

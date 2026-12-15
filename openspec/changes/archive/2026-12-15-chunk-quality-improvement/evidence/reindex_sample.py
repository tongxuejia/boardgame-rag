"""change chunk-quality-improvement 的集成验证脚本（隔离数据目录重新入库 12 页样本）。

在系统临时目录重新解析《活在当下》12 页合并 PDF、按新规则切块并写入临时 Qdrant，
统计切块构成与低质量标记，再用真实 embedding 做改造后的检索排名对比。
不读写项目 `data/` 下的 qdrant 与 sqlite，结束后删除临时目录。

```powershell
.\.venv\Scripts\python.exe openspec\changes\chunk-quality-improvement\evidence\reindex_sample.py
```

改造前基线用 `scripts/retrieval_experiment.py`（复制项目 `data/qdrant`）跑同一条问法。
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from app.config import Settings
from app.embedding import LocalEmbedder
from app.games import document_id_for
from app.ingestion.indexer import DocumentIndexer
from app.retrieval.base import RouteResults
from app.retrieval.fusion import fuse
from app.retrieval.qdrant_retriever import QdrantRetriever
from app.storage.qdrant_store import QdrantStore

GAME_ID = "37d613f8caa94543946ee33038739bbb"
CHECKSUM = "4903ec8561f162eb1c0c28c0123521a5e340d59b148e5e68dd3e88838f2c14d0"
PDF = ROOT / "data" / "origins" / GAME_ID / f"{CHECKSUM}.pdf"
QUESTION = "如果有4个玩家，每个玩家的起始资源是什么"
NEEDLE = "分數牌"
HAN = re.compile(r"[\u4e00-\u9fff]")


def han(text: str) -> int:
    return len(HAN.findall(text))


def normalize(text: str) -> str:
    return re.sub(r"(\d+)\s*[个位名]\s*玩家", r"\1人", text)


def rows(route_results: RouteResults, limit: int, flags: dict[str, bool]) -> list[dict]:
    out = []
    for rank, chunk in enumerate(fuse(route_results, limit), start=1):
        out.append(
            {
                "rank": rank,
                "chunk_id": chunk.chunk_id,
                "score": round(chunk.score, 4),
                "pages": [chunk.page_start, chunk.page_end],
                "section_path": chunk.section_path,
                "han": han(chunk.text),
                "low_quality": flags.get(chunk.chunk_id),
                "hit": NEEDLE in chunk.text,
            }
        )
    return out


def main() -> int:
    workdir = Path(tempfile.mkdtemp(prefix="bg-chunk-quality-"))
    settings = Settings(data_dir=workdir)
    settings.data_dir.mkdir(parents=True, exist_ok=True)

    embedder = LocalEmbedder(settings.embedding_model_path)
    store = QdrantStore(settings.qdrant_path)
    store.ensure_collection(embedder.dimension)
    indexer = DocumentIndexer(settings, store, embedder)

    chunks = indexer.build(PDF, CHECKSUM, GAME_ID)
    written = indexer.write(
        chunks,
        CHECKSUM,
        f"origins/{GAME_ID}/{CHECKSUM}.pdf",
        GAME_ID,
        document_id_for(GAME_ID, CHECKSUM),
    )
    flags = {chunk.chunk_id: chunk.low_quality for chunk in chunks}

    short = [chunk for chunk in chunks if han(chunk.text) < 80]
    low = [chunk for chunk in chunks if chunk.low_quality]
    print(f"workdir={workdir}")
    print(f"chunks={len(chunks)} written={written} low_quality={len(low)} han_lt_80={len(short)}")
    for chunk in low:
        print(
            f"  LOW {chunk.chunk_id} p{chunk.page_start}-{chunk.page_end} "
            f"han={han(chunk.text)} path={chunk.section_path!r} text={chunk.text[:40]!r}"
        )

    # 回归：配件清单块与第 8 页 47 字计分说明仍被索引且未被标记为低质量
    checks = []
    for needle in ("150張牌", "按旗幟紀錄表的排名行動"):
        matches = [chunk for chunk in chunks if needle in chunk.text]
        print(f"CHECK {needle!r} matched={len(matches)}")
        for chunk in matches:
            print(
                f"  chunk={chunk.chunk_id} p{chunk.page_start}-{chunk.page_end} "
                f"han={han(chunk.text)} low_quality={chunk.low_quality} "
                f"path={chunk.section_path!r}"
            )
        checks.append(
            {
                "needle": needle,
                "matched": len(matches),
                "chunks": [
                    {
                        "chunk_id": chunk.chunk_id,
                        "pages": [chunk.page_start, chunk.page_end],
                        "han": han(chunk.text),
                        "low_quality": chunk.low_quality,
                        "section_path": chunk.section_path,
                    }
                    for chunk in matches
                ],
            }
        )

    retriever = QdrantRetriever(store, embedder)
    normalized = normalize(QUESTION)
    records = []
    for limit in (5, 8):
        raw_routes = retriever.retrieve(QUESTION, limit, game_id=GAME_ID)
        norm_routes = retriever.retrieve(normalized, limit, game_id=GAME_ID)
        fused_routes = RouteResults(
            routes={
                "dense_raw": raw_routes.routes["dense"],
                "dense_normalized": norm_routes.routes["dense"],
            }
        )
        for group, route_results in (
            ("G1_raw", raw_routes),
            ("G2_normalized", norm_routes),
            ("G3_fused_rrf", fused_routes),
        ):
            record_rows = rows(route_results, limit, flags)
            hit_rank = next((row["rank"] for row in record_rows if row["hit"]), None)
            records.append(
                {
                    "group": group,
                    "top_k": limit,
                    "best_dense_score": round(route_results.best_score(), 4),
                    "hit_rank": hit_rank,
                    "rows": record_rows,
                }
            )

    for record in records:
        print(
            f"\n=== {record['group']} top_k={record['top_k']} "
            f"best_dense={record['best_dense_score']} 目标切块排名={record['hit_rank']}"
        )
        for row in record["rows"]:
            mark = " <== 目标" if row["hit"] else ""
            low_mark = " [low]" if row["low_quality"] else ""
            print(
                f"  {row['rank']}. {row['score']:.4f} p{row['pages'][0]}-{row['pages'][1]} "
                f"han={row['han']} {row['section_path'][:28]!r}{low_mark}{mark}"
            )

    out = ROOT / "eval" / "retrieval-experiment-20261214-chunk-quality.json"
    out.write_text(
        json.dumps(
            {
                "change": "chunk-quality-improvement",
                "game_id": GAME_ID,
                "raw": QUESTION,
                "normalized": normalized,
                "chunks": len(chunks),
                "low_quality_chunks": len(low),
                "han_lt_80": len(short),
                "regression_checks": checks,
                "records": records,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\n明细已写入：{out}")

    store.close()
    shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

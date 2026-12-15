"""只读导出某份资料的章节树与切块构成，用于人工核对切块质量与短节合并结果。

只做「解析 → 章节树 → 切块」，不写 Qdrant、不改 `data/`，也不需要 embedding 模型。

```powershell
# 直接指定 PDF（多图上传的合并 PDF 在 data\origins\{game_id}\{checksum}.pdf）
.\.venv\Scripts\python.exe scripts\dump_chunks.py --pdf data\origins\37d613f8caa94543946ee33038739bbb\4903ec85....pdf

# 或给游戏目录 / 游戏名下的唯一 PDF
.\.venv\Scripts\python.exe scripts\dump_chunks.py --pdf data\origins\37d613f8caa94543946ee33038739bbb

# 只看包含关键词的切块
.\.venv\Scripts\python.exe scripts\dump_chunks.py --pdf <path> --needle 計分階段
```

输出两段：`章节树（合并前）` 给出每个章节自身正文的汉字数，`切块（合并后）` 给出最终切块。
短节合并的验证方式是：在章节树里挑一个汉字数低于 `CHUNK_MIN_TOKENS` 的非根级短节，
确认切块列表里不再有它的 `section_path`，且它的正文出现在「上一个达标兄弟节」或父节的切块 text 中。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import get_settings
from app.ingestion.chunker import _section_tokens, split_sections
from app.ingestion.parser import parse_document
from app.ingestion.sections import build_section_tree, flatten

HAN = re.compile(r"[\u4e00-\u9fff]")
PREVIEW = 36


def _han(text: str) -> int:
    return len(HAN.findall(text))


def _resolve_pdf(value: str) -> Path:
    path = Path(value)
    if path.is_dir():
        pdfs = sorted(path.glob("*.pdf"))
        if not pdfs:
            raise SystemExit(f"目录下没有 PDF：{path}")
        return pdfs[0]
    if not path.exists():
        raise SystemExit(f"文件不存在：{path}")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description="只读导出章节树与切块构成")
    parser.add_argument("--pdf", required=True, help="PDF 路径，或含 PDF 的资料目录")
    parser.add_argument("--needle", action="append", default=[], help="只标记包含该关键词的切块，可重复")
    args = parser.parse_args()

    settings = get_settings()
    pdf = _resolve_pdf(args.pdf)
    document = parse_document(pdf, cache_home=settings.pdx_cache_home)
    tree = build_section_tree(document)

    print(f"文件：{pdf}")
    print(f"页数：{document.page_count}　CHUNK_MIN_TOKENS={settings.chunk_min_tokens}　"
          f"LOW_QUALITY_MAX_HAN={settings.low_quality_max_han}")
    print("\n== 章节树（合并前，汉字数为章节自身正文，不含子节）==")
    for section in flatten(tree):
        flag = "  <-- 低于下限" if _section_tokens(section) < settings.chunk_min_tokens else ""
        parent = section.parent_path or "(根级)"
        print(f"  {_section_tokens(section):>5}  {section.path!r}  父={parent!r}{flag}")

    chunks = split_sections(
        tree,
        game_id="inspect",
        checksum="0" * 64,
        max_tokens=settings.chunk_max_tokens,
        min_tokens=settings.chunk_min_tokens,
        target_tokens=settings.chunk_target_tokens,
        overlap_ratio=settings.chunk_overlap_ratio,
        low_quality_max_han=settings.low_quality_max_han,
    )

    print(f"\n== 切块（合并后，共 {len(chunks)} 块）==")
    for chunk in chunks:
        marks = []
        if chunk.low_quality:
            marks.append("LOW")
        for needle in args.needle:
            if needle in chunk.text:
                marks.append(f"含{needle}")
        mark = f"  [{' / '.join(marks)}]" if marks else ""
        preview = chunk.text.replace("\n", " ")[:PREVIEW]
        print(
            f"  #{chunk.index:<3} p{chunk.page_start}-{chunk.page_end} "
            f"汉字={_han(chunk.text):<4} {chunk.section_path!r}{mark}\n"
            f"       {preview!r}"
        )

    section_han = sum(_han(region.text) for section in flatten(tree) for region in section.regions)
    chunk_han = sum(_han(chunk.text) for chunk in chunks)
    print(f"\n汉字合计：章节正文 {section_han} / 切块 {chunk_han}（差额来自超长块的重叠复制）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

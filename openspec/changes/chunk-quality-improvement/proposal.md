# Proposal

## Why

《活在当下》12 页样本切成 48 块，其中一个 33 字的图注噪声切块与真正的答案切块共用章节路径，占掉 `top_k=5` 的一个上下文名额，导致「如果有4个玩家，每个玩家的起始资源是什么」被拒答（`best_dense=0.5327` 高于阈值 0.39，不是阈值问题）。同一份资料还有 15 个切块不足 80 字、配件清单项被误判为标题产生无语义章节路径。离线实验（`eval/retrieval-experiments.md`）的结论是切块质量是当前最大的单一因素，优先级高于查询归一化、提高 `top_k` 与多路融合。对应 backlog `BL-013`（并入 `BL-004`、`BL-011`）。

## What Changes

- 切块时把「不含标题区域 + 含图片区域 + 有效汉字数低于可配置阈值（默认 20）」的切块标记为低质量，写入切块 payload；切块本身 MUST NOT 被丢弃。
- 检索时在向量查询条件里排除低质量切块，被排除的切块不占用返回名额；库内没有该标记的既有切块不受影响；排除后没有任何候选时回退返回该游戏的低质量切块，不返回空结果。
- 过短章节（低于配置下限）先按现有规则合并同父相邻的连续短节，剩余孤立短节并入同父的上一个长度达到下限的兄弟节，没有这样的兄弟节时并入父节，两者都没有时保持独立；根级章节不与其他章节合并。
- 标题候选中以数量表达开头（阿拉伯数字紧跟物件量词，可带前导 `+`）或以句末标点结尾的，视为清单项或正文，MUST NOT 生成章节。
- 新增配置项：低质量判定的有效汉字阈值 `LOW_QUALITY_MAX_HAN`，默认 20。
- 本期不实现「有效汉字 < 10」长度兜底，只做版面结构判定；该偏差与理由见 `design.md` 决策 1，并记入 `openspec/backlog.md` 的 BL-015。
- 规格同步：`document-ingestion` 中「不同章节 MUST NOT 合并」补充短节合并的例外说明，「过短章节合并」覆盖孤立短节。
- 既有资料需要重新入库一次才会带上低质量标记与新的切块构成。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `document-ingestion`：低质量切块标记、过短章节并入兄弟节或父节、清单项不生成章节、章节不合并的例外说明。
- `rule-retrieval`：检索时排除低质量切块。

## Impact

- 代码：`app/ingestion/chunker.py`、`app/ingestion/sections.py`、`app/ingestion/indexer.py`、`app/storage/qdrant_store.py`、`app/config.py`。
- 配置：新增低质量有效汉字阈值 `LOW_QUALITY_MAX_HAN`（默认 20），同步 `.env.example` 与 README。
- 数据：既有资料需重新入库一次；未重新入库的切块没有低质量标记，仍可被检索。
- 测试：`tests/test_ingestion_structure.py`、`tests/test_retrieval.py`、`tests/test_qdrant_store.py`、`tests/test_config.py`。
- 证据：隔离数据目录重新入库 12 页样本的前后切块数、低质量块数与排名对比，追加到 `eval/retrieval-experiments.md`。

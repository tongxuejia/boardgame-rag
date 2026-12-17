# Proposal

> 所属模块：规则检索
> 迭代：2026-12 检索质量迭代（接续 `retrieval-evaluation-baseline`，仓库无 tag，按年月 + 主题标识）
> 评审人：维护者（本仓库无独立评审人机制）

## Why

基线存档里唯一未进前 5 的可回答题是 q06「起始玩家會拿取多少分的分數牌？」：目标切块在候选深度内排第 10（存档记录的 dense 最高分 0.7141 属于前 5 名中的其他切块，目标切块自身相似度 0.5909），前 9 名全被「得分牌 / 計分」章节占满。根因是稠密向量分不开「分數牌」与「得分牌」这对近形异义词，而答案句又埋在一个 405 汉字的混杂切块里被稀释，语义向量既拿不到字面差异，也拿不到短句权重。

这类问题正是 `BL-012` 记录的失败模式（当时观测到「N个玩家」把答案块挤出前 5，并因此对多路融合下过「不要引入 RRF」的结论）；但那条结论是在脏块未删、48 块切块上测的，且没把融合分数与阈值判定口径分开。切块质量已由 `chunk-quality-improvement` 修复，评测底座已由 `retrieval-evaluation-baseline` 建好（可比标识 `07aa0c3d`），现在具备重新评估多路融合的条件。同时 `BL-001`（Top-1 不够靠前）与 `BL-019`（阈值扫描）都需要一个比纯稠密更强的排序候选集合。

## What Changes

- 新增字面检索路：`app/retrieval/lexical.py` 提供标准库实现的中文 BM25 索引，中文连续片段按二字组切词、长度 1 按单字、字母与数字按连续串切词并折叠大小写，切词前做 NFKC 归一化；索引文本与稠密路一致（章节路径 + 正文），字面索引硬排除低质量切块且不提供低质量回退。
- 词法索引随资料变化保持一致：启动时按库内切块全量构建；入库成功与删除资料后以写时复制方式全量重建，重建成功后 MUST 与向量库内容一致；重建失败保留上一完整版本继续服务、记录完整错误，不回滚已提交的资料主操作，下一次成功重建或重启后恢复一致。
- 新增混合检索：`app/retrieval/hybrid.py` 的 `HybridRetriever` 同时返回 `dense` 与 `lexical` 两路候选（每路候选深度默认 20），复用既有 `app/retrieval/fusion.py` 的 RRF（`RRF_K=60`）融合，输出前 `top_k`；权重为 0 的路由在融合前排除，同分时按切块标识升序确定次序。
- **内部契约变更（非对外 BREAKING）**：融合后分数不再是相似度量级（RRF 约为 0.01–0.03），因此检索层拒答判定改用 dense 路自身排序前 `top_k` 条窗口内的原始相似度最高分（窗口与融合列表组成无关），`answer.py` 与评测 runner 同步；**拒答判定口径与基线完全一致**（单路时全量 max 与该窗口 max 等价），但融合后的展示排序与候选深度按本期目标变化。HTTP/SSE 不输出检索分数，对外字段契约不变。
- 字面路为增强路由：其检索抛异常时记日志并退化为 dense 单路完成问答，不向用户返回检索服务错误；dense 路自身失败沿用现有错误处理。
- 评分参数进配置：`rrf_dense_weight`、`rrf_lexical_weight` 默认 1.0（有限非负数），`retrieval_candidate_limit` 默认 20（正整数且 MUST ≥ `top_k`），非法配置启动失败并报字段名；三个参数写入存档快照与报告，保证调参与对比可复现。
- 评测侧适配：`scripts/evaluate_retrieval.py` 装配混合检索，`--candidate-limit` 缺省取 `settings.retrieval_candidate_limit`（显式传参优先）；快照的 `routes` 记录实际路由集合、新增两个权重字段，拒答矩阵改用 dense 前 `top_k` 窗口原始分；排名与 Recall/MRR 改在融合后按候选深度截断的列表上计算；生成一份新存档与报告。新旧存档因 routes/权重不同必然 key 不同，报告层面标注「不可直接比较」；逐题排名对照是本 change 显式约定的一次性回归核对，不改变可比性规则。
- 明确不做：reranker（`BL-001` 仍待处理，先看混合召回能把候选质量抬到哪）、查询改写与同义归一化、阈值调整（`BL-019` 仍待处理）、切块规则调整、多游戏黄金集（`BL-018`）。

## 范围边界

本期只做「增加字面召回并融合」：

1. BM25 字面路（分词、索引、按游戏隔离、未确定游戏不检索、低质量硬排除、候选深度、空库/空查询边界、故障降级）。
2. 两路 RRF 融合与权重（含零权重排除、同分确定性、零权重回退等价单路），输出前 `top_k`。
3. 拒答判定口径与融合分数解耦（用 dense 路前 `top_k` 窗口原始分）。
4. 评测脚本、快照、报告与指标口径适配，并产出新基线存档。
5. 入库/删除后的词法索引重建与失败语义。

不在本期：

- bge-reranker 重排（`BL-001`），也不引入第三路。
- 查询归一化 / 同义词（「分數牌」→「得分牌」这类改写），理由同 `BL-012`：赌主流写法。
- 阈值重定（`BL-019`）：本期不改 `similarity_threshold`，只保证判定口径不变。
- 切块参数与低质量规则调整：索引内容不变，不改入库行为。
- 多游戏黄金集（`BL-018`）：仍只在《活在当下》19 题上验收。
- 删除游戏流程（项目既定暂不实现）。

## 前置依赖

- 已入库索引 `data/qdrant`（基线快照：《活在当下》39 块，低质量 1 块，1 份资料）与基线存档 `eval/results/2026-12-16-carpe-diem.json`（可比标识 `07aa0c3d`）。
- 基线逐题首条证据排名（11 道可答题均为单锚点）：q01=4、q02=4、q03=1、q04=1、q05=1、**q06=10**、q07=2、q08=3、q09=2、q10=1、q11=2；q12–q19 为应拒答题。基线汇总：Recall@1=0.3636、Recall@3=0.7273、Recall@5=0.9091、MRR@5=0.5758；拒答四项为正确拒答 1、漏拒 7、误拒 0、正确放行 11。
- 评测命令 `scripts/evaluate_retrieval.py`、黄金集 `eval/golden/retrieval.json`、答案存档 `eval/answers/20261216-carpe-diem.json`。
- 本地 embedding 模型 `bge-small-zh-v1.5`，与基线同一模型。
- 不新增第三方依赖：BM25 用标准库实现，不引 `rank_bm25`、不引分词库。

## 验收标准（摘要，完整场景见 `specs/rule-retrieval/spec.md` 与 `specs/retrieval-evaluation/spec.md`）

1. **q06 达标**：在同一黄金集、同一索引快照、`top_k=5`、候选深度 20、发货默认权重（dense/lexical 均为 1.0；若按 design 决策 7 调参，以最终写入代码默认值并同步文档的权重为准）下，q06 首条证据在融合候选列表中的排名从 10 提升到 ≤5。
2. **其余 10 道可答题逐题不退化**：对 q01–q05、q07–q11，混合检索下首条证据排名 MUST 为整数（不得跌出候选深度成为空排名）且 ≤ 基线同题排名（4/4/1/1/1/2/3/2/1/2），每题命中锚点数不低于基线（基线均为 1/1）；汇总 Recall@1/3/5 与 MRR@5 MUST NOT 低于基线（0.3636/0.7273/0.9091/0.5758）。
3. **拒答判定完全不变**：19 题逐题的 `best_score`（存档四舍五入口径）与 `predicted_refuse` MUST 与基线存档逐题相等，四项计数保持正确拒答 1、漏拒 7、误拒 0、正确放行 11；判定只使用 dense 路自身前 `top_k` 窗口原始分，融合分与字面分不参与。
4. **隔离与质量边界**：字面路在已指定游戏时 MUST NOT 返回其他游戏切块；游戏未唯一确定时 MUST NOT 执行字面检索；字面路 MUST NOT 返回低质量切块（低质量回退仅可由 dense 路按既有规则提供）；空查询、空索引不报错。
5. **索引一致性与失败语义**：入库成功且重建成功后同一进程内可检索到新资料原词；删除且重建成功后不再命中已删切块；重建失败时保留上一完整索引版本、不影响已提交的主操作并记录错误；字面路自身异常时检索降级为 dense 单路而不是整体失败。
6. **配置与可复现**：三个新参数有默认值与取值域校验，非法配置启动失败；新存档记录实际路由集合、两个权重与候选深度，报告同步展示；同一索引副本连续两次批跑的汇总指标逐字段一致。
7. **端到端证据**：对运行中的系统实际发起 q06 问答与一道应拒答题，留存 SSE/API 记录（或浏览器截图）与关键日志到 `openspec/changes/retrieval-recall-uplift/evidence/`，证明排序、来源页码与拒答行为符合预期。

## Capabilities

### New Capabilities

无。本期不引入新的系统能力边界，改的是既有检索与既有评测的行为契约。

### Modified Capabilities

- `rule-retrieval`：新增字面路与融合召回，明确两路各自的可观察行为、融合后排序、dense 原始分数窗口可单独取得、低质量与游戏隔离对两路的不同生效方式、重建失败与字面路故障的降级语义、新配置合法性。
- `retrieval-evaluation`：拒答判定口径固定为 dense 路前 `top_k` 窗口原始分（不受融合影响），检索指标排名基于融合候选列表，快照与报告记录路由集合和融合权重，新增跨 key 一次性回归核对的约定。

## Impact

- 代码：新增 `app/retrieval/lexical.py`、`app/retrieval/hybrid.py`；改 `app/retrieval/base.py`（`RouteResults.dense_best(top_k)` 窗口方法）、`app/retrieval/fusion.py`（权重参数、零权重排除、确定性 tie-break）、`app/answer.py`（候选深度 + dense 窗口原始分判定 + 字面路异常降级）、`app/services.py`（装配、启动构建与重建引用替换）、`app/ingestion/service.py` 与 `app/api/games.py`（入库/删除后重建词法索引及失败处理）、`app/storage/qdrant_store.py`（`scroll_chunks` 补 `section_path`）、`app/config.py`（三个新配置项与交叉校验）。
- 评测：`app/evaluation/runner.py`（融合候选列表排名、快照 `routes`/权重、拒答用 dense 窗口原始分、报告权重行）、`scripts/evaluate_retrieval.py`（装配混合检索、候选深度默认取 settings）、`eval/evaluation-baseline.md` 之后的第二份基线存档与报告（建议文件名 `eval/results/<日期>-carpe-diem-hybrid.json` 与 `eval/evaluation-baseline-hybrid.md`，日期以实际执行日为准）。
- 测试：新增 `tests/test_retrieval_lexical.py`、`tests/test_retrieval_hybrid.py`；扩充现有 `tests/test_retrieval.py`（现有 `fuse` 用例与单路分数透传断言均在该文件，不新建 `test_fusion.py`）、`tests/test_evaluation_runner.py`、`tests/test_answer*.py`、`tests/test_qdrant_store.py`、`tests/test_config.py`、`tests/test_services.py`。
- 配置与文档：`.env.example` 与 `README.md` 增补三个配置项说明、候选深度参数优先级与调参影响；不新增依赖。
- 证据：`openspec/changes/retrieval-recall-uplift/evidence/` 存放端到端验收证据；`verification.md` 记录红灯输出、全量 pytest、strict 校验与逐题对比命令输出。
- 运行时：检索延迟增加一次内存 BM25 打分与更深的候选（每路 20 条）；词法索引重建发生在启动、入库完成与删除资料时，规模为库内切块数，采用全量写时复制；重建期间检索不阻塞（读旧引用）。

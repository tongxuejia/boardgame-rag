# Design

## Context

见 `proposal.md` 的 Why。影响实现的现状约束：

- `app/retrieval/base.py` 已有 `RouteResults`（按路由名分组）与 `Retriever` 协议，`retrieve(query, limit, game_id)` 返回多路结果；`app/retrieval/fusion.py` 的 `fuse()` 已实现 RRF（`RRF_K=60`），单路时原样透传原始分数。也就是说「多路」这一半的骨架是现成的，`QdrantRetriever` 只产出一路 `dense`。
- `app/answer.py:99` 用 `fuse(route_results, settings.top_k)` 取结果，`:100` 取 `best_score`（`RouteResults.best_score()` 是对全部路由全部分数取 max），`:193` 用它和 `similarity_threshold` 比。今天只有一路，所以 `best_score` 就是稠密相似度；一旦两路生效，`fuse()` 返回的是 RRF 分数（量级 0.01–0.03），阈值判定会失效。
- `app/evaluation/runner.py:117` 同样调 `fuse(route_results, candidate_limit)`（评测当前融合截断到候选深度 20），`:145` 用 `best_score_within(scores, top_k)` 做拒答判定，口径与线上一致。
- 检索请求传的 `limit` 就是 `settings.top_k`（5），没有更深的候选；评测脚本用 `--candidate-limit 20` 拿深候选。RRF 需要两路都给出足够深的候选才有意义。
- `QdrantStore.scroll_chunks()` 已能只读导出 `id/text/low_quality/checksum/game_id`，但缺 `section_path`，而稠密路的索引文本是「章节路径 + 正文」拼接（`app/ingestion/indexer.py:59`），字面路要用同一份文本才能对齐。
- 入库写入在 `app/ingestion/service.py:100`（Qdrant 与 sqlite 提交成功之后），删除资料在 `app/api/games.py:126`（`delete_by_game_checksum(..., wait=True)` 之后），是词法索引需要跟随的全部两个线上变更点；`delete_by_source` 仅测试使用。
- 库内规模：《活在当下》39 块（低质量 1 块）。字面索引全量重建成本可忽略。
- 基线存档 `eval/results/2026-12-16-carpe-diem.json`（key `07aa0c3d`）：`routes=['dense']`、`candidate_limit=20`、`top_k=5`、阈值 0.39；11 道可答题均为单锚点，逐题 rank 为 q01=4、q02=4、q03/04/05/10=1、q06=10、q07=2、q08=3、q09=2、q11=2；拒答为正确拒答 1、漏拒 7、误拒 0、正确放行 11。

## Goals / Non-Goals

**Goals:**

- 让「问题含切块原词、但语义向量分不开近形异义词」这类情况能召回（q06 是验收样本）。
- 保持检索层拒答判定口径与基线逐题一致，使基线存档里的拒答矩阵（漏拒 7 / 误拒 0）可继续对照。
- 词法索引与向量库在重建成功后强一致，且资料增删后无需重启；重建失败有明确的保留旧版本与恢复语义。
- 字面路故障可降级，不拖垮既有问答主链路。
- 不新增第三方依赖。

**Non-Goals:**

- 不改切块参数、低质量判定、入库流程语义。
- 不引入 reranker、第三路检索、查询改写与同义词表。
- 不改 `similarity_threshold` 默认值，也不做阈值扫描（`BL-019` 单独做）。
- 不保证其他游戏（卡卡颂、卡坦岛）的指标，验收只在《活在当下》黄金集上做（`BL-018` 待补）。
- 不实现删除游戏流程（项目既定暂不做）。

## Decisions

### 决策 1：字面路自实现 BM25，不引 `rank_bm25`，也不用分词库

中文没有空格，直接用空格切词对中文等于不切词；引 `jieba` 会带来词典体积与不可控的切词变动（同一个词可能因词典版本切法不同，指标不可复现）。选「中文相邻二字组 + 字母数字连续串」：二字组对中文是无词典、可复现、对错别字和异体写法也不敏感的做法，且「分數牌」会切成「分數/數牌」，能命中切块里的同词；BM25 的长度归一化又能削弱 405 字混杂块的稀释效应。

切词器规则固定为：先做 NFKC 归一化（全角字母数字、兼容字符折叠），再按字符类别切片段——CJK 表意文字片段取相邻二字组，片段长度为 1 时取该单字；字母/数字连续片段整体保留并小写；标点与空白作为片段分隔符丢弃。因此纯标点/纯空白查询得到空词元列表，`search()` 直接返回 `[]`；空索引（`avgdl=0`、文档数 0）同样返回 `[]`，不允许除零。

分数用标准 BM25（`k1=1.2`、`b=0.75`），按游戏分别建统计（`df`、`avgdl`、文档长度）避免跨游戏污染 IDF；只保留每个游戏内得分非 0 的候选。`search()` 排序确定性规定为「BM25 分降序，同分按 `chunk_id` 升序」，与融合层 tie-break 保持同一原则。

替代方案：`rank_bm25` 库（多一个依赖，且仍需自己解决中文切词）；字符 unigram（召回更糙、「分」这种高频字噪声太大）。

### 决策 2：索引文本与稠密路一致，构建方式为「全量重建 + 写时复制」

字面索引的记录文本用 `section_path + "\n" + text`，与 `indexer.write()` 送进 embedding 的输入完全相同，避免两路对同一块看到不同内容。数据来源是 `store.scroll_chunks()`（给该方法补 `section_path` 字段，只读接口不改其他存储逻辑）。

更新方式是全量重建而不是增量维护：两个变更点（入库完成、资料删除）各自重建一次，成本 O(库内切块数)，当前 39 块，即使涨到数千块也只是毫秒级到几十毫秒。重建过程在局部变量中构建完整的新 `Bm25Index`（含全部游戏的统计字典），成功后才把 `HybridRetriever`/共享持有者中的索引引用整体替换；检索协程通过单次读取引用拿到的永远是某一完整版本，不需要锁。

**重建失败语义**：若 `scroll_chunks` 或构建过程抛错，新引用不会被替换，旧索引继续提供服务；异常在钩子处捕获并记录完整堆栈（入库任务/删除接口的主操作状态不受重建成败影响，因为 Qdrant 与 sqlite 均已提交成功）。这意味着删除后重建失败的短暂窗口内，旧索引仍可能命中已删切块——这是「主操作不回滚 + 旧版本继续服务」的明确取舍；恢复路径是下一次入库/删除触发的成功重建，或进程重启时的启动全量构建。规格中的强一致承诺（「MUST NOT 再命中」）以重建成功完成为前提，并单列失败场景描述该窗口行为。

替代方案：写入时增量 add、删除时按 checksum 移除（快，但两处都要改，且失败后索引与库不一致且无自愈路径）；把 BM25 落盘到 `data/`（多一份需要备份与迁移的资产，本期不需要）；重建失败即把入库任务标 failed（数据已提交却报失败，会诱发用户重复上传与状态不一致，否决）。

### 决策 3：融合沿用现有 RRF，权重进配置，零权重路由排除

`fuse()` 增加 `dense_weight`、`lexical_weight` 参数（默认 1.0），把 `1/(RRF_K+rank)` 乘上权重后累加；`RRF_K=60` 保持不变。等权 RRF 对两路的相对质量不敏感：字面路在长文档上可能给出噪声候选，等权时会把稠密路本来正确的排名挤下去（`BL-012` 观测到的正是这种挤占）。权重进配置是为了让「调参」这件事可复现、可写进快照，而不是在代码里试数。

融合前先丢弃权重为 0 的路由（不进入 `active` 集合，不贡献候选与 0 分补位），随后沿用现有分支逻辑：`active` 仅一路时透传该路有序结果并保留原始分；两路及以上时走加权 RRF。这样 `rrf_lexical_weight=0` 与「只装配 dense 路」在集合、顺序、分数尺度上完全等价，包括 dense 候选不足 `top_k` 时也不会出现 lexical-only 的 0 分补位块。两个权重都为 0 时返回空列表。

同分确定性：RRF 总分相同时按 `(-score, chunk_id)` 排序，消除 dict 插入顺序依赖，保证重复运行与逐题排名对比可复现。

配置合法域（pydantic Settings）：`rrf_dense_weight`、`rrf_lexical_weight: float = Field(1.0, ge=0)`，并加模型级校验拒绝 `NaN`/无穷（`math.isfinite`）；`retrieval_candidate_limit: int = Field(20, ge=1)`，模型级校验 `retrieval_candidate_limit >= top_k`（`top_k` 现有 `ge=1`）。非法值在 `build_services()` 实例化 Settings 时快速失败，错误信息带字段名。

替代方案：只做「字面路补召回」（稠密路前 k 保留在前面，字面路只填空位）。这样改动更保守，但 `BL-012` 的场景正是「字面更强的块要能越过语义相近的块」，补召回填不出这个效果。

### 决策 4：拒答判定与融合解耦，用稠密路「自身前 top_k 窗口」原始分

`RouteResults` 增加 `dense_best(top_k: int)`：取 `dense` 路**自身有序列表切片 `[:top_k]`** 的原始相似度最大值（不足 `top_k` 取全部，无 dense 路返回 `0.0`）。注意它不是「融合后前 5 中的 dense 成员」的 max——融合列表可能包含 lexical-only 块而把 dense 块挤出前 5，两种定义在多路下不等价；选择 dense 自身窗口是为了与基线「稠密路按分降序的前 5 条」严格对齐，且不被融合组成影响。`answer.py` 与 `evaluation/runner.py` 的拒答判定都改为调用 `dense_best(settings.top_k)`。

`ScoredChunk.score` 在融合结果里仍是融合分，仅用于排序与展示；融合 MUST NOT 回写 dense 原始分。由于 dense 路由按原始分降序返回，当前数据下 `dense_best(5)` 与全量 max、与基线 `best_score_within(scores, 5)` 数值相同，因此线上判定与基线逐题一致（基线 19 题 `best_score` 可直接对照）。测试中用非降序的 RouteResults 桩强制锁定「切片窗口」语义，防止实现退化为全量 max。

代价是「字面路命中但稠密分不足仍会拒答」，已在 `rule-retrieval` 的 spec 里显式写成场景，作为已知取舍。替代方案：用融合分定阈值（需要重新标定阈值口径，会让基线不可比，且 `BL-019` 的扫描工作全部作废）；或用两路最高分取大（等于把字面分当相似度，尺度不同，无法与 0.39 比较）。

### 决策 5：线上候选深度与评测对齐为 20，参数优先级唯一

新增 `retrieval_candidate_limit`（默认 20），线上 `answer._retrieve` 用它作为每路 `retrieve(query, limit=retrieval_candidate_limit, game_id)` 的 limit，再 `fuse(route_results, settings.top_k)` 截断到 `top_k`；评测 runner 内部同样先取每路候选深度、融合后截断到候选深度（用于记录实际排名的列表）。

评测脚本 `--candidate-limit` 的 argparse 默认值改为 `None`：未显式传参时取 `settings.retrieval_candidate_limit`，显式传整数时覆盖 settings；快照记录最终生效值。这样环境变量调整对线上与评测同时生效，不存在两个默认值真相源。

代价是每次检索多取 15 条候选的向量扫描与字面打分，属于本地 Qdrant + 内存 BM25 的轻量开销。

### 决策 6：词法索引归属、重建钩子、游戏隔离与故障降级

新增 `app/retrieval/lexical.py`（`Bm25Index`：`rebuild(rows)` / `search(query, limit, game_id)`）与 `app/retrieval/hybrid.py`（`HybridRetriever(store, embedder, index, candidate_limit, dense_weight, lexical_weight)`，实现 `Retriever`，返回 `{"dense": [...], "lexical": [...]}`）。`services.build_services()` 中先用 `scroll_chunks()` 全量构建索引，再注入 `HybridRetriever` 与 `IngestionService`；`IngestionService` 在 `write()` 成功提交后触发重建，`api/games.py` 删除资料成功后触发重建。重建钩子统一走一个 `rebuild_lexical_index()` 辅助函数，内部捕获并记录重建异常（决策 2），不改变调用方主操作的返回与状态码。

游戏隔离：`Bm25Index` 按 `game_id` 分桶保存统计与文档，`search()` 必须接收非空 `game_id`；`HybridRetriever.retrieve()` 在 `game_id` 为空/未解析时 MUST NOT 调用 lexical 路（与 dense 路现有「未确定游戏不检索」对齐），直接返回空 RouteResults 或走既有游戏解析前置流程——具体接入点沿用 `answer.py` 现有的游戏解析分支，不新增跨游戏路径。

字面路降级：`HybridRetriever` 内部对 `index.search()` 捕获 `Exception`，记录 `lexical_route_failed` 日志（异常类型 + 请求标识/game_id），本次 RouteResults 只保留 dense 路，由 `fuse()` 单路透传；MUST NOT 让字面路异常冒泡成 `VECTOR_STORE_UNAVAILABLE`。dense 路异常不在捕获范围内，沿用 `answer.py` 现有错误处理。

替代方案：把索引放到 `QdrantStore` 内部（存储层不该懂 BM25）；每次检索时现算（39 块也要重复分词，浪费且延迟不可控）；字面路异常即整体失败（附加召回不应降低主链路可用性）。

### 决策 7：评测适配、排名口径与「不退化」的可判定判据

`runner.py` 快照的 `routes` 从写死 `["dense"]` 改为实际装配的路由集合，并记录 `rrf_dense_weight`、`rrf_lexical_weight`；`scripts/evaluate_retrieval.py` 装配 `HybridRetriever`。报告头部检索参数区同步渲染路由集合与两个权重。

**排名列表口径**：评测调用 retriever 拿到两路各 ≤20 条后，`fuse(route_results, candidate_limit)` 得到融合并截断到 20 的列表；`first_evidence_rank`、Recall/MRR 一律在该融合列表上计算，`top_hits` 仍只记录前 `top_k=5`。拒答判定使用决策 4 的 `dense_best(top_k)`，与融合列表解耦。

**跨 key 对比的定位**：上线后 comparability key 必然变化（`routes` 与权重进了快照），主规格仍规定 key 不同即「不可直接比较」、报告按不可比渲染；本期验收额外执行一次**显式命名的跨存档逐题回归核对**（旧：`2026-12-16-carpe-diem.json`；新：hybrid 存档），这是 change 级一次性验收动作，不修改可比性规则本身。

**对比前置校验**：逐题对比前先核对两份快照的输入未变——`snapshot.index.game_chunk_count=39`、`low_quality_chunk_count=1`、`document_checksums` 列表一致、黄金集 `checksum` 与 `item_count=19` 一致、答案文件 checksum 一致、`top_k=5`/`similarity_threshold=0.39`/embedding 模型一致。任一不一致则对比作废，需在同一数据副本上重建基线后再比，避免把数据变化归因于检索改动。

**通过判据（全部满足）**：

1. q06 新 `first_evidence_rank` 为整数且 ≤ 5；
2. q01–q05、q07–q11 每题新排名为整数（不得为 `None`，即证据不得跌出融合候选深度 20）且 ≤ 基线排名（4/4/1/1/1/2/3/2/1/2），每题 `anchors_matched` 不低于基线（基线均为 1/1）；
3. 汇总 Recall@1/3/5、MRR@5 不低于基线数值（0.3636 / 0.7273 / 0.9091 / 0.5758）——第 2 条逐题排名约束已蕴含汇总不退化，此条作为显式闸门；
4. 19 题逐题 `best_score`（存档 round(4) 口径）与 `predicted_refuse` 与基线完全相等，四项计数保持 1/7/0/11；
5. 同一隔离索引副本连续两次批跑，汇总 JSON 块逐字段一致（含确定性 tie-break 前提）。

**调参治理**：先按发货默认等权 1.0/1.0 跑；若判据 1–4 有未满足项，允许在固定黄金集上扫描 `rrf_lexical_weight`（含 0.5、0.3 等），每次运行的权重、逐题排名与指标全部记入 `verification.md` 与新报告。最终发货默认值 MUST 与通过验收的权重一致：若需要改默认值，必须在同一 change 内同步修订 proposal/spec/tasks 中「默认 1.0」的表述并重新 `openspec validate --strict`，不允许用环境变量临时传参跑出一份与代码默认值不一致的「达标存档」。若任何正权重（含权重 0 但保留 dense-only 等价路径）都无法满足判据 1–2，则判定混合检索在本数据上无净收益：暂停勾选验收项，在 proposal/design 记录实验数据，由维护者决定改为「能力保留、默认关闭」并修订规格后再验收，或放弃本 change；不得在规格场景未修订时以 0 权重存档冒充「混合召回达标」。

新基线存档落为 `eval/results/<执行日期>-carpe-diem-hybrid.json`，报告另存 `eval/evaluation-baseline-hybrid.md`，旧基线文件保留作为单路参照，不覆盖。

## Risks / Trade-offs

- **等权 RRF 让某些题排名变差** → 权重可配；按决策 7 的顺序先等权、再扫描，全部数据留档；不允许无实验数据的主观调参。
- **二字组带来高频噪声**（「玩家」「可以」这类） → BM25 的 IDF 会压低高频词权重；同时限制每路候选深度为 20，噪声块最多挤占候选而非直接进前 5；逐题不退化判据会捕捉挤占。
- **拒答仍用稠密分，字面强命中也可能被拒** → 已写入 spec 场景作为显式取舍，避免被误认为缺陷；后续 `BL-019` 阈值扫描若证明稠密分可分性不足，再考虑引入融合分的独立标定。
- **旧存档与新存档 key 不同** → 报告头部打印 routes 与权重并标注不可直接比较；逐题 diff 是 change 内显式回归核对；旧基线保留不覆盖。
- **重建发生在入库线程且可能失败** → 写时复制保证旧版本可用、检索不阻塞；失败不影响主操作状态但有短暂陈旧窗口（删除场景可能仍命中），靠日志、下次重建与重启自愈；若后续库内规模上千块，需改为增量维护（记为后续项，不在本期）。
- **BM25 内存索引与多游戏共享** → 游戏分桶 + `game_id` 强制参数 + 未解析游戏不调用，三层保证隔离；索引只存词项统计与 `chunk_id` 映射，不复制正文以外的新数据源。
- **评测候选列表语义变化**（单路 20 → 融合后截断 20） → 已在评测 spec 新增 MODIFIED「检索指标计算」与「排名基于融合后列表」场景，rank/Recall/MRR 口径同步更新，避免实现后才发现口径分歧。

## Migration Plan

1. 代码与配置改动随 change 分支提交（红灯测试先在 change 分支提交，不进 `main`）；不涉及数据迁移，不需要重新入库（切块与 payload 不变，只补读 `section_path` 这个已存在的字段）。
2. 部署顺序：进程启动即全量构建词法索引；启动后用 `/health/ready`、日志（各路候选数、融合后前 3 条）与一次真实 q06 提问验证两路生效；验证证据存入 `evidence/`。
3. 回退：把 `RRF_LEXICAL_WEIGHT` 配为 0 即在融合前排除字面路，等价于只用稠密路（集合、顺序、分数尺度一致，spec 有场景覆盖）；彻底回退直接还原 `build_services()` 装配与 `answer.py` 的候选深度，无需回滚数据。
4. 评测三步走：① 新代码下以 `RRF_LEXICAL_WEIGHT=0` 跑 dense-only，确认 19 题 `best_score`/判定与基线 `07aa0c3d` 完全一致（重构无偏证据）；② 跑混合路生成 hybrid 存档与报告；③ 按决策 7 做输入快照前置核对、逐题排名/拒答对比与连续两次一致性检查，命令与输出记录到 `verification.md`。

## Open Questions

- 二字组在表格类密集版面（卡卡颂）上是否仍有效，需 `BL-018` 的多游戏黄金集才能回答；本期不作结论。
- 重建失败是否需要进程内自动重试（当前设计为不重试、靠下一次触发与重启自愈）；若验收阶段认为删除后的陈旧窗口不可接受，再在本 change 内补充一次同步重试与对应场景。

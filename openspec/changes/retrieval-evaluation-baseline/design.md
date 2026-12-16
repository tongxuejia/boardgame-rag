# Design

## Context

动机见 `proposal.md`。实现侧现状与约束：

- 检索入口 `app/retrieval/qdrant_retriever.py::QdrantRetriever.retrieve` 返回 `RouteResults`，`app/retrieval/fusion.py::fuse` 单路时保持原始相似度分数；线上拒答判定是 `best_score < settings.similarity_threshold`，`top_k=5`。
- `app/storage/qdrant_store.py` 只暴露 `query`、`count`、`count_matching`、`upsert`、`delete_*`，没有全量读取接口，因此无法在库外核对锚点、统计低质量块、列出资料校验和与库内 `game_id`。
- 切块 payload 字段为 `text`、`game_id`、`document_id`、`section_path`、`page_start`、`page_end`、`source_file`、`checksum`、`image_refs`、`low_quality`；切块 ID 由 `game_id + checksum + section_path + index` 派生，切块规则一变就会变（`chunk-quality-improvement` 归档里 48 → 39 块时目标 ID 从 `e90cc3ea` 变成 `76d3bf0b`）。
- 索引文本来自 OCR，可能存在乱码（`BL-003`、`BL-013`）；锚点 MUST 从索引切块文本中挑选，不能直接抄规则原文。
- 本地 Qdrant 单进程持锁，服务运行时无法直接打开 `data/qdrant`；`scripts/evaluate.py` 要求先停服务，`scripts/retrieval_experiment.py` 的做法是复制目录并忽略 `.lock`。
- `scripts/retrieval_experiment.py` 通过 `app.services.build_services` 装配依赖，该函数会建 SQLite 表并启动 OCR 预热线程，不适合评测使用。
- `game_id` 是 `uuid.uuid4().hex`（`app/games.py`），清空 `data/` 重新上传后会变化；黄金集不能只靠写死的 `game_id` 存活。
- 既有评测资产：`scripts/evaluate.py`（页级前 5 命中 + 拒答准确率 + 页码准确率，写 `eval/results.json`）、`eval/azul_eval.json`（13 条问题 + `evidence_pages` + `reference_answer`）、`eval/retrieval-experiments.md`（人工实验记录）。
- 仓库无 CI、无版本号机制；验证靠全量 `pytest` 与本地命令输出。

## Goals / Non-Goals

**Goals:**

- 一份题集能反复跑出同一份数字，不依赖 LLM、不依赖服务进程。
- 指标覆盖检索（`Recall@1/3/5`、`MRR@5`）、拒答边界（混淆矩阵 + 分类率）、答案要点（覆盖率）。
- 每次运行留下带可比性快照的存档，两次运行能否直接比较由快照决定。
- 评测只读，不改任何运行时行为。

**Non-Goals:**

- 不改检索、拒答、入库、网页端行为；不新增配置项。
- 不做多轮/多跳、reranker 前后对比、`Pk`/`WindowDiff`、LLM-as-judge、反向 QA 合成。
- 评测命令不调用模型生成答案；要点覆盖率读固定答案存档。
- 不做阈值扫描表（只把每题 `best_score` 存档，供后续离线扫描）。
- 不替换 `scripts/evaluate.py`。既有 JSON 与实验记录保持不动。

## Decisions

### 1. 只读接口：`QdrantStore.scroll_chunks(game_id)`

- 只读方法，签名形如 `scroll_chunks(game_id: str, *, batch_size: int = 256) -> list[dict]`，返回该游戏全部切块的 `id`、`text`、`low_quality`、`checksum`；内部用 Qdrant `scroll` 分页（`with_payload=True`、`with_vectors=False`），过滤条件 `game_id`。
- 用途四处：锚点核对（需要全量文本）、低质量块计数、快照里的资料校验和列表、索引缺失目标游戏时的 `game_id` 提示。
- 边界：`query`、`upsert`、`delete_*`、`count` 全部不动；不新增写路径；不改变检索排序与拒答判定。这是本变更唯一改到 `app/` 既有文件的地方，提案里已明确写出。
- 备选「不动存储层、用 `DocumentIndexer` 重新解析切块再核对」：核对的是「当前代码重新切的结果」，索引若是旧参数建的会失真，不做。

### 2. 证据用锚点文本匹配，锚点取自索引文本

- 同一题允许多个锚点（证据被拆成多块时）。命中判定：切块文本归一化后包含锚点。归一化 = NFKC + 去掉全部空白 + `casefold`，与 `app/games.py::normalize_name` 口径一致。
- 锚点从 `scroll_chunks` 导出的真实切块文本里挑一句 8–20 字的完整短句，不抄规则原文，避免 OCR 断字/异体字导致永远对不上。
- 切块规则改动后锚点可能失效，用 `--check-golden` 先核对；这是数据维护，不需要新 change。

### 3. 锚点核对两类信号：未命中终止、重复命中告警

- 命中数为 0 → 未命中，必须列出题目与锚点。**批跑默认终止**，避免「锚点写错」被算成 `Recall=0`，把数据问题记成检索问题。
- `--allow-unmatched` 显式放行时，这些题目从检索指标分母剔除，存档里单独计数 `anchor_missing`，报告列出。分母本身也写进存档，避免口径漂移。
- 命中数 > 1 → 「锚点不唯一」告警但不失败：切块有 `chunk_overlap_ratio=0.125` 的重叠，同一句出现在相邻块里是正常现象；告警是为了提示锚点过短或过于通用。
- 告警与未命中都写进 `--check-golden` 输出，同时进报告清单。

### 4. 候选深度与线上口径分离

- 检索 `retrieve(query, candidate_limit)`，`candidate_limit` 默认 20、可用 `--candidate-limit` 覆盖；`fuse` 同样取该深度。
- 指标一律按前 5 计算（与线上 `top_k=5` 对齐），候选深度只用于在明细里记录实际排名，回答「是第 6 还是第 30」。
- 拒答判定只用前 `settings.top_k` 条的最高分，与线上完全一致；候选深度不得污染 `best_score`。
- 快照同时记录 `top_k` 与 `candidate_limit`，避免两份存档因为深度不同而误判可比。

### 5. 指标是纯函数，runner 只做编排

- `app/evaluation/metrics.py`：
  - `first_evidence_rank(texts, anchors) -> int | None`、`matched_anchors(texts, anchors) -> int`
  - `recall_at(rank, k) -> float`、`mrr_at(rank, k) -> float`
  - `retrieval_scores(rows) -> dict`（`recall@1/3/5`、`mrr@5`；参与统计数为 0 时返回 `None`）
  - `refusal_confusion(rows) -> dict`（四项计数 + 漏拒率 + 误拒率）
  - `key_point_coverage(key_points, answer) -> (float | None, list[str])`
- `app/evaluation/runner.py`：`evaluate(golden, retriever, settings, *, answers=None, candidate_limit=20) -> dict`，内部只调 `retriever.retrieve` + `fuse`。
- 好处：所有指标可用构造文本单测，不需要 Qdrant 与真实模型。

### 6. 隔离执行：复制索引副本，不重建、不装配服务

- `scripts/evaluate_retrieval.py` 直接构造 `QdrantStore(temp)` + `LocalEmbedder(settings.embedding_model_path)` + `QdrantRetriever`，**不调用 `build_services`**（它会建 SQLite 表并启动 OCR 预热线程）。
- 复制 `data/qdrant` 到临时目录并忽略 `.lock`；复制失败（服务占用、文件锁）→ 可读错误提示「停止服务后重试」。复制期间 MUST 无入库写入；脚本无法在复制前读源库计数（打开源库会抢锁并生成 `.lock`），因此只记录副本的 `game_chunk_count` 并在文档里保留人工约束。
- 目标游戏在副本里没有切块 → 报错并列出副本内实际存在的 `game_id`；`--game-id` 可覆盖黄金集里的值，解决清库重传后 `game_id` 变化。
- 结束删除临时目录（`shutil.rmtree`），不写项目数据。

### 7. 拒答矩阵只覆盖检索层，附分类率

- 预测侧复用线上规则：前 `top_k` 最高分 `< similarity_threshold` 判为拒答。
- 四项计数 + 漏拒率（漏拒 ÷ 应拒答数）+ 误拒率（误拒 ÷ 可回答数）。总和准确率仍输出，但报告把两个分类率放在主位，避免「11 可答 + 8 拒答混在一个分母」被误读。
- 生成层拒答（system prompt 兜底，`BL-002`）不在矩阵内：覆盖它必须真实调用 LLM，与「离线可重复」冲突。报告写明该边界，`BL-002` 保持待处理。
- 每题 `best_score` 存档；阈值扫描表本期不出，后续可离线从存档算。

### 8. 答案要点覆盖率读固定答案存档

- 输入 `--answers eval/answers/<date>-<game-slug>.json`，格式 `{"题目 id": "系统真实回答"}`，由人工在网页真实提问后落盘。
- 评测命令 MUST NOT 调模型生成答案：同一问题不同次生成措辞不同，会把「模型抖动」混进「改动效果」。
- 全部要点命中 = 1.0；未提供的题目 = `None` 并标注未采集；汇总只对已提供答案的题目求平均，同时记录 `answered` 数量。
- 报告与检索指标分栏，注明「答案来自固定存档，不随代码变化自动更新」；换答案文件的时机是「改了提示词/模型/喂给模型的上下文」，只改检索或切块不需要换答案（但切块改动要先核对锚点）。
- 快照记录答案文件的路径、校验和、题目数与采集时间，便于判断该栏对应哪一版回答。

### 9. 快照字段固定 + 可比标识

存档结构（JSON，键顺序固定，便于 diff）：

```json
{
  "snapshot": {
    "golden": {"path": "eval/golden/retrieval.json", "checksum": "sha256:…", "item_count": 19,
                "answerable": 11, "refusal": 8, "schema_version": 1},
    "game": {"game_id": "…", "name": "活在当下"},
    "index": {
      "source": "data/qdrant",
      "collection": "rule_chunks",
      "game_chunk_count": 39,
      "low_quality_chunk_count": 1,
      "document_checksums": ["4903ec85…"],
      "chunk_params": {"chunk_target_tokens": 320, "chunk_max_tokens": 512, "chunk_min_tokens": 80,
                        "chunk_overlap_ratio": 0.125, "low_quality_max_han": 20},
      "chunk_params_source": "current_settings"
    },
    "retrieval": {"top_k": 5, "candidate_limit": 20, "similarity_threshold": 0.39,
                   "embedding_model": "bge-small-zh-v1.5", "routes": ["dense"]},
    "answers": {"path": "eval/answers/20261216-carpe-diem.json", "checksum": "sha256:…",
                 "answered_items": 11, "collected_at": "2026-12-16T09:00:00+00:00"},
    "code": {"revision": "47182fe", "dirty": false},
    "generated_at": "2026-12-16T10:00:00+00:00"
  },
  "comparable_key": "1a2b3c4d",
  "summary": { "recall@1": 0.0, "recall@3": 0.0, "recall@5": 0.0, "mrr@5": 0.0,
               "refusal": {"correct_refusal": 0, "missed_refusal": 0, "false_refusal": 0,
                            "correct_pass": 0, "missed_rate": 0.0, "false_rate": 0.0},
               "key_point_coverage": null, "answered": 0, "anchor_missing": 0 },
  "by_question_type": {"fact": {"items": 0, "recall@5": 0.0, "mrr@5": 0.0}},
  "details": [{"id": "…", "first_evidence_rank": 3, "anchors_matched": 1, "anchors_total": 1,
                "best_score": 0.51, "predicted_refuse": false, "fallback_used": false,
                "key_point_coverage": null, "missing_key_points": [], "top_hits": []}]
}
```

- `comparable_key` = 快照去掉 `generated_at` 与 `code` 后规范化 JSON 的 sha256 前 8 位。代码版本差异只报告告警，不打断可比性（否则任何无关提交都会让历史数据失效）。
- `chunk_params_source: current_settings` 明确「切块参数是当前配置值，不保证等于建索引时的值」；资料校验和来自 payload，是判断索引版本的硬证据。
- `fallback_used`：用 `scroll_chunks` 得到的低质量块集合反推——返回的命中全部带低质量标记即视为触发回退，避免改 `query` 接口。
- 代码版本用 `git rev-parse HEAD` + `git status --porcelain` 获取；不在 git 仓库或 git 不可用时记 `null` 并告警，不失败。

### 10. 题量与报告位置

- 黄金集 19 条：11 条可回答（沿用 q01–q11 编号，题面按当前索引的《活在当下》规则内容编写；`eval/azul_eval.json` 的 q01–q11 属于《花砖物语》，与索引里的游戏不一致，MUST NOT 沿用题面）+ 8 条应拒答（沿用 q12、q13，加 6 条同游戏但规则未写的难负例：价格、扩展包、出版商/客服、语言版本、官方赛制、配件材质）。
- 8 条拒答题 → 漏拒率粒度 12.5%，够用于阈值取舍；分组指标标注题数并注明「样本仅供参考」（11 条可答题每组 2–4 条）。
- 黄金集：`eval/golden/retrieval.json`，文件名不绑定某款游戏（题集是通用的，换游戏只改文件内 `game_id` 与题目）；JSON 存档：`eval/results/<YYYY-MM-DD>-<game-slug>.json`；基线报告：`eval/evaluation-baseline.md`；答案存档：`eval/answers/<YYYYMMDD>-<game-slug>.json`。
- 报告含：快照摘要与代码版本、总体指标表、按问法分组（标注题数）、未命中清单（含排名与命中锚点数）、要点未覆盖清单、锚点未命中/不唯一清单、未采集标注。

## Risks / Trade-offs

- [锚点是文本匹配，OCR 或原文修订会让锚点失效] → `--check-golden` 先核对，未命中默认终止；改切块规则后必须重跑核对。
- [锚点过短导致假命中，高估 Recall] → 锚点 8–20 字、必须完整落在单个切块内；重复命中给告警。
- [复制索引时若正在入库，副本可能不一致] → 文档要求无入库写入时运行；快照记录切块数与资料校验和供事后比对；无法在复制前读源库计数（抢锁）。
- [切块参数取自当前配置，可能不等于建索引时的值] → 快照样例标注来源；以资料校验和为索引版本硬证据。
- [黄金集只有 19 条、11 条可答，指标颗粒粗] → 只用于同一快照内前后对比，不跨游戏外推；分组指标标注题数；扩题集属于数据资产维护。
- [拒答矩阵不含生成层拒答] → 报告与 `BL-002` 都写明边界，避免把矩阵当成端到端拒答质量。
- [要点覆盖率靠字符串包含，同义改写判未覆盖] → 列出缺失要点供人工复核；不引入语义匹配或 judge。
- [答案存档过期] → 快照记录答案文件路径、校验和与采集时间；换答案的触发条件写进报告。
- [复制 `data/qdrant` 的耗时随索引增长] → 当前 39 块可忽略；规模上去后再评估只读快照方案。

## Migration Plan

1. 规格先行：`openspec validate "retrieval-evaluation-baseline" --strict` 通过后停下，等维护者确认。
2. 确认后用 `openspec-scenario-verify` 阶段 A 先写测试并记录红灯，红灯测试只留在 change 分支。
3. 实现顺序：`QdrantStore.scroll_chunks` → `app/evaluation/golden.py` → `metrics.py` → `runner.py` → `scripts/evaluate_retrieval.py`。
4. 用 `scroll_chunks` 导出现有切块文本，据此编写 `eval/golden/retrieval.json` 的锚点与要点，再跑 `--check-golden`。
5. 首次基线运行（无入库写入时停服务）：产出 `eval/results/2026-12-16-carpe-diem.json` 与 `eval/evaluation-baseline.md`；未采集答案，覆盖率标未采集。
6. 归档后回填 `openspec/backlog.md`：`BL-001`、`BL-002`、`BL-012` 的建议改为引用本评测入口；新增后续项（答案文本采集流程、卡卡颂黄金集、阈值扫描）。
7. 回滚：删除新增文件、还原 `QdrantStore` 方法即可，无数据迁移、无配置变更、无索引变更。

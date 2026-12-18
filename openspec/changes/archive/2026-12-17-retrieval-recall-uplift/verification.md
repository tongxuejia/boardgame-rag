# Verification — retrieval-recall-uplift

- 分支：`change/retrieval-recall-uplift`（从 `change/retrieval-evaluation-baseline` 切出）
- 执行日期：2026-12-16（2026-12-17 文档审查订正 #1/#2/#3/#4：更正 6.6 时间戳差异路径表述并追加路径级深比、补存当日 strict 复跑、订正 tasks 5.3 的 pytest 数字与参数化用例表述；仅文档/证据变更，无代码改动，最终轮 `290 passed` 日志继续有效，无需重跑 pytest）
- 环境：Windows + PowerShell 5；项目内 `.venv`（Python 3.11）；单元/API 测试全部使用替身模型与临时目录，不加载真实模型

## 闸门与命令记录

| 命令 | 结果 | 证据 |
| --- | --- | --- |
| 实现前基线 `python -m pytest -q --tb=short -rf` | `233 passed, 1 warning in 116.56s` | 实现前会话记录 |
| 阶段 A 红灯（8 个目标测试文件） | `47 failed, 40 passed in 14.97s`，失败原因均为断言未满足（无 ImportError 冒充红灯） | [red-run.log](./red-run.log) |
| 阶段 B 全量 `python -m pytest -q --tb=short -rf`（补 3 个 gap 测试后） | `289 passed, 1 warning in 154.62s` | 会话记录（日志后被最终轮覆盖） |
| 最终全量 `python -m pytest -q --tb=short -rf`（7.4 前补日志字段与 formatter 白名单测试后） | **`290 passed, 1 warning in 133.17s`** | [pytest-full.log](./pytest-full.log) |
| `openspec validate "retrieval-recall-uplift" --strict` | `Change 'retrieval-recall-uplift' is valid`；规格阶段首次 strict 在实现前的规格确认会话执行（AGENTS.md 停靠闸门，当时输出未重定向入库），[gate-output.log](./gate-output.log) 留存实现/评测期间、2026-12-16 18:15 回填证据后、2026-12-17 审查订正后共 3 次入库复跑，结果均为 valid | [gate-output.log](./gate-output.log) |
| `openspec validate --all --strict` | `10 passed, 0 failed (10 items)`（gate-output.log 留存 2026-12-16 两次与 2026-12-17 一次，结果相同） | [gate-output.log](./gate-output.log) |
| `python scripts/evaluate_retrieval.py --help` | 正常输出全部参数，含 `--candidate-limit` 新说明（缺省取 `RETRIEVAL_CANDIDATE_LIMIT`，显式传参优先） | [gate-output.log](./gate-output.log) |
| 真实 SSE 端到端（新代码 uvicorn 127.0.0.1:8000，`/health/ready` 70s 后 ok，games=3） | q06 `game→29 delta→source(5 条)→done`；q12 `game→refusal→done` | [7.4-summary.txt](./evidence/7.4-summary.txt)、[7.4-q06.sse.txt](./evidence/7.4-q06.sse.txt)、[7.4-q12.sse.txt](./evidence/7.4-q12.sse.txt)、[7.4-server-log-excerpt.jsonl](./evidence/7.4-server-log-excerpt.jsonl) |

阶段 A 初版测试的两处修正（修正的是测试自身，未放宽实现或 spec 断言）：

1. `test_tokenize_single_char_fragment` 初版断言「得分：8」必须含单字「分」，与 spec「连续汉字长度 ≥2 切相邻二字组、仅长度 1 片段取单字」冲突。已改为：`分：8 → ["分","8"]`、`得分：8 → ["得分","8"]`。
2. `test_delete_commit_unaffected_by_rebuild_failure` 初版在 `TestClient` 上下文退出后访问 store，触发 `RuntimeError: QdrantLocal instance is closed`（lifespan 关闭 store）。已把删除后的断言移入 `with client:` 块内。

阶段 B 扫描后补的 3 个 gap 测试（均先确认缺口再补）：

- `tests/test_retrieval.py::test_fusion_output_limited_to_top_k`：两路各 20 条时融合输出恰好 `top_k=5` 条且降序（spec「输出数量受 top_k 约束」）。
- `tests/test_retrieval_lexical.py::test_search_during_rebuild_sees_consistent_snapshot`：对应 tasks 2.4 命名用例，锁定写时复制期间读方看到完整旧版本、替换后看到完整新版本。
- `tests/test_answer.py::test_lexical_failure_with_empty_dense_falls_back_to_refusal`：字面路异常且 dense 空时，`_retrieve` 返回空候选与 `best_score=0.0`，SSE 仍为 `game/refusal/done`（spec「字面路异常且语义路无候选时走既有拒答」）。

状态口径：`covered` = 场景有自动化测试且全量闸门通过；`manual-pending` = 需真实模型批跑、启动服务或人工证据，尚未执行。

## spec: rule-retrieval

### Requirement: 字面关键词路检索

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| 近形异义词命中（spec L8） | unit | `tests/test_retrieval_lexical.py::test_search_prefers_rare_word_over_common_word`（含原词切块压过仅常见词切块）；双路并存由 `tests/test_retrieval_hybrid.py::test_returns_both_routes` 锁定 | covered | pytest-full.log |
| 中文按二字组切词（L12） | unit | `test_tokenize_cjk_bigrams`（含「起始/玩家/拿取」、无三字以上词元） | covered | pytest-full.log |
| 全角半角与字母大小写不影响命中（L16） | unit | `test_tokenize_alnum_folds_case`、`test_tokenize_nfkc_width`（`ＢＭ２５→bm25`、`８分→8/分`） | covered | pytest-full.log |
| 字面路按游戏过滤（L20） | unit | `test_search_filters_by_game`、`test_rebuild_keeps_games_separate` | covered | pytest-full.log |
| 未确定游戏时不执行字面检索（L24） | unit | `tests/test_retrieval_hybrid.py::test_missing_game_id_skips_lexical_route`（无 `game_id` 时不调用 index.search、路由中无 lexical 键）；`test_search_requires_non_empty_game_id` | covered | pytest-full.log |
| 字面路排除低质量切块（L28） | unit | `test_rebuild_skips_low_quality`（低质量行不入索引，正常命中数等于请求数） | covered | pytest-full.log |
| 仅命中低质量切块时字面路为空、不回退（L32） | unit | 合并于 `test_rebuild_skips_low_quality`：用例断言查询只命中低质量行时 `search(...) == []`，且无任何低质量回退路径（BM25Index 仅索引非低质量行） | covered | pytest-full.log |
| 字面路按候选深度取候选（L36） | unit | `test_search_respects_limit`（limit=2 时返回 2 条，不受 `top_k` 影响）；候选深度由配置注入见 `tests/test_services.py::test_build_services_wires_hybrid_retriever` | covered | pytest-full.log |
| 空查询与空索引返回空结果（L40） | unit | `test_search_empty_index_and_empty_tokens_return_empty`、`test_tokenize_punctuation_only_returns_empty` | covered | pytest-full.log |

### Requirement: 多路融合排序

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| 两路都把同一块排第一（L47） | unit | `tests/test_retrieval.py::test_fusion_two_routes_deduplicates`（并集 3 块、无重复） | covered | pytest-full.log |
| 只被字面路命中的切块仍可进入结果（L51） | unit | `test_fusion_two_routes_deduplicates` 中 `c` 仅 bm25 路命中仍在融合结果；`tests/test_retrieval_hybrid.py::test_returns_both_routes` | covered | pytest-full.log |
| 权重取自配置；零权重等价 dense-only（L55） | unit | `test_weight_zero_route_excluded_matches_single_route`（词法权重 0 时集合/顺序/原始分与单 dense 路完全一致）、`test_weights_shift_order`、`test_equal_weights_unchanged_from_default`；配置注入 `test_build_services_wires_hybrid_retriever`；真实模型 19 题零权重无偏复跑已通过（tasks 6.3，逐题零差异） | covered | pytest-full.log；[6.3-dense-only-diff.log](./evidence/6.3-dense-only-diff.log) |
| 两路权重均为零时返回空（L59） | unit | `test_both_weights_zero_returns_empty` | covered | pytest-full.log |
| 只有一路有结果（L63） | unit | `test_fusion_single_route_keeps_scores`（透传并保留原始分）、`tests/test_retrieval_hybrid.py::test_single_route_still_returns_hits` | covered | pytest-full.log |
| 两路都没有结果（L67） | unit | `test_both_routes_empty_returns_empty` | covered | pytest-full.log |
| 输出数量受 top_k 约束（L71） | unit | `test_fusion_output_limited_to_top_k`（两路各 20 条、limit=5 → 恰好 5 条且分数降序） | covered | pytest-full.log |
| 同分次序确定（L75） | unit | `test_fuse_tie_break_by_chunk_id`、`test_search_tie_break_by_chunk_id`（均按 chunk_id 升序） | covered | pytest-full.log |
| 低质量回退仅可由稠密路提供（L79） | unit | 合并覆盖：`tests/test_qdrant_store.py::test_query_falls_back_to_low_quality_when_all_low_quality` 锁定 dense 路既有低质量回退；`test_single_route_still_returns_hits` 锁定融合层单路原样透传、不做质量过滤；BM25 侧硬排除由 `test_rebuild_skips_low_quality` 锁定 | covered | pytest-full.log |

### Requirement: 词法索引与库内内容一致

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| 启动后可检索既有资料（L86） | unit | 合并覆盖：`test_build_services_wires_hybrid_retriever` 验证 `build_services()` 执行 `Bm25Index.rebuild(store.scroll_chunks())` 并注入 HybridRetriever；`tests/test_qdrant_store.py::test_scroll_chunks_returns_texts_and_flags` 与全部 `test_rebuild_*` 验证数据源与构建。真实进程启动检索已由 7.4 SSE 证据覆盖（启动后 q06 双路各 20 候选并答对） | covered | pytest-full.log；[7.4-server-log-excerpt.jsonl](./evidence/7.4-server-log-excerpt.jsonl) |
| 入库后同一进程内立即可检索（L90） | api | `tests/test_retrieval_hybrid.py::test_lexical_index_rebuilt_after_ingestion`（真实 IngestionService.process + 重建钩子，任务 success 后新词可检索） | covered | pytest-full.log |
| 删除资料后不再命中（L94） | api | `test_lexical_index_rebuilt_after_document_delete`（TestClient 调 DELETE 后重建，独有词返回空） | covered | pytest-full.log |
| 重建不影响其他游戏（L98） | unit | `test_rebuild_keeps_games_separate`、`test_search_filters_by_game`（全量重建按 game_id 分桶） | covered | pytest-full.log |
| 重建失败时保留上一完整版本（L102） | unit/api | `test_failed_rebuild_keeps_previous_snapshot`（失败后引用不变、旧索引可检索、记录 `lexical_index_rebuild_failed`）、`test_ingestion_commit_unaffected_by_rebuild_failure`、`test_delete_commit_unaffected_by_rebuild_failure`（主操作提交不回滚） | covered | pytest-full.log |

### Requirement: 各路原始分数可分别取得

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| 融合后可取稠密原始分（L109） | unit | `tests/test_retrieval_hybrid.py::test_dense_best_uses_route_own_top_k_window`（非降序桩锁定取 dense 自身前 5 的最大值 0.9，不受融合列表影响） | covered | pytest-full.log |
| 只被字面路命中的切块不贡献稠密原始分（L113） | unit | `test_dense_best_ignores_lexical_route` | covered | pytest-full.log |
| 判定窗口不使用 dense top_k 之外的候选（L117） | unit/api | `test_dense_best_uses_route_own_top_k_window`（第 6 条 0.99 在窗口外）、`tests/test_answer.py::test_dense_best_uses_only_first_top_k`（SSE 拒答链路，第 6 条 0.99 不救回） | covered | pytest-full.log |

### Requirement: 字面路故障降级

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| 字面路异常时退化为语义路（L124） | unit/api | `test_lexical_failure_degrades_to_dense`（路由中无 lexical 键、dense 透传融合）；`tests/test_answer.py::test_lexical_route_error_degrades_to_dense_answer`（SSE 无 error，正常 delta + source 页码 2） | covered | pytest-full.log |
| 字面路异常且语义路无候选时走既有拒答（L128） | api | `tests/test_answer.py::test_lexical_failure_with_empty_dense_falls_back_to_refusal`（`chunks=[]`、`best_score=0.0`，事件恰为 `game/refusal/done`） | covered | pytest-full.log |

### Requirement: 检索参数配置合法性

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| 非法融合权重被拒绝启动（L135） | unit | `tests/test_config.py::test_config_rejects_negative_or_nonfinite_weight` 的 6 个参数化用例（`rrf_dense_weight`/`rrf_lexical_weight` 两字段 × 负值/NaN/无穷，参数表见 [test_config.py L85-95](../../../../tests/test_config.py#L85-L95)），每个用例均断言 `ValidationError` 文本含对应字段名 | covered | pytest-full.log |
| 候选深度小于 top_k 被拒绝启动（L139） | unit | `test_config_rejects_candidate_limit_below_top_k` | covered | pytest-full.log |
| 未配置新参数时使用合法默认值（L143） | unit | `test_retrieval_config_defaults`（candidate_limit=20、两权重=1.0） | covered | pytest-full.log |

### Requirement(MODIFIED): 相关度不足时判定为无相关内容

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| 问题与知识库无关（L152） | api | `tests/test_query.py::test_refusal_when_score_below_threshold`、`test_refusal_when_no_hits` | covered | pytest-full.log |
| 融合分数不参与判定（L156） | api | `tests/test_answer.py::test_refusal_uses_dense_window_score_not_fused`（融合/词法高分不影响，判定分=dense 窗口 0.30 < 0.39 → refusal） | covered | pytest-full.log |
| 字面命中但稠密分不足时仍判无相关内容（L160） | api | 同上：lexical 候选 `lex-1` 原始分 5.0 但 dense 窗口最高 0.30，SSE 仍为 `game/refusal/done` | covered | pytest-full.log |
| 单一语义路时判定不变（L164） | api/unit | `tests/test_query.py::test_refusal_when_score_below_threshold`；`test_weight_zero_route_excluded_matches_single_route`；19 题真实逐题一致性已由 tasks 6.3/6.5 验证（分数/判定零差异） | covered | pytest-full.log；[6.5-comparison.log](./evidence/6.5-comparison.log) |

## spec: retrieval-evaluation

### Requirement(MODIFIED): 检索指标计算

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| 证据排第 1（L8） | unit | `tests/test_evaluation_metrics.py::test_rank_one_scores` | covered | pytest-full.log |
| 证据排第 3（L12） | unit | `test_rank_three_scores` | covered | pytest-full.log |
| 证据超出前 5 但仍在候选深度内（L16） | unit | `test_rank_beyond_five_keeps_rank`（排名 8 记明细、Recall/MRR 为 0） | covered | pytest-full.log |
| 多锚点取最靠前命中（L20） | unit | `test_multiple_anchors_take_best_rank_and_count`（排名 2、命中锚点 2/2） | covered | pytest-full.log |
| 汇总为算术平均（L24） | unit | `test_summary_is_arithmetic_mean` | covered | pytest-full.log |
| 可回答题为 0 时输出空值（L28） | unit | `test_empty_answerable_set_returns_null` | covered | pytest-full.log |
| 检索结果为空（L32） | unit | `tests/test_evaluation_runner.py::test_empty_retrieval_marks_zero` | covered | pytest-full.log |
| 排名基于融合后列表而非单路列表（L36） | unit | `tests/test_evaluation_runner.py::test_rank_computed_on_fused_candidate_list`（仅 lexical 召回的证据按融合排名记第 4） | covered | pytest-full.log |

### Requirement(MODIFIED): 拒答判定混淆矩阵

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| 全部判定正确（L43） | unit | `test_confusion_all_correct` | covered | pytest-full.log |
| 混入漏拒与误拒（L47） | unit | `test_confusion_counts_missed_and_false_refusal_rates`（含分类分母比率） | covered | pytest-full.log |
| 阈值来自配置（L51） | unit | `test_confusion_threshold_from_settings`；非法域 `tests/test_config.py::test_threshold_out_of_range_is_rejected` | covered | pytest-full.log |
| 候选深度大于 top_k 时只用前 top_k（L55） | unit | `tests/test_evaluation_metrics.py::test_refusal_uses_only_top_k`、`tests/test_evaluation_runner.py::test_refusal_uses_dense_raw_score` | covered | pytest-full.log |
| 每题记录最高相关度与判定（L59） | unit | `test_details_record_rank_and_anchor_counts`、`test_refusal_uses_dense_raw_score` | covered | pytest-full.log |
| 融合不改变逐题拒答判定（L63） | unit + integration | 自动化：`test_refusal_uses_dense_raw_score`（融合后判定仍取 dense 原始分窗口）；真实 19 题 `best_score`/判定/四项计数与基线逐题一致（tasks 6.3/6.5） | covered | pytest-full.log；[6.5-comparison.log](./evidence/6.5-comparison.log) |

### Requirement(MODIFIED): 结果存档与可比性快照

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| 存档包含快照与逐题明细（L70） | unit | `test_snapshot_fields_present`、`test_snapshot_records_routes_and_weights` | covered | pytest-full.log |
| 参数一致时可比标识相同（L74） | unit | `test_comparable_key_stable_across_runs` | covered | pytest-full.log |
| top_k 变化时可比标识不同（L78） | unit | `test_comparable_key_changes_with_top_k` | covered | pytest-full.log |
| 权重或路由集合变化时可比标识不同（L82） | unit | `test_comparable_key_changes_with_routes_and_weights`（dense-only 与 hybrid 标识不同；跨标识一次性回归核对按 spec 约定处理） | covered | pytest-full.log |
| 代码版本差异只告警（L86） | unit | `test_code_revision_warns_without_changing_key` | covered | pytest-full.log |
| 同一快照重复运行结果一致（L90） | unit + integration | 自动化：`test_repeat_run_summary_identical`；真实索引副本连续两次批跑 summary 与逐题排名/分数 diff 为空（task 6.6，仅两个时间戳不同） | covered | pytest-full.log；[6.6-consistency-diff.log](./evidence/6.6-consistency-diff.log) |

### Requirement(MODIFIED): 评测报告输出

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| 报告含总体指标与未命中清单（L97） | unit | `test_report_contains_metric_table_and_misses` | covered | pytest-full.log |
| 报告标注未采集要点（L101） | unit | `test_report_marks_missing_answers` | covered | pytest-full.log |
| 报告标注锚点未命中题目（L105） | unit | `test_report_lists_unmatched_anchors` | covered | pytest-full.log |
| 分组指标标注样本数（L109） | unit | `test_report_group_metrics_mark_sample_size` | covered | pytest-full.log |
| 报告展示路由集合与融合权重（L113） | unit | `test_report_renders_routes_and_weights`（检索参数区渲染 routes 与两个权重） | covered | pytest-full.log |

## 真实模型离线评测结果（tasks 6.2–6.6，2026-12-16）

评测均使用本地 `bge-small-zh-v1.5`，脚本自动复制 `data/qdrant` 到临时目录，未改动项目数据；每题 `best_score` 按 round 4 比较。

### 6.2 / 6.3 dense-only 无偏复跑（`RRF_LEXICAL_WEIGHT=0`，在同一条 PowerShell 命令内设置）

- 命令输出：`Recall@1=0.3636 Recall@3=0.7273 Recall@5=0.9091 MRR@5=0.5758`，拒答 `1/7/0/11`，要点覆盖 `0.8182`，与基线一致；评测脚本本身批跑成功即满足 6.2。
- 逐题 diff（19 题 id 集合相同）：`best_score`（round 4）、`predicted_refuse`、`first_evidence_rank` 差异均为 **NONE**；`summary` 完全相等；`snapshot.index` 相等；黄金集 checksum（`83b8cdac…08c9`）与答案文件 checksum（`3066e089…9226`）相等。
- 快照差异仅为新增的 `rrf_dense_weight=1.0` / `rrf_lexical_weight=0.0` 字段，`routes` 仍为 `["dense"]`；可比标识按 spec 设计由 `07aa0c3d` 变为 `9f973e66`（权重进入 key，跨标识一次性回归核对已由本次逐题 diff 完成）。
- 证据：[6.3-dense-only-run.log](./evidence/6.3-dense-only-run.log)、[6.3-dense-only-diff.log](./evidence/6.3-dense-only-diff.log)、[dense-only-rerun.json](./evidence/dense-only-rerun.json) / [.md](./evidence/dense-only-rerun.md)。

### 6.4 混合跑（默认等权 1.0/1.0）

- 产物：[eval/results/2026-12-16-carpe-diem-hybrid.json](../../../../eval/results/2026-12-16-carpe-diem-hybrid.json)、[eval/evaluation-baseline-hybrid.md](../../../../eval/evaluation-baseline-hybrid.md)；控制台日志 [6.4-hybrid-run.log](./evidence/6.4-hybrid-run.log)。
- 汇总：`Recall@1=0.3636 Recall@3=1.0000 Recall@5=1.0000 MRR@5=0.6515`，拒答 `1/7/0/11` 不变，要点覆盖 `0.8182`，锚点未命中 0；可比标识 `9929d7df`，快照 `routes=["dense","lexical"]`、两权重均为 `1.0`。

### 6.5 输入快照前置核对 + 逐题回归（全部 PASS）

完整输出见 [6.5-comparison.log](./evidence/6.5-comparison.log)：

- 前置核对四项全 PASS：index（`game_chunk_count=39`、`low_quality_chunk_count=1`、document checksum `4903ec85…c14d0`、chunk_params）、黄金集（checksum 一致且 19 题=11 可答+8 拒答）、答案文件 checksum、`top_k=5`/`similarity_threshold=0.39`/embedding/`candidate_limit=20`。
- q06 排名 **10 → 2**，满足 ≤5；q01 4→2、q02 4→3，q03/q04/q05/q07/q08/q09/q10/q11 排名不变（1/1/1/2/3/2/1/2），**无任何可答题回退**。
- 19 题 `best_score` 与 `predicted_refuse` 与基线**逐题相等**（混合只改融合排名，不改 dense 原始分窗口判定）。
- 汇总门槛全 PASS：Recall@3 `0.7273→1.0000`、Recall@5 `0.9091→1.0000`、MRR@5 `0.5758→0.6515`、Recall@1 与要点覆盖率持平；拒答四项 `1/7/0/11` 完全相等。
- 等权 1.0/1.0 即通过全部验收，**task 6.7 权重扫描未触发**；未使用零权重存档冒充混合达标（6.3 的零权重存档仅用于无偏复跑验证）。

### 6.6 连续两次一致性

- 连续两次真实批跑（[6.6-run1.log](./evidence/6.6-run1.log)、[6.6-run2.log](./evidence/6.6-run2.log)；[consistency-run1.json](./evidence/consistency-run1.json)、[consistency-run2.json](./evidence/consistency-run2.json)）：可比标识同为 `9929d7df`，summary 相等，run1/run2/正式混合存档三者逐题 `first_evidence_rank` 与 round4 `best_score` 差异为 **NONE**。
- 完整存档深比（2026-12-17 用归档 JSON 重新做路径级深比并订正早期含混表述）：run1 vs run2、run1 vs 正式 hybrid 存档均**只有 `/snapshot/generated_at` 一个路径不同**（存档顶层键为 `by_question_type`/`comparable_key`/`details`/`snapshot`/`summary`，不存在顶层 `generated_at` 字段），排除该路径后完全相等；路径级输出、时间戳字面值与订正说明已追加到 [6.6-consistency-diff.log](./evidence/6.6-consistency-diff.log) 末尾。

## 端到端验收（task 7.4，2026-12-16）

- 停掉 2026-12-15 启动的旧代码 uvicorn（PID 24604），用项目 `.venv` 启动当前分支代码；`GET /health/ready` 约 70s 返回 `config/games(3)/vector_store/embedding = ok`。
- **q06**（`起始玩家會拿取多少分的分數牌？`，显式传 `game_id=37d613f8…`）：SSE 序列 `game → 29×delta → source(5 条) → done`；拼接回答明确「起始玩家拿取 **8 分**的分數牌」并补充 2/3/4 人规则；来源含第 3 页「遊戲設置 > 每位玩家拿取：」与第 10–11 页相关章节；`retrieval_complete` 日志 `chunks=5 best_score=0.7141 route_counts={"dense":20,"lexical":20}`。
- **q12**（应拒答题「今天北京的天气怎么样？」）：SSE 序列 `game → refusal(NO_RELEVANT_CONTENT) → done`；日志 `best_score=0.308 route_counts={"dense":20,"lexical":0}`，低于 0.39 阈值且词法路无候选，走既有拒答。
- 证据文件：[7.4-summary.txt](./evidence/7.4-summary.txt)（可读拼接与来源页码）、[7.4-q06.sse.txt](./evidence/7.4-q06.sse.txt)、[7.4-q12.sse.txt](./evidence/7.4-q12.sse.txt)、[7.4-server-log-excerpt.jsonl](./evidence/7.4-server-log-excerpt.jsonl)（request_id 贯穿）。
- E2E 过程发现并修复一个可观测性缺口：`retrieval_complete` 新增的 `route_counts`/`top_chunks` 最初被 [app/logging_setup.py](../../../../app/logging_setup.py) 的 JSON 字段白名单丢弃；已把两字段加入 `_EXTRA_FIELDS`，并在 `tests/test_answer.py::test_retrieval_complete_log_records_route_counts` 中增加 `JsonFormatter` 落盘断言，修复后重跑全量 **290 passed** 并重新采集了上述日志。
- 本期无前端代码改动，按 tasks 7.4 约定以 API/SSE + JSON 日志替代浏览器截图。

## 归档记录（2026-12-17）

- 维护者完成文档/证据审查并确认方案 A：在推送/建 PR 与 backlog 回填之前，先在 `change/retrieval-recall-uplift` 分支本地归档（沿用基线变更归档提交先于合并的仓库先例）；OpenSpec CLI 的 30/34 任务计数警告（8.1–8.4 未完成）已经维护者明确确认，仅勾选有实际命令与移动结果为证的 8.2。
- delta 已智能合并到主规格：[rule-retrieval/spec.md](../../../specs/rule-retrieval/spec.md) 合并 6 条 ADDED + 1 条 MODIFIED（共 12 个需求），[retrieval-evaluation/spec.md](../../../specs/retrieval-evaluation/spec.md) 合并 4 条 MODIFIED（共 8 个需求）；主规格无 `## ADDED/MODIFIED/... Requirements` 残留，`openspec validate --specs --strict` → 9 passed, 0 failed。
- change 目录移动到 [archive/2026-12-17-retrieval-recall-uplift/](./)（本文件内指向仓库根 `app/`、`tests/`、`eval/` 的相对链接深度已同步增加一级）；归档后 `openspec validate --all --strict` → **9 passed, 0 failed**（活动 changes 为空，仅 9 个主规格 item），完整输出与「按 change 名称校验返回 Unknown item 属预期」的说明追加于 [gate-output.log](./gate-output.log) 末段。
- 归档前已形成 3 个本地提交：`2f8060f`（实现+测试）、`ce49287`（混合评测产物）、`0894878`（change 文档与证据）；主规格同步与目录移动作为第 4 个归档提交。
- 剩余交付项：8.1 推送分支并创建 PR（目标分支待维护者确认：直接指向 `main` 会包含基线分支 2 个未合并提交，或堆叠到 `change/retrieval-evaluation-baseline`）、8.3 回填 `openspec/backlog.md`、8.4 合并并同步推送 `main`；均未执行、等待授权。

## 结论

- 两份 spec 的全部 `unit`/`api` 场景均映射到自动化测试且状态为 `covered`（最终全量 290 passed；归档前 change+主规格 strict 为 10 项全过，归档后活动校验项为 9 个主规格、9 项全过）；tasks 6.2–6.6 的真实模型评测与 task 7.4 的服务级 SSE 证据均已取得并随归档目录保存。
- 唯一未执行的条件项 6.7 因等权一次达标而无需触发。
- 实现、评测、证据与归档动作均已在本地提交/落盘；8.1 推送与 PR、8.3 backlog 回填、8.4 合并推送仍需维护者明确授权。

## 推送 main 交付记录（2026-12-18）

- **8.3 已完成**：backlog 回填提交 `2382648`（`docs(backlog): 回填 retrieval-recall-uplift 混合召回结论（8.3）`），提交前 `openspec validate --all --strict` → 9 passed, 0 failed；更新点为 BL-001、BL-012、BL-019 与「已完成 / 已声明但未实施」两节，详见 [backlog.md](../../../../backlog.md)。
- **交付方式变更**：维护者于 2026-12-18 明确指示「直接推送到 main 分支」，替代 task 8.1 原定的「推送 change 分支 + 创建 PR」。全部实现与文档提交（`2f8060f`、`ce49287`、`0894878`、`3ba0373`、`2382648`）均先落在 `change/retrieval-recall-uplift`，未直接在 `main` 编写代码。
- **首次推送（代码 + 归档 + backlog）**：`git fetch origin` 后 `git rev-list --left-right --count origin/main...HEAD` 为 `0 7`（远端无新提交、可快进）；`git checkout main` 后 `git merge --ff-only change/retrieval-recall-uplift` 输出 `Updating 47182fe..2382648 Fast-forward`（70 files changed, 11846 insertions），基线 change `retrieval-evaluation-baseline` 的两个未合并提交 `59d0eba`、`0487d1e` 随快进一并进入 `main`（维护者在明确知悉「直推 main 会包含这两个提交」后授权）；`git push origin main` 实际输出 `47182fe..2382648  main -> main`，exit code 0（PowerShell 把 git 的 stderr 进度包装成红色 NativeCommandError，非失败）。
- **远端核验**：推送后 `git ls-remote origin refs/heads/main` 返回 `23826487333ad9c5367a81635f21169486dc935e`，与本地 `main`、`change/retrieval-recall-uplift` 指向完全一致；`git status -sb` 为 `## main...origin/main`，无 ahead/behind。
- **第二次推送（本证据提交）**：本节与 tasks.md 8.1/8.4 勾选作为推送后的文档证据提交，在 change 分支形成后再次 `--ff-only` 合并到 `main` 并推送；该提交自身 hash 不内联自指，最终远端状态以 `git ls-remote origin refs/heads/main` 与 `git log --oneline origin/main` 为准。
- 至此 task 8 的 8.1–8.4 全部关闭（8.1 的 PR 环节经维护者明确授权以直推 main 替代）；change 分支本地保留、未推送远端，远端无同名分支，无需清理 PR。

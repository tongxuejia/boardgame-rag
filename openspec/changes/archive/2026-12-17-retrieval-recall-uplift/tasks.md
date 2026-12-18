# Tasks

## 1. 规格与红灯测试

- [x] 1.1 规格先行：运行 `openspec validate "retrieval-recall-uplift" --strict`，输出记录到 `verification.md`；修订后的规格须经维护者明确确认后才进入实现
- [x] 1.2 阶段 A：用 `openspec-scenario-verify` 为 `unit` / `api` 场景先写测试并确认红灯（先落签名占位，让红灯原因落在 `NotImplementedError` 而非 `ImportError`），红灯输出记入 `verification.md`：新增 `tests/test_retrieval_lexical.py`、`tests/test_retrieval_hybrid.py`，并在现有 `tests/test_retrieval.py`（现有 `fuse` 与单路分数透传用例所在文件，不新建 `tests/test_fusion.py`）扩充融合与 `RouteResults` 用例

## 2. 字面检索路

- [x] 2.1 `app/retrieval/lexical.py` 实现切词：NFKC 归一化、中文相邻二字组、长度 1 的 CJK 片段取单字、字母数字连续串折叠小写、标点空白丢弃，验证 `tests/test_retrieval_lexical.py::test_tokenize_cjk_bigrams`、`test_tokenize_single_char_fragment`、`test_tokenize_alnum_folds_case`、`test_tokenize_nfkc_width`、`test_tokenize_punctuation_only_returns_empty`
- [x] 2.2 实现 `Bm25Index.rebuild(rows)`：按 `game_id` 分别统计 `df`、`avgdl` 与文档长度，索引文本为「章节路径 + 正文」（与 `indexer.write()` 的 embedding 输入一致），跳过 `low_quality=True`，验证 `test_rebuild_skips_low_quality`、`test_rebuild_keeps_games_separate`、`test_rebuild_indexes_section_path_with_body`
- [x] 2.3 实现 `Bm25Index.search(query, limit, game_id)`：必须传非空 `game_id`、按游戏检索、BM25 分数降序且同分按 `chunk_id` 升序、最多返回 `limit` 条、无命中返回空列表、空索引与空词元返回空列表，验证 `test_search_filters_by_game`、`test_search_respects_limit`、`test_search_returns_empty_on_no_match`、`test_search_prefers_rare_word_over_common_word`、`test_search_tie_break_by_chunk_id`、`test_search_empty_index_and_empty_tokens_return_empty`
- [x] 2.4 实现写时复制重建：局部构建完整新索引后整体替换引用，`rebuild` 期间读取方看到完整旧版本，验证 `test_search_during_rebuild_sees_consistent_snapshot`
- [x] 2.5 重建失败语义：`rebuild` 抛错时不替换旧索引引用、旧版本仍可检索且异常可被调用方捕获记录，验证 `test_failed_rebuild_keeps_previous_snapshot`

## 3. 混合检索与融合

- [x] 3.1 `app/retrieval/fusion.py` 增加 `dense_weight` / `lexical_weight`（默认 1.0，`RRF_K=60` 不变）：权重为 0 的路由在融合前排除，单路激活时透传原始分，两路均为 0 返回空，同分按 `chunk_id` 升序，验证 `tests/test_retrieval.py::test_weight_zero_route_excluded_matches_single_route`、`test_weights_shift_order`、`test_equal_weights_unchanged_from_default`、`test_both_weights_zero_returns_empty`、`test_fuse_tie_break_by_chunk_id`；确认既有 `test_fusion_single_route_keeps_scores` 与 `test_fusion_two_routes_deduplicates` 保持绿
- [x] 3.2 `app/retrieval/base.py` 增加 `RouteResults.dense_best(top_k)`：取 `dense` 路**自身有序列表前 `top_k` 条**原始分最大值（不足取全部，无 dense 路返回 0.0），验证 `tests/test_retrieval_hybrid.py::test_dense_best_uses_route_own_top_k_window`（用非降序桩锁定切片语义）、`test_dense_best_ignores_lexical_route`、`test_dense_best_zero_without_dense_hits`
- [x] 3.3 `app/retrieval/hybrid.py` 实现 `HybridRetriever`：两路各取候选深度、返回 `dense` / `lexical` 两组命中、单路为空仍返回另一路、两路皆空返回空、`game_id` 为空时不调用字面路，验证 `test_returns_both_routes`、`test_single_route_still_returns_hits`、`test_both_routes_empty_returns_empty`、`test_missing_game_id_skips_lexical_route`
- [x] 3.4 字面路故障降级：`HybridRetriever` 捕获 `index.search` 异常、记录降级日志并仅返回 dense 路结果，验证 `test_lexical_failure_degrades_to_dense`
- [x] 3.5 `app/storage/qdrant_store.py` 的 `scroll_chunks` 补 `section_path` 字段（只读接口，不改其他存储逻辑），验证 `tests/test_qdrant_store.py::test_scroll_chunks_returns_texts_and_flags`（在现有用例上补 `section_path` 断言）

## 4. 配置、装配与一致性钩子

- [x] 4.1 `app/config.py` 增加 `retrieval_candidate_limit: int = 20`、`rrf_dense_weight: float = 1.0`、`rrf_lexical_weight: float = 1.0`，并加校验：权重有限非负（拒绝负数/NaN/无穷）、候选深度 ≥1 且 ≥ `top_k`，验证 `tests/test_config.py::test_retrieval_config_defaults`、`test_config_rejects_negative_or_nonfinite_weight`、`test_config_rejects_candidate_limit_below_top_k`
- [x] 4.2 `app/services.py` 启动时用 `scroll_chunks()` 全量构建 `Bm25Index` 并装配 `HybridRetriever`（注入权重与候选深度），验证 `tests/test_services.py::test_build_services_wires_hybrid_retriever`（或等价用例）通过
- [x] 4.3 `app/ingestion/service.py` 在 `write()` 与 sqlite 提交成功后触发词法索引重建，重建异常被捕获记录且不改变入库任务成功状态，验证 `tests/test_retrieval_hybrid.py::test_lexical_index_rebuilt_after_ingestion`、`test_ingestion_commit_unaffected_by_rebuild_failure`
- [x] 4.4 `app/api/games.py` 删除资料（`wait=True`）成功后触发词法索引重建，重建异常不回滚删除主操作，验证 `test_lexical_index_rebuilt_after_document_delete`、`test_delete_commit_unaffected_by_rebuild_failure`

## 5. 线上检索与拒答口径

- [x] 5.1 `app/answer.py` 用 `retrieval_candidate_limit` 作为每路 retrieve 的 limit，再 `fuse(route_results, settings.top_k)` 截断；阈值判定改用 `route_results.dense_best(settings.top_k)`，验证 `tests/test_answer.py::test_refusal_uses_dense_window_score_not_fused`、`test_candidate_depth_passed_to_retriever`、`test_dense_best_uses_only_first_top_k`
- [x] 5.2 字面路异常时问答链路不返回 `VECTOR_STORE_UNAVAILABLE`，验证 `tests/test_answer.py::test_lexical_route_error_degrades_to_dense_answer`
- [x] 5.3 两路生效时线上回答链路仍能返回来源、页码与 SSE 事件，既有 `tests/test_answer.py` 与 API 测试全绿（最终全量 290 passed，见 7.2 与 `pytest-full.log`；含 `tests/test_query.py` 全部 SSE 用例）

## 6. 评测适配与基线对比

- [x] 6.1 `app/evaluation/runner.py` 融合后按候选深度截断得到评测排名列表（`first_evidence_rank`/Recall/MRR 基于该列表），快照记录实际 `routes` 集合与两个融合权重，拒答判定改用 `dense_best(top_k)`，报告渲染路由集合与权重，验证 `tests/test_evaluation_runner.py::test_snapshot_records_routes_and_weights`、`test_refusal_uses_dense_raw_score`、`test_rank_computed_on_fused_candidate_list`、`test_report_renders_routes_and_weights`、`test_comparable_key_changes_with_routes_and_weights`
- [x] 6.2 `scripts/evaluate_retrieval.py` 装配 `HybridRetriever`；`--candidate-limit` 默认改为 `None`（缺省取 `settings.retrieval_candidate_limit`，显式传参优先），保留 `--golden`/`--json`/`--report`/`--answers` 参数；`--help` 输出留档 gate-output.log，真实批跑成功（6.3/6.4/6.6 共 4 次），见 `verification.md`
- [x] 6.3 **重构无偏验证（dense-only 复跑）**：用新代码以 `RRF_LEXICAL_WEIGHT=0` 跑同一黄金集到临时存档，确认 19 题逐题 `best_score`（round 4）、`predicted_refuse` 与汇总四项计数和基线 `eval/results/2026-12-16-carpe-diem.json` 完全一致（实际：逐题 rank/score/refuse 零差异、summary 相等），命令与 diff 输出见 `verification.md` 与 `evidence/6.3-*`
- [x] 6.4 生成混合路新存档与报告：实际产物为 `eval/results/2026-12-16-carpe-diem-hybrid.json` 与 `eval/evaluation-baseline-hybrid.md`（命令同 tasks 模板），汇总 Recall@1/3/5=0.3636/1.0000/1.0000、MRR@5=0.6515，快照 routes=`["dense","lexical"]`、权重 1.0/1.0，已记入 `verification.md`
- [x] 6.5 **输入快照前置核对 + 逐题回归对比**：四项前置核对全 PASS（chunk=39、低质量=1、checksums、黄金集 19 题、答案 checksum、top_k=5/threshold=0.39/embedding/candidate_limit=20）；q06 排名 10→2（≤5）；q01 4→2、q02 4→3，其余 8 题排名不变，无回退；Recall@3/5 与 MRR 提升、Recall@1 与要点覆盖持平；19 题 `best_score`/判定逐题相等、拒答四项 1/7/0/11；完整只读对比输出见 `evidence/6.5-comparison.log` 与 `verification.md`
- [x] 6.6 **可复现性**：连续两次真实批跑可比标识同为 `9929d7df`，汇总块与逐题 `first_evidence_rank`/`best_score` diff 为 NONE（完整 JSON 仅两个 `generated_at` 时间戳不同），命令与 diff 见 `evidence/6.6-*` 与 `verification.md`
- [x] 6.7 **调参决策闸门**：等权 1.0/1.0 已一次通过 6.5 全部门槛，**未触发权重扫描**，代码默认权重即达标存档的 1.0/1.0，无需修订 proposal/spec；零权重存档仅用于 6.3 无偏复跑，未用于冒充混合达标

## 7. 文档、端到端证据与闸门

- [x] 7.1 `.env.example` 与 `README.md` 增补 `RETRIEVAL_CANDIDATE_LIMIT`、`RRF_DENSE_WEIGHT`、`RRF_LEXICAL_WEIGHT` 的取值域、默认值、零权重回退语义与调参影响，说明评测脚本候选深度优先级（CLI > 配置 > 20）；README 中的评测命令已在 6.3/6.4/6.6 实际执行、服务启动命令已在 7.4 实际执行，均可直接运行
- [x] 7.2 用 `openspec-scenario-verify` 阶段 B 补齐 `gap`、把场景状态从 `red` 更新为 `covered`，全量 `.\.venv\Scripts\python.exe -m pytest -q --tb=short -rf` 输出记入 `verification.md`（最终 290 passed，pytest-full.log；289→290 为 7.4 前补的日志字段/formatter 测试）
- [x] 7.3 运行 `openspec validate "retrieval-recall-uplift" --strict` 与 `openspec validate --all --strict`，完整输出记入 `verification.md`（gate-output.log：change valid；10 passed, 0 failed）
- [x] 7.4 **端到端验收证据**：已用当前分支代码启动 uvicorn（127.0.0.1:8000，`/health/ready` ok），实际发起 q06「起始玩家會拿取多少分的分數牌？」与应拒答题 q12「今天北京的天气怎么样？」，SSE 原文、可读摘要、来源页码（q06 含第 3/10/11 页等 5 条来源）与含 `route_counts={"dense":20,"lexical":20}` / `{"dense":20,"lexical":0}` 的 `retrieval_complete` 日志均存入 `openspec/changes/retrieval-recall-uplift/evidence/`（`7.4-*`）并在 `verification.md` 引用；本期无前端代码改动，以 API/SSE 证据替代浏览器截图；过程中发现的日志白名单缺口已修复并补测试（最终全量 290 passed）

## 8. 交付与归档

- [x] 8.1 所有实现与红灯测试在 change 分支提交（不提交到 `main`），推送并创建 PR；PR 描述链接 `proposal.md`、`verification.md` 与 evidence 目录
  - 2026-12-18 执行口径变更：实现/红灯测试/评测/文档共 5 个提交均在 `change/retrieval-recall-uplift` 分支完成（`2f8060f`、`ce49287`、`0894878`、`3ba0373`、`2382648`），未直接在 `main` 上编写。维护者明确指示「直接推送到 main 分支」，**不推送 change 分支、不创建 PR**，原定 PR 流程由 8.4 的快进合并 + 直推 `main` 替代；归档文档与 evidence 链接随提交进入 `main`，路径为 `openspec/changes/archive/2026-12-17-retrieval-recall-uplift/`。
- [x] 8.2 维护者审查通过、tasks 全部勾选、pytest 全绿、strict 校验通过、端到端证据入库后，按流程执行 `openspec archive retrieval-recall-uplift` 同步主规格，并再次运行 `openspec validate --all --strict`（2026-12-17 执行并留证：delta 已同步两份主规格，`openspec validate --specs --strict` 9 passed；change 移至 `openspec/changes/archive/2026-12-17-retrieval-recall-uplift/`；归档后 `openspec validate --all --strict` 9 passed/0 failed、活动 changes 为空，输出见 gate-output.log 末段。说明：维护者选择方案 A，在 8.1 推送/PR 与 8.3/8.4 完成前先行本地归档；CLI 报告 30/34（8.1–8.4 未完成）警告已经维护者明确确认，8.1/8.3/8.4 无完成证据故保持未勾）
- [x] 8.3 归档后回填 `openspec/backlog.md`：`BL-012` 在保留历史结论的前提下追加状态演进（混合召回已实现并按本次验收结果记录，若结论为默认关闭则如实写明）；`BL-001`、`BL-019` 引用新 hybrid 存档、逐题排名对比与权重扫描数据；更新或删除「已声明但未实施的方向」中「BM25 / 混合检索（当前仅 dense + 预留融合步骤）」一行，避免与已归档能力矛盾
  - 2026-12-18 完成并随独立 docs 提交：①BL-012 保留 2026-12-14 手工实验与「归一化需更多规则书验证」原结论，追加混合路默认开启（等权 1.0/1.0）、门限与融合分解耦、q06 10→2/q01 4→2/q02 4→3 与汇总指标，并明确原始手工题不在 19 题黄金集、未单独复测，6.7 权重扫描未触发；②BL-001 排名基线更新为 hybrid 存档 `9929d7df`（Recall@1 仍 0.3636，reranker 待办不变），引用 `evidence/6.5-comparison.log` 与零权重存档 `9f973e66`，如实注明无权重扫描表；③BL-019 引用三份存档（`07aa0c3d`/`9929d7df`/`9f973e66`）逐题 `best_score`/判定相等的证据（6.5 与 `6.3-dense-only-diff.log`），注明阈值扫描表仍不存在、6.7 不产生阈值数据；④「已声明但未实施的方向」删除 BM25 行，「已完成」节新增混合检索条目。
- [x] 8.4 按仓库流程合并 PR 并同步推送 `main`（含归档后的 openspec 目录与 evidence）
  - 2026-12-18 按维护者「直接推送到 main 分支」授权执行（无 PR）：`git fetch origin` 后 `origin/main...HEAD` 为 `0 7`（纯快进、无分叉）；`git checkout main` → `git merge --ff-only change/retrieval-recall-uplift`，输出 `Updating 47182fe..2382648 Fast-forward`（70 files changed），基线 change 的两个未合并提交 `59d0eba`、`0487d1e` 一并进入 `main`（维护者事前已知悉并授权）；`git push origin main` 输出 `47182fe..2382648  main -> main`，exit 0。推送后 `git ls-remote origin refs/heads/main` = `23826487333ad9c5367a81635f21169486dc935e`，与本地 `main` 一致。本条与 8.1 勾选、verification 交付记录组成证据提交，随后再次快进推送 `main`（最终远端 hash 以 `git ls-remote` 为准）。

## Workflow follow-up

- 归档 change 并同步主规格后，本文件随 change 移入 `openspec/changes/archive/`；后续 reranker（`BL-001`）与阈值扫描（`BL-019`）以本次 hybrid 存档为新基线另行立项。

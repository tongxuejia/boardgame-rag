# Tasks

## 1. 规格与红灯测试

- [x] 1.1 规格先行：运行 `openspec validate "retrieval-evaluation-baseline" --strict`，输出记录到 `verification.md`
- [x] 1.2 阶段 A：用 `openspec-scenario-verify` 为 `unit` / `api` 场景先写测试并确认红灯，红灯输出记入 `verification.md`（红灯测试留在 change 分支）：`tests/test_evaluation_golden.py`、`tests/test_evaluation_metrics.py`、`tests/test_evaluation_runner.py`、`tests/test_qdrant_store.py` 新增用例

## 2. 存储层只读接口

- [x] 2.1 `QdrantStore.scroll_chunks(game_id)` 分页返回切块 `id`、`text`、`low_quality`、`checksum`，不改 `query`/`upsert`/`delete_*`，验证 `tests/test_qdrant_store.py::test_scroll_chunks_returns_texts_and_flags`、`test_scroll_chunks_filters_by_game` 通过

## 3. 黄金集

- [x] 3.1 `app/evaluation/golden.py` 实现加载与结构校验（必填字段、`question_type` 取值、应拒答题与可回答题一致性、`id` 唯一、校验和），验证 `tests/test_evaluation_golden.py::test_load_valid_golden_set`、`test_missing_evidence_anchors_rejected`、`test_refusal_item_with_evidence_rejected`、`test_unknown_question_type_rejected`、`test_duplicate_item_id_rejected`、`test_checksum_is_content_sensitive` 通过
- [x] 3.2 实现锚点核对（NFKC + 去空白 + casefold、未命中列出、重复命中告警），验证 `tests/test_evaluation_golden.py::test_anchor_match_ignores_width_whitespace_and_case`、`test_unmatched_anchors_reported`、`test_duplicate_anchor_matches_warn` 通过
- [x] 3.3 新增 `eval/golden/retrieval.json`：11 条可回答题（q01–q11，补 `question_type`、`evidence_anchors`、`key_points`）+ 8 条应拒答题（原 2 条 + 6 条同游戏难负例）；锚点从 `scroll_chunks` 导出的切块文本中挑选，验证 `.\.venv\Scripts\python.exe scripts\evaluate_retrieval.py --golden eval\golden\retrieval.json --check-golden` 输出「未命中：0」

## 4. 指标计算

- [x] 4.1 `app/evaluation/metrics.py` 实现 `first_evidence_rank`、`matched_anchors`、`recall_at`、`mrr_at`、`retrieval_scores`，验证 `tests/test_evaluation_metrics.py::test_rank_one_scores`、`test_rank_three_scores`、`test_rank_beyond_five_keeps_rank`、`test_multiple_anchors_take_best_rank_and_count`、`test_summary_is_arithmetic_mean`、`test_empty_answerable_set_returns_null` 通过
- [x] 4.2 实现拒答混淆矩阵与分类率（阈值来自配置、只用前 `top_k`），验证 `tests/test_evaluation_metrics.py::test_confusion_all_correct`、`test_confusion_counts_missed_and_false_refusal_rates`、`test_confusion_threshold_from_settings`、`test_refusal_uses_only_top_k` 通过
- [x] 4.3 实现答案要点覆盖率（归一化匹配、未提供返回空值并列出缺失要点），验证 `tests/test_evaluation_metrics.py::test_coverage_all_points`、`test_coverage_partial_points_lists_missing`、`test_coverage_none_when_answer_missing`、`test_coverage_ignores_width_whitespace_and_case` 通过

## 5. 批跑与隔离

- [x] 5.1 `app/evaluation/runner.py` 实现 `evaluate()`：候选深度检索、指标汇总、按问法分组、逐题明细；拒答判定只用前 `top_k`，验证 `tests/test_evaluation_runner.py::test_summary_matches_expected`、`test_details_record_rank_and_anchor_counts`、`test_empty_retrieval_marks_zero` 通过
- [x] 5.2 实现锚点未命中默认终止与 `--allow-unmatched` 剔除分母，验证 `tests/test_evaluation_runner.py::test_unmatched_anchors_abort_run`、`test_allow_unmatched_excludes_from_denominator` 通过
- [x] 5.3 实现索引副本隔离（复制、结束清理、缺目标游戏报错并列出库内 `game_id`、复制失败可读错误），验证 `tests/test_evaluation_runner.py::test_source_data_unmodified`、`test_temp_dir_removed`、`test_missing_game_chunks_error_lists_available_ids` 通过
- [x] 5.4 新增命令 `scripts/evaluate_retrieval.py`（`--golden`、`--json`、`--report`、`--answers`、`--candidate-limit`、`--game-id`、`--check-golden`、`--allow-unmatched`），直接构造 `QdrantStore` + `LocalEmbedder` + `QdrantRetriever`（不调用 `build_services`），验证 `.\.venv\Scripts\python.exe scripts\evaluate_retrieval.py --help` 列出全部参数

## 6. 存档、报告与基线

- [x] 6.1 实现 JSON 存档与 `comparable_key`（含 `code.revision`，代码版本只告警不进标识），验证 `tests/test_evaluation_runner.py::test_snapshot_fields_present`、`test_comparable_key_stable_across_runs`、`test_comparable_key_changes_with_top_k`、`test_code_revision_warns_without_changing_key`、`test_repeat_run_summary_identical` 通过
- [x] 6.2 实现 markdown 报告（总体表、分组标注题数、未命中清单含排名与锚点数、要点未覆盖、锚点未命中、未采集标注），验证 `tests/test_evaluation_runner.py::test_report_contains_metric_table_and_misses`、`test_report_marks_missing_answers`、`test_report_lists_unmatched_anchors`、`test_report_group_metrics_mark_sample_size` 通过
- [x] 6.3 首次真实基线运行（无入库写入时停服务）：`.\.venv\Scripts\python.exe scripts\evaluate_retrieval.py --golden eval\golden\retrieval.json --json eval\results\2026-12-16-carpe-diem.json --report eval\evaluation-baseline.md`，把汇总指标与快照记入 `verification.md`

## 7. 文档与闸门

- [x] 7.1 `README.md` 增补评测小节：黄金集与答案存档位置、新命令示例、换答案文件的时机、与 `scripts/evaluate.py`（页级历史指标）的区别
- [x] 7.2 用 `openspec-scenario-verify` 阶段 B 补齐 `gap`、把场景状态从 `red` 更新为 `covered`，并把全量 `pytest` 输出记入 `verification.md`：`.\.venv\Scripts\python.exe -m pytest -q --tb=short -rf`
- [x] 7.3 运行 `openspec validate "retrieval-evaluation-baseline" --strict` 与 `openspec validate --all --strict`，输出记入 `verification.md`
- [ ] 7.4 归档后回填 `openspec/backlog.md`：`BL-001`、`BL-002`、`BL-012` 的建议改为引用本评测入口，并新增后续项（答案文本采集流程、卡卡颂黄金集、阈值扫描表）

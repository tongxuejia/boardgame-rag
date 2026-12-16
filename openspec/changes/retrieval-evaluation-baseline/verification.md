# Verification

## 规格校验（实现前）

```powershell
openspec validate "retrieval-evaluation-baseline" --strict
# Change 'retrieval-evaluation-baseline' is valid
```

## 阶段 A：红灯记录（实现前）

分支 `change/retrieval-evaluation-baseline`。为让红灯原因落在 `NotImplementedError`（而非 `ImportError`），先落签名占位：
`app/evaluation/{__init__,golden,metrics,runner}.py` 与 `QdrantStore.scroll_chunks`。

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_evaluation_golden.py tests\test_evaluation_metrics.py `
  tests\test_evaluation_runner.py tests\test_qdrant_store.py -q --tb=no -rf
# 42 failed, 6 passed in 5.70s
```

红灯明细（全部 `NotImplementedError`，无 `ImportError` / 拼写错误）：

```
FAILED tests/test_evaluation_golden.py::test_load_valid_golden_set
FAILED tests/test_evaluation_golden.py::test_missing_evidence_anchors_rejected
FAILED tests/test_evaluation_golden.py::test_refusal_item_with_evidence_rejected
FAILED tests/test_evaluation_golden.py::test_unknown_question_type_rejected
FAILED tests/test_evaluation_golden.py::test_duplicate_item_id_rejected
FAILED tests/test_evaluation_golden.py::test_checksum_is_content_sensitive
FAILED tests/test_evaluation_golden.py::test_anchor_match_ignores_width_whitespace_and_case
FAILED tests/test_evaluation_golden.py::test_unmatched_anchors_reported
FAILED tests/test_evaluation_golden.py::test_duplicate_anchor_matches_warn
FAILED tests/test_evaluation_metrics.py::test_rank_one_scores
FAILED tests/test_evaluation_metrics.py::test_rank_three_scores
FAILED tests/test_evaluation_metrics.py::test_rank_beyond_five_keeps_rank
FAILED tests/test_evaluation_metrics.py::test_multiple_anchors_take_best_rank_and_count
FAILED tests/test_evaluation_metrics.py::test_summary_is_arithmetic_mean
FAILED tests/test_evaluation_metrics.py::test_empty_answerable_set_returns_null
FAILED tests/test_evaluation_metrics.py::test_confusion_all_correct
FAILED tests/test_evaluation_metrics.py::test_confusion_counts_missed_and_false_refusal_rates
FAILED tests/test_evaluation_metrics.py::test_confusion_threshold_from_settings
FAILED tests/test_evaluation_metrics.py::test_refusal_uses_only_top_k
FAILED tests/test_evaluation_metrics.py::test_coverage_all_points
FAILED tests/test_evaluation_metrics.py::test_coverage_partial_points_lists_missing
FAILED tests/test_evaluation_metrics.py::test_coverage_none_when_answer_missing
FAILED tests/test_evaluation_metrics.py::test_coverage_ignores_width_whitespace_and_case
FAILED tests/test_evaluation_runner.py::test_summary_matches_expected
FAILED tests/test_evaluation_runner.py::test_details_record_rank_and_anchor_counts
FAILED tests/test_evaluation_runner.py::test_empty_retrieval_marks_zero
FAILED tests/test_evaluation_runner.py::test_unmatched_anchors_abort_run
FAILED tests/test_evaluation_runner.py::test_allow_unmatched_excludes_from_denominator
FAILED tests/test_evaluation_runner.py::test_missing_game_chunks_error_lists_available_ids
FAILED tests/test_evaluation_runner.py::test_source_data_unmodified
FAILED tests/test_evaluation_runner.py::test_temp_dir_removed
FAILED tests/test_evaluation_runner.py::test_snapshot_fields_present
FAILED tests/test_evaluation_runner.py::test_comparable_key_stable_across_runs
FAILED tests/test_evaluation_runner.py::test_comparable_key_changes_with_top_k
FAILED tests/test_evaluation_runner.py::test_code_revision_warns_without_changing_key
FAILED tests/test_evaluation_runner.py::test_repeat_run_summary_identical
FAILED tests/test_evaluation_runner.py::test_report_contains_metric_table_and_misses
FAILED tests/test_evaluation_runner.py::test_report_marks_missing_answers
FAILED tests/test_evaluation_runner.py::test_report_lists_unmatched_anchors
FAILED tests/test_evaluation_runner.py::test_report_group_metrics_mark_sample_size
FAILED tests/test_qdrant_store.py::test_scroll_chunks_returns_texts_and_flags
FAILED tests/test_qdrant_store.py::test_scroll_chunks_filters_by_game
```

实现前即为绿的既有用例（`tests/test_qdrant_store.py` 6 条：写入-查询-删除往返、按校验和删除、低质量排除与回退、游戏隔离）。

补充说明：

- `tests/test_evaluation_runner.py::test_copy_failure_gives_readable_error` 覆盖「复制失败给出可读错误」场景：用 `monkeypatch` 让 `shutil.copytree` 抛 `PermissionError`，断言错误含「停止服务」。该用例不在 `tasks.md` 列的测试名内，为补齐 `spec.md:74` 场景而加。
- `test_scroll_chunks_filters_by_game` 除按游戏过滤外，还断言 `scroll_chunks(None)` 读全库并返回 `game_id`：脚本用它列出库内实际存在的 `game_id`（`spec.md:70` 的报错需要）。`scroll_chunks` 因此接受 `game_id=None`，是 `design.md` 决策 1 签名的唯一扩展。

## 场景映射：retrieval-evaluation

spec 位置写作 `文件:行号`。阶段 A 的 `red` / `green` 原始记录保留在上方，本节状态为最终状态：`covered` = 有测试覆盖且闸门通过。

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| `retrieval-evaluation:8` 合法黄金集被加载 | unit | `test_evaluation_golden.py::test_load_valid_golden_set` | covered | 阶段 A 红灯 → 阶段 B 转绿 |
| `retrieval-evaluation:12` 可回答题缺少证据锚点被拒绝 | unit | `test_evaluation_golden.py::test_missing_evidence_anchors_rejected` | covered | 同上 |
| `retrieval-evaluation:16` 应拒答题带证据被拒绝 | unit | `test_evaluation_golden.py::test_refusal_item_with_evidence_rejected` | covered | 同上 |
| `retrieval-evaluation:20` 问法标签取值非法被拒绝 | unit | `test_evaluation_golden.py::test_unknown_question_type_rejected` | covered | 同上 |
| `retrieval-evaluation:24` 题目标识重复被拒绝 | unit | `test_evaluation_golden.py::test_duplicate_item_id_rejected` | covered | 同上 |
| `retrieval-evaluation:28` 黄金集校验和对内容敏感 | unit | `test_evaluation_golden.py::test_checksum_is_content_sensitive` | covered | 同上 |
| `retrieval-evaluation:35` 锚点全部命中 | unit | `test_evaluation_golden.py::test_anchor_match_ignores_width_whitespace_and_case`（同时断言未命中与告警为空）+ 真实索引 `--check-golden` | covered | 阶段 B 命令输出「未命中：0；锚点不唯一：0」 |
| `retrieval-evaluation:39` 锚点在索引中不存在 | unit | `test_evaluation_golden.py::test_unmatched_anchors_reported` | covered | 阶段 A 红灯 → 阶段 B 转绿 |
| `retrieval-evaluation:43` 归一化后匹配 | unit | `test_evaluation_golden.py::test_anchor_match_ignores_width_whitespace_and_case` | covered | 同上 |
| `retrieval-evaluation:47` 锚点命中多个切块 | unit | `test_evaluation_golden.py::test_duplicate_anchor_matches_warn` | covered | 同上 |
| `retrieval-evaluation:51` 存在未命中时批跑默认终止 | unit | `test_evaluation_runner.py::test_unmatched_anchors_abort_run`（并断言检索未被调用） | covered | 同上 |
| `retrieval-evaluation:55` 显式放行时移出分母 | unit | `test_evaluation_runner.py::test_allow_unmatched_excludes_from_denominator` | covered | 同上 |
| `retrieval-evaluation:62` 运行不改动项目数据 | unit | `test_evaluation_runner.py::test_source_data_unmodified`（运行前后逐文件 SHA-256 相同） | covered | 同上 |
| `retrieval-evaluation:66` 临时目录被清理 | unit | `test_evaluation_runner.py::test_temp_dir_removed` | covered | 同上 |
| `retrieval-evaluation:70` 索引缺失目标游戏时报错 | unit | `test_evaluation_runner.py::test_missing_game_chunks_error_lists_available_ids` | covered | 同上 |
| `retrieval-evaluation:74` 复制失败给出可读错误 | unit | `test_evaluation_runner.py::test_copy_failure_gives_readable_error` | covered | 同上 |
| `retrieval-evaluation:81` 证据排第 1 | unit | `test_evaluation_metrics.py::test_rank_one_scores` | covered | 同上 |
| `retrieval-evaluation:85` 证据排第 3 | unit | `test_evaluation_metrics.py::test_rank_three_scores` | covered | 同上 |
| `retrieval-evaluation:89` 证据超出前 5 但仍在候选深度内 | unit | `test_evaluation_metrics.py::test_rank_beyond_five_keeps_rank` + `test_evaluation_runner.py::test_report_contains_metric_table_and_misses`（明细记 8） | covered | 同上 |
| `retrieval-evaluation:93` 多锚点取最靠前命中 | unit | `test_evaluation_metrics.py::test_multiple_anchors_take_best_rank_and_count` + `test_evaluation_runner.py::test_details_record_rank_and_anchor_counts` | covered | 同上 |
| `retrieval-evaluation:97` 汇总为算术平均 | unit | `test_evaluation_metrics.py::test_summary_is_arithmetic_mean` + `test_evaluation_runner.py::test_summary_matches_expected` | covered | 同上 |
| `retrieval-evaluation:101` 可回答题为 0 时输出空值 | unit | `test_evaluation_metrics.py::test_empty_answerable_set_returns_null` | covered | 同上 |
| `retrieval-evaluation:105` 检索结果为空 | unit | `test_evaluation_runner.py::test_empty_retrieval_marks_zero` | covered | 同上 |
| `retrieval-evaluation:112` 全部判定正确 | unit | `test_evaluation_metrics.py::test_confusion_all_correct` | covered | 同上 |
| `retrieval-evaluation:116` 混入漏拒与误拒 | unit | `test_evaluation_metrics.py::test_confusion_counts_missed_and_false_refusal_rates` | covered | 同上 |
| `retrieval-evaluation:120` 阈值来自配置 | unit | `test_evaluation_metrics.py::test_confusion_threshold_from_settings` | covered | 同上 |
| `retrieval-evaluation:124` 候选深度大于 top_k 时只用前 top_k | unit | `test_evaluation_metrics.py::test_refusal_uses_only_top_k` | covered | 同上 |
| `retrieval-evaluation:128` 每题记录最高相关度与判定 | unit | `test_evaluation_runner.py::test_details_record_rank_and_anchor_counts`、`test_snapshot_fields_present` | covered | 同上 |
| `retrieval-evaluation:135` 全部要点命中 | unit | `test_evaluation_metrics.py::test_coverage_all_points` | covered | 同上 |
| `retrieval-evaluation:139` 部分要点命中 | unit | `test_evaluation_metrics.py::test_coverage_partial_points_lists_missing` | covered | 同上 |
| `retrieval-evaluation:143` 未提供答案 | unit | `test_evaluation_metrics.py::test_coverage_none_when_answer_missing` + `test_evaluation_runner.py::test_report_marks_missing_answers` | covered | 同上 |
| `retrieval-evaluation:147` 全角半角与空白不影响匹配 | unit | `test_evaluation_metrics.py::test_coverage_ignores_width_whitespace_and_case` | covered | 同上 |
| `retrieval-evaluation:151` 报告分栏并标注来源 | unit | `test_evaluation_runner.py::test_report_marks_missing_answers`（断言「不随代码变化」） | covered | 同上 |
| `retrieval-evaluation:158` 存档包含快照与逐题明细 | unit | `test_evaluation_runner.py::test_snapshot_fields_present` | covered | 同上 |
| `retrieval-evaluation:162` 参数一致时可比标识相同 | unit | `test_evaluation_runner.py::test_comparable_key_stable_across_runs` | covered | 同上 |
| `retrieval-evaluation:166` 参数变化时可比标识不同 | unit | `test_evaluation_runner.py::test_comparable_key_changes_with_top_k` | covered | 同上 |
| `retrieval-evaluation:170` 代码版本差异只告警 | unit | `test_evaluation_runner.py::test_code_revision_warns_without_changing_key` | covered | 同上 |
| `retrieval-evaluation:174` 同一快照重复运行结果一致 | unit | `test_evaluation_runner.py::test_repeat_run_summary_identical` | covered | 同上 |
| `retrieval-evaluation:181` 报告含总体指标与未命中清单 | unit | `test_evaluation_runner.py::test_report_contains_metric_table_and_misses` | covered | 同上 |
| `retrieval-evaluation:185` 报告标注未采集要点 | unit | `test_evaluation_runner.py::test_report_marks_missing_answers` | covered | 同上 |
| `retrieval-evaluation:189` 报告标注锚点未命中题目 | unit | `test_evaluation_runner.py::test_report_lists_unmatched_anchors` | covered | 同上 |
| `retrieval-evaluation:193` 分组指标标注样本数 | unit | `test_evaluation_runner.py::test_report_group_metrics_mark_sample_size` | covered | 同上 |

`integration` / `browser` / `manual` 场景为 0（本 change 的 spec 场景全部可 unit 覆盖）；真实索引相关的三条命令验证见下节。

## 阶段 B：实现后验收

实现范围：`app/storage/qdrant_store.py`（新增只读 `scroll_chunks`）、`app/evaluation/golden.py`、`metrics.py`、`runner.py`、`scripts/evaluate_retrieval.py`、`eval/golden/retrieval.json`、`README.md`（离线评测小节）。既有 `query` / `upsert` / `delete_*` / `count` 与检索、拒答、入库、网页端行为未改动。

```powershell
.\.venv\Scripts\python.exe -m pytest -q --tb=short -rf
# 233 passed, 1 warning in 89.08s (0:01:29)
```

```powershell
openspec validate "retrieval-evaluation-baseline" --strict
# Change 'retrieval-evaluation-baseline' is valid
```

```powershell
openspec validate --all --strict
# Totals: 9 passed, 0 failed (9 items)
```

阶段 A 的 42 个红灯用例全部转绿，`.\.venv\Scripts\python.exe` 侧新增对照用例 `test_copy_failure_gives_readable_error` 也一并转绿；`tests/test_qdrant_store.py` 6 条既有用例保持绿。

### 黄金集与锚点核对

`eval/golden/retrieval.json`：19 条 = 11 条可回答（q01–q11，`count` 3 / `fact` 3 / `procedure` 3 / `scoring` 2）+ 8 条应拒答（q12 天气、q13 电子版购买 + q14 售价、q15 扩展包、q16 客服电话、q17 语言版本、q18 官方赛制、q19 配件材质）。锚点全部从索引切块文本里挑，未抄规则原文。

文件名不绑定游戏：题集是通用资产，以后换游戏只改文件内 `game_id` 与题目；评测目标游戏由 `game_id`（或 `--game-id`）决定。首版曾按 proposal 原写法命名为 `azul.json`，因「黄金题集不该以一款游戏命名」改为现名，`proposal.md`、`design.md`（决策 10 与文件位置）、`tasks.md`、`README.md` 一并同步。

**题源口径（文档已同步）**：`eval/azul_eval.json` 的 q01–q11 是《花砖物语》问题（工厂展示板块、磁砖、花纹列、地板列），而 `data/qdrant` 里入库的是《活在当下》（Carpe Diem，`37d613f8…`）——按原题写锚点不可能在索引中命中。因此保留 q01–q11 的编号，题目内容改写为《活在当下》规则书里的 11 个可回答问题；应拒答题沿用原 q12、q13 并新增 6 条同游戏难负例。`proposal.md`（What Changes 与前置依赖）与 `design.md`（决策 10）已按同一口径改好，不再写「沿用 `eval/azul_eval.json` 的 q01–q11」。

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_retrieval.py --golden eval\golden\retrieval.json --check-golden
# 锚点核对（37d613f8caa94543946ee33038739bbb，39 个切块）：未命中：0；锚点不唯一：0
```

首版 q02 锚点 `24張 噴泉牌` 命中 2 个切块（切块重叠导致），按告警机制提示后改为 `洗勻24張噴泉牌，面朝下疊好`，复跑告警归零。

### 命令参数

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_retrieval.py --help
# --golden / --json / --report / --answers / --candidate-limit / --game-id / --check-golden / --allow-unmatched 全部列出
```

### 首次真实基线

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_retrieval.py `
  --golden eval\golden\retrieval.json `
  --json eval\results\2026-12-16-carpe-diem.json `
  --report eval\evaluation-baseline.md
# 可比标识：66b5a49e
# 可回答题 11 题：Recall@1=0.3636 Recall@3=0.7273 Recall@5=0.9091 MRR@5=0.5758
# 拒答：正确拒答 1、漏拒 7、误拒 0、正确放行 11
# 要点覆盖率：未采集（已采集 0 题）；锚点未命中 0 题
```

快照要点：`game_id=37d613f8caa94543946ee33038739bbb`、`game_chunk_count=39`、`low_quality_chunk_count=1`、资料校验和 `4903ec85…`、`top_k=5`、`candidate_limit=20`、`similarity_threshold=0.39`、`embedding_model=bge-small-zh-v1.5`；`answers` 全为 null（未采集）；`code.revision=47182fe`、`dirty=true`。

两条可直接用于后续迭代的结论：

- 检索侧：`Recall@5=0.9091`，11 题里仅 q06（起始玩家分数牌）首条证据排第 10；分组看 `fact` 组 Recall@3 只有 0.6667。
- 拒答侧：8 条应拒答题只有 q12（天气）被判拒答，漏拒率 87.5%，误拒 0。这说明「同游戏但规则未写的难负例」全部越过 `similarity_threshold=0.39`，`BL-002` 的阈值/规则取舍有了量化起点；生成层拒答仍不在矩阵内。

运行未改动项目数据：命令只读复制 `data/qdrant`，快照记录源路径与切块数，临时目录结束后删除（`test_source_data_unmodified`、`test_temp_dir_removed` 守住）。

### 答案采集与要点覆盖率（首次）

服务在 `127.0.0.1:8000` 运行（`/health/ready` 返回 ok，`/api/games` 含 `活在当下`），用临时脚本（放在系统临时目录，用后即删）对 11 道可回答题逐题 `POST /api/query`（SSE，显式传 `game_id=37d613f8caa94543946ee33038739bbb`），把 `delta` 拼成回答写入 `eval/answers/20261216-carpe-diem.json`。答案由网页链路真实生成，评测命令本身不调模型。

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_retrieval.py --golden eval\golden\retrieval.json `
  --answers eval\answers\20261216-carpe-diem.json `
  --json eval\results\2026-12-16-carpe-diem.json --report eval\evaluation-baseline.md
# 可比标识：07aa0c3d
# 可回答题 11 题：Recall@1=0.3636 Recall@3=0.7273 Recall@5=0.9091 MRR@5=0.5758
# 要点覆盖率：0.8182（已采集 11 题）；锚点未命中 0 题
```

- `q06` 的回答是生成层拒答（「资料库中没有找到相关规则」）：它检索侧首条证据排第 10，喂给模型的 top5 不含目标块，这条检索 miss 已端到端传导成答案缺失。
- 首次计分覆盖率 0.7273（8/11）。核对未覆盖项时发现 `q07` 的要点写作「7 個回合」，而规则原文与回答都用「七個回合」，属要点笔误，改为「七個回合」后复跑得 **0.8182（9/11）**（黄金集校验和随之变化，可比标识由 66b5a49e 变为 07aa0c3d）。
- 剩余两处未覆盖：`q06` 为真实缺失；`q08` 的回答是「有**鏟子**圖案的格子」，加粗标记把「鏟子圖案」切断，属 `design.md` 已声明的「字符串包含」局限，人工复核可判为覆盖，未调整指标口径。
- 基线报告现在带答案存档栏（路径、校验和、题数、采集时间）；上一节「未采集」那次运行（66b5a49e）的记录保留，作为「无答案时标注未采集、不记 0」的证据。

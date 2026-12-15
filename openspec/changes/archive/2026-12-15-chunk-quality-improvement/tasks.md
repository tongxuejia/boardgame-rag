# Tasks

## 1. 规格与红灯测试

- [x] 1.1 规格先行：运行 `openspec validate "chunk-quality-improvement" --strict` 并把输出记录到 `verification.md`
- [x] 1.2 阶段 A：用 `openspec-scenario-verify` 为 `unit` / `api` 场景先写测试并确认红灯，红灯输出记入 `verification.md`（红灯测试留在 change 分支）

## 2. 低质量切块标记与检索过滤

- [x] 2.1 新增配置项 `low_quality_max_han`（默认 20），验证 `tests/test_config.py::test_low_quality_threshold_default_and_override` 通过
- [x] 2.2 切块器按「无 title 区域 + 含 figure 区域 + 有效汉字低于阈值」计算标记，验证 `tests/test_ingestion_structure.py::test_figure_caption_noise_chunk_is_marked_low_quality`、`test_body_chunk_with_figure_is_not_low_quality`、`test_short_chunk_with_title_is_not_low_quality`、`test_short_chunk_without_title_or_figure_is_not_low_quality`、`test_downgraded_list_item_chunk_is_not_low_quality`、`test_low_quality_threshold_is_configurable` 通过
- [x] 2.3 索引器把标记写入切块 payload，验证 `tests/test_ingestion_structure.py::test_document_indexer_writes_low_quality_flag` 通过
- [x] 2.4 向量查询按查询级条件排除低质量切块，排除后无候选时回退返回该游戏的低质量切块，验证 `tests/test_qdrant_store.py::test_query_excludes_low_quality_chunks`、`test_query_keeps_chunks_without_flag`、`test_query_falls_back_to_low_quality_when_all_low_quality`、`test_query_exclusion_keeps_game_isolation` 通过
- [x] 2.5 `.env.example` 与 README 补充新配置项说明，验证两份文件均包含 `LOW_QUALITY_MAX_HAN`

## 3. 短节合并

- [x] 3.1 孤立短节并入同父的上一个长度达到下限的兄弟节，验证 `tests/test_ingestion_structure.py::test_isolated_short_section_merges_into_previous_sibling` 通过
- [x] 3.2 没有可并入的兄弟节时并入父节，验证 `tests/test_ingestion_structure.py::test_isolated_short_section_merges_into_parent` 通过
- [x] 3.3 根级短章节不合并，验证 `tests/test_ingestion_structure.py::test_root_short_sections_are_not_merged` 通过
- [x] 3.4 没有兄弟节也没有父节时保持独立，验证 `tests/test_ingestion_structure.py::test_short_section_without_sibling_or_parent_stays_alone` 通过

## 4. 清单项不生成章节

- [x] 4.1 数量表达开头的标题候选不生成章节，验证 `tests/test_ingestion_structure.py::test_quantity_list_item_does_not_create_section` 通过
- [x] 4.2 句末标点（全角或半角）结尾的标题候选不生成章节，验证 `tests/test_ingestion_structure.py::test_sentence_title_does_not_create_section`、`test_halfwidth_sentence_title_does_not_create_section` 通过
- [x] 4.3 编号标题、抽象量词标题与冒号结尾标题仍生成章节，验证 `tests/test_ingestion_structure.py::test_numbered_and_colon_titles_still_create_sections`、`test_abstract_quantifier_title_still_creates_section` 通过

## 5. 集成、回归与闸门

- [x] 5.1 在隔离数据目录重新入库 12 页样本，记录前后切块数与低质量块数，验证「如果有4个玩家，每个玩家的起始资源是什么」在默认 `top_k=5`、不归一化下召回答案块（按内容关键词判定并记录新 `chunk_id`）
- [x] 5.2 回归：确认 150張牌 块与第 8 页 47 字计分说明仍被索引且未被标记为低质量
- [x] 5.3 用 `scripts/retrieval_experiment.py` 做前后排名对比，数据追加到 `eval/retrieval-experiments.md` 与对应 JSON
- [x] 5.4 阶段 B：补齐剩余 `gap` 场景，运行全量 `pytest` 与 `openspec validate --all --strict`，输出记入 `verification.md` 并把 `red` 更新为 `covered`
- [x] 5.5 更新 `openspec/backlog.md` 中 `BL-013`、`BL-004`、`BL-011` 的状态，`BL-015`（长度兜底）保持待处理

## Workflow follow-up

- [x] 归档前与维护者确认项目数据是否重新入库（已重传：48 → 39 块，浏览器证据见 `evidence/01-document-39-chunks.png`）
- 按项目流程归档本 change 并验证归档结果。

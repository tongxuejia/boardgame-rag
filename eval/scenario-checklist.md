# 场景验收记录

对照 `openspec/changes/boardgame-rule-rag/specs/` 的六个 capability 逐条手工验证。
真实扫描件：Azul 繁体中文规则书 5 页（`samples/azul_rules_scan.pdf`，物理页序 1–5）。

| 能力 | 场景 | 结果 | 证据 |
| --- | --- | --- | --- |
| document-ingestion | 上传 PDF 成功受理（202） | PASS | 真实上传返回 202、`task_id` 与校验和 |
| document-ingestion | 不支持的文件类型被拒绝 | PASS | `tests/test_uploads.py::test_upload_rejects_unsupported_file_type` |
| document-ingestion | 入库后切块带 `game_id` | PASS | `test_document_indexer_writes_full_payload` 断言 payload 的 `game_id` |
| document-ingestion | 上传后查询状态为 pending | PASS | 上传响应 `status=pending`；轮询见 processing → success |
| document-ingestion | 处理失败给出错误码与原因 | PASS | `test_failed_task_reports_error_code`，失败时库内 0 个切块 |
| document-ingestion | 扫描件解析成功保留页码 | PASS | 真实样本解析出 5 页、96 个版面区域 |
| document-ingestion | 解析失败不入库 | PASS | 同上，`store.count() == 0` |
| document-ingestion | 按章节边界切块 | PASS | 真实样本产出 12 个切块，路径来自章节树 |
| document-ingestion | 超长章节拆分且路径不变 | PASS | `test_long_section_is_split_with_same_path` |
| document-ingestion | 相邻短节合并 | PASS | `test_adjacent_short_sections_are_merged` |
| document-ingestion | 表格不被切开 | PASS | `test_table_is_never_split` |
| document-ingestion | 无标题资料降级为未识别章节 | PASS | `test_section_tree_falls_back_to_unknown_section` |
| document-ingestion | 切块参数可配置 | PASS | 切块器所有阈值均来自 `Settings`，测试用不同参数得到不同切分 |
| document-ingestion | 跨页章节记录页码区间 | PASS | 真实样本出现 `pages=2-3` 的切块 |
| document-ingestion | 解析后原文件仍可读取 | PASS | `test_upload_pdf_returns_202_and_completes` 校验归档文件内容 |
| document-ingestion | 切块可定位原图区域 | PASS | payload 含 `image_refs[].page/bbox/region_type` |
| document-ingestion | 同一文件重复上传幂等 | PASS | `test_repeated_upload_is_idempotent` |
| document-ingestion | 新资料覆盖旧切块 | PASS | `test_new_document_replaces_old_chunks` |
| rule-retrieval | 语义命中相关规则 | PASS | 评测集前 5 命中率 100%（11 题） |
| rule-retrieval | 按 `game_id` 过滤 | PASS | `test_qdrant_retriever_uses_embedder_and_filters_game` |
| rule-retrieval | 命中项带完整溯源元数据 | PASS | `test_document_indexer_writes_full_payload` |
| rule-retrieval | 无关问题判定无相关内容 | PASS | 评测 q12 最高分 0.2227，低于阈值 0.39 |
| rule-retrieval | 检索超时返回错误 | PASS | `test_retrieval_timeout_emits_error` |
| answer-generation | 仅依据检索内容生成 | PASS | 真实 qwen 回答“近期造访过葡萄牙的玩家”，并标注第 1 页；未引入资料外规则 |
| answer-generation | 流式输出正文 | PASS | `test_stream_deltas_then_source_and_done`；浏览器观察增量文本；真实接口返回多个 `delta` |
| answer-generation | 每次提问独立处理 | PASS | `test_each_query_is_independent` |
| answer-generation | 不猜测图片语义 | PASS | 地板列数值 OCR 乱码时，真实模型明确回复“无法从文本确定，故不另行断言” |
| answer-generation | 模型不可用返回明确错误 | PASS | `test_llm_error_emits_only_error`，错误事件不含规则内容 |
| answer-sourcing | 来源由系统拼装 | PASS | `test_sources_come_from_chunk_metadata_not_model_text` |
| answer-sourcing | 正文结束后返回来源 | PASS | 事件顺序 delta → source → done |
| answer-sourcing | 跨页切块展示页码区间 | PASS | `test_stream_deltas_then_source_and_done` 返回 12–13 |
| answer-sourcing | 页码口径为物理页序 | PASS | 真实样本来源页码 1–5 与 PDF 物理页一致 |
| answer-sourcing | 拒答不返回来源 | PASS | `test_refusal_when_score_below_threshold` 仅 refusal → done |
| answer-sourcing | 生成层拒答不返回来源 | PASS | `test_llm_refusal_with_extra_text_suppresses_sources`；真实模型复测无 `source` |
| query-refusal | 无依据时拒答且不调用模型 | PASS | 拒答用例中 `llm.calls == []` |
| query-refusal | 拒答文案固定 | PASS | 文案来自 `Settings.refusal_message`，接口测试断言原文 |
| query-refusal | 拒答不是 HTTP 错误 | PASS | 拒答响应 HTTP 200，事件带 `NO_RELEVANT_CONTENT` |
| web-console | 上传并查看状态变化 | PASS（浏览器） | 浏览器实测：处理中 30% → 处理完成 100% → 规则已入库 |
| web-console | 失败提示 | PASS | 上传失败展示错误码与原因（前端 `showUploadError`） |
| web-console | 提问后增量答案 | PASS（浏览器） | 浏览器实测答案逐字显示 |
| web-console | 展示来源页码与章节路径 | PASS（浏览器） | 浏览器实测「第 2 页 · 遊戲設置」 |
| web-console | 拒答与错误区分且拒答无来源 | PASS（浏览器） | 拒答显示固定话术；错误显示模型服务失败；均无来源列表 |

## 7.1 端到端实测（真实模型）

使用 `samples/azul_rules_scan.pdf`（5 页）与用户配置的 OpenAI 兼容服务：

| 步骤 | 结果 | 证据 |
| --- | --- | --- |
| 上传 | PASS | `POST /api/uploads` 返回 202，校验和 `22de2378…b8788` |
| 状态轮询 | PASS | `pending → success 100%` |
| 提问（可回答） | PASS | 问“起始玩家”得到“近期造访过葡萄牙的玩家”，来源第 1 页 `遊戲設置` |
| 提问（跨页） | PASS | 首轮范例来源覆盖第 2–3 页 |
| 提问（无依据） | PASS | 问天气返回固定拒答，且不返回 `source` |
| 提问（生成层拒答） | PASS | 问“可以上传其它游戏的资料吗”返回 `refusal` 且无 `source`（修复后真实模型复测） |
| 来源页码 | PASS | `source` 事件页码为物理页序 1–5，与 PDF 一致 |
| 日志 | PASS | 日志文件可用 `e2e-query-1` 检索到 query_start / retrieval_complete / answer_complete |

## 评测摘要（`eval/results.json`）

- 题数：13（可回答 11，应拒答 2）
- 前 5 命中率：100.0%
- 拒答准确率：92.3%
- 页码准确率（Top-1 命中页）：63.6%

说明：q13（询问购买渠道）得分 0.4256，高于阈值 0.39，检索层未拒答；依靠 system prompt 在生成层拒答。

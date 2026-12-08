# 场景验收映射

- Change: `multi-game-rule-support`
- 生成时间: 2026-12-08
- 层级: `unit` / `api` / `integration` / `browser` / `manual`
- 状态: `covered`（有自动化断言）/ `gap`（无验证证据）/ `manual-pending`（需人工或浏览器验证，尚未执行）

## game-catalog（13）

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| `spec.md:12` 列出已注册游戏 | api | `test_games.py::test_games_api_creates_lists_and_manages_aliases`、`test_list_games_reports_document_count` | covered | pytest |
| `spec.md:16` 空目录 | api | `test_games.py::test_games_api_is_empty_when_catalog_empty` | covered | pytest |
| `spec.md:23` 以新名称新建游戏 | unit/api | `test_games.py::test_create_game_and_reuse_by_name_or_alias`、`test_games_api_creates_lists_and_manages_aliases` | covered | pytest |
| `spec.md:27` 同名新建复用 | unit/api | 同上（复用分支 `created=False`） | covered | pytest |
| `spec.md:31` 新名称命中已有别名 | unit/api | 同上（`catan` 复用分支） | covered | pytest |
| `spec.md:35` 新建游戏不填别名 | unit | `test_games.py::test_resolve_nested_names_prefers_longer`（创建时无别名） | covered | pytest |
| `spec.md:42` 添加别名 | unit | `test_games.py::test_add_and_delete_alias` | covered | pytest |
| `spec.md:46` 别名与已有别名冲突 | unit | `test_games.py::test_alias_conflicting_with_other_alias_is_rejected` | covered | pytest |
| `spec.md:50` 别名与已有名称冲突 | unit | `test_games.py::test_alias_conflicting_with_other_game_name_is_rejected` | covered | pytest |
| `spec.md:57` 创建后补充别名 | unit | `test_games.py::test_add_and_delete_alias` | covered | pytest |
| `spec.md:61` 删除别名 | unit | `test_games.py::test_deleted_alias_no_longer_identifies_game` | covered | pytest |
| `spec.md:65` 删除不存在的别名 | unit/api | `test_add_and_delete_alias`、API 404 断言 | covered | pytest |
| `spec.md:72` 绑定不存在的游戏 | api | `test_uploads.py::test_upload_rejects_unknown_game`、`test_query.py::test_explicit_unknown_game_returns_404` | covered | pytest |

## game-resolution（13）

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| `spec.md:12` 问题包含游戏名称 | api | `test_query.py::test_question_mentioning_game_name_selects_it` | covered | pytest |
| `spec.md:16` 补充别名后识别 | unit | `test_games.py::test_add_and_delete_alias`（补充后 `resolve` 命中） | covered | pytest |
| `spec.md:20` 长短名称同时命中 | unit/api | `test_resolve_nested_names_prefers_longer`、`test_nested_game_names_resolve_to_longer_name` | covered | pytest |
| `spec.md:24` 问题未包含任何游戏名称 | unit/api | `test_resolve_without_match_in_multi_game_catalog`、`test_question_without_game_name_in_multi_game_catalog_requires_selection` | covered | pytest |
| `spec.md:31` 最终只指向一款游戏 | unit | `test_games.py::test_resolve_same_game_multiple_aliases` | covered | pytest |
| `spec.md:38` 单游戏目录未提及游戏名 | unit/api | `test_resolve_single_game_fallback`、`test_stream_deltas_then_source_and_done` | covered | pytest |
| `spec.md:45` 多游戏目录未提及游戏名 | unit/api | `test_resolve_without_match_in_multi_game_catalog`、`test_question_without_game_name_in_multi_game_catalog_requires_selection` | covered | pytest |
| `spec.md:49` 独立命中多款游戏 | unit/api | `test_resolve_independent_matches_returns_candidates`、`test_independent_matches_return_candidates` | covered | pytest |
| `spec.md:53` 目录为空 | unit/api | `test_resolve_empty_catalog`、`test_empty_catalog_asks_for_upload` | covered | pytest |
| `spec.md:60` 从候选列表选择后重发 | api | `test_explicit_game_skips_text_resolution` | covered | pytest |
| `spec.md:64` 显式游戏不存在 | unit/api | `test_resolve_explicit_game`、`test_explicit_unknown_game_returns_404` | covered | pytest |
| `spec.md:71` 自动识别后的响应 | api | `test_stream_deltas_then_source_and_done`（`game` 事件含 id 与名称） | covered | pytest |
| `spec.md:75` 用户选择后的响应 | api | `test_explicit_game_skips_text_resolution`（`game` 事件含 id 与名称） | covered | pytest |

## document-ingestion（13）

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| `spec.md:8` 上传 PDF 成功受理 | api | `test_uploads.py::test_upload_pdf_returns_202_and_completes` | covered | pytest |
| `spec.md:12` 上传并绑定已有游戏 | api | 同上（使用 `game_id`） | covered | pytest |
| `spec.md:16` 上传时新建游戏 | api | `test_upload_with_game_name_creates_game` | covered | pytest |
| `spec.md:20` 缺少游戏归属被拒绝 | api | `test_upload_requires_game` | covered | pytest |
| `spec.md:24` 不支持的文件类型被拒绝 | api | `test_upload_rejects_unsupported_file_type`、`test_upload_rejects_content_mismatch` | covered | pytest |
| `spec.md:31` 入库后切块带游戏标识 | unit | `test_ingestion_structure.py::test_chunks_carry_game_id_via_payload`、`test_document_indexer_writes_full_payload` | covered | pytest |
| `spec.md:38` 同一文件重复上传 | api | `test_repeated_upload_is_idempotent` | covered | pytest |
| `spec.md:42` 相同文件上传到不同游戏 | api | `test_same_file_to_two_games_is_isolated` | covered | pytest |
| `spec.md:51` 上传扩展资料 | api | `test_second_document_accumulates_in_same_game`（含两份资料的检索命中断言） | covered | pytest |
| `spec.md:55` 新资料不影响其他游戏 | api | `test_same_file_to_two_games_is_isolated`（第二款入库后第一款资料不变） | covered | pytest |
| `spec.md:62` 查看某游戏的资料 | api | `test_document_list_exposes_metadata_and_excludes_other_games` | covered | pytest |
| `spec.md:69` 删除扩展资料 | api | `test_delete_document_removes_only_its_chunks` | covered | pytest |
| `spec.md:73` 删除不存在的资料 | api | 同上（404 与 `DOCUMENT_NOT_FOUND`） | covered | pytest |

## rule-retrieval（5）

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| `spec.md:8` 固定游戏标识下的检索 | unit | `test_retrieval.py::test_qdrant_retriever_uses_embedder_and_filters_game` | covered | pytest |
| `spec.md:12` 按解析出的游戏检索 | unit/api | `test_two_games_are_isolated_in_retrieval`、`test_query.py::test_source_events_carry_game_id` | covered | pytest |
| `spec.md:16` 按显式选择的游戏检索 | api | `test_explicit_game_skips_text_resolution`（来源 `game_id` 断言） | covered | pytest |
| `spec.md:20` 未确定游戏时不检索 | api | `test_ambiguous_game_does_not_call_retrieval`（检索替身一调用即失败） | covered | pytest |
| `spec.md:27` 命中项可用于溯源 | api | `test_sources_come_from_chunk_metadata_not_model_text`、`test_source_events_carry_game_id`（页码、章节、文件、game_id） | covered | pytest |

## web-console（15）

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| `spec.md:8` 上传后查看状态 | browser | 选中「卡坦岛」提交 `azul_rules_scan.pdf`，显示「处理完成 100%」与入库校验和 | covered | 页面截图（2026-12-08） |
| `spec.md:12` 上传时新建游戏 | browser | 新建「璀璨宝石」后上传，显示处理完成 100% 且资料数变为 1 | covered | 页面截图（2026-12-08） |
| `spec.md:16` 新建游戏时选填别名 | browser | 新建「花砖物语」并填别名 `Azul`，创建后别名已保存，上传归属该游戏 | covered | 页面截图（2026-12-08） |
| `spec.md:20` 新名称命中已有别名 | browser | 输入 Catan 创建时提示已关联到卡坦岛，下拉无重复 | covered | 浏览器验证（2026-12-08） |
| `spec.md:24` 处理失败提示 | browser | 上传损坏图片后显示「处理失败」并给出 `EXTRACT_FAILED` 原因 | covered | 页面截图（2026-12-08） |
| `spec.md:31` 提问后看到增量答案 | browser | 候选点击后正文与来源正常显示 | covered | 浏览器验证（2026-12-08） |
| `spec.md:35` 未识别游戏时选择候选 | browser | 两款游戏时出现候选按钮，点击后重发并出答案 | covered | 浏览器验证（2026-12-08） |
| `spec.md:39` 目录为空时提示上传 | browser | 空目录提问显示「请先上传」提示 | covered | 浏览器验证（2026-12-08） |
| `spec.md:48` 回答后展示游戏 | browser | 答案区显示「本次游戏：卡坦岛」 | covered | 浏览器验证（2026-12-08） |
| `spec.md:55` 补充别名 | browser | 添加「卡坦」后标签出现 | covered | 浏览器验证（2026-12-08） |
| `spec.md:59` 别名冲突提示 | browser | 添加 Catan 时提示已被占用且列表不变 | covered | 浏览器验证（2026-12-08） |
| `spec.md:63` 删除别名 | browser | 删除「卡坦」后标签消失 | covered | 浏览器验证（2026-12-08） |
| `spec.md:70` 查看资料列表 | browser | 无头 Edge 渲染出 azul_rules.pdf、13 个切块、校验和与删除按钮 | covered | DOM 快照（2026-12-08） |
| `spec.md:74` 删除资料 | browser | 确认弹窗后删除，出现「资料已删除，后续检索不再使用它」 | covered | 页面截图（2026-12-08） |
| `spec.md:78` 取消删除 | browser | 在「卡坦岛」点删除后选「取消」，资料保持不变 | covered | 人工确认（2026-12-08） |

## 发现并修复的问题

- `web/app.js` 的 `renderDocuments` 中，`forEach` 参数名 `document` 遮蔽了全局 `document`，导致资料列表渲染抛出 `document.createElement is not a function`。已将参数改名为 `doc`，修复后页面正常显示资料列表。
- `web/styles.css` 的 `.alert` 未设置换行规则，失败提示中的长路径溢出卡片边框。已加 `overflow-wrap: anywhere`，人工验收时确认正常换行。

## 汇总

- 总场景：59
- covered：59
- gap：0
- manual-pending：0

## 闸门

- [x] 全量 `pytest`：`74 passed, 1 warning in 68.35s`（2026-12-08）
- [x] `openspec validate "multi-game-rule-support" --strict`：`Change 'multi-game-rule-support' is valid`（2026-12-08）
- [x] 前端语法检查：`node --check web/app.js` 通过（2026-12-08）
- [x] 页面验证：资料列表 DOM 快照包含 `azul_rules.pdf`（无头 Edge，2026-12-08）
- [x] 网页人工验收：15 条 web-console 场景全部通过（2026-12-08，临时数据目录 + 本地假 LLM）

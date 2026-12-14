# Tasks

## 1. 页序判定内核

- [x] 1.1 实现文件名自然排序键（NFKC、去首尾空白、casefold、数字段按整数比较、同键按提交下标稳定排序），验证 `test_natural_sort_orders_numeric_segments` 通过
- [x] 1.2 实现页眉页脚文本的页码提取（独立数字、`第N页`、`Page N`、`N/M`，限定 1–999），验证 `test_extract_page_number_patterns` 与 `test_extract_page_number_ignores_rule_numbers` 通过
- [x] 1.3 实现内容页码锚点规划与无页码页插入算法（按文件名顺序统计前置锚点数，覆盖首锚点之前与末锚点之后），验证 `test_plan_order_by_page_numbers`、`test_plan_order_inserts_unnumbered_before_first_anchor`、`test_plan_order_inserts_unnumbered_after_last_anchor`、`test_plan_order_keeps_same_gap_filename_order` 通过
- [x] 1.4 定义并实现“矛盾”：同一页码出现在多张图、同页多值、锚点少于 2 个；页码远大于图片数量不算矛盾，验证 `test_duplicate_page_numbers_are_conflict`、`test_page_number_greater_than_image_count_is_allowed` 通过
- [x] 1.5 实现文件名可判定规则（每个主干含数字段且最后一段数字互不相同）与回退排序，验证 `test_filename_order_is_determinable`、`test_filename_order_falls_back_when_page_numbers_conflict`、`test_filename_order_is_ambiguous_without_digits`、`test_same_name_files_use_submission_index` 通过
- [x] 1.6 实现多图校验和：`sha256(b"multi-image-v1" + concat(sorted(sha256(原图字节).digest())))`，验证 `test_checksum_is_order_independent`、`test_checksum_ignores_filenames`、`test_checksum_differs_for_different_image_sets` 通过
- [x] 1.7 收紧文件名可判定：主干不超过 24 字符、数字段不超过 2 个，哈希式长名视为不可判定，验证 `test_filename_order_rejects_hash_like_names`、`test_filename_order_rejects_long_names`、`test_filename_order_rejects_many_digit_groups`、`test_hash_names_without_page_numbers_go_to_confirmation` 通过
- [x] 1.8 唯一缺失页码补位：锚点连续区间只缺 1 个页码且恰好 1 页无页码时放到缺失位置，验证 `test_single_unnumbered_page_fills_missing_page`、`test_single_unnumbered_page_keeps_filename_insertion_when_two_pages_missing` 通过

## 2. 页序预检与启动预热

- [x] 2.1 实现轻量页序读取器：裁顶部/底部条带（最长边 1280）、调用可注入 OCR 引擎、返回每页页码候选，验证 `test_precheck_reads_top_and_bottom_strips` 通过（假引擎，不加载真实模型）
- [x] 2.2 读取器内部用锁串行化推理，预热与懒加载共用同一把锁；提供就绪状态，验证 `test_precheck_calls_are_serialized` 与 `test_precheck_not_ready_skips_ocr` 通过
- [x] 2.3 获取锁超过 2 秒时标记 `busy` 并跳过预检；截止时间只统计 OCR 时间，验证 `test_precheck_busy_falls_back_to_filename` 与 `test_precheck_timeout_falls_back_to_filename` 通过
- [x] 2.4 预检异常标记 `error`；只完成部分页面时标记 `precheck_incomplete=true`，验证 `test_precheck_error_falls_back_to_filename`、`test_partial_precheck_marks_incomplete` 通过
- [x] 2.5 在应用 `lifespan` 后台线程预热预检 OCR（复用 `PADDLE_PDX_CACHE_HOME`，失败只记日志），验证 `test_warmup_failure_does_not_block_startup` 通过
- [x] 2.6 将预检读取器注入 `Services`，并更新 `tests/conftest.py` 的 `make_services` 使用假读取器，验证现有测试不因新增依赖失败
- [x] 2.7 用 3–5 张真实规则图抽样验证 18% 条带与 1280 缩放能否稳定读到页码；参数不适用时调整并把结果记入 `verification.md`（5 张 Azul 图无印刷页码；12 页《活在当下》验证底部居中窄带可稳定读到 2–12）
- [x] 2.8 记录预检耗时、图片数、锚点数、页序来源、预检状态与超时/异常，验证日志字段可在测试中读取（`test_precheck_and_request_logs_are_safe`）
- [x] 2.9 预检按「底部居中窄带 → 整条底部 → 顶部居中窄带 → 整条顶部」逐层取页码，验证 `test_precheck_prefers_bottom_center_band`、`test_precheck_falls_back_to_full_strip_when_band_is_empty`、`test_precheck_keeps_conflict_when_all_layers_are_ambiguous` 通过；真实 12 页样本得到 11 个锚点、`order_source=content`
- [x] 2.10 四层都读不到时用原始分辨率重读底部居中窄带，验证 `test_precheck_reads_small_number_at_native_resolution` 通过；真实样本第 1 页由「读不到」变为识别出 `1`

## 3. 待确认上传暂存

- [x] 3.1 新增 `pending_uploads` 表与 `PendingUploadRepository`（令牌、游戏意图、文件清单、建议顺序、锚点、过期时间、`task_id`/`document_id`/`checksum`），验证 `test_pending_upload_round_trip` 通过
- [x] 3.2 新增 `pending_upload_ttl_minutes`（默认 60）并在服务启动与新建暂存前清理过期记录、暂存目录与无记录孤儿目录；已确认且任务仍在 `pending/processing` 的记录不清理暂存目录，验证 `test_expired_pending_uploads_are_cleaned`、`test_orphan_pending_directories_are_cleaned`、`test_cleanup_skips_active_confirmed_uploads` 通过
- [x] 3.3 暂存目录使用服务器生成的安全文件名、原始文件名写入元数据，验证 `test_staged_files_use_generated_names` 通过
- [x] 3.4 实现取消接口：未确认令牌删除记录与目录并返回 204；已确认令牌返回 409 `INVALID_PARAMETER`，验证 `test_cancel_pending_upload_removes_files` 与 `test_cancel_confirmed_token_rejected` 通过
- [x] 3.5 确认接口用条件更新串行化：`UPDATE ... WHERE token=? AND task_id IS NULL`，并发确认只创建一个任务，验证 `test_repeated_continue_returns_same_task` 与 `test_concurrent_continue_creates_one_task` 通过
- [x] 3.6 确认时解析游戏：`game_id` 不存在返回 `GAME_NOT_FOUND` 并保留令牌；`game_name` 创建或复用游戏；两者冲突返回 `INVALID_PARAMETER`，验证 `test_continue_missing_game_rejected`、`test_continue_creates_game_by_name`、`test_continue_reuses_alias` 通过
- [x] 3.7 暂存文件缺失返回 `PENDING_UPLOAD_NOT_FOUND` 并删除记录；合并失败返回 `UPLOAD_FAILED` 并保留令牌，验证 `test_continue_missing_staged_files_rejected` 与 `test_continue_merge_failure_keeps_token` 通过
- [x] 3.8 已确认记录保留到 TTL，期间重复确认返回同一任务；过期清理后返回 404，验证 `test_confirm_idempotent_within_ttl`（`test_repeated_continue_returns_same_task`）与 `test_confirm_after_ttl_rejected`（`test_expired_token_rejected`）通过

## 4. 任务模型与上传接口

- [x] 4.1 `tasks` 表新增 `duplicate INTEGER NOT NULL DEFAULT 0` 与 `originals_dir TEXT`，更新 `TaskRecord`、`TaskRepository.create` 与任务状态响应，验证 `test_existing_tasks_table_gains_new_columns` 与 `test_task_payload_includes_duplicate` 通过
- [x] 4.2 将 `file` 改为可选列表并手动校验空列表，配置新增 `max_upload_images`（默认 50），验证 `test_empty_upload_rejected`、`test_too_many_images_rejected`、`test_multiple_pdfs_rejected`、`test_mixed_file_types_rejected` 通过
- [x] 4.3 逐文件校验类型、magic、PIL 可解码性、非空与累计大小，任一不合法时清理暂存并整体拒绝；超大返回 413，验证 `test_corrupt_image_rejects_whole_upload`、`test_truncated_image_rejects_whole_upload`、`test_total_size_limit_returns_413` 通过
- [x] 4.4 多图在暂存时计算每图摘要与多图校验和；同步命中已入库资料时返回 202 `duplicate=true`、不建任务，验证 `test_duplicate_multi_upload_short_circuits` 通过
- [x] 4.5 内容页码可判定时按页码顺序合并为临时 PDF 并创建单一任务，验证 `test_upload_multiple_images_creates_one_document` 通过（202、单一 `document_id`、页码数与图片数一致）
- [x] 4.6 页码不可用但文件名可判定时直接按文件名入库、不返回 409，验证 `test_upload_uses_filename_order_without_prompt` 通过
- [x] 4.7 两级都不可判定时返回 409 `ORDER_AMBIGUOUS`、暂存图片并发放 `upload_token`，响应携带 `suggested_order`/`anchors`/`expires_at`，不创建任务，验证 `test_ambiguous_order_stages_upload_and_returns_token` 通过
- [x] 4.8 确认接口凭令牌按建议页序合并并创建任务，不重新上传文件，验证 `test_continue_with_token_creates_task_without_reupload` 通过
- [x] 4.9 令牌过期返回 `PENDING_UPLOAD_NOT_FOUND`，验证 `test_expired_token_rejected` 通过
- [x] 4.10 受理结果包含 `order`（带 `index`/`name`）、`page_numbers`、`order_source`、`filename_conflict`、`content_conflict`、`precheck_status`、`precheck_incomplete`、`image_count`、`duplicate`；单文件标记 `order_source=single`，验证 `test_upload_response_includes_order_metadata`（`test_upload_multiple_images_creates_one_document`）与 `test_single_upload_marks_single_source` 通过
- [x] 4.11 `AppError` 增加 `details`，`main.py` 处理器合并进响应体，新增两个错误码并固定状态码（409/404/413/400），验证 `test_app_error_details_are_returned` 与 `test_error_status_codes`（分散在拒绝/过期/超大测试中）通过
- [x] 4.12 `main.py` 请求日志记录路由模板而非原始路径，验证日志中不出现令牌（`test_precheck_and_request_logs_are_safe`）
- [x] 4.13 保持单 PDF 与单图片走原有流程，验证现有 `test_upload_pdf_returns_202_and_completes` 等单文件测试全部通过

## 5. 合并、归档与删除

- [x] 5.1 用 PyMuPDF 逐页创建合并 PDF：逐张读取尺寸、透明图合成白底、按 150 DPI 换算页面尺寸；验证 `test_pdf_builder_streams_images`（同时打开图片数不超过 1）与 `test_merged_pdf_preserves_scan_resolution` 通过
- [x] 5.2 归档改为按游戏隔离：`origins/{game_id}/{checksum}.pdf` 与 `origins/{game_id}/{checksum}/0001.png` + `manifest.json`，同步更新现有归档路径断言，验证 `test_multi_image_archived_as_pdf`、`test_multi_image_originals_are_archived`、`test_same_checksum_in_two_games_has_separate_archives` 通过
- [x] 5.3 `_archive` 覆盖写入，失败重试不复用旧文件；任务失败且无切块时清理归档与暂存，验证 `test_archive_overwrites_stale_file` 与 `test_failed_task_cleans_archives` 通过
- [x] 5.4 重复跳过时不覆盖 `original_name`/`source_file`，任务结果标记 `duplicate=true`，验证 `test_duplicate_does_not_overwrite_metadata` 通过
- [x] 5.5 同一组图片以不同提交顺序重复上传时返回同一 `document_id` 且切块数量不变，验证 `test_reordered_duplicate_images_are_idempotent`（`test_duplicate_multi_upload_short_circuits`）通过
- [x] 5.6 删除资料时删除该游戏归档；旧版共享归档仅在无其他资料引用时删除，验证 `test_delete_document_removes_game_archives`、`test_delete_does_not_remove_other_game_archive`、`test_delete_legacy_archive_respects_reference` 通过
- [x] 5.7 删除后用同一组图片按新页序重传会重新解析入库，验证 `test_delete_then_reupload_uses_new_order` 通过
- [x] 5.8 归档文件删除失败只记日志，不影响资料删除结果，验证 `test_delete_tolerates_archive_removal_failure` 通过

## 6. 前端多图上传与页序确认

- [x] 6.1 上传控件支持 `multiple`，多图时列出「序号 · 文件名」、显示「正在检查页序」与最终页序/页码/来源/图片数量，验证 `node --check web/app.js` 通过
- [x] 6.2 `fetchJson` 抛错时保留完整响应体；收到 `ORDER_AMBIGUOUS` 时展示「重新选择文件」「仍然继续」，继续时凭令牌调用确认接口、不重新上传，验证 `node --check web/app.js` 通过
- [x] 6.3 「重新选择文件」调用取消接口；`PENDING_UPLOAD_NOT_FOUND` 提示暂存过期；`GAME_NOT_FOUND` 提示游戏失效；`UPLOAD_FAILED` 保留令牌允许重试（证据：`evidence/browser-07/08/14/15`）
- [x] 6.4 展示 `precheck_status` 非 `ok` 与 `precheck_incomplete=true` 的提示；文件名兜底、内容页码冲突、文件名冲突分别提示（证据：`evidence/browser-03/10/11/12/13`）
- [x] 6.5 `duplicate=true` 时提示「已存在相同资料，未重复入库」，不覆盖已有页序（证据：`evidence/browser-05-duplicate.png`）
- [x] 6.6 浏览器走通：内容页码排序、文件名兜底、页序待确认继续、取消、令牌过期、重复上传；截图存 `openspec/changes/multi-image-ordered-ingestion/evidence/`（证据：`browser-03/05/07/08/09/11`）
- [x] 6.7 上传时填写新游戏名称无需先点「创建游戏」：无别名时只传 `game_name`，待确认时延迟到继续才创建，填别名时自动先建后传（证据：`browser-20/21/22/23`）

## 7. 配置、文档与验收

- [x] 7.1 `.env.example` 增加 `MAX_UPLOAD_IMAGES`、`PENDING_UPLOAD_TTL_MINUTES`、`PAGE_PRECHECK_DEADLINE_SECONDS`，并在 README 配置说明中同步
- [x] 7.2 用 `openspec-scenario-verify` 阶段 A 为 `unit`/`api` 场景写红灯测试并记录到 `verification.md`，阶段 B 补齐 `gap` 场景并把 `red` 更新为 `covered`
- [x] 7.3 运行全量 `pytest` 并记录输出，确认无回归
- [x] 7.4 运行 `openspec validate "multi-image-ordered-ingestion" --strict` 并记录输出

## Workflow follow-up

- 归档前把 `openspec/backlog.md` 中 `BL-008` 状态更新为「已完成」。
- 按项目流程归档本 change 并验证归档结果。

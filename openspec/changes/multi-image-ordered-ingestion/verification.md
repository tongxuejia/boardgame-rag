# Verification

## 阶段 A：红灯记录（实现前）

命令：

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_ordering.py tests/test_precheck.py tests/test_multi_upload.py tests/test_uploads.py -q
```

结果摘要：`62 failed, 13 passed`；新增单元与接口测试全部因 `NotImplementedError` 或无新字段（`422`、`KeyError: 'order_source'`、`KeyError: 'duplicate'`、归档路径不存在）红灯。红灯原因均为断言未满足或 `NotImplementedError`，没有用导入错误冒充红灯。

## 阶段 A 补充：真实样本暴露的页序缺陷

用 `samples/活在当下` 的 12 页真实规则图跑集成验证后，发现两处与 design 不一致：

- 预检把顶部与底部条带的数字合并成一个集合，页眉的「2人/3人遊戲」把真实第 3 页识别成 `[2, 3, 23]`，导致整体内容页码被判冲突；
- 文件名兜底接受 32 位哈希名，按哈希自然排序静默入库，实际页序与印刷页码无关。

据此补充红灯测试：

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_ordering.py tests/test_precheck.py -q
# 5 failed, 28 passed
# test_filename_order_rejects_hash_like_names            True is not False
# test_hash_names_without_page_numbers_go_to_confirmation 返回 filename 方案而非 None
# test_filename_order_rejects_long_names                 True is not False
# test_filename_order_rejects_many_digit_groups          True is not False
# test_precheck_prefers_bottom_center_band               [[3, 23]] != [[3]]
```

红灯原因均为断言未满足。

## 阶段 A 补充：小字号页码与唯一缺页

第二轮真实样本验证发现第 1 页（`257d…`）的页脚页码「1」没有被读出：整条条带缩放到 1280 后，该页码只剩约 7 像素，检测器直接丢弃。单独按原始分辨率裁底部居中区域重跑 OCR 可以得到「1」（`1092x246` 时为 `['…', '1']`，放大 2 倍反而识别成「一」）。

补充红灯测试：

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_ordering.py tests/test_precheck.py -q
# 2 failed, 34 passed
# test_single_unnumbered_page_fills_missing_page   assert [2, None, 3] == [2, 1, 3]
# test_precheck_reads_small_number_at_native_resolution  [[1]] != [[]]
```

红灯原因均为断言未满足。

## 阶段 B：实现后验收

命令与结果：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
# 169 passed, 1 warning in 93.94s

node --check web/app.js
# node --check OK

openspec validate "multi-image-ordered-ingestion" --strict
# Change 'multi-image-ordered-ingestion' is valid
```

### 真实 12 页规则书集成验证（`samples/活在当下`）

命令（隔离数据目录启动服务后执行）：

```powershell
.\.venv\Scripts\python.exe C:\Users\李铭\AppData\Local\Temp\sample_upload.py
# STATUS 202 in 9.3s
# order_source=content，content_conflict=false，precheck_status=ok
# page_numbers=[1,2,3,4,5,6,7,8,9,10,11,12]
# 首项为 257d…（印刷第 1 页）
# TASK status=success，用时约 2 分 18 秒
```

切块检查（`evidence/integration-living-today.json`）：

```
chunk_count = 48
page_range = [1, 12]，missing_pages = []
unrecognized_sections = []
cross_page_chunks = 2（[2,3] 遊戲設置延续、[10,11] 範例延续）
```

结论：12 个锚点全部采用，页序与印刷页码 1–12 完全一致；跨页章节与跨页表格落在同一章节路径下，页码区间连续，没有「未识别章节」。

说明：本轮之前第 1 页的页码曾被缩放丢弃，表现为 11 个锚点 + 1 页无页码、封面被插到第 5 页。改为原始分辨率补读后该页恢复为锚点，「唯一缺失页码补位」规则因此未被这份样本触发，仅由单元测试覆盖。

### 真实规则图预检抽样（任务 2.7）

用 `samples/` 中 5 张真实 Azul 规则图（2835×~2870）运行预检读取器：

```
warmup True seconds 55.0
status ok incomplete False seconds 14.4
5 张图 candidates 全部为 []
```

补充诊断（原图条带、最长边 2000）显示：条带内能稳定识别正文、`AZUL`、`www.planbgames.com`、`中國製造` 等文本，但这些样本本身没有印刷页码；仅封面出现 `60` 这类非页码数字。因此：

- 18% 条带与 1280 缩放没有导致识别失败，条带裁剪与 OCR 正常；
- 样本无印刷页码，预检正确返回零锚点并回退文件名；
- 出现单个 `60` 时锚点不足 2 个，仍按文件名兜底，不会误排页序；
- 参数保留，不做调整。

## 场景映射：document-ingestion

spec 位置写作 `文件:行号`。

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| `document-ingestion:8` 上传 PDF 成功受理 | api | `test_uploads.py::test_upload_pdf_returns_202_and_completes` | covered | 全量 pytest |
| `document-ingestion:12` 上传并绑定已有游戏 | api | `test_uploads.py::test_upload_pdf_returns_202_and_completes`（带 `game_id`） | covered | 全量 pytest |
| `document-ingestion:16` 上传时新建游戏 | api | `test_uploads.py::test_upload_with_game_name_creates_game`、`test_multi_upload.py::test_multi_upload_with_game_name_creates_game` | covered | 全量 pytest |
| `document-ingestion:20` 页序待确认时不创建游戏 | api | `test_multi_upload.py::test_ambiguous_order_stages_upload_and_returns_token`（断言 tasks 为 0）、`test_continue_creates_game_by_name` | covered | 全量 pytest |
| `document-ingestion:24` 缺少游戏归属被拒绝 | api | `test_uploads.py::test_upload_requires_game` | covered | 400 `GAME_REQUIRED` |
| `document-ingestion:28` 游戏标识不存在被拒绝 | api | `test_uploads.py::test_upload_rejects_unknown_game` | covered | 404 `GAME_NOT_FOUND` |
| `document-ingestion:32` 不支持的文件类型被拒绝 | api | `test_uploads.py::test_upload_rejects_unsupported_file_type` | covered | 400 `INVALID_FILE_TYPE` |
| `document-ingestion:36` 一次上传多张图片 | api | `test_multi_upload.py::test_upload_multiple_images_creates_one_document` | covered | 全量 pytest |
| `document-ingestion:40` 多文件混合或含多个 PDF 被拒绝 | api | `test_multi_upload.py::test_multiple_pdfs_rejected`、`test_mixed_file_types_rejected` | covered | 400 `INVALID_FILE_TYPE` |
| `document-ingestion:44` 空文件列表被拒绝 | api | `test_multi_upload.py::test_empty_upload_rejected` | covered | 400 `INVALID_PARAMETER` |
| `document-ingestion:51` 解析完成后原文件仍可读取 | api | `test_uploads.py::test_upload_pdf_returns_202_and_completes`（断言 `origins/{game_id}/{checksum}.pdf`） | covered | 全量 pytest |
| `document-ingestion:55` 多图合并后原始图片仍可读取 | api | `test_multi_upload.py::test_multi_image_originals_are_archived` | covered | 0001.png/0002.png/manifest.json |
| `document-ingestion:59` 合并文档以 PDF 归档 | api | `test_multi_upload.py::test_multi_image_archived_as_pdf`、`test_merged_pdf_preserves_scan_resolution` | covered | 全量 pytest |
| `document-ingestion:63` 同一文件在不同游戏各自归档 | api | `test_multi_upload.py::test_same_checksum_in_two_games_has_separate_archives`、`test_uploads.py::test_same_file_to_two_games_is_isolated` | covered | 全量 pytest |
| `document-ingestion:67` 任务失败不留下可复用归档 | api | `test_multi_upload.py::test_failed_task_cleans_archives`、`test_archive_overwrites_stale_file` | covered | 全量 pytest |
| `document-ingestion:74` 同一文件重复上传 | api | `test_uploads.py::test_repeated_upload_is_idempotent` | covered | 全量 pytest |
| `document-ingestion:78` 相同文件上传到不同游戏 | api | `test_uploads.py::test_same_file_to_two_games_is_isolated` | covered | 全量 pytest |
| `document-ingestion:82` 同一组图片乱序重复上传 | api | `test_multi_upload.py::test_duplicate_multi_upload_short_circuits`（合并）＋ `test_ordering.py::test_checksum_is_order_independent`（顺序无关校验和） | covered | 全量 pytest |
| `document-ingestion:86` 重复上传不覆盖已有元数据 | api | `test_multi_upload.py::test_duplicate_does_not_overwrite_metadata` | covered | 全量 pytest |
| `document-ingestion:90` 多图重复上传直接返回已存在 | api | `test_multi_upload.py::test_duplicate_multi_upload_short_circuits` | covered | 202、`duplicate=true`、无 `task_id` |
| `document-ingestion:97` 删除扩展资料 | api | `test_games.py::test_delete_document_removes_only_its_chunks` | covered | 全量 pytest |
| `document-ingestion:101` 删除不存在的资料 | api | `test_multi_upload.py::test_delete_unknown_document_returns_404` | covered | 404 `DOCUMENT_NOT_FOUND` |
| `document-ingestion:105` 删除不误伤其他游戏的相同资料 | api | `test_multi_upload.py::test_delete_does_not_remove_other_game_archive`、`test_delete_legacy_archive_respects_reference`、`test_games.py::test_delete_document_removes_only_its_chunks` | covered | 全量 pytest |
| `document-ingestion:109` 删除后可修正页序重新入库 | api | `test_multi_upload.py::test_delete_then_reupload_uses_new_order` | covered | 新任务 success、切块数 1 |
| `document-ingestion:118` 文件名乱序但内容页码可读 | api/unit | `test_multi_upload.py::test_upload_multiple_images_creates_one_document`、`test_ordering.py::test_plan_order_by_page_numbers` | covered | `order_source=content` |
| `document-ingestion:122` 部分页面没有页码 | unit | `test_ordering.py::test_plan_order_keeps_same_gap_filename_order`（含首/末锚点测试） | covered | 全量 pytest |
| `document-ingestion:126` 无页码页在首锚点之前 | unit | `test_ordering.py::test_plan_order_inserts_unnumbered_before_first_anchor` | covered | 全量 pytest |
| `document-ingestion:130` 无页码页在末锚点之后 | unit | `test_ordering.py::test_plan_order_inserts_unnumbered_after_last_anchor` | covered | 全量 pytest |
| `document-ingestion:134` 唯一缺失页码由无页码页补位 | unit | `test_ordering.py::test_single_unnumbered_page_fills_missing_page`、`test_single_unnumbered_page_keeps_filename_insertion_when_two_pages_missing` | covered | 只补 1 个缺口，2 个缺口时不猜 |
| `document-ingestion:138` 小字号页码仍能读取 | unit | `test_precheck.py::test_precheck_reads_small_number_at_native_resolution` | covered | 真实样本第 1 页页码恢复 |
| `document-ingestion:142` 页码冲突时回退文件名 | unit | `test_ordering.py::test_filename_order_falls_back_when_page_numbers_conflict` | covered | `content_conflict=true` |
| `document-ingestion:146` 页码缺失但文件名有序 | api | `test_multi_upload.py::test_upload_uses_filename_order_without_prompt` | covered | `order_source=filename` |
| `document-ingestion:150` 哈希式文件名不当作页序 | unit | `test_ordering.py::test_filename_order_rejects_hash_like_names`、`test_hash_names_without_page_numbers_go_to_confirmation`、`test_filename_order_rejects_long_names`、`test_filename_order_rejects_many_digit_groups` | covered | 返回 None，进入 409 确认 |
| `document-ingestion:154` 文件名数字段自然排序 | unit | `test_ordering.py::test_natural_sort_orders_numeric_segments` | covered | 全量 pytest |
| `document-ingestion:158` 页码远大于图片数量不算矛盾 | unit | `test_ordering.py::test_page_number_greater_than_image_count_is_allowed` | covered | 全量 pytest |
| `document-ingestion:162` 少于两个锚点 | unit | `test_ordering.py::test_single_anchor_falls_back_to_filename` | covered | 全量 pytest |
| `document-ingestion:166` 同名文件 | api/unit | `test_ordering.py::test_same_name_files_use_submission_index`、`test_multi_upload.py::test_same_name_files_return_index_and_name` | covered | 建议页序含 index+name |
| `document-ingestion:173` 页码缺失且文件名无序 | api | `test_multi_upload.py::test_ambiguous_order_stages_upload_and_returns_token` | covered | 409、暂存、tasks=0 |
| `document-ingestion:177` 用户确认仍然继续 | api | `test_multi_upload.py::test_continue_with_token_creates_task_without_reupload`、`test_continue_uses_suggested_order` | covered | `order_source=forced` 且页序等于建议页序 |
| `document-ingestion:181` 重复确认返回同一任务 | api | `test_multi_upload.py::test_repeated_continue_returns_same_task` | covered | 全量 pytest |
| `document-ingestion:185` 并发确认只创建一个任务 | api | `test_multi_upload.py::test_concurrent_continue_creates_one_task` | covered | 4 并发、tasks=1、同一 task_id |
| `document-ingestion:189` 取消确认 | api | `test_multi_upload.py::test_cancel_pending_upload_removes_files` | covered | 204、暂存删除 |
| `document-ingestion:193` 已确认令牌不可取消 | api | `test_multi_upload.py::test_cancel_confirmed_token_rejected` | covered | 409 `INVALID_PARAMETER` |
| `document-ingestion:197` 令牌过期 | api | `test_multi_upload.py::test_expired_token_rejected` | covered | 404，暂存目录已清理 |
| `document-ingestion:201` 确认时游戏已被删除 | api | `test_multi_upload.py::test_continue_missing_game_rejected` | covered | 404 且保留令牌 |
| `document-ingestion:205` 确认时按名称新建游戏 | api | `test_multi_upload.py::test_continue_creates_game_by_name` | covered | 全量 pytest |
| `document-ingestion:209` 确认时名称命中已有别名 | api | `test_multi_upload.py::test_continue_reuses_alias` | covered | 不重复建游戏 |
| `document-ingestion:213` 暂存文件丢失 | api | `test_multi_upload.py::test_continue_missing_staged_files_rejected` | covered | 404 且删除令牌记录 |
| `document-ingestion:217` 确认时合并失败 | api | `test_multi_upload.py::test_continue_merge_failure_keeps_token` | covered | 500 `UPLOAD_FAILED`、保留令牌 |
| `document-ingestion:224` 预检未就绪但文件名有序 | api/unit | `test_multi_upload.py::test_precheck_status_falls_back_to_filename[not_ready]`、`test_precheck.py::test_precheck_not_ready_skips_ocr` | covered | `precheck_status=not_ready` |
| `document-ingestion:228` 预检读取器忙碌 | api/unit | `test_multi_upload.py::test_precheck_status_falls_back_to_filename[busy]`、`test_precheck.py::test_precheck_busy_falls_back_to_filename` | covered | `precheck_status=busy` |
| `document-ingestion:232` OCR 失败但文件名有序 | api/unit | `test_multi_upload.py::test_precheck_status_falls_back_to_filename[error]`、`test_precheck.py::test_precheck_error_falls_back_to_filename` | covered | `precheck_status=error` |
| `document-ingestion:236` OCR 失败且文件名无序 | api | `test_multi_upload.py::test_precheck_error_without_filename_goes_to_confirmation` | covered | 409 而非 500 |
| `document-ingestion:240` 预检超时 | api/unit | `test_multi_upload.py::test_precheck_status_falls_back_to_filename[timeout]`、`test_precheck.py::test_precheck_timeout_falls_back_to_filename` | covered | `precheck_status=timeout` |
| `document-ingestion:244` 预检只完成部分页面 | api/unit | `test_multi_upload.py::test_partial_precheck_marks_incomplete_in_response`、`test_precheck.py::test_partial_precheck_marks_incomplete` | covered | `precheck_incomplete=true` |
| `document-ingestion:251` 跨图章节连续 | integration | 真实 12 页样本 + 切块检查 | covered | `evidence/integration-living-today.json`：2 个跨页切块、无「未识别章节」 |
| `document-ingestion:255` 页码区间连续 | integration | 真实 12 页样本 + 切块检查 | covered | 同上：`page_range=[1,12]`、`missing_pages=[]` |
| `document-ingestion:262` 其中一张图片损坏 | api | `test_multi_upload.py::test_corrupt_image_rejects_whole_upload` | covered | 400、无任务、暂存清空 |
| `document-ingestion:266` 图片无法解码 | api | `test_multi_upload.py::test_truncated_image_rejects_whole_upload` | covered | 400 `INVALID_FILE_TYPE` |
| `document-ingestion:270` 合计大小超过上限 | api | `test_multi_upload.py::test_total_size_limit_returns_413` | covered | 413 `FILE_TOO_LARGE` |
| `document-ingestion:274` 处理阶段单页解析失败 | api | `test_multi_upload.py::test_failed_task_cleans_archives` | covered | failed、归档已清理 |
| `document-ingestion:281` 按内容页码受理 | api | `test_multi_upload.py::test_upload_multiple_images_creates_one_document`、`test_upload_response_includes_order_metadata` | covered | 全量 pytest |
| `document-ingestion:285` 按文件名受理 | api | `test_multi_upload.py::test_upload_uses_filename_order_without_prompt` | covered | 全量 pytest |
| `document-ingestion:289` 用户确认后受理 | api | `test_multi_upload.py::test_continue_uses_suggested_order` | covered | `order` 等于建议页序 |
| `document-ingestion:293` 单文件受理 | api | `test_multi_upload.py::test_single_upload_marks_single_source` | covered | `single`，无 order/page_numbers |
| `document-ingestion:297` 预检部分完成 | api | `test_multi_upload.py::test_partial_precheck_marks_incomplete_in_response` | covered | `precheck_incomplete=true` |
| `document-ingestion:301` 页序待确认的受理结果 | api | `test_multi_upload.py::test_app_error_details_are_returned` | covered | token/suggested_order/anchors/expires_at |

## 场景映射：web-console

用 Playwright（Chromium，`headless`）对隔离数据目录上的服务执行三轮共 23 个浏览器流程，截图见 `evidence/`。逐条日志见 `evidence/browser-run.md`、`evidence/browser-run-remaining.md` 与 `evidence/browser-run-name-intent.md`。

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| `web-console:8` 上传后查看状态 | browser | Playwright 流程 | covered | `browser-01-home.png`、`browser-02-game-created.png` |
| `web-console:12` 多图选择与页序预检 | browser | Playwright 流程 | covered | `browser-03-filename-order.png`（共 2 张、页序与序号） |
| `web-console:16` 文件名兜底提示 | browser | Playwright 流程 | covered | `browser-03-filename-order.png`（按文件名排序） |
| `web-console:20` 预检未就绪或忙碌 | browser | Playwright 流程 | covered | `browser-03-filename-order.png`（`预检未完成（not_ready）`） |
| `web-console:24` 预检超时或异常 | browser | Playwright 拦截响应注入 `timeout` | covered | `browser-12-precheck-timeout.png` |
| `web-console:28` 预检只完成部分页面 | browser | Playwright 拦截响应注入 `precheck_incomplete` | covered | `browser-13-precheck-partial.png` |
| `web-console:32` 内容页码冲突提示 | browser | 合成 `Page 11` 重复页码样本 | covered | `browser-10-content-conflict.png`（内容页码冲突，已按文件名排序） |
| `web-console:36` 内容页码与文件名不一致 | browser | 合成 `Page 11/22` 与文件名反向样本 | covered | `browser-11-filename-mismatch.png` |
| `web-console:40` 页序待确认时提示重传 | browser | Playwright 流程 | covered | `browser-06-ambiguous.png` |
| `web-console:44` 仍然继续 | browser | Playwright 流程 | covered | `browser-09-continue-forced.png`（按确认页序合并） |
| `web-console:48` 重新选择文件 | browser | Playwright 流程 | covered | `browser-07-cancelled.png` |
| `web-console:52` 确认令牌过期 | browser | 删除暂存目录模拟过期 | covered | `browser-08-token-missing.png`（`PENDING_UPLOAD_NOT_FOUND`） |
| `web-console:56` 确认时游戏已失效 | browser | SQLite 删除游戏后点击继续 | covered | `browser-14-game-gone.png`（`GAME_NOT_FOUND`） |
| `web-console:60` 确认时合并失败 | browser | Playwright 拦截继续接口返回 500 | covered | `browser-15-merge-failed.png`（`UPLOAD_FAILED`） |
| `web-console:64` 多图上传完成 | browser | Playwright 流程 | covered | `browser-04-upload-success.png`（2 张图、5 切块） |
| `web-console:68` 重复上传 | browser | Playwright 流程 | covered | `browser-05-duplicate.png`（未重复入库） |
| `web-console:72` 多图上传被整体拒绝 | browser | 有效图 + 损坏图混合上传 | covered | `browser-16-rejected.png`（`INVALID_FILE_TYPE`） |
| `web-console:76` 上传时新建游戏 | browser | 只填名称直接上传 | covered | `browser-20-upload-with-new-name.png`（游戏创建并绑定 1 份资料） |
| `web-console:80` 页序待确认时不创建游戏 | browser | 填名称后上传无页码图，取消 | covered | `browser-21-new-name-ambiguous.png`；取消后游戏仍不存在 |
| `web-console:84` 确认时创建游戏 | browser | 同一令牌点「仍然继续」 | covered | `browser-22-new-name-on-continue.png`；此时才创建并选中游戏 |
| `web-console:88` 新建游戏时选填别名 | browser | 新建游戏填写别名后上传 | covered | `browser-17-alias-create.png`（别名已保存并入库） |
| `web-console:92` 新名称命中已有别名 | browser | 用已有别名作为新游戏名称 | covered | `browser-18-alias-hit.png`（提示已关联，不重复创建） |
| `web-console:96` 处理失败提示 | browser | 上传空白图触发解析失败 | covered | `browser-19-task-failed.png`（处理失败 + `OCR_FAILED`） |

### 浏览器验证命令与结果

```powershell
$env:DATA_DIR="$env:TEMP\bg-data"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
E:\python\python.exe C:\Users\李铭\AppData\Local\Temp\browser_evidence.py
# DONE，退出码 0

E:\python\python.exe C:\Users\李铭\AppData\Local\Temp\browser_remaining.py
# 10 个场景全部产出截图；最后一条等待因错误码写错（EXTRACT_FAILED → 实际 OCR_FAILED）超时，
# 但页面已正确显示「处理失败」与 OCR_FAILED，截图 browser-19-task-failed.png 有效。

E:\python\python.exe C:\Users\李铭\AppData\Local\Temp\browser_name_intent.py
# 4 个流程全部通过，退出码 0：
# 花砖物语直接入库（document_count=1）；待定游戏待确认时未创建、取消后仍未创建；
# 继续创建游戏在确认时创建；填别名时自动创建并保存 ["自动别名"]
```

逐条文本断言（来自 `evidence/browser-run.md`）：

```
orderInfo: 共 2 张图片；按文件名排序；页序：1·page1.jpg → 2·page2.jpg；页序预检未完成（not_ready）
success: 《浏览器验证桌游》的规则已入库（校验和 6b9a48966ed1…）
duplicate: 已存在相同资料，未重复入库（校验和 6b9a48966ed1…）
ambiguous: 无法确定页序。建议顺序：2·back.jpg → 1·cover.jpg
token error: 暂存已过期或不存在，请重新选择文件。（PENDING_UPLOAD_NOT_FOUND）
forced: 共 2 张图片；按确认页序合并；页序：2·back.jpg → 1·cover.jpg
```

## 核对结论

- 逐条核对了 `document-ingestion` 的 64 个场景，除 2 个 `integration` 场景外，62 个均有具体测试。
- 本轮发现并补齐的缺口：
  - 删除不存在的资料（404）
  - 少于两个锚点
  - 同名文件受理结果的下标与文件名
  - 多图上传按新游戏名称创建游戏
  - 用户确认后受理页序等于建议页序
  - 预检 `not_ready` / `busy` / `error` / `timeout` 的接口级文件名兜底
  - OCR 失败且文件名无序时返回 409
  - 预检部分完成的接口响应字段
  - 令牌过期清理暂存目录、单文件响应省略 `page_numbers`
- `web-console` 的 23 个场景全部由 Playwright 截图覆盖。
- 上传时填写新游戏名称现在可以直接建游戏并绑定资料：无别名时只传 `game_name`，页序待确认则等到「仍然继续」才创建，取消不留下空游戏；填了别名时自动先建后传。
- 结论：`unit` / `api` / `browser` / `integration` 场景均已 `covered`。真实 12 页样本验证了内容页码排序、跨页章节与页码区间；无页码封面的位置偏差已记录为已知限制。

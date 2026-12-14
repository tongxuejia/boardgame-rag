# Proposal

## Why

当前一次上传只受理单个文件，一页一图的规则材料分别上传时各自成为独立文档：跨图章节标题无法继承、跨页表格与上下文断裂，切块页码恒为 1，章节路径可能退化为「未识别章节」。维护者希望一次提交整套图片，并尽量按图片中的印刷页码还原真实页序。对应 backlog `BL-008`。

## What Changes

- 上传接口支持一次提交单个 PDF 或一张及以上图片（可重复的 `file` 字段），多图按一页一张处理；空列表、多个 PDF、图片与 PDF 混合均明确拒绝，合计超限返回 413。
- 多图上传时在上传请求内做轻量 OCR 预检，只读页眉页脚，提取印刷页码；预检在线程池执行，读取器加锁串行化，未就绪/忙碌时直接跳过，有总时限与异常兜底。
- 页序判定三级：内容页码可用时按页码排序；内容页码不可用时，若文件名数字段可判定则按文件名排序；两级都不可用时才提示用户确认。无页码页按“文件名顺序中前置锚点数量”插入对应空档。
- 页序无法判定时暂存已校验图片并返回 `ORDER_AMBIGUOUS`（409）与确认令牌；用户可凭令牌继续（不重新上传），也可取消暂存；确认幂等且并发只创建一个任务；令牌有过期时间。
- 页序待确认时暂不创建游戏；确认继续时再校验或按名称创建/复用游戏。
- 页序确定后用 PyMuPDF 逐页合成为一份多页 PDF，复用现有逐页解析，页码连续、章节树与切块基于整份文档；逐页插入避免 50 张 300 DPI 图同时驻留内存。
- 合并 PDF 按 150 DPI 页面尺寸保存，避免 300 DPI 扫描件在 150 DPI 渲染时被降采样。
- 多图资料校验和按各图内容摘要排序后计算，同一组图片以任意提交顺序重复上传保持幂等；重复命中时返回 `duplicate=true`，不覆盖已有文件名与来源。
- 归档按游戏隔离为 `origins/{game_id}/{checksum}.pdf`，原始图片按顺序保存在 `origins/{game_id}/{checksum}/` 并写 `manifest.json`；失败任务清理未写入切块的归档，重传覆盖写入，不复用旧错序文件。
- 删除资料时清理该游戏的归档；旧版共享归档仅在无其他资料引用时删除，避免误伤其他游戏；删除后可按新页序重新入库。
- 多文件上传先整体校验类型、magic、可解码性、非空与合计大小，任一文件不合法则整体拒绝，不入库部分图片。
- 应用启动时后台预热页序预检 OCR 模型，降低首次上传等待。
- 受理结果返回带提交下标的最终页序、对齐页码、页序来源（内容页码/文件名/用户确认）、文件名冲突、内容页码冲突、预检状态、预检完整性、图片数量与 `duplicate` 标记。
- 新增错误码与固定状态码：`ORDER_AMBIGUOUS` 409、`PENDING_UPLOAD_NOT_FOUND` 404、`FILE_TOO_LARGE` 413、参数/类型 400。
- **BREAKING**：上传接口的 `file` 参数由单文件改为文件列表（同名 `file` 字段可重复），单个 PDF 或单张图片请求保持兼容；任务表新增 `duplicate` 与 `originals_dir` 字段。
- 网页上传区支持多选图片，展示页序预检状态、最终页序、页码、来源与预检完整性；页序无法判定时提供「重新选择文件」与「仍然继续」，并处理令牌过期、游戏失效、合并失败与重复上传。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `document-ingestion`：多图受理、三级页序判定、无页码页区间插入、预检失败兜底、暂存与令牌确认/取消/并发幂等、合并文档统一解析、重复上传语义、游戏隔离归档、失败清理、删除时清理归档、多文件原子校验、受理结果页序元数据。
- `web-console`：多图选择、页序预检状态与完整性提示、文件名/内容页码冲突提示、页序待确认时的继续/取消、令牌过期、游戏失效、合并失败与重复上传提示。

## Impact

- 代码：`app/api/uploads.py`（多文件、预检、暂存与令牌确认/取消、合并、响应元数据）、新增页序判定与预检模块、新增待确认上传仓库、`app/tasks_repo.py`（`duplicate`/`originals_dir` 迁移）、`app/api/tasks.py`（任务结果返回 `duplicate`）、`app/errors.py`（新增错误码与 `AppError.details`）、`app/main.py`（异常响应合并 `details`、日志脱敏）、`app/services.py`（注入预检读取器与暂存仓库、启动预热）、`app/ingestion/service.py`（游戏隔离归档、覆盖写入、失败清理）、`app/api/games.py`（删除资料时清理归档与旧版引用计数）、`web/app.js`、`web/index.html`。
- 数据：多图资料归档到 `data/origins/{game_id}/{checksum}.pdf` 与 `data/origins/{game_id}/{checksum}/`；待确认上传暂存在 `data/uploads/pending/{upload_id}/`，令牌与文件清单位于 SQLite 新表 `pending_uploads`；`tasks` 表新增两个字段；`documents` 表不变。
- 依赖：仅使用现有 PaddleOCR 移动端模型、PIL 与 PyMuPDF，无新增依赖。
- 配置：新增 `max_upload_images`（默认 50）、`pending_upload_ttl_minutes`（默认 60）、`page_precheck_deadline_seconds`（默认 60），同步 `.env.example` 与 README。
- 测试：新增页序判定、无页码区间、预检未就绪/忙碌/超时/部分完成、暂存令牌并发确认、游戏失效、暂存缺失、合并失败、重复上传语义、游戏隔离归档、失败清理、删除引用计数、PDF 流式构建、响应契约、错误码状态测试；`tests/test_uploads.py` 覆盖多图受理、内容/文件名/确认三级页序、乱序幂等、混合/损坏/截断/超大文件整体拒绝、单文件回归。
- 证据：浏览器多图流程截图存 `openspec/changes/multi-image-ordered-ingestion/evidence/`。

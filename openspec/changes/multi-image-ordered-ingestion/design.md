# Design

## Context

见 `proposal.md` 的 Why。当前实现与约束：

- [uploads.py](file:///e:/AI/RAG-learn/boardgame-rag/app/api/uploads.py) 以单 `UploadFile` 接收，边读边算 SHA-256，写入 `data/uploads/{task_id}{suffix}` 后创建单条任务；端点是 `async def`。
- [service.py](file:///e:/AI/RAG-learn/boardgame-rag/app/ingestion/service.py) 先 `_archive` 再查重复；`_archive` 按 `origins/{checksum}{suffix}` 命名并在目标存在时复用。解析失败不回滚归档，重传会复用旧文件。
- 归档路径不含 `game_id`，而同一 checksum 允许存在于多个游戏；删除资料若直接删归档会误伤其他游戏，同一组图在两个游戏里页序不同也会共用一份归档。
- [tasks_repo.py](file:///e:/AI/RAG-learn/boardgame-rag/app/tasks_repo.py) 已有 `ALTER TABLE` 轻量迁移先例，可新增任务字段。
- [parser.py](file:///e:/AI/RAG-learn/boardgame-rag/app/ingestion/parser.py) 以 `RENDER_DPI = 150` 渲染 PDF；PIL 存 PDF 默认 72 DPI，300 DPI 扫描件会被降采样。
- `PPStructureV3` 首次加载约 105 秒（backlog `BL-006`）；页序预检必须用独立的轻量 `PaddleOCR`。已确认 `paddleocr 3.8.0` 提供 `PaddleOCR`，且 `PP-OCRv5_mobile_det/rec` 已在 `E:\AI\shared-models\paddlex` 缓存。
- [app.js](file:///e:/AI/RAG-learn/boardgame-rag/web/app.js) 的 `fetchJson` 只保留 `code/message`，会丢弃 409 响应中的令牌与锚点。

## Goals / Non-Goals

**Goals:**

- 一页一图的多图材料合成一份多页文档，页码连续，切块不断章。
- 页序按「内容页码 → 文件名 → 用户确认」三级判定，只有真正无法确定时才提示。
- 归档按游戏隔离，删除资料不误伤其他游戏；失败任务不留下可被复用的旧归档。
- 同一组图片任意提交顺序得到同一资料标识；重复上传有明确的 `duplicate` 语义。
- 单 PDF / 单图片功能不变。

**Non-Goals:**

- 不做手动拖拽排序或缩略图编辑器。
- 不支持一次合并多个 PDF，也不支持图片与 PDF 混合合并。
- 不识别罗马数字或中文数字页码；这类页面按无页码处理。
- 不改变 OCR 版面模型与切块参数。

## Decisions

### 1. 接口、组合规则与状态码

- `file` 改为可选列表 `file: list[UploadFile] | None = File(None)`，入口手动校验空列表并返回 `INVALID_PARAMETER`（400），避免 FastAPI 直接返回 422。
- 新增 `POST /api/uploads/{token}/continue` 凭令牌继续，`DELETE /api/uploads/{token}` 取消暂存。
- 1 个文件：PDF 或图片，跳过页序预检，走原有流程。
- ≥2 个文件：必须全部是图片；含 PDF 或混合返回 `INVALID_FILE_TYPE`（400）。数量超过 `max_upload_images`（默认 50）返回 `INVALID_PARAMETER`（400）。
- 新增配置：`pending_upload_ttl_minutes`（默认 60）、`page_precheck_deadline_seconds`（默认 60）。
- HTTP 状态固定：受理 202；`ORDER_AMBIGUOUS` 409；`PENDING_UPLOAD_NOT_FOUND` 404；`FILE_TOO_LARGE` 413；取消成功 204；参数/类型错误 400；游戏不存在 404。

### 2. 页序预检

预检在请求内、创建任务之前执行：

1. 先做廉价校验：文件列表非空、数量上限、扩展名、游戏归属是否提供；再做 OCR 预检。
2. 逐文件流式暂存到 `data/uploads/pending/{upload_id}/`，校验 magic、非空与累计大小；图片额外用 PIL `verify()` 验证可解码。暂存时顺便计算每张图的内容 SHA-256。
3. 用多图校验和先做一次同步重复检查；命中已入库资料时直接返回 `duplicate=true`，不进入预检、不建任务。
4. 对每张图裁出顶部与底部条带（各约 18% 高度、整幅宽度），最长边缩放到 ≤ 1280。取页码时先看底部居中的窄带，再整条底部、顶部居中窄带、整条顶部，取第一个只得到一个页码的层（见第 3 节）。
5. 通过 `run_in_threadpool` 调用独立 `PaddleOCR` 实例（`PP-OCRv5_mobile_det/rec`、关闭方向分类与矫正、CPU），避免阻塞事件循环。
6. 读取器用 `threading.Lock` 串行化推理；预热线程与懒加载共用同一把锁。
7. 读取器未就绪时直接跳过预检，标记 `precheck_status=not_ready`；获取锁超过 2 秒则标记 `busy`。两种情况都走文件名兜底，不阻塞上传。
8. `page_precheck_deadline_seconds` 只统计真正执行 OCR 的时间，不含模型加载与锁等待。超时后停止继续读页，标记 `precheck_status=timeout`；未读完所有页时标记 `precheck_incomplete=true`。
9. OCR 异常标记 `precheck_status=error`；异常、超时、未就绪、忙碌都走「文件名兜底 → 暂存确认」，不返回 500。
10. 页序确定后合并 PDF、创建任务；页序无法判定时保留暂存目录并登记令牌。

预检读取器作为注入依赖加到 `Services`（`page_number_reader`），测试替换为假实现。`lifespan` 启动时后台线程预热；预热失败只记日志。

### 3. 页码提取与“矛盾”定义

对每条 OCR 文本行归一化（NFKC、去空白），按以下模式提取，只接受 1–999 的整数：

- 独立数字，可带装饰：`^[-—_－\s]*(\d{1,4})[-—_－\s]*$`
- `第\s*(\d{1,4})\s*页`
- `[Pp]age\s*(\d{1,4})`
- `(\d{1,4})\s*/\s*(\d{1,4})`（取前者）

同一页的候选按位置分层取用，只有同一层出现多个不同值才算该层不可用：

1. 底部条带的居中下方窄带（横向居中 44%、纵向下 45%）；
2. 整条底部条带；
3. 顶部条带的居中上方窄带（横向居中 44%、纵向上 45%）；
4. 整条顶部条带；
5. 原始分辨率的底部居中窄带（横向居中 44%、纵向下 10%）。

取第一个只得到单一页码的层；五层都不可用才把该页视为多值冲突或没有页码。前四层在缩放到 1280 的条带上取用，窄带用于排除页眉页脚的正文与侧栏文字（例如「3人遊戲」「（10）」与页码同处底部条带但不在页码位置）；第五层保留原始像素，用于页脚小字号页码——实测把 2481×3508 的扫描件缩到 1280 后，字号约 7px 的页码会被检测器丢弃，原始分辨率下可正常读出。

以下情况视为内容页码不可用：

- 同一页码出现在多张图片上；
- 同一张图片识别出多个不同页码；
- 有效锚点少于 2 个。

页码远大于图片数量不算矛盾（可能只是整本规则中截取的一段）；只要锚点互不重复，就按页码升序。

### 4. 页序规划（三级）

1. **内容页码**：至少 2 个无冲突锚点时，按页码升序。
2. **文件名**：内容页码不可用时，只有当每个文件名都像页序时才采用——主干含数字段、去扩展名后不超过 24 个字符、数字段不超过 2 个，且最后一段数字互不相同。哈希式长名（如 32 位摘要）不满足该条件，视为文件名不可判定，避免把随机顺序当成页序静默入库。
3. **用户确认**：两级都不可用时返回 `ORDER_AMBIGUOUS`。

无页码页的插入算法：

- 先把有页码的页按页码升序排成锚点序列。
- 若锚点覆盖的连续区间里只缺 1 个页码，且恰好 1 页无页码，直接把该页放到缺失页码的位置（高置信：位置唯一）；其余情况不猜测。
- 再把无页码页按文件名自然顺序排序。
- 对每个无页码页，统计文件名顺序中位于它前面的锚点数量 `k`，把它插入到第 `k` 个锚点之后；`k=0` 表示放在最前，`k=锚点数` 表示放在最后。同一空档内保持文件名顺序。

冲突标记：

- `filename_conflict=true`：页序来自内容页码，且文件名自然顺序与内容页码顺序不同。
- `content_conflict=true`：内容页码因重复、同页多值或锚点不足而不可用，最终回退到文件名。
- `page_numbers` 与 `order` 下标一一对应，无页码页为 `null`；`order_source=filename/forced` 时全部为 `null`。

自然排序键：NFKC、去首尾空白、casefold，连续数字段按整数比较，同键按提交下标稳定排序。内容页码只决定相对顺序，输出物理页码始终从 1 连续递增。

### 5. 暂存、确认与取消

- SQLite 新表 `pending_uploads`：`token`、`game_id`、`game_name`、`files_json`、`suggested_order_json`、`anchors_json`、`created_at`、`expires_at`、`task_id`、`document_id`、`checksum`，由 `PendingUploadRepository` 管理。
- 暂存文件用服务器生成的安全名，原始文件名写入 `files_json`；不使用客户端文件名拼接路径。
- 游戏绑定只保存意图：上传接口不会仅因 `game_name` 而创建游戏；页序待确认时更不会创建。若前端为保存别名而预先调用 `/api/games` 创建了游戏，则上传会带 `game_id`，游戏在待确认前已存在，这是客户端的显式操作。确认继续时再校验 `game_id` 或按 `game_name` 创建/复用游戏。
- 确认时若 `game_id` 已不存在返回 `GAME_NOT_FOUND`（404），保留令牌；若 `game_name` 命中已有名称或别名，复用该游戏；两者同时提供且冲突返回 `INVALID_PARAMETER`。
- 并发确认用条件更新串行化：先预生成 `task_id`，执行 `UPDATE pending_uploads SET task_id=?, ... WHERE token=? AND task_id IS NULL`；rowcount 为 1 的请求创建任务，其余请求读取已有 `task_id` 并返回同一任务；若任务行尚未出现，返回 202 与该 `task_id`、状态 `pending`。任务创建失败时清空 `task_id` 并返回 `UPLOAD_FAILED`（500），保留令牌。
- 合并失败（磁盘满等）返回 `UPLOAD_FAILED`，保留令牌供重试；暂存文件缺失则删除记录并返回 `PENDING_UPLOAD_NOT_FOUND`。
- 取消：未确认令牌删除记录与暂存目录，返回 204；已确认令牌返回 409 `INVALID_PARAMETER`，不删除任务。
- 幂等窗口等于 TTL：已确认记录保留到 `expires_at`，期间重复确认返回同一任务；过期清理后返回 404。
- 清理：启动时与每次新建暂存前，删除过期记录、暂存目录与无对应记录的孤儿目录。

### 6. 校验和

- 单文件：`sha256(文件字节)`，与现状一致。
- 多图：`sha256(b"multi-image-v1" + concat(sorted(sha256(每张原图字节).digest())))`。
- 每个摘要固定 32 字节，直接拼接无歧义；文件名、提交顺序与最终页序都不进入校验和。
- 同一组图片任意顺序上传得到同一资料标识；不同游戏各自拥有独立文档与归档。
- 改名重传不会自动修正已入库页序；修正路径是删除资料（同时清理该游戏归档）后重新上传。

### 7. 合并 PDF

- 用 PyMuPDF 逐页创建：对每张图单独 `PIL.Image.open` 读取尺寸（透明图先合成到白色背景），关闭后 `new_page(width=px_w*72/150, height=px_h*72/150)`，再 `insert_image(page.rect, filename=...)`。
- 不在内存中同时保留全部图片，避免 50 张 300 DPI 图占用约 1.3 GB。
- 页面尺寸按 150 DPI 换算，使 `render_pages` 以 150 DPI 渲染时回到原图像素，避免 300 DPI 扫描件被降采样。
- 逐张失败即整体失败；临时 PDF 写到 `data/uploads/{task_id}.pdf`。
- 合计大小仍受 `max_upload_mb` 限制；超过返回 413 `FILE_TOO_LARGE` 并清理暂存。

### 8. 归档模型（按游戏隔离）

- 归档路径：`data/origins/{game_id}/{checksum}{suffix}`；多图合并为 `.pdf`，单图保留原后缀。
- 原始图片：`data/origins/{game_id}/{checksum}/0001.png`，并写 `manifest.json` 记录原始文件名与最终页序。
- 任务表新增 `originals_dir`（多图暂存目录）与 `duplicate` 字段，沿用 `ALTER TABLE` 迁移。
- worker 顺序：先查 `count_matching(game_id, checksum)`；命中则标记 `duplicate=true`、删除暂存、直接成功，不覆盖 `original_name`/`source_file`；未命中才归档。
- `_archive` 覆盖写入：目标已存在时先删除再移动，保证失败重试使用新合并 PDF；不再因目标存在而复用旧文件。
- 归档原图时先清空同游戏同 checksum 的目录，再移动并写 manifest，避免残留旧页。
- 处理成功后写切块与文档记录；失败时若 `count_matching == 0`，删除本次归档 PDF、原图目录与暂存目录；若已有切块则保留。
- 旧版 `origins/{checksum}.pdf` 保留只读；新上传不再读取旧路径，因此不会被旧归档污染。

### 9. 删除资料与在途任务

- 删除顺序：先删切块与 `documents` 记录，再尽力删除归档文件；文件删除失败只记日志，不影响删除结果。
- 新路径：删除 `origins/{game_id}/{checksum}{suffix}` 与 `origins/{game_id}/{checksum}/`。
- 旧路径：删除前统计其他 `documents` 是否引用同一 checksum；仅当没有其他引用时才删旧文件，避免跨游戏误删。
- 在途任务：文档尚未创建时删除返回 `DOCUMENT_NOT_FOUND`（404）；已存在文档时新任务会命中重复并跳过。残留归档在下次重传时会被覆盖，不会导致错序复用。

### 10. 响应契约

多图受理成功（202）：

```json
{
  "task_id": "...",
  "status": "pending",
  "checksum": "...",
  "game_id": "...",
  "document_id": "...",
  "image_count": 3,
  "order": [{"index": 0, "name": "page3.png"}, {"index": 2, "name": "page1.png"}],
  "page_numbers": [1, 2, 3],
  "order_source": "content",
  "filename_conflict": true,
  "content_conflict": false,
  "precheck_status": "ok",
  "precheck_incomplete": false,
  "duplicate": false
}
```

`order_source` 取 `content` / `filename` / `forced`；单文件为 `single` 且省略 `order`/`page_numbers`。

重复命中（多图同步短路）返回 202，`duplicate=true`，`document_id` 为已有资料，省略 `order`/`page_numbers`，不创建任务。

页序无法判定（409）：

```json
{
  "code": "ORDER_AMBIGUOUS",
  "message": "无法确定页序，建议按顺序命名后重传",
  "upload_token": "...",
  "suggested_order": [{"index": 1, "name": "b.png"}],
  "anchors": [{"index": 0, "name": "a.png", "page": 3}],
  "expires_at": "2026-12-09T12:00:00+00:00"
}
```

确认接口返回与 202 相同的任务信息，`order_source` 为 `forced`；重复确认返回同一任务。

### 11. 异常与错误码

- 新增 `ErrorCode.ORDER_AMBIGUOUS` 与 `ErrorCode.PENDING_UPLOAD_NOT_FOUND`。
- `AppError` 增加可选 `details: dict`；[main.py](file:///e:/AI/RAG-learn/boardgame-rag/app/main.py) 的异常处理器把 `details` 合并进响应体。
- 预检 OCR 异常/超时不是错误响应：按第 4 节兜底；只有两级都无法判定时才返回 `ORDER_AMBIGUOUS`。
- `UPLOAD_FAILED` 用于确认时合并/磁盘错误（500）；`FILE_TOO_LARGE` 413；`INVALID_FILE_TYPE` 400；`INVALID_PARAMETER` 400；`GAME_NOT_FOUND` 404；`PENDING_UPLOAD_NOT_FOUND` 404。
- `main.py` 请求日志记录路由模板而不是原始路径，避免把 `upload_token` 写进日志。

### 12. 前端

- `fetchJson` 抛错时把完整响应体挂到 `error.body`，用于读取 `upload_token`、`anchors`、`expires_at`。
- 文件输入加 `multiple`，多图时列出「序号 · 文件名」；上传后显示「正在检查页序…」，成功展示最终页序、页码、页序来源与图片数量。
- 收到 `ORDER_AMBIGUOUS` 时保存令牌，展示「重新选择文件」与「仍然继续」；继续调用确认接口，不重新上传；重新选择调用取消接口。
- 收到 `PENDING_UPLOAD_NOT_FOUND` 时提示暂存已过期并要求重新选择文件。
- `duplicate=true` 时提示「已存在相同资料，未重复入库」，页序沿用首次。
- `precheck_status` 非 `ok` 或 `precheck_incomplete=true` 时展示页序可能不准确的提示。
- 按文件名兜底时展示「按文件名排序」；内容页码冲突或与文件名不一致时展示对应提醒。

## Risks / Trade-offs

- 预检延迟与 CPU 占用 → 线程池、互斥锁、启动预热、未就绪/忙碌直接跳过、总时限。
- 页码误识别 → 只取页眉页脚、只接受 1–999、要求 ≥2 个无冲突锚点；冲突时回退文件名。
- 预检只完成部分页面 → `precheck_incomplete=true`，页面提示风险，不静默当作完整结果。
- 大图集合内存 → PyMuPDF 逐页插入，不在内存保留全部 PIL 图；总大小仍受 50 MB 限制。
- 暂存占用磁盘 → 取消接口 + TTL + 启动孤儿清理。
- 令牌泄漏或重复确认 → 随机 UUID；条件更新保证只建一个任务；日志记录路由模板。
- 已入库错序修正 → 必须删除资料；删除会清理该游戏归档，重传覆盖写入。
- 旧版共享归档 → 新上传不再读取旧路径；删除旧资料时按引用计数决定是否清文件。

## Migration Plan

- `tasks` 表新增 `duplicate INTEGER NOT NULL DEFAULT 0` 与 `originals_dir TEXT`，沿用现有 `PRAGMA table_info` + `ALTER TABLE` 迁移。
- 新增 `pending_uploads` 表（`CREATE TABLE IF NOT EXISTS`）。
- 归档路径改为 `origins/{game_id}/...`；旧路径保留只读，无需数据迁移。
- `documents` 表不变。
- 回滚只需回退代码；已入库资料仍可检索，旧归档不受影响。

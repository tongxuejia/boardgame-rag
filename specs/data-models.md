# 桌游规则 RAG 系统 — 数据模型

> 本文档定义数据的权威 schema、校验规则与存储位置，是 `design.md` 第 7 节数据模型概要的展开。
> 接口中的请求/响应结构见 `api-spec.yaml`，其行为要求见 `proposal.md`。

## 1. 通用约定

- ID 格式：`task_id` 用 UUID；`game_id` 为 1–64 位字母、数字、下划线或连字符；`version` 为 1–32 位字母、数字、点、下划线或连字符（如 `v1`、`v2.1`）。
- 校验和：文件 SHA-256，十六进制字符串。用于原图归档命名、切块 ID 生成与重复上传判重。
- 时间：ISO 8601，UTC，带时区（如 `2026-12-03T11:00:00Z`）。
- 切块 ID：由 `game_id + version + checksum + section_path + chunk_index` 确定性哈希生成。同一份资料重跑得到同一批 ID，配合 `upsert` 保证幂等（DD-18）。确定性输入中不含文本内容本身，故资料修订后须换 `version`，否则不视为新版本。
- 数值配置：`chunk_size`、`overlap`、top-k、相似度阈值、超时、文件大小上限等均由 `.env` 注入，不入库、不写死在 schema（design 9.5）。

## 2. 实体总览

| 实体 | 存储位置 | 用途 | 生命周期 |
|---|---|---|---|
| Chunk | Qdrant（向量 + payload） | 可检索单元与溯源元数据，检索时直接过滤与取页码 | 随版本保留，逻辑失效不物理删除 |
| Game | SQLite | 游戏注册表与当前生效版本 | 长期，随游戏增删 |
| Task | SQLite | 上传任务进度与错误 | 长期保留供审计与排查 |
| 原图文件 | 挂载目录 | 图片展示预留的原始资料 | 归档后不删除（DD-15） |

三处存储通过 `game_id` + `version` + `checksum` 互相引用，备份必须同一时间点整体快照；共享模型目录不在此列（design 9.3、DD-17）。

## 3. Chunk（Qdrant）

稠密向量与 BM25 稀疏向量随 payload 一同存入 Qdrant。检索时按 `game_id` + `active_version` 硬过滤，命中后无需二次查询即可取溯源字段。

```yaml
id: string                      # 确定性哈希，见 §1
vector:
  dense: array[number]          # bge-small-zh-v1.5 输出，维度由模型决定
  sparse:                       # Qdrant 原生 BM25 稀疏向量
    indices: array[integer]
    values: array[number]
payload:
  text: string                  # 切块正文，纯文本，不含章节路径
  game_id: string
  version: string
  section_path: string          # 章节路径，如「第四章 > 交易 > 4.1 资源交易」
  page_start: integer           # 印刷页码起点；page_source_type=physical 时为物理页序
  page_end: integer             # >= page_start，跨页块为页码区间
  page_source_type: enum[printed, physical]
  source_file: string           # 原图归档相对路径
  checksum: string              # 来源文件 SHA-256
  image_refs: array[ImageRef]   # 本期只存不用，见 §6
```

校验规则：

- `text` 非空，保持纯文本。`section_path` 不写进正文；仅在构造 embedding 输入与 LLM prompt 时临时拼接（DD-02）。
- `page_start` ≥ 1，`page_end` ≥ `page_start`。跨页块由系统拼装为「第 12–13 页」展示（DD-12）。
- `page_source_type` 为 `printed` 时表示规则书印刷页码，此时需同时记录物理页序映射供内部核对；为 `physical` 时表示资料无印刷页码、以 PDF 页序为准，展示时须可区分来源类型。
- `game_id` + `version` 与 `source_file`、`checksum` 必须一致；同一 `checksum` 的切块归属同一游戏与版本。
- payload 中全部字段参与过滤或溯源，`image_refs` 本期恒可为 `[]`。

## 4. Game（SQLite）

```yaml
game_id: string                 # 主键
name: string                    # 显示名称，如《卡坦岛》
active_version: string          # 当前生效版本
updated_at: datetime
```

校验规则：

- `active_version` 切换是单条记录的事务更新，本身原子（DD-05）。
- 切换目标版本必须已有切块入库，否则拒绝（api-spec `PUT /api/games/{game_id}/active-version`）。
- 检索始终按 `game_id` + `active_version` 过滤；旧版本切块保留但不再被检索到，可回滚。

## 5. Task（SQLite）

```yaml
task_id: string                 # UUID，主键
game_id: string
version: string
checksum: string                # 文件 SHA-256
status: enum[pending, processing, success, failed]
progress: integer               # 0–100
error_code: enum[ErrorCode] | null
error_message: string | null
created_at: datetime
updated_at: datetime
```

校验规则：

- `status=failed` 时 `error_code` 与 `error_message` 必填；其他状态为 `null`。
- 任务状态是进度视图，不是入库事实判据。恢复时以 Qdrant 中是否存在该 `checksum` 的切块反推状态：有则置 `success`，无则重新处理（DD-18）。
- 服务启动时扫描 `pending` / `processing` 的中间态任务重新入队，因链路幂等可从头重跑。
- `success` 的含义是切块已入库且 `active_version` 已切换。

## 6. ImageRef 与来源标注（预留字段）

本期只存不用：原图归档、版面框写入 payload、`images` 字段在来源标注中恒为空数组；不写裁剪逻辑、不渲染前端组件、不设验收场景（DD-15）。

### ImageRef

```yaml
file: string                    # 整页原图相对路径，非裁剪图
page: integer                   # 物理页序，与切块 page_start/page_end 对齐
bbox: [number, number, number, number]   # 归一化坐标 0-1，顺序 [x_min, y_min, x_max, y_max]
region_type: enum[title, text, image, table]
```

- 存整页图 + 坐标而非裁剪小图：坐标是解析的天然产物，不产生图片副本，且保留整页上下文。
- 数组形式支持跨页块：一个块跨两页时含两个元素，分别与两页的 `page` 对齐。
- 前端将来按 `bbox` 叠加高亮框或裁剪显示，不改变存储与解析链路。

### 来源标注（Source）

由系统从命中切块 payload 拼装，不由 LLM 生成，以保证溯源准确率 100%（DD-11）。

```yaml
game_id: string
version: string
page_start: integer
page_end: integer
page_source_type: enum[printed, physical]
section_path: string
source_file: string
images: array[ImageRef]         # 本期恒为 []
```

- 跨页块展示为页码区间（如「第 12–13 页」）。
- `page_source_type=physical` 时展示须可区分，避免玩家按印刷页码核对时产生歧义。

## 7. 枚举定义

### ErrorCode

| 值 | 含义 | 触发场景 |
|---|---|---|
| `INVALID_PARAMETER` | 参数校验失败 | 缺少必填项、格式不合法 |
| `INVALID_FILE_TYPE` | 文件类型不在白名单 | 上传非 PDF/PNG/JPG |
| `FILE_TOO_LARGE` | 超过大小上限 | 上传文件过大 |
| `UPLOAD_FAILED` | 上传处理失败 | 归档或接收失败 |
| `EXTRACT_FAILED` | 内容提取失败 | 解析无法产出文本 |
| `OCR_FAILED` | OCR 失败或图片模糊 | 资料质量不足（proposal 第 8 节） |
| `INDEX_FAILED` | 入库失败 | 向量化或 Qdrant 写入失败 |
| `TASK_NOT_FOUND` | 任务不存在 | 查询无效的 task_id |
| `GAME_NOT_FOUND` | 游戏不存在 | 未注册的游戏标识 |
| `VERSION_NOT_FOUND` | 版本不存在 | 切换目标版本无切块 |
| `VECTOR_STORE_UNAVAILABLE` | 向量库不可用 | Qdrant 连接失败（design 9.4） |
| `QUERY_TIMEOUT` | 查询超时 | 超过配置的超时阈值 |
| `INTERNAL_ERROR` | 未分类内部错误 | 其他异常 |

### 其他枚举

- `TaskStatus`：`pending` / `processing` / `success` / `failed`
- `page_source_type`：`printed` / `physical`
- `region_type`：`title` / `text` / `image` / `table`
- 健康检查 `status`：`ok` / `unavailable`

## 8. 追溯

| 数据结构 | 支撑需求 | 相关决策 |
|---|---|---|
| Chunk | FR-03、FR-04、FR-05 | DD-01、DD-02、DD-11、DD-12、DD-18 |
| Game | FR-09 | DD-05 |
| Task | FR-01、FR-03、FR-08 | DD-04、DD-18 |
| ImageRef / Source | FR-02、FR-05 | DD-11、DD-15 |
| ErrorCode | FR-01、FR-07、FR-08 | design 9.4 |

# Design

## Context

当前实现围绕单一 `GAME_ID` 构建：`Settings.game_id` 必填；上传接口把配置值写入任务；`DocumentIndexer` 在切块与 payload 中写入该值；`QdrantRetriever` 在构造时绑定该值；网页只展示一个游戏徽标。入库采用「同游戏覆盖」：新资料处理成功前调用 `delete_by_game` 清除旧切块。本期直接移除 `GAME_ID`，目录从空开始，不迁移现有测试数据。

现有可复用基础：Qdrant payload 已包含 `game_id`、`checksum`、`source_file` 与页码/章节信息；切块 ID 由 `game_id + checksum + section_path + chunk_index` 确定性生成，配合 `upsert` 天然幂等；SQLite 已有 `tasks` 表与独立连接模式。见 [proposal.md](proposal.md) 的动机与 [specs](specs/) 的行为要求。

## Goals / Non-Goals

**Goals:**

- 游戏目录、资料记录与切块归属都可持久化，目录从空开始，由上传创建游戏。
- 同一游戏多份资料累积，删除单份资料只影响自身切块。
- 提问默认零额外操作，通过名称/别名自动解析游戏；歧义时一次选择即可继续。
- 所有检索路径都强制单游戏过滤，杜绝跨游戏串味。

**Non-Goals:**

- 不实现游戏重命名、删除游戏或多版本规则。
- 不迁移现有测试数据，也不保留 `GAME_ID` 兼容路径。
- 不支持一次提问跨多款游戏检索或对比回答。
- 不引入 LLM 做游戏分类，也不自动学习或推断别名；别名由维护者在新建游戏时选填，或后续在网页手动补充、删除。
- 不改变解析、切块、OCR、生成与拒答的既有策略。
- 不新增鉴权与多用户隔离。

## Decisions

### D1. 游戏目录与资料元数据放在 SQLite，检索数据仍在 Qdrant

新增 `games`、`game_aliases`、`documents` 三张表，与现有 `tasks` 共用 `data/tasks.db`。

- `games(game_id PK, name, name_key UNIQUE, created_at, updated_at)`：`game_id` 由系统生成 UUID；`name_key` 为去空白、NFKC、casefold 后的名称，用于防重复。
- `game_aliases(alias_key PK, alias, game_id, created_at)`：`alias_key` 同样归一化，主键保证一个别名只属于一款游戏。
- 名称与别名共享一个“可识别名称”命名空间：`name_key` 与 `alias_key` 跨表检查，同一归一化文本不得同时指向多款游戏；SQLite 的唯一约束只保证各自表内不重复，跨表冲突由应用层统一校验。
- `documents(document_id PK, game_id, checksum, original_name, source_file, chunk_count, created_at)`，`UNIQUE(game_id, checksum)`。

`Services` 新增 `games: GameRepository`，由启动装配创建并注入上传、查询与健康检查；`TaskRepository` 继续负责任务状态。

理由：游戏与资料是低频事务数据，SQLite 足够；Qdrant payload 继续承载检索过滤与溯源，避免检索时回查 SQLite。备选是把游戏表放 Qdrant payload 或 JSON 文件，但前者不适合事务性唯一约束，后者并发与迁移都更脆弱。

### D2. 上传必须提供 `game_id` 或 `game_name`，二者都给时校验一致

`POST /api/uploads` 增加表单字段：

- `game_id`：绑定已有游戏；不存在返回 `GAME_NOT_FOUND`。
- `game_name`：按名称复用或新建游戏；名称归一化后命中已有游戏的名称或别名则复用。
- 两者同时提供且指向不同游戏，返回 `INVALID_PARAMETER`；都不提供返回 `GAME_REQUIRED`。

新建游戏的 `game_id` 用 `uuid4().hex`。本期移除 `GAME_ID` 配置，上传必须显式提供 `game_id` 或 `game_name`，不存在全局默认游戏。

`POST /api/games` 接受展示名称与可选 `aliases`：名称命中已有游戏（名称或别名）时复用该游戏并补充别名；任一别名与已有名称或别名冲突时返回 `ALIAS_CONFLICT`，整次创建/补充不生效；响应带 `created` 标识，供页面区分“新建”与“关联到已有游戏”。网页的“新建游戏”采用两步：先调用 `POST /api/games` 保存名称与别名，再用返回的 `game_id` 上传文件；上传接口的 `game_name` 保留给直接调用的场景，不承载别名。

### D3. 资料累积，删除以 `game_id + checksum` 定位切块

- `document_id` 采用确定性生成：`uuid5(uuid.NAMESPACE_URL, f"document|{game_id}|{checksum}")`。同一游戏同一文件重复上传得到同一个 `document_id`，避免后台判重后任务指向不存在的资料。
- 上传任务在解析出 `game_id` 与 `checksum` 后计算 `document_id`，`tasks` 表新增可空列。
- Worker 完成解析后写入切块，payload 增加 `document_id`；随后插入或更新 `documents` 行，主键使用同一个确定性 `document_id`。
- 判重条件为「`documents` 已有该 `(game_id, checksum)`，或 Qdrant 已有该 `game_id + checksum` 的切块」；命中则直接置成功，并用同一确定性 ID 补齐资料行，保证任务、资料、切块三者一致。
- 删除资料时调用 `QdrantStore.delete_by_game_checksum(game_id, checksum)`，再删除 `documents` 行；不再调用 `delete_by_game`。

按 `game_id + checksum` 删除与 `documents` 的 `UNIQUE(game_id, checksum)` 对齐；`document_id` 仍写入 payload 供溯源。本期不迁移旧切块，因此不需要为缺字段的数据保留特殊路径。切块 ID 继续使用 `game_id + checksum + section_path + chunk_index`；同游戏同文件本就应判重，不会冲突。

### D4. 游戏解析采用确定性名称/别名匹配与嵌套消歧

新增 `GameRepository.resolve(question, explicit_game_id)`，返回三种结果：

1. `resolved(game)`：显式 `game_id` 存在；或所有命中指向同一款游戏；或不同游戏的命中中，有一款游戏的命中区间完整包含其他所有命中区间；或无命中但目录只有一款游戏。
2. `ambiguous(candidates)`：无命中且目录多款游戏，或不同游戏的命中互不包含。
3. `empty`：目录为空。

匹配前把问题与名称/别名做同一套归一化（NFKC、去空白、casefold），再做子串匹配并记录命中区间。同一款游戏的多个别名命中直接视为该游戏；不同游戏只有在一个命中完整包含其他命中时才取更长的那个，否则一律返回候选。理由：完整包含通常意味着同一处文本的长短名，不是用户同时提到多款游戏；互不包含则是真正的多游戏问题，必须让用户选，不能默认。确定性匹配可离线、可测试、零延迟；LLM 分类会引入额外延迟与不确定性，且没有评测集支撑。备选是让用户每次显式选择，操作成本高，已被用户否决。

### D5. 查询接口先解析游戏，再检索；无法解析时用 SSE 业务事件返回候选

`POST /api/query` 请求体增加可选 `game_id`。处理顺序：

1. 解析游戏；`ambiguous` 时输出 `game_selection_required` 事件（含候选列表）与 `done`，不检索、不调用模型；`empty` 时同样输出 `game_selection_required` 与 `done`，候选为空并提示先上传资料。
2. `resolved` 后输出一次 `game` 事件（含 `game_id` 与名称），再执行检索。
3. `Retriever.retrieve` 签名改为 `retrieve(query, limit, *, game_id)`；`QdrantRetriever` 不再在构造时绑定游戏。
4. 其余拒答、流式生成、来源拼装保持不变；`source` 事件中的每条来源继续带 `game_id`。

`game_selection_required` 用业务事件而非 HTTP 错误，保持流式接口形态一致，网页可直接在同一问题下重发并携带所选 `game_id`。显式 `game_id` 不存在属于请求错误：在建立 SSE 流之前返回 HTTP 404 `GAME_NOT_FOUND`，不发送任何流事件（状态码口径见下文「错误码与 HTTP 状态码约定」）。

### D6. 网页保持单输入框，候选选择作为一次性兜底

- 上传卡片增加游戏下拉与「新建游戏」输入；新建游戏时提供选填的别名文本框，多个别名用中英文逗号分隔。
- 选定游戏后展示资料列表、带确认的删除按钮与别名标签；每个别名可删除（删除前确认），并提供“添加别名”输入框，保存后立即用于后续提问识别。
- 新游戏名称命中已有名称或别名时，页面提示已关联到已有游戏，不重复创建。
- 提问卡片不加常驻下拉；收到 `game_selection_required` 时渲染候选按钮，候选为空时提示先上传资料；点击候选后以同一问题加 `game_id` 重发。
- 回答区显示 `game` 事件带来的游戏名称；`/health/ready` 的 `game_id` 字段改为游戏数量，避免继续暗示单游戏。
- 保持现有静态 HTML/CSS/JS，不引入前端框架。

### API 与数据契约摘要

| 接口 | 变化 |
| --- | --- |
| `POST /api/uploads` | 新增 `game_id` / `game_name` 表单字段；响应增加 `game_id`、`document_id` |
| `GET /api/tasks/{task_id}` | 增加 `document_id` |
| `POST /api/query` | 请求增加可选 `game_id`；SSE 增加 `game`、`game_selection_required` 事件；显式 `game_id` 不存在时在建立流前返回 404 `GAME_NOT_FOUND` |
| `GET /api/games` | 新增，返回游戏及别名、资料数 |
| `POST /api/games` | 新增，按名称复用或创建游戏，接受可选初始别名；名称命中已有别名时复用已有游戏，响应含 `created` |
| `POST /api/games/{game_id}/aliases` | 新增，补充别名并校验名称/别名冲突 |
| `DELETE /api/games/{game_id}/aliases/{alias}` | 新增，删除别名；不存在返回 `ALIAS_NOT_FOUND` |
| `GET /api/games/{game_id}/documents` | 新增，列出该游戏资料（标识、文件名、校验和、入库时间） |
| `DELETE /api/documents/{document_id}` | 新增，删除资料及其切块 |

新增错误码：`GAME_NOT_FOUND`、`GAME_REQUIRED`、`ALIAS_CONFLICT`、`ALIAS_NOT_FOUND`、`DOCUMENT_NOT_FOUND`。

### 错误码与 HTTP 状态码约定

- 被引用资源不存在统一返回 HTTP 404：`GAME_NOT_FOUND`、`DOCUMENT_NOT_FOUND`、`ALIAS_NOT_FOUND`、`TASK_NOT_FOUND`。
- 请求参数本身不合法返回 HTTP 400：`GAME_REQUIRED`、`ALIAS_CONFLICT`、`INVALID_PARAMETER`、`INVALID_FILE_TYPE`。
- 文件超过大小上限返回 HTTP 413：`FILE_TOO_LARGE`。
- 流式回答开始后的错误不再改变 HTTP 状态码，改用 SSE `error` 事件携带错误码；无法确定游戏时使用 `game_selection_required` 业务事件。

本文件早期版本与 `tasks.md` 3.2 曾把查询接口的 `GAME_NOT_FOUND` 定为 HTTP 400。实现与测试统一采用 404，并以此处为准：同一个业务错误码不应因入口不同而返回不同状态码，上传、资料、别名、任务等接口表达“资源不存在”都用 404，查询接口保持一致便于客户端统一处理。该调整只涉及状态码，不改变错误码与业务语义。

## Risks / Trade-offs

- [名称匹配漏识别：问题没写游戏名] → 单游戏目录自动兜底；多游戏目录返回候选让用户点一次；后续可由用户补别名提升命中率。
- [别名初期缺失导致自动识别率低] → 新建时可选填，选定游戏后可随时补充或删除别名；不做自动推断，避免把错误叫法写入目录。
- [名称匹配误识别：短名称是其他词的一部分] → 使用归一化、别名唯一约束与“嵌套取长名、独立多命中返回候选”；仍误判时用户可在候选步骤纠正，但当前设计对“单一明确命中”不提供二次确认。
- [现有测试数据不迁移] → 升级或联调前清空 `data/`（含 Qdrant、`tasks.db` 与归档原图），或改用新的 `data_dir`，再重新上传规则，避免旧切块成为无法管理的孤儿。
- [同一游戏并发上传相同文件] → `documents` 的 `UNIQUE(game_id, checksum)` 与单线程入库队列兜底；冲突时按幂等成功处理。
- [删除资料与进行中的查询竞争] → 查询使用已取回的命中结果，允许本次回答完成；后续请求不再命中已删切块。
- [取消“上传即覆盖”改变既有习惯] → 网页资料列表显式展示删除入口，替换旧规则需先删后传。

## Migration Plan

1. 启动时仅幂等创建 `games`、`game_aliases`、`documents` 表，并确保 `tasks` 含 `document_id` 列（复用旧库时再幂等 `ALTER TABLE` 补齐）；不创建默认游戏，也不扫描 Qdrant。
2. 本期不迁移现有测试数据；部署或联调前清空 `data/`（含 Qdrant、`tasks.db` 与归档原图，或改用新的 `data_dir`），重新上传规则。
3. 回滚：旧版本无法读取新目录表，且已移除 `GAME_ID` 配置；如需回滚，需同时恢复旧配置与旧数据快照，本期不承诺双向兼容。

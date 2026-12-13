# Proposal

## Why

当前系统通过固定配置 `GAME_ID` 只能服务一款桌游，知识库、上传与检索都绑定单一游戏。`openspec/backlog.md` 的「已声明但未实施的方向」已把「多游戏隔离（当前固定单 `game_id`）」列为后续独立 change；BL-004 也注明短章节问题不阻塞多桌游。现有「花砖物语」规则仅是测试数据，字段可能不全，本期不为它保留迁移路径。现在需要让多款桌游的规则资料共存，同时不牺牲提问的简洁性。

## What Changes

- 新增游戏目录：每个游戏有系统生成的标识、展示名称和别名；目录初始为空，由上传流程或新建游戏接口创建。
- 上传时绑定已有游戏或直接新建游戏；同一游戏可累积多份资料（基础规则、扩展、FAQ），同文件重复上传幂等，可删除单份资料使其切块失效，且不影响其他游戏。
- 切块记录所属游戏与资料标识；检索按解析出的游戏过滤。
- 提问时从问题文本匹配游戏名称或别名：命中同一款游戏或长短名嵌套时直接过滤；不同游戏的命中互不包含、或未命中且库中多款游戏时返回候选，网页让用户选一次后重发，而不是每次提问都先选游戏；库中仅一款游戏时未命中直接使用该游戏；目录为空时提示先上传资料。
- 网页上传区提供游戏选择与新建；新建游戏时可选填别名，选定游戏后可补充或删除别名；提问区保持单一输入框，仅在歧义时出现候选选择；提供游戏资料列表与删除入口。
- **BREAKING**：移除 `GAME_ID` 配置与固定单游戏语义；现有测试数据不迁移，需清空 `data/` 后重新上传；上传接口新增游戏参数，查询接口新增可选游戏标识。

## Capabilities

### New Capabilities

- `game-catalog`: 游戏目录的注册、查询、别名维护，以及名称与别名的唯一性约束。
- `game-resolution`: 从玩家问题中解析目标游戏，处理同一游戏命中、长短名嵌套、未识别、多游戏歧义与显式指定游戏的校验。

### Modified Capabilities

- `document-ingestion`: 上传从「固定单游戏、单份覆盖」改为「绑定或新建游戏、同游戏多份资料累积、可删除单份资料」，切块携带游戏与资料标识。
- `rule-retrieval`: 检索范围从「配置中的固定 `game_id`」改为「本次请求解析出的 `game_id`」，并拒绝跨游戏返回。
- `web-console`: 上传区增加游戏选择/新建（新建时可选填别名）、别名补充编辑与资料列表，提问区增加歧义候选选择，并展示当前问题的目标游戏。

## Impact

- 配置：`app/config.py`、`.env.example`、`README.md`（移除 `GAME_ID` 配置；不新增默认游戏名称，别名不进入配置）。
- API：`app/api/uploads.py`、`app/api/query.py`，新增游戏目录与别名接口。
- 存储：`app/games.py`（游戏、别名与资料记录）、`app/tasks_repo.py`（任务增加资料标识）、`app/storage/qdrant_store.py`（按资料删除、计数）。
- 入库：`app/ingestion/service.py`、`app/ingestion/indexer.py`（切块归属与资料记录）。
- 检索与问答：`app/services.py`、`app/retrieval/qdrant_retriever.py`、`app/answer.py`（游戏解析与过滤）。
- 前端：`web/index.html`、`web/app.js`、`web/styles.css`。
- 测试：`tests/test_uploads.py`、`tests/test_query.py`、`tests/test_retrieval.py`、`tests/test_qdrant_store.py`、`tests/conftest.py`，并新增 `tests/test_games.py` 覆盖游戏目录、别名与解析。

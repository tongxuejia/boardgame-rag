# Tasks

## 1. 配置与游戏目录

- [x] 1.1 调整 `app/config.py`：移除 `game_id` 配置（不新增 `game_name` 配置）；更新 `.env.example`、`README.md`、`tests/conftest.py` 与 `tests/test_config.py`，验证 `pytest tests/test_config.py` 通过、无游戏配置时服务正常启动
- [x] 1.2 在 `app/games.py` 实现 SQLite 表 `games`、`game_aliases`、`documents` 与 `GameRepository`（列表、按名称或别名复用、创建时保存可选别名、补充/删除别名、资料记录读写），并接入 `Services`，验证新增 `tests/test_games.py` 覆盖同名复用、名称与别名交叉冲突、创建时带别名、删除别名与资料唯一约束
- [x] 1.3 在 `GameRepository` 实现 `resolve(question, explicit_game_id)`：归一化、同游戏多命中、嵌套取长名、独立多命中歧义、单游戏兜底与空目录，验证单元测试覆盖同一游戏多命中、长短名嵌套、独立多命中返回候选、多游戏未命中、空目录、显式不存在
- [x] 1.4 确认启动装配不创建默认游戏、不扫描 Qdrant；验证空库启动时 `GET /api/games` 返回空列表，上传并处理成功后 `documents` 正常出现
- [x] 1.5 在 `app/errors.py` 增加 `GAME_NOT_FOUND`、`GAME_REQUIRED`、`ALIAS_CONFLICT`、`ALIAS_NOT_FOUND`、`DOCUMENT_NOT_FOUND`；错误码的返回断言由 2.2 与 2.5 的 API 测试覆盖

## 2. 上传与资料管理

- [x] 2.1 扩展 `app/tasks_repo.py`：`tasks` 表增加可空 `document_id` 列并兼容旧库，创建/读取任务时带上该字段，验证 `pytest tests/test_uploads.py` 通过且旧库启动不报错
- [x] 2.2 修改 `app/api/uploads.py`：支持 `game_id` 绑定与 `game_name` 新建/复用，校验二者一致性与缺失情况，且不再回退到全局 `GAME_ID`；按 `uuid5(NAMESPACE_URL, "document|{game_id}|{checksum}")` 生成确定性 `document_id`，响应增加 `game_id` 与 `document_id`，验证 TestClient 覆盖绑定已有、新建游戏、缺少游戏、游戏不存在，以及同游戏同文件重复上传返回一致 `document_id`
- [x] 2.3 修改 `app/ingestion/indexer.py` 与 `app/ingestion/service.py`：切块与 payload 使用上传绑定的 `game_id`/`document_id`，移除 `delete_by_game` 覆盖逻辑，改为同游戏校验和判重，命中时用同一确定性 `document_id` 补齐资料行，验证上传测试覆盖同游戏重复上传、同文件上传到两款游戏，以及任务、资料、切块三者 `document_id` 一致
- [x] 2.4 在 `app/storage/qdrant_store.py` 增加按 `game_id + checksum` 计数与删除，验证 `pytest tests/test_qdrant_store.py` 覆盖只删除目标游戏目标资料的切块
- [x] 2.5 新增游戏与资料接口：`GET /api/games`、`POST /api/games`（接受可选别名，名称命中已有名称或别名时复用，响应含 `created`）、`POST /api/games/{game_id}/aliases`、`DELETE /api/games/{game_id}/aliases/{alias}`、`GET /api/games/{game_id}/documents`、`DELETE /api/documents/{document_id}`，验证接口测试覆盖列表、创建带别名、复用与 `created`、别名冲突、删除别名、删除资料后切块不可检索、删除不存在资料

## 3. 检索与问答解析

- [x] 3.1 修改检索接口：`Retriever.retrieve` 增加 `game_id` 参数，`QdrantRetriever` 去掉构造期绑定，更新 `app/answer.py` 与测试替身，验证 `pytest tests/test_retrieval.py` 通过且不同游戏只返回各自切块
- [x] 3.2 修改 `app/api/query.py` 与 `app/answer.py`：请求接受可选 `game_id`，先调用 `GameRepository.resolve`，解析成功后发送 `game` 事件再检索，歧义或空目录发送 `game_selection_required` 事件并停止，显式 `game_id` 不存在时在建立流前返回 HTTP 404 `GAME_NOT_FOUND`，验证 `pytest tests/test_query.py` 覆盖自动识别、长短名嵌套、单游戏兜底、独立多命中候选、空目录、显式选择与显式不存在
- [x] 3.3 在 `game` 事件与来源事件中带上本次游戏标识，答案展示使用 `game` 事件的游戏名称，验证 `pytest tests/test_query.py` 的来源断言仍通过且新增游戏字段断言正确
- [x] 3.4 更新 `/health/ready` 的游戏信息以反映游戏目录而非单一固定标识，验证 `pytest tests/test_health.py` 通过

## 4. 网页交互

- [x] 4.1 修改 `web/index.html` 与 `web/app.js`：上传区增加游戏下拉与新建游戏输入（名称必填、别名选填，逗号分隔），选定游戏后展示别名标签与添加/删除入口（删除别名需确认）、资料列表与带确认的删除操作，验证浏览器中可完成「新建游戏填别名 → 上传 → 用别名提问命中 → 补充/删除别名 → 删除资料」流程
- [x] 4.2 修改提问区：保持单一输入框，收到 `game_selection_required` 时展示候选按钮并用同一问题重发，候选为空时提示先上传资料，回答区展示本次游戏名称，验证浏览器中能完成自动识别回答、歧义选择后回答与空目录提示三条路径
- [x] 4.3 在 `web/styles.css` 补充游戏选择、别名输入与标签、候选按钮与资料列表样式，验证桌面与窄屏下不重叠、可点击

## 5. 集成验证

- [x] 5.1 运行完整 `pytest`，确认全部通过且没有因移除 `GAME_ID` 配置导致的旧测试失败
- [x] 5.2 用同一份样本 PDF 分别上传到两款游戏，验证检索互不串味、删除其中一份资料后另一款游戏不受影响
- [x] 5.3 清空 `data/`（含 Qdrant、`tasks.db` 与归档原图）后启动，验证游戏目录为空；上传新游戏后资料可见、检索正常，旧测试数据不会被引用
- [x] 5.4 在多游戏目录下验证别名生命周期：仅填名称创建游戏时相关问题走候选，补充别名后同一问题直接命中，删除别名后又回到候选

## Workflow follow-up

- 实现与验证完成后，更新 `openspec/backlog.md`：把「多游戏隔离（当前固定单 `game_id`）」标记为已完成，并回填本次 change 名称。
- 按项目评审要求归档该 change。

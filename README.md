# 桌游规则 RAG

把扫描版桌游规则书入库，用自然语言提问，只依据规则原文回答并标注页码。支持多款桌游：上传时绑定或新建游戏，提问时自动识别游戏，无法确定时让你选一次。无对话记忆，全部模型在 CPU 上运行。

## 环境要求

- Windows + PowerShell 5
- Python 3.11（本机使用 `E:\python\python.exe`）
- 模型统一放在 `E:\AI\shared-models\`，运行数据放在项目内 `data/`

## 首次安装

```powershell
# 1. 创建项目内虚拟环境
E:\python\python.exe -m venv .venv

# 2. 安装依赖
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 3. 下载本地 embedding 模型（约 100MB）
.\.venv\Scripts\python.exe -c "from huggingface_hub import snapshot_download; snapshot_download('BAAI/bge-small-zh-v1.5', local_dir=r'E:\AI\shared-models\bge-small-zh-v1.5')"

# 4. 准备配置
Copy-Item .env.example .env
```

编辑 `.env`，至少填写：

| 变量 | 说明 |
| --- | --- |
| `MODEL_ROOT` | 模型根目录，默认 `E:\AI\shared-models` |
| `EMBEDDING_MODEL_PATH` | 本地 bge 模型目录 |
| `SIMILARITY_THRESHOLD` | 相关度阈值，低于该值直接拒答 |
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | OpenAI 兼容的模型服务 |

游戏不写入配置：每个游戏由上传时绑定的名称创建，并可在网页维护别名。

多图上传相关可选配置：`MAX_UPLOAD_IMAGES`（单次最多图片数，默认 50）、
`PENDING_UPLOAD_TTL_MINUTES`（页序待确认暂存有效期，默认 60）、
`PAGE_PRECHECK_DEADLINE_SECONDS`（页序预检 OCR 时限，默认 60）。

PaddleX 版面模型不需要手动下载：首次上传扫描件时会缓存到
`%MODEL_ROOT%\paddlex`（也可用 `PADDLE_PDX_CACHE_HOME` 显式指定）。

切块相关可选配置：`CHUNK_TARGET_TOKENS` / `CHUNK_MAX_TOKENS` / `CHUNK_MIN_TOKENS` /
`CHUNK_OVERLAP_RATIO`，以及 `LOW_QUALITY_MAX_HAN`（低质量切块的有效汉字阈值，默认 20）。
无标题区域、含图片区域且有效汉字低于该阈值的切块只在入库时打 `low_quality` 标记，
检索时被排除且不占返回名额；全部候选都是低质量时回退返回它们。该标记只对重新入库的资料生效。

混合检索相关可选配置：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `RETRIEVAL_CANDIDATE_LIMIT` | `20` | dense 与词法每路各自的候选深度，进入加权 RRF 融合；必须 `>= TOP_K`，否则启动失败 |
| `RRF_DENSE_WEIGHT` | `1.0` | dense（向量）路在 RRF 融合中的非负有限权重；`0` 表示融合前排除该路 |
| `RRF_LEXICAL_WEIGHT` | `1.0` | 词法（BM25 二元组）路权重；`0` 表示融合前排除该路，即等价 dense-only |

词法索引在启动时由 SQLite 现存切块重建（含 `section_path` 与正文，跳过低质量块），
入库成功或删除资料后自动重建刷新；重建失败只记日志、保留上一份可用索引，不影响入库与删除提交。
拒答阈值仍只比较 dense 路自身前 `TOP_K` 名的原始相似度，融合分与 BM25 分不参与拒答判定。

> `requirements.txt` 将 `paddlepaddle` 锁定在 3.2.x。3.3.x 在 Windows CPU 上会触发
> oneDNN PIR 属性转换错误，导致版面模型无法推理。

## 启动

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

打开 <http://127.0.0.1:8000/>：

1. 在「规则资料」选择或新建游戏，再上传 PDF / PNG / JPG，等待状态变为「处理完成」。
2. 在「提问」输入问题，系统会按游戏名称或别名自动识别；无法唯一确定时页面给出候选。答案会边生成边显示，完成后展示来源页码区间与章节路径。

同一游戏可以累积多份资料；如需替换旧规则，先在资料列表中删除旧资料再上传。

首次处理扫描件会下载 PP-StructureV3 模型并做 CPU OCR，耗时较长；之后走缓存。
启动时加载本地 embedding 模型约需 30–60 秒，`/health/ready` 返回 200 表示就绪。

## 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/games` | 列出游戏、别名与资料数 |
| `POST` | `/api/games` | `{"name": "...", "aliases": []}`，同名或命中别名时复用 |
| `POST` | `/api/games/{game_id}/aliases` | `{"alias": "..."}` 添加别名 |
| `DELETE` | `/api/games/{game_id}/aliases/{alias}` | 删除别名 |
| `GET` | `/api/games/{game_id}/documents` | 列出该游戏已入库资料 |
| `DELETE` | `/api/documents/{document_id}` | 删除单份资料及其切块 |
| `POST` | `/api/uploads` | multipart 上传 `file`（可重复，单个 PDF 或多张图片）+ `game_id` 或 `game_name`，返回 202；页序待确认返回 409 |
| `POST` | `/api/uploads/{token}/continue` | 凭确认令牌按建议页序继续，返回 202 |
| `DELETE` | `/api/uploads/{token}` | 取消未确认的暂存上传，返回 204 |
| `GET` | `/api/tasks/{task_id}` | 轮询任务状态、进度与失败原因 |
| `POST` | `/api/query` | `{"question": "...", "game_id": "可选"}`，返回 SSE：`game` / `game_selection_required` / `delta` / `source` / `refusal` / `error` / `done` |
| `GET` | `/health/live`、`/health/ready` | 存活与就绪检查 |

## 运行产物

```
data/
  qdrant/          # 向量库（本地模式）
  tasks.db         # 上传任务、游戏目录、别名与资料记录
  uploads/         # 上传临时文件与页序待确认暂存（pending/）
  origins/         # 按游戏与 SHA-256 归档的原件
  logs/app.jsonl   # JSON lines 运行日志
```

## 离线评测

评测底座用固定黄金集反复跑出同一份数字，不依赖 LLM、不启动服务。运行前 MUST 无入库写入：
命令会把 `data/qdrant` 复制到临时目录后只读批跑，结束后删除临时目录，不改项目 `data/`。

```powershell
# 只核对证据锚点是否仍在索引里（改切块规则后先跑这个）
.\.venv\Scripts\python.exe scripts\evaluate_retrieval.py --check-golden

# 完整批跑，落存档与报告
.\.venv\Scripts\python.exe scripts\evaluate_retrieval.py `
  --golden eval\golden\retrieval.json `
  --json eval\results\2026-12-16-carpe-diem.json `
  --report eval\evaluation-baseline.md
```

- 黄金集：`eval/golden/retrieval.json`（问题 + 问法标签 + 证据锚点 + 答案要点 + 应拒答标记），文件名不绑定某款游戏，评测哪款游戏由文件内的 `game_id` 决定。锚点必须是索引切块里真实出现的短句，不能用规则原文；未命中默认终止批跑，`--allow-unmatched` 放行并把这些题移出检索指标分母。
- 答案存档：`--answers eval\answers\<date>-<game>.json`，格式 `{"题目 id": "系统真实回答"}`，由人工在网页真实提问后存档。不提供时报告的要点覆盖率标注「未采集」，不记为 0。改了提示词、模型或喂给模型的上下文后需要换答案文件；只改检索或切块不必换答案（但切块改动要先跑 `--check-golden`）。
- 指标口径：`Recall@1/3/5`、`MRR@5` 一律按前 5 计算；检索与线上同为 dense + 词法双路加权 RRF，快照记录 `routes`（实际出现候选的路由集合）与 `rrf_dense_weight` / `rrf_lexical_weight`。每路候选深度由 `--candidate-limit` 决定，取值优先级为「显式命令行参数 > `RETRIEVAL_CANDIDATE_LIMIT` 环境配置 > 代码默认 20」，该深度同时用于路检索与融合候选列表；拒答判定只用 dense 路自身前 `top_k` 条原始分的最大值与 `similarity_threshold` 比较，与线上一致。需要 dense-only 复跑时设置 `RRF_LEXICAL_WEIGHT=0`。
- 与 `scripts/evaluate.py` 的区别：后者是页级旧指标（前 5 命中证据页 + 页码准确率），读 `eval/azul_eval.json` 并直接打开项目索引；本命令以切块级锚点为准、带可比快照，两份存档能否直接比较由 `comparable_key` 判定（忽略生成时间与代码版本）。

## 测试

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

单元测试使用替身模型与临时目录，不会调用真实 LLM；真实 OCR 与端到端验证需要一份扫描件样本。

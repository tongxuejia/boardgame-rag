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

## 测试

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

单元测试使用替身模型与临时目录，不会调用真实 LLM；真实 OCR 与端到端验证需要一份扫描件样本。

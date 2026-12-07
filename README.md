# 桌游规则 RAG

把扫描版桌游规则书入库，用自然语言提问，只依据规则原文回答并标注页码。单游戏、无对话记忆，全部模型在 CPU 上运行。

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
| `GAME_ID` | 本期固定游戏标识，例如 `azul` |
| `MODEL_ROOT` | 模型根目录，默认 `E:\AI\shared-models` |
| `EMBEDDING_MODEL_PATH` | 本地 bge 模型目录 |
| `SIMILARITY_THRESHOLD` | 相关度阈值，低于该值直接拒答 |
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | OpenAI 兼容的模型服务 |

PaddleX 版面模型不需要手动下载：首次上传扫描件时会缓存到
`%MODEL_ROOT%\paddlex`（也可用 `PADDLE_PDX_CACHE_HOME` 显式指定）。

> `requirements.txt` 将 `paddlepaddle` 锁定在 3.2.x。3.3.x 在 Windows CPU 上会触发
> oneDNN PIR 属性转换错误，导致版面模型无法推理。

## 启动

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

打开 <http://127.0.0.1:8000/>：

1. 在「规则资料」选择 PDF / PNG / JPG 并上传，等待状态变为「处理完成」。
2. 在「提问」输入问题，答案会边生成边显示，完成后展示来源页码区间与章节路径。

首次处理扫描件会下载 PP-StructureV3 模型并做 CPU OCR，耗时较长；之后走缓存。
启动时加载本地 embedding 模型约需 30–60 秒，`/health/ready` 返回 200 表示就绪。

## 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/api/uploads` | multipart 上传 `file`，返回 202 与 `task_id` |
| `GET` | `/api/tasks/{task_id}` | 轮询任务状态、进度与失败原因 |
| `POST` | `/api/query` | `{"question": "..."}`，返回 SSE：`delta` / `source` / `refusal` / `error` / `done` |
| `GET` | `/health/live`、`/health/ready` | 存活与就绪检查 |

## 运行产物

```
data/
  qdrant/          # 向量库（本地模式）
  tasks.db         # 上传任务状态
  uploads/         # 上传临时文件
  origins/         # 按 SHA-256 归档的原件
  logs/app.jsonl   # JSON lines 运行日志
```

## 测试

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

单元测试使用替身模型与临时目录，不会调用真实 LLM；真实 OCR 与端到端验证需要一份扫描件样本。

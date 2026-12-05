# AGENTS.md

## 项目约定

### 模型与依赖存放

- 所有模型文件（PP-StructureV3、bge-small-zh-v1.5、bge-reranker 等）统一下载到 `E:\AI\shared-models\`，按模型名分子目录：
  - `E:\AI\shared-models\paddlex\`：PaddleX 模型缓存，通过 `PADDLE_PDX_CACHE_HOME` 指定
  - `E:\AI\shared-models\bge-small-zh-v1.5\`：本地 embedding 模型
  - `E:\AI\shared-models\bge-reranker-base\`：本地重排序模型（后续启用）
- 禁止将模型下载到 C 盘用户目录（如 `~/.paddlex`、`~/.cache`）。
- 代码通过 `MODEL_ROOT` 拼接模型路径，不得硬编码绝对路径。
- Python 依赖安装在项目内 `.venv`，不污染系统 Python。
- 运行数据（Qdrant、SQLite、归档原图）放在项目内 `data/`。

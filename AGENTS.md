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

## 交付流程

所有 change 与直接改动都遵循以下流程，细节以本节为准：

- 规格先行：`openspec validate "<change>" --strict` 通过只是写代码的必要条件，不是开始条件。通过后 MUST 立即停下，把文档位置报给维护者并等待明确确认；未获确认 MUST NOT 写测试、改实现或跑实现层验证。即使同一条请求同时要求「实现」「验收」「跑闸门」，也不得越过该停靠点；实现由维护者审查文档后另行发起（`openspec-apply-change`）。
- 实现前：用 `openspec-scenario-verify` 的阶段 A 为 `unit` / `api` 场景先写测试并确认红灯，红灯输出记入 `verification.md`；红灯测试放 change 分支，不提交到 `main`。
- 实现后：用同一 skill 的阶段 B 补剩余 `gap`、跑闸门，并把 `red` 更新为 `covered`。
- 必须实际运行并记录命令输出：全量 `pytest`、`openspec validate --strict`、改前端时 `node --check web/app.js`。
- `tasks.md` 的 `[x]` 只能在有对应测试或命令输出后勾选；没有证据保持未勾。
- 浏览器截图等证据存到 `openspec/changes/<change>/evidence/` 并提交，不能只写「已截图」。

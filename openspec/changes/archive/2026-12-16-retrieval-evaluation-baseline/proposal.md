# Proposal

> 所属模块：测评系统
> 迭代：2026-12 检索质量迭代（当前迭代，接续 `chunk-quality-improvement`；仓库无 tag，按年月 + 主题标识）
> 评审人：维护者（本仓库无独立评审人机制）

## Why

检索侧的现有结论全部来自一次性脚本和手工实验，无法复现也无法对比：

- `scripts/evaluate.py` 只统计「前 5 是否命中证据页」，粒度是页而不是切块，且要求项目 `data/qdrant` 未被服务占用。
- `scripts/retrieval_experiment.py` 只做单条问法的三组输入对照，没有题集概念。
- `eval/retrieval-experiments.md` 的结论靠人工比对切块文本，改一次切块规则或阈值就要重来一遍。

因此 backlog 里的三个待处理问题都卡在同一处：`BL-001`（Top-1 页码准确率 63.6%，需要可量化的前后对比才能判断 reranker 是否值得做）、`BL-002`（边缘无关问题在检索层未被拒答，需要拒答矩阵量化而不是单条 q13）、`BL-012`（「N个玩家」把答案块挤出前 5，已修切块质量但缺少回归闸门）。本变更先把「可重复、可量化、可比较」的评测底座建起来，不改动检索、拒答与生成行为。

## What Changes

- 新增黄金集数据资产 `eval/golden/retrieval.json`：《活在当下》共 19 条——11 条可回答题（按索引里的《活在当下》规则内容编写，沿用 q01–q11 编号，配问法标签、证据锚点、答案要点）+ 8 条应拒答题（沿用 q12 天气、q13 电子版购买，再加 6 条同游戏但规则未写的难负例）。文件名不绑定游戏，评测目标由文件内 `game_id` 决定。
- 新增评测模块 `app/evaluation/`：黄金集加载与校验、证据锚点核对、检索指标（`Recall@1/3/5`、`MRR@5`）、拒答混淆矩阵与漏拒率/误拒率、答案要点覆盖率、结果存档与报告渲染，全部可单元测试。
- `app/storage/qdrant_store.py` 新增只读方法 `scroll_chunks(game_id)`：用于锚点核对、低质量切块统计、快照里的资料校验和与库内 `game_id` 提示；不改变 `query`、写入与删除行为。
- 新增命令 `scripts/evaluate_retrieval.py`：把 `data/qdrant` 复制到临时目录后批跑，只读项目数据；检索用 `--candidate-limit`（默认 20）取候选深度，指标按前 5 计算，拒答判定只用前 `top_k`；支持 `--check-golden` 只做锚点核对、`--game-id` 覆盖、`--answers` 提供系统真实回答。
- 首次运行产出基线：`eval/results/2026-12-16-carpe-diem.json` 与 `eval/evaluation-baseline.md`，作为后续检索类改动的对比起点。
- 既有评测资产保持不动：`scripts/evaluate.py`、`eval/azul_eval.json`、`scripts/retrieval_experiment.py`、`eval/retrieval-experiments.md` 与既有 JSON 明细不改动、不迁移。

## 范围边界

本期只做「最小评测底座」，覆盖：

1. 黄金集（问题 + 证据锚点 + 答案要点 + 问法标签 + 应拒答标记），含同游戏难负例。
2. 隔离数据目录批跑（复制索引副本，不写项目数据），批跑前强制锚点核对。
3. 检索指标：`Recall@1`、`Recall@3`、`Recall@5`、`MRR@5`，附候选深度内的实际排名用于诊断。
4. 拒答判定混淆矩阵（正确拒答 / 漏拒 / 误拒 / 正确放行）与分类率（漏拒率、误拒率）。
5. 答案要点覆盖率（输入为系统真实回答的人工存档）。
6. 结果存档（含可比性快照与可比标识）+ 基线报告。

本期明确不做，超出推荐范围：

- 多轮对话与多跳问题的指标（系统本身没有对话记忆）。
- reranker 前后对比指标（reranker 尚未接入，对比在后续 change 做）。
- 切分边界指标 `Pk` / `WindowDiff`（需要人工标注配对，成本超出本期）。
- LLM-as-judge、脚本现场调模型生成答案、反向 QA 合成查询。
- 阈值扫描：只把每题 `best_score` 存档，供后续离线扫描阈值（服务 `BL-002`），本期不出扫描表。
- 生成层拒答（system prompt 兜底）的自动化评测，见 `design.md` 决策 6。

## 前置依赖

- 已入库的向量索引：`data/qdrant`（《活在当下》39 块）。运行前 MUST 无入库写入；服务占锁时复制可能失败，需停止服务或等待空闲。
- 本地 embedding 模型 `bge-small-zh-v1.5`，与线上同一模型，避免指标漂移。
- 现有检索链路 `QdrantRetriever` + `fuse` 与配置 `top_k`、`similarity_threshold`，评测直接复用，不新增配置项。
- 黄金集题目 MUST 对应当前索引里的游戏《活在当下》（Carpe Diem），`game_id` 随快照记录、并可用 `--game-id` 覆盖；锚点 MUST 从索引里的切块文本中挑选，不能直接抄规则原文（索引文本来自 OCR）。`eval/azul_eval.json` 是《花砖物语》的页级旧题集（13 条问题与页码证据），游戏与证据粒度都不同，MUST NOT 直接沿用题面。
- 要点覆盖率需要一份「系统真实回答」的人工存档（`--answers`）；没有时该项显示未采集。
- 不依赖 LLM、不依赖服务进程、不依赖网络。

## 验收标准（摘要，完整场景见 `specs/retrieval-evaluation/spec.md`）

1. 黄金集加载时校验必填字段、问法标签取值、应拒答题与可回答题的结构一致性、`id` 唯一，非法文件给出含题目 id 的可读错误。
2. 锚点核对输出每个锚点命中的切块数：未命中列出题目，重复命中给出告警；存在未命中题目时批跑默认终止，显式放行时这些题移出检索指标分母并单独计数。
3. 批跑只读项目数据：运行前后项目 `data/` 下文件哈希不变，临时目录运行结束被清理；索引里没有目标游戏时报可读错误并列出库内 `game_id`。
4. 指标可验证：证据排名 1 / 3 / 超出前 5 分别得到约定的 `Recall@k` 与 `MRR@5` 值；排名在候选深度内时明细记录实际名次；汇总为可回答题的算术平均，可回答题为 0 时输出空值而非 0。
5. 拒答矩阵四项计数、漏拒率、误拒率可验证；阈值取自配置；候选深度大于 `top_k` 时拒答判定只用前 `top_k` 的最高分。
6. 答案要点覆盖率在提供系统真实回答时为命中比例、未提供时为空值并标注未采集，不以 0 代替。
7. 存档包含黄金集校验和、游戏、索引快照（含低质量块数、资料校验和、切块数）、检索参数（含 `candidate_limit`）、代码版本与逐题明细；除生成时间与代码版本外参数一致的两份存档可比标识相同，改 `top_k` 后不同；同一快照连续两次运行的汇总指标逐字段一致。
8. markdown 报告包含总体指标表、按问法标签分组（标注样本数与「仅供参考」）、未命中题目清单（含首条证据排名与命中锚点数）、要点未覆盖清单、锚点未命中清单与代码版本不一致告警。

## Capabilities

### New Capabilities

- `retrieval-evaluation`：评测题集（黄金集）的结构与校验、锚点核对、隔离数据目录批跑、检索与拒答指标计算、结果存档与报告输出。

### Modified Capabilities

无。本变更不改变检索、拒答、入库与网页端的既有行为；`QdrantStore` 只新增只读查询方法。

## Impact

- 代码：新增 `app/evaluation/`（`golden.py`、`metrics.py`、`runner.py`）与 `scripts/evaluate_retrieval.py`；`app/storage/qdrant_store.py` 新增只读 `scroll_chunks(game_id)`，`query`、写入与删除逻辑不动。
- 数据资产：新增 `eval/golden/retrieval.json`、`eval/results/2026-12-16-carpe-diem.json`、`eval/evaluation-baseline.md`。
- 配置：不新增配置项，只读取既有 `top_k`、`similarity_threshold`、`embedding_model_path` 与 `chunk_*`、`low_quality_max_han` 写入快照。
- 测试：新增 `tests/test_evaluation_golden.py`、`tests/test_evaluation_metrics.py`、`tests/test_evaluation_runner.py`，`tests/test_qdrant_store.py` 增加只读接口用例；既有 190 个测试不受影响。
- 文档：`README.md` 增补评测入口与「与 `scripts/evaluate.py` 的区别」。
- 运行时：零影响。评测命令离线运行，不改服务行为、不改 Qdrant 索引。

---
name: openspec-scenario-verify
description: Map OpenSpec spec scenarios to tests and fill gaps. Use when implementing or verifying a change, adding tests, or checking tasks. 当需要把 spec 场景落成测试、补齐覆盖、核对 tasks 完成情况时使用。Do not use for general code review.
---

# OpenSpec 场景验收

把 change 的 spec 场景落成可检查的测试映射。只用命令输出作为完成证据，不靠 `tasks.md` 的勾选。

分两个阶段：实现前先行为 `unit` / `api` 场景生成测试并确认红灯；实现后补齐、跑闸门并记录证据。

## 输入

- change 名，目录为 `openspec/changes/<change>/`
- 读取 `specs/*/spec.md` 与 `tasks.md`

## 1. 抽取并分类场景

- 遍历 `specs/*/spec.md`，按 `### Requirement:` 和 `#### Scenario:` 提取，记录 `文件:行号`。
- 按层级分类：业务逻辑与 API 行为归 `unit` / `api`，走测试先行；真实 OCR/模型、浏览器交互归 `integration` / `browser`，实现后验证；纯文案、无法观察的归 `manual`，不要硬写测试。

## 2. 阶段 A：实现前（测试先行）

- 只为 `unit` / `api` 场景写测试，断言只依据场景文本，不读实现代码。
- 先读 `tests/conftest.py`，复用 `make_settings`、`make_services`、`FakeLLM`、`FakeRetriever`、`FakeEmbedder`、`FakeIndexer`、`default_game`。
- 运行 `pytest` 确认红灯：
  - 红灯原因必须是断言未满足或 `NotImplementedError`；
  - 出现 `ImportError`、`NameError` 或拼写错误，说明测试本身坏了，先修测试；
  - 新模块尚不存在时，优先把测试放在 API 层（`TestClient` 已存在），避免用导入错误冒充红灯。
- 测试放在当前 change 的功能分支，不提交到 `main`；红灯输出摘要记入 `verification.md`。
- 在映射表中把对应场景标为 `red`；`integration` / `browser` / `manual` 标为 `manual-pending`。

## 3. 阶段 B：实现后（验收）

- 扫描 `tests/`，把每个场景对应到具体测试函数，更新映射表。
- 只为仍为 `gap` 的场景补测试；不改实现，除非测试暴露真实缺陷，先报告再改。
- 运行全量 `pytest` 与 `openspec validate "<change>" --strict`。
- 集成场景用 `samples/` 真实样本单独跑，不塞进 pytest；浏览器场景交给浏览器验证。
- 全部通过后把 `red` / `green` 更新为 `covered`，并填入命令与结果摘要。
- 停下让用户确认；没有运行输出前不要勾 `tasks.md`。

## 4. 映射表

- 写入 `openspec/changes/<change>/verification.md`；用户只要预览时先在对话里输出。
- 表头固定：

  | 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
  | --- | --- | --- | --- | --- |

- 层级取值：`unit`、`api`、`integration`、`browser`、`manual`。
- 状态取值：`red`（已写测试、红灯已确认）、`green`（测试通过、待闸门）、`covered`（闸门通过并有证据）、`gap`（无验证证据）、`manual-pending`（需人工或浏览器验证，尚未执行）。
- 近似场景可合并，在「覆盖测试/方式」注明合并了哪些。

## 5. 测试写法约定

- `TestClient` + `conftest` 替身；不加载真实模型、不访问网络。
- 一个测试只断言一个行为；断言业务结果，不断言内部调用。
- 不为追求「全覆盖」给同一行为重复写测试。
- 场景有歧义时停下来问，不猜。

## 禁止

- 不改 `specs/`、`design.md` 来迁就代码；发现不一致时报告，由用户决定改代码还是改文档。
- 不在没有命令输出的情况下宣称完成。
- 不允许为了让测试变绿而修改测试断言；只有 spec 变更才能改断言。

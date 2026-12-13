# Spec Delta

## MODIFIED Requirements

### Requirement: 按游戏标识过滤检索范围
系统 SHALL 在检索时按本次请求解析或显式指定的 `game_id` 过滤切块，MUST NOT 返回其他 `game_id` 的切块，也 MUST NOT 在未确定游戏时跨游戏检索。

#### Scenario: 固定游戏标识下的检索
- **WHEN** 系统使用请求中显式指定的 `game_id` 执行检索
- **THEN** 返回的切块 `game_id` 全部与指定值一致

#### Scenario: 按解析出的游戏检索
- **WHEN** 系统从问题中识别出目标游戏并执行检索
- **THEN** 返回的切块 `game_id` 全部与识别出的游戏一致

#### Scenario: 按显式选择的游戏检索
- **WHEN** 用户在候选列表中选择游戏后重新提交问题
- **THEN** 返回的切块 `game_id` 全部与所选游戏一致

#### Scenario: 未确定游戏时不检索
- **WHEN** 系统无法唯一确定目标游戏
- **THEN** 系统不执行向量检索，也不返回任何切块

### Requirement: 检索结果携带溯源元数据
每个检索命中项 MUST 携带页码区间、章节路径、来源文件与所属游戏，供答案溯源与游戏展示直接使用。

#### Scenario: 命中项可用于溯源
- **WHEN** 检索返回任意一条命中切块
- **THEN** 该命中项包含非空的页码范围、来源文件与所属游戏标识

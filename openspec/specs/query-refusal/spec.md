# query-refusal Specification

## Purpose

在没有可靠依据时明确告知玩家无法回答，避免系统生成看似合理但实际不存在的规则，从而控制错误答案的产生。

## Requirements

### Requirement: 无相关依据时拒答
当检索判定为无相关内容时，系统 SHALL 直接返回拒答结果，且 MUST NOT 调用模型生成规则描述。

#### Scenario: 知识库没有对应规则
- **WHEN** 玩家提问的内容在知识库中不存在
- **THEN** 系统返回拒答话术，答案中不包含任何规则描述

### Requirement: 拒答使用固定话术
系统 SHALL 使用固定的拒答文案，便于玩家区分「没有资料」与「系统出错」。

#### Scenario: 拒答文案固定
- **WHEN** 任意一次请求被判定为拒答
- **THEN** 返回的文案与预定义的拒答话术完全一致

### Requirement: 拒答不表现为 HTTP 错误
拒答 SHALL 作为正常的业务结果返回，HTTP 状态码 MUST 为成功，并通过业务标识表明这是拒答。

#### Scenario: 拒答的响应形式
- **WHEN** 请求被判定为拒答
- **THEN** HTTP 状态码为 200，响应体中带有表示无相关内容的业务码

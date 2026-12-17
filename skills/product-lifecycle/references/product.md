# 产品需求与交互设计

本流程对应产品方案阶段，把“使用者与现状 → 成功指标 → 范围与排除项 → 业务规则与权限 → 交互状态 → 可测试验收条件”串成一条可追溯的链路。通用边界服从[核心流程约定](core.md)；本次任务允许写入的范围以[路由与加载边界](routing.md)或 `scripts/route.py` 的结果为准。

## 1. 停止位置与写入授权

- **只讨论 / 先聊需求**：只在聊天中整理、追问与推演，不创建或修改任何文件；需要落盘时先向用户确认。
- **只出方案 / 只出蓝图**：只写入路由允许的蓝图文件（默认 `docs/ITERATION_PLAN.md`，重构场景按路由指定 `docs/REFACTOR_PLAN.md`）；产品结论、需求编号与验收映射并入蓝图，不写业务代码。
- 方案确认前不得进入实现；关键假设未确认或验收条件缺失时，停在方案确认点等待拍板。
- 任何写入或删除前用 `scripts/product.py guard-write` 校验路径是否在路由授权范围内；被拒绝的路径不得修改，也不得删除既有文件。

## 2. 需求梳理清单

| 维度 | 必须回答的问题 |
| --- | --- |
| 使用者与场景 | 谁在什么频率、什么触发条件下完成什么任务？现有做法慢、贵或易错在哪里？ |
| 成功指标 | 用什么可度量的指标判断成功（如耗时、错误率、单次上限）？样例数字只作测试样例，不写成全局规则 |
| 最小范围（MVP） | 本轮必须交付什么？每条需求有唯一 `R` 编号并标记是否 `in_scope` |
| 排除项 | 明确不做、留待后续的需求；单列但不参与本轮验收覆盖 |
| 业务规则 | 上限、去重、重试、顺序、幂等、状态流转与并发限制 |
| 权限与安全 | 谁能上传、重试、查看、删除？跨租户隔离、敏感数据与审计要求 |
| 页面与异常状态 | 空态、加载、成功、部分失败、整体失败、禁用、超限、重试中与权限不足 |
| 关键假设 | 代码、文档与测试无法确认的规则逐条列出，标记 `key` 与 `confirmed/unconfirmed` |

落盘结构见 [PRD 模板](../assets/PRD.md)。

## 3. 需求到验收的映射规则

1. 每条 `in_scope` 需求至少对应一条自动化验收条件（AC）或明确的人工验收项，写入 PRD 的“验收映射”表。
2. 每条 AC 必须引用已存在的需求编号；引用不存在的编号判为无效。
3. 验收条件写成“输入或动作 → 可观察结果”，禁止只写“功能正常”。
4. 涉及失败重试、幂等或重复提交的需求必须包含对应场景。批量上传样例的固定场景 `retry_one_failed_file` 要求：`files_retried == 1` 且 `existing_successes_written_again == 0`。
5. 关键假设未确认时列入“未决问题”并停在方案确认点；非关键假设可记录，但不阻断推进。
6. 需求、指标或范围变更时更新蓝图的变更与熔断记录；已确认的决策不重复讨论。

## 4. 自动检查需求映射与越界写入

准备结构化需求快照（JSON，字段与模板表格一致）：

```json
{
  "requirements": [{"id": "R1", "title": "...", "in_scope": true}],
  "acceptance": [
    {"id": "AC-1", "requirement_id": "R1", "type": "automated", "scenario": "retry_one_failed_file"}
  ],
  "required_scenarios": ["retry_one_failed_file"],
  "scenario_results": {
    "retry_one_failed_file": {"files_retried": 1, "existing_successes_written_again": 0}
  },
  "assumptions": [{"id": "A1", "key": true, "status": "confirmed", "text": "..."}]
}
```

运行 [product.py](../scripts/product.py)：

```text
python skills/product-lifecycle/scripts/product.py check-plan <需求快照.json>
python skills/product-lifecycle/scripts/product.py guard-write --route <路由.json> --project <项目根目录> --write <相对路径>
```

`check-plan` 输出 `passes`、`in_scope_requirement_ids`、`automated_by_requirement`、`manual_by_requirement`、`uncovered_requirements`、`unknown_requirement_ids`、`scenarios` 与 `problems`。问题编码：

| 编码 | 含义 |
| --- | --- |
| `missing_acceptance_for_requirement` | 范围内需求没有自动化 AC 或人工验收项 |
| `unknown_requirement_id` | AC 引用了不存在的需求编号 |
| `missing_retry_acceptance` | 缺少失败重试场景的验收条件 |
| `retry_behavior_mismatch` | 重试场景结果不满足单次重试且不重写成功项 |
| `unconfirmed_key_assumption` | 关键假设尚未确认 |
| `invalid_acceptance_type` | AC 类型不是 `automated` 或 `manual` |
| `write_outside_scope` / `path_outside_project` / `removal_outside_scope` | 写入或删除越出本次路由授权 |

`guard-write` 输出 `passes`、`permitted_writes`、`blocked_writes`、`permitted_removals`、`blocked_removals` 与 `violations`。只有 `permitted_writes` 中的路径可以落盘；任何删除默认被拒绝。

## 5. 批量上传样例

| 需求 | 验收要点 |
| --- | --- |
| R1 批量上限 | 一次最多 20 个文件，第 21 个被拒绝；已成功项不受影响 |
| R2 失败重试 | 单个失败文件可单独重试；只重试失败项，不重复写入已成功项 |
| R3 兼容旧行为 | 固定原有单文件上传行为，接口与交互不回归 |
| 排除项 | 文件夹、拖拽批量等留待后续版本，除非用户明确纳入 |

## 6. 交接给技术方案

范围、指标、业务规则与验收映射确认后，进入[技术方案与架构取舍](design.md)：把每条需求与 AC 对应到模块、接口、数据变更、验证级别和实施顺序。

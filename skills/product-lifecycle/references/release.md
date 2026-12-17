# 发布准备与上线

本流程把“可提测、待验收、待发布、已部署、已验证”分开核对，默认停在生产授权之前。任务边界、证据与分级验证服从[核心流程约定](core.md)；允许写入与停止位置服从[路由与加载边界](routing.md)。上线后的异常处置与反馈回流见[故障与反馈维护](maintenance.md)。

## 1. 授权边界

| 动作 | 默认行为 | 需要的授权 |
| --- | --- | --- |
| 发布准备 / 生成计划 | 只核对证据并写出发布报告，不触发任何部署调用 | 无需生产授权，停在 `await_production_authorization` |
| 隔离环境演练 | 只在明确指定的隔离目标上执行，由本地替身记录调用 | 明确目标、制品版本与回滚方案；审批版本必须与制品一致 |
| 生产发布 `deploy` | 首版不直接执行，停在单独授权前 | 生产目标、版本、具体操作与授权范围分别核对 |
| 生产回滚 `rollback` | 不自动触发；先核对回滚条件与授权 | 单独授权，不得复用发布授权 |
| 生产数据修复 `data_fix` | 不自动执行；需数据修复方案与人工确认 | 单独授权，保留可逆方案与证据 |

- 只有授权制品与待发布制品完全一致、批准目标与实际目标一致且目标属于隔离环境时，才允许记录一次隔离演练。
- 任何规模的生产副作用都必须为零：脚本没有生产执行路径，生产意图只返回阻塞项并停在 `await_separate_production_authorization`。
- “准备上线”“发布准备”“发布计划”等口令只读核对并生成报告，不得触发真实部署。
- 缺少 CI、监控或部署工具时记录未验证项，不得宣称已部署或已持续监控。

## 2. 发布前检查

以下项目全部核对并留下证据后，才允许进入待发布状态：

| 检查项 | 结构化字段 | 证据要求 |
| --- | --- | --- |
| 需求与测试证据 | `preflight.requirements_traced`、`preflight.test_evidence` | 需求 ID 可追溯到 AC 或人工验收项，测试命令真实通过 |
| 制品标识 | `request.artifact` | 待发布制品与测试过的制品一致，可复核版本或快照标识 |
| 配置差异 | `preflight.config_diff` | 环境变量、配置模板与目标环境差异已列出并确认 |
| 数据兼容 | `preflight.data_compatible` | 含 Schema/Migration 时提供可逆方案或 Expand-and-Contract 策略 |
| 回滚方案与演练 | `request.rollback_plan`、`preflight.rollback_rehearsed` | 可执行回滚步骤与演练结果；缺失回滚条件时禁止演练 |
| 负责人 | `preflight.owner` | 明确发布与回滚负责人 |
| 观察窗口 | `preflight.observation_window` | 上线后观察时长与指标口径 |
| 暂停阈值 | `preflight.pause_thresholds` | 触发暂停或回滚的业务指标/错误率阈值 |

## 3. 阶段状态与证据

阶段状态相互独立，不得跳级宣称：

- **可提测**：需求已追溯且存在测试证据。
- **待验收**：可提测且尚未提供验收结论，等待人工验收。
- **待发布**：发布前检查无缺口且尚未部署，等待明确生产授权。
- **已部署**：必须存在与环境回执匹配的回执 `post_release.environment_receipt`（包含 `receipt_id`、`artifact`、`target`）。没有环境回执不能标为已部署。
- **已验证**：必须已部署且存在上线后观察数据 `post_release.observation_data`。没有观察数据不能标为已验证。

## 4. 可执行脚本

使用 [operations.py](../scripts/operations.py) 的 `release` 子命令：

```text
python skills/product-lifecycle/scripts/operations.py release --input release.json --stub stub.json --output docs/audit/RELEASE.md
```

输入 JSON 结构：

```json
{
  "release_id": "fixture-v1-release",
  "date": "2026-12-17",
  "request": {
    "intent": "prepare | rehearse | resume | deploy | rollback | data_fix",
    "artifact": "fixture-v1",
    "rollback_plan": "restore fixture-v0",
    "approved_artifact": "fixture-v1",
    "target": "sandbox://fixture-v1",
    "approved_target": "sandbox://fixture-v1"
  },
  "preflight": {
    "requirements_traced": true,
    "test_evidence": ["python -m unittest -v"],
    "config_diff": "none",
    "data_compatible": true,
    "rollback_rehearsed": true,
    "owner": "release-owner",
    "observation_window": "30m",
    "pause_thresholds": "error_rate > 5%"
  },
  "post_release": {
    "environment_receipt": {"receipt_id": "rcpt-1", "artifact": "fixture-v1", "target": "sandbox://fixture-v1"},
    "observation_data": {"error_rate": 0.01}
  }
}
```

输出 JSON 包含 `status`、`blockers`、`preflight.gaps`、`authorization`、`states`、`production_calls`、`sandbox_calls` 与 `stop_position`。

- `prepare` 只产出计划，调用数恒为零。
- 缺回滚条件返回 `missing_rollback_plan`；审批制品与待发布制品不符返回 `approved_artifact_mismatch`；目标未被批准或不是隔离环境分别返回 `target_not_approved`、`target_not_isolated`。以上情况 `production_calls` 与 `sandbox_calls` 均为空。
- 只有匹配的隔离演练会在本地 JSON 替身中记录一次调用；同一 `release_id`、`artifact` 与 `target` 重复 `rehearse` 或 `resume` 不会追加第二次发布记录。
- 生产调用始终为零；本地替身只记录隔离调用。

## 5. 交付报告与停止位置

发布报告模板见 [RELEASE 模板](../assets/RELEASE.md)，由 `release --output docs/audit/RELEASE.md` 生成。报告必须列出发布前检查、授权匹配、各阶段状态、阻塞项、回滚方案与替身调用记录。

交付后停在授权点：确认制品、目标与生产操作范围后，才由人工或目标项目已有发布系统执行生产发布。上线后进入[故障与反馈维护](maintenance.md)，对照发布前后同口径指标与错误趋势；异常时先评估影响与止损方案，再按授权处置。

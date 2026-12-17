# 故障与反馈维护

本流程覆盖上线后异常处置、故障复盘、产品反馈回流下一轮以及依赖与漏洞治理。默认未经额外授权不修改生产；所有结论区分已有证据与待验证假设。任务边界服从[核心流程约定](core.md)，允许写入与停止位置服从[路由与加载边界](routing.md)，发布前检查见[发布准备与上线](release.md)。

## 1. 上线后异常处置

1. **对照版本与影响**：确认受影响版本、时间窗口、影响人群、场景与业务指标，对照发布前后同口径数据区分回归与既有问题。
2. **先止损后修复**：按已授权范围评估回滚、降级或暂停入口等止损方案；生产回滚、数据修复与发布分别核对授权，不得复用发布授权。未获授权时只给出方案与风险，不执行生产操作。
3. **复现与回归测试**：在隔离环境或测试中写出能复现症状的失败断言，记录版本、命令与退出码，再最小修复并补齐回归测试；验证级别按[研发、测试与交付](delivery.md)判定。
4. **复盘与待办**：保留原始证据、处置记录与回归测试，经 `operations.py intake` 回流待办；需要完整复盘时用 `operations.py postmortem` 生成复盘文档。

人工等待、信息缺口与失败重试如实保留，不得用“已修复”替代真实证据。缺少监控或日志时列出证据缺口与待验证假设。

## 2. 根因确认规则

- 根因只有同时满足以下条件才算确认：给出根因描述，且 `root_cause_evidence_ids` 至少引用一条已存在、内容非空且类型不是 `guess`/`rumor`/`suspected`/`unverified` 的证据。
- 证据不足时 `root_cause_confirmed` 为 `false`，输出中 `root_cause` 保持为空，猜测只保存在 `root_cause_hypothesis` 或 `hypotheses` 中，并记录 `insufficient_root_cause_evidence`。
- 存在已确认根因但缺少回归测试时记录 `missing_regression_test`，不得省略回归测试直接关闭故障。
- 复盘必须串联：版本 `version`、症状 `symptoms`、证据 `evidence`、处置证据 `mitigation_evidence`、回归测试 `regression_test` 与待办 `backlog_id`。

## 3. 产品反馈回流

反馈与故障按同一结构接入，字段至少包含 `version`、`scenario`、`impact` 与 `symptoms`：

- **去重**：按版本、场景、影响与症状匹配已有条目；同一来源重复导入或症状重叠时关联已有待办，不新建重复项。
- **新建**：没有匹配条目时生成 `BL-xxx` 待办并记录来源 `source_ids`；反馈条目标记 `awaiting_product_confirmation`，经产品确认后才进入下一轮需求。
- **保留原始价值**：反馈内容只作为下一轮需求输入，不自动扩大当前发布授权或直接改业务代码。
- 待办结构化存储供脚本去重与追踪，同时可生成目标项目的 `docs/BACKLOG.md` 供人阅读；两者都保留版本、场景、影响与根因状态。

## 4. 可执行脚本

使用 [operations.py](../scripts/operations.py) 的 `intake` 与 `postmortem` 子命令。

### 4.1 故障与反馈接入

```text
python skills/product-lifecycle/scripts/operations.py intake --input incident.json --backlog backlog.json --markdown docs/BACKLOG.md
```

输入示例（已确认根因的故障）：

```json
{
  "kind": "incident",
  "source_id": "INC-001",
  "version": "fixture-v1.2.0",
  "scenario": "batch_upload",
  "impact": "high",
  "symptoms": ["上传失败率上升", "重试后出现重复文件"],
  "evidence": [
    {"id": "ev-metric-1", "type": "metric", "summary": "批量接口错误率升高", "source": "metrics/upload"}
  ],
  "mitigation_evidence": [
    {"id": "act-1", "action": "回滚到 fixture-v1.1.0", "result": "错误率恢复", "source": "deploy-log#42"}
  ],
  "regression_test": "tests/test_upload.py::test_batch_retry",
  "root_cause": "批量重试复用已关闭连接导致连接池耗尽",
  "root_cause_evidence_ids": ["ev-metric-1"]
}
```

输出 JSON 包含 `action`（`created` 或 `linked`）、`backlog_id`、`linked_backlog_ids`、`additional_items`、`created_items`、`record` 与 `item`。重复反馈返回 `linked`，`additional_items` 为空，不新增条目。

### 4.2 复盘渲染

```text
python skills/product-lifecycle/scripts/operations.py postmortem --input incident.json --backlog backlog.json --output docs/audit/POSTMORTEM.md
```

复盘模板见 [POSTMORTEM 模板](../assets/POSTMORTEM.md)。模板固定呈现版本、症状、处置证据、根因状态、回归测试与关联待办；证据不足时明确写“未确认假设（证据不足，不得写成根因）”。

## 5. 依赖与漏洞治理

- 依赖升级、漏洞修复与 CVE 治理仍遵循相同证据链：记录当前版本、漏洞来源与影响范围，审批后再引入升级；未经明确批准不新增第三方依赖。
- 涉及依赖清单/锁文件时按 V3 执行全量验证，保留构建、测试、Lint 与格式结果。
- 高危且无可用补丁时先评估隔离、降级或禁用入口等止损方案，给出风险与候选方案，由人决定是否接受剩余风险。

## 6. 停止位置

- 日常小修：完成复现断言、最小修复与分级验证后汇报，不创建蓝图。
- 线上故障：止损方案涉及生产变更时停在授权前；复现与修复在隔离环境完成。
- 故障复盘与反馈接入：交付复盘与待办后停在产品确认点，未经确认不进入下一轮实现。
- 缺少生产凭证、监控或账号时记录未验证项，不宣称已止损、已恢复或已持续监控。

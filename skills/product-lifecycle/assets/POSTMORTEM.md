# {{title}}

- 日期：{{date}}
- 版本：{{version}}
- 场景：{{scenario}}
- 影响：{{impact}}
- 根因状态：{{root_cause_status}}
- 关联待办：{{backlog_id}}

> 使用说明：由 `scripts/operations.py postmortem` 从故障输入生成。证据不足时根因保持“未确认假设”，不得把猜测写成根因；重复反馈按版本、场景、影响与症状关联已有待办，不重复建项。

## 1. 症状

{{symptoms}}

## 2. 处置证据

{{mitigation}}

## 3. 证据与根因

{{evidence_and_root_cause}}

## 4. 回归测试

{{regression_test}}

## 5. 待办与下一轮反馈

{{backlog}}

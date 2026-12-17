# 代码分级审查报告 (CODE_REVIEW_REPORT.md)

- **审查范围**：`master` 分支 `d2d6af9`（Phase 0–6）至 Phase 7 工作区改动，含新增双端接续演练 `tests/handoff_drill.py` 与分发/路由/状态/发布/验证脚本
- **关联蓝图**：`docs/ITERATION_PLAN.md`
- **审查结论**：`✅ P0/P1/P2 已全部修复并补防回归测试`（1 个 P0、7 个 P1 修复于 `9460ee6`；CR-09~CR-14 六项 P2 修复于 `de3d070`）

## 一、 缺陷明细清单（按 P0 -> P3 排序）

### [CR-01] [严重级别：P0] | [置信度：Confirmed] | `skills/product-lifecycle/scripts/route.py::RULES`（路由优先级与越权写入）
- **【缺陷归类】**：逻辑漏洞 / 越权写入
- **【当前状态】**：`FIXED @ 9460ee6`
- **【潜在风险】**：通用口令“方案通过”被放在限制性意图之前且匹配过宽，用户输入“只审查，方案通过后再改”或发布准备类口令时会被路由为 `deliver`，返回 `write_scope=authorized_project_files`，使只读审查或报告类任务获得项目文件写入授权。
- **【最小侵入修复建议】**：
```python
# 变更前：宽泛 keyword 提前匹配，劫持只读/专项意图
# 变更后：仅匹配明确交付口令，并放在只读、瘦身、发布准备规则之后
rule(
    "deliver_to_test",
    None,
    "product_iteration",
    "deliver",
    ("做到提测", "进入提测", "交付到提测", "实现到提测"),
    references=("references/design.md", "references/delivery.md"),
    write_scope="authorized_project_files",
    stop_position="stop_at_test_delivery_with_manual_checklist",
)
```
- **【防回归验证方式】**：`tests/test_entry.py::EntryTests.test_approved_plan_routes_to_test_delivery` 验证“方案通过，做到提测。”路由到 `deliver`；`test_delivery_phrase_does_not_override_readonly_or_specialist_intents` 验证只读审查、发布准备、单点修复不被劫持；`references/routing.md` 同步补“方案通过，做到提测”条目。

### [CR-02] [严重级别：P1] | [置信度：Confirmed] | `skills/product-lifecycle/scripts/operations.py::release`（环境回执校验）
- **【缺陷归类】**：逻辑漏洞 / 契约破坏
- **【当前状态】**：`FIXED @ 9460ee6`
- **【潜在风险】**：当审批制品与目标为空时，空环境回执中的空 `artifact`/`target` 也能通过相等比较，或空 `receipt_id` 被当作有效回执，导致没有真实部署证据却标记“已部署/已验证”。
- **【最小侵入修复建议】**：
```python
# 变更前：仅比较回执字段与目标/制品是否相等
# 变更后：要求制品与目标非空，且回执含非空 receipt_id 并同时匹配制品与目标
if (
    isinstance(receipt, dict)
    and artifact
    and target
    and _clean(receipt.get("receipt_id"))
    and _clean(receipt.get("artifact")) == artifact
    and _clean(receipt.get("target")) == target
):
    receipt_valid = True
```
- **【防回归验证方式】**：`tests/test_operations.py::OperationsTests.test_release_states_reject_empty_receipts_and_blocked_requests` 与 `test_ac11` 断言空回执不得进入“已部署/已验证”并报告 `environment_receipt_mismatch`。

### [CR-03] [严重级别：P1] | [置信度：Confirmed] | `skills/product-lifecycle/scripts/operations.py::release`（待发布状态判定）
- **【缺陷归类】**：逻辑漏洞 / 契约破坏
- **【当前状态】**：`FIXED @ 9460ee6`
- **【潜在风险】**：“待发布”状态把缺少授权、需要单独生产授权等正常等待项也算入发布前阻断，导致准备充分的发布计划无法进入“待发布”，或与既定五阶段状态语义不一致。
- **【最小侵入修复建议】**：
```python
# 变更后：仅把非授权等待类阻断计入待发布判定
waiting_for_authorization = {
    "missing_authorization",
    "production_intent_requires_separate_authorization",
}
publish_blockers = [
    blocker for blocker in blockers if blocker not in waiting_for_authorization
]
reachable["待发布"] = not gaps and not publish_blockers and not deployed
```
- **【防回归验证方式】**：`tests/test_operations.py::test_ac11` 断言仅准备、缺少回滚条件、审批制品/目标不匹配三种场景的“待发布”状态分别为真、假、假，并在证据中保留阻断原因。

### [CR-04] [严重级别：P1] | [置信度：Confirmed] | `skills/product-lifecycle/scripts/product.py::check_plan`（失败重试场景校验）
- **【缺陷归类】**：逻辑漏洞 / 契约破坏
- **【当前状态】**：`FIXED @ 9460ee6`
- **【潜在风险】**：当蓝图覆盖失败重试场景时，缺失 `scenario_results`、值为 `None` 或非对象时不会被判定为失败，导致未验证“单文件失败重试不重复写入成功项”也能通过检查。
- **【最小侵入修复建议】**：
```python
retry = scenario_results.get(RETRY_SCENARIO)
retry_required = RETRY_SCENARIO in covered_scenarios or RETRY_SCENARIO in {
    scenario
    for scenario in spec.get("required_scenarios", [])
    if isinstance(scenario, str)
}
if isinstance(retry, dict):
    if (
        retry.get("files_retried") != 1
        or retry.get("existing_successes_written_again") != 0
    ):
        _add_unique(problems, "retry_behavior_mismatch")
elif retry_required:
    _add_unique(problems, "retry_behavior_mismatch")
```
- **【防回归验证方式】**：`tests/test_product.py::test_check_plan_requires_retry_scenario_results` 覆盖缺失、`None`、字符串三种输入均返回 `passed=False` 且包含 `retry_behavior_mismatch`。

### [CR-05] [严重级别：P1] | [置信度：Confirmed] | `skills/product-lifecycle/scripts/verify.py::_check_commands`（验证命令门禁）
- **【缺陷归类】**：逻辑漏洞 / 假绿风险
- **【当前状态】**：`FIXED @ 9460ee6`
- **【潜在风险】**：命令结果缺少 `exit_code`、`exit_code` 为布尔值或缺少 `scope` 时仍可能被判定通过，导致未真实执行或范围不符的命令绕过 V1/V2/V3 门禁。
- **【最小侵入修复建议】**：
```python
# exit_code 必须为非布尔整数且为 0
if exit_code is None or isinstance(exit_code, bool) or not isinstance(exit_code, int):
    problems.append(f"invalid_exit_code:{name}")
elif exit_code != 0:
    problems.append(f"command_failed:{name}")
if scope != expected_scope:
    problems.append(f"command_scope_mismatch:{name}")
```
- **【防回归验证方式】**：`tests/test_delivery.py::test_classify_rejects_missing_exit_code_and_scope` 验证缺失/非法 `exit_code` 报 `invalid_exit_code`，缺失或错误 `scope` 报 `command_scope_mismatch`。

### [CR-06] [严重级别：P1] | [置信度：Confirmed] | `skills/product-lifecycle/scripts/check.py::check_project`（双蓝图与无效蓝图判定）
- **【缺陷归类】**：契约与重构风险
- **【当前状态】**：`FIXED @ 9460ee6`
- **【潜在风险】**：双蓝图同时存在但其中一份无法解析时，仅统计可解析蓝图会漏报 `multiple_active_plans`，可能继续基于错误活跃蓝图写入；唯一蓝图无法解析时也未明确返回 `invalid_plan_format`。
- **【最小侵入修复建议】**：
```python
existing_plans = [rel for rel in PLAN_FILES if (root / rel).is_file()]
if not existing_plans:
    blockers.append("missing_plan")
elif len(existing_plans) > 1:
    blockers.append("multiple_active_plans")
    details["multiple_active_plans"] = {"plans": existing_plans}
elif not parsed_plans:
    blockers.append("invalid_plan_format")
```
- **【防回归验证方式】**：`tests/test_state.py::test_check_handles_unparseable_dual_plans_and_colon_headings` 验证双蓝图含不可解析文件时返回 `multiple_active_plans` 且 `can_write=False`，单份不可解析返回 `invalid_plan_format`。

### [CR-07] [严重级别：P1] | [置信度：Confirmed] | `skills/product-lifecycle/scripts/check.py::parse_plan`（Phase 标题兼容）
- **【缺陷归类】**：契约与重构风险
- **【当前状态】**：`FIXED @ 9460ee6`
- **【潜在风险】**：旧蓝图使用 `**Phase 0：基线**`、`**Phase 1: 交付**` 等加粗或冒号标题时无法解析，阶段被静默忽略，导致错误判断下一阶段或放行未完成阶段。
- **【最小侵入修复建议】**：
```python
PHASE_HEADING = re.compile(r"(?m)^- \[([ xX])\] \*{0,2}Phase\s+(\d+)\b[^\n]*$")
DEPENDENCY_LINE = re.compile(r"(?:\*\*前置依赖\*\*|前置依赖)\s*[:：]?\s*([^\n]*)")
```
- **【防回归验证方式】**：`tests/test_state.py::test_check_handles_unparseable_dual_plans_and_colon_headings` 验证加粗冒号标题与中点标题均可解析，返回正确的下一阶段。

### [CR-08] [严重级别：P1] | [置信度：Confirmed] | `tools/package_skill.py::install/uninstall`（安装目标路径逃逸）
- **【缺陷归类】**：安全隐患
- **【当前状态】**：`FIXED @ 9460ee6`
- **【潜在风险】**：项目内 `.agents`、`.claude` 或 `skills/product-lifecycle` 路径若为符号链接/目录联接，安装或卸载会沿链接写入或删除项目外文件。
- **【最小侵入修复建议】**：
```python
def _is_link(path):
    return path.is_symlink() or bool(getattr(path, "is_junction", lambda: False)())


def safe_target(project, platform):
    # 逐段检查路径组件，拒绝链接或解析后离开项目的目标
    ...


# install/uninstall 返回 invalid_target，原因 path_outside_project，退出码 1
```
- **【防回归验证方式】**：`tests/test_entry.py::test_install_rejects_target_escaping_project_via_link` 在 Windows 用 `mklink /J`、POSIX 用 `os.symlink` 创建逃逸链接，断言安装与卸载均返回 `invalid_target`、非零退出码且项目外文件未被改动。

### [CR-09] [严重级别：P2] | [置信度：Confirmed] | `skills/product-lifecycle/scripts/timeline.py::compare_datasets`
- **【缺陷归类】**：逻辑漏洞 / 边界条件
- **【当前状态】**：`FIXED @ de3d070`
- **【潜在风险】**：改善率恰好等于阈值时被 `<= threshold` 判为无收益。
- **【最小侵入修复建议】**：仅在改善率为 0 或低于阈值时拒绝，并补边界断言。
- **【防回归验证方式】**：`tests/test_performance.py::test_compare_accepts_improvement_equal_to_threshold` 覆盖阈值相等、略低于阈值与零改善三种边界。

### [CR-10] [严重级别：P2] | [置信度：Confirmed] | `skills/product-lifecycle/scripts/timeline.py::analyze_timeline/_render_gantt`
- **【缺陷归类】**：逻辑漏洞 / 边界条件
- **【当前状态】**：`FIXED @ de3d070`
- **【潜在风险】**：时间轴起点非零时甘特图按绝对时间定位，条块可能显示空白。
- **【最小侵入修复建议】**：渲染前统一减去 `origin` 并补非零起点用例。
- **【防回归验证方式】**：`tests/test_performance.py::test_analyze_normalizes_nonzero_origin_gantt` 验证非零起点时区间与条块按相对时间渲染。

### [CR-11] [严重级别：P2] | [置信度：Confirmed] | `skills/product-lifecycle/scripts/timeline.py::_render_report`
- **【缺陷归类】**：契约与重构风险
- **【当前状态】**：`FIXED @ de3d070`
- **【潜在风险】**：报告只读取 `timeline.measurement_contract`，忽略顶层合同，可能漏掉 `prepared_before_start` 等校验。
- **【最小侵入修复建议】**：合并两层合同并校验关键标记。
- **【防回归验证方式】**：`tests/test_performance.py::test_report_merges_top_level_contract_flags` 验证顶层合同标记生效且正常合同保持有效。

### [CR-12] [严重级别：P2] | [置信度：Confirmed] | `tools/package_skill.py::compare/install`
- **【缺陷归类】**：容错与可观测性
- **【当前状态】**：`FIXED @ de3d070`
- **【潜在风险】**：目标同名路径为目录时被视为 `create`，写入抛 `IsADirectoryError` 且可能留下半安装文件。
- **【最小侵入修复建议】**：比较阶段识别类型冲突，并保证写入原子性或失败清理。
- **【防回归验证方式】**：`tests/test_entry.py::test_install_reports_type_conflict_without_partial_write` 验证文件与父目录类型冲突均被前置阻断且工作区快照不变。

### [CR-13] [严重级别：P2] | [置信度：Confirmed] | `tools/validate.py::validate_package`
- **【缺陷归类】**：兼容性问题
- **【当前状态】**：`FIXED @ de3d070`
- **【潜在风险】**：直接调用 Python 3.12 才提供的 `Path.is_junction()`，在通用 Python 3 环境可能报 `AttributeError`。
- **【最小侵入修复建议】**：使用 `getattr` 回退或明确最低版本。
- **【防回归验证方式】**：`tests/test_entry.py::test_validate_package_works_without_path_is_junction` 在移除 `Path.is_junction` 时仍通过结构校验。

### [CR-14] [严重级别：P2] | [置信度：Confirmed] | `tests/`
- **【缺陷归类】**：测试覆盖缺口
- **【当前状态】**：`FIXED @ de3d070`
- **【潜在风险】**：`gate` 未激活/意外激活分支、发布 `rollback`/`data_fix` 意图与目标未批准用例、复盘证据不足/问题列表非空场景、AC-10 三轮以上样本与时间预算断言缺少针对性覆盖。
- **【最小侵入修复建议】**：按清单补少量定向用例。
- **【防回归验证方式】**：`test_delivery.py::test_gate_flags_unactivated_and_unexpected_activation`、`test_operations.py::test_release_blocks_rollback_data_fix_and_unapproved_target`、`test_postmortem_marks_unconfirmed_root_cause_and_links_backlog` 与 `test_performance.py::test_ac10` 已覆盖上述场景。

---

## 二、 闭环转化动作记录

1. **P0 / P1 缺陷（CR-01 ~ CR-08）**：已登记到 `docs/ITERATION_PLAN.md` §5【变更与熔断记录】，完成修复并补充防回归测试，执行 V3 全量验证后提交 `fix(cr)`；本报告状态更新为对应 commit hash。
2. **P2 建议（CR-09 ~ CR-14）**：已从 `docs/BACKLOG.md` 全部完成并补回归测试，提交 `de3d070`，V3 全量复验通过。
3. **结论**：确认级 P0/P1 清零，P2 待办已全部关闭，可进入归档。

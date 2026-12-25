# 研发、测试与交付

本流程承接[技术方案与架构取舍](design.md)的确认结果，把实现、验证、审查消项与阶段交付串成可验证闭环。统一边界与状态恢复服从[核心流程约定](core.md)，允许写入的范围服从[路由与加载边界](routing.md)。

## 1. 三条短路径

| 路径 | 进入条件 | 必须产出的证据 | 停止位置 |
| --- | --- | --- | --- |
| 单点 Bug | 路由命中 `micro`，问题边界清晰 | 可复现的失败断言 → 最小修复 → 修复后测试转绿与分级验证记录 | 验证通过并汇报；不创建蓝图 |
| 跨模块/蓝图交付 | 已有确认蓝图或改动跨模块 | 分级验证、待激活测试启用、阶段门禁与本地提交 | 完成当前 Phase 或到达约定的待确认点 |
| 只读审查 | 路由命中 `review` | 分级审查报告；不修改业务代码 | 交付报告，等待确认后再修复 |

## 2. 单点 Bug 微闭环

1. **先复现**：在隔离环境或现有测试中写出能稳定失败的断言，记录命令与退出码；不得先改代码再补测试。
2. **最小修复**：只改与缺陷直接相关的内部实现，不顺带重构或扩大范围。
3. **分级验证**：按第 3 节判定 V1/V2/V3 并执行对应命令。
4. **不建蓝图**：单点修复不创建 `docs/ITERATION_PLAN.md` 或 `docs/REFACTOR_PLAN.md`；需要跨阶段演进时回到[产品需求与交互设计](product.md)或[技术方案与架构取舍](design.md)。

## 3. 分级验证与自动门禁

改动影响面决定验证级别，实际级别取项目规则与下列判定的较高者：

| 级别 | 触发条件 | 必跑命令 |
| --- | --- | --- |
| V1 局部 | 改动限于单一模块内部实现（私有函数、组件内部、样式、纯新增未引用文件、文档/注释），未触碰外部引用符号 | 编译/类型检查 + 仅改动文件对应测试 + 仅改动文件 Lint/Format |
| V2 关联 | 未命中 V3，但改动被其他文件引用的符号、对外签名/返回结构/行为语义、测试公共夹具/Mock，或新增单个对外入口 | V1 全部 + 测试范围扩展到直接引用方的测试 |
| V3 全量 | 修改 Level 0/1 共享底座或领域核心行为；跨模块契约；数据库 Schema/Migration；构建配置、依赖清单、全局配置/环境变量、启动链路/中间件/路由机制；或无法可靠圈定受影响测试（反射、DI、动态路由、生成代码） | 编译/类型检查 + 全量测试 + 全量 Lint + 全量 Format |

- **未跟踪文件同样纳入判定**：新增但未提交的迁移文件、配置或脚本不会因为未跟踪而漏判，Migration 一律按 V3 处理。
- **拿不准就高不就低**：无法确认影响面时升级为 V3，并在证据中标注影响面未圈定。
- **固定检查点**：Phase 0 基线、并行汇总后、审查 P0/P1 修复后与收尾归档前必跑 V3。
- **命令失败、未执行、阻塞或范围不符都不能判为通过**；缺少运行时或账号时登记未执行项，不得口头通过或降低级别。

使用 [verify.py](../scripts/verify.py) 的 `classify` 命令把结构化改动集与真实命令结果换算为级别、触发原因与通过结论：

```text
python skills/product-lifecycle/scripts/verify.py classify --changes changes.json --results results.json
```

`changes.json` 每条改动至少提供 `path`、`kind`（如 `internal`、`style`、`docs`、`public_symbol`、`shared_contract`、`migration`、`test_fixture`、`entrypoint`、`build_config`、`dependency_manifest`、`global_config`、`startup_chain`）、`scope`（`internal`/`public`/`shared`）、必要时的 `callers`、`layer` 与 `dynamic_references`。`results.json` 的 `commands` 列出 `name`（`build`/`test`/`lint`/`format`）、`status`、`exit_code` 与运行范围 `scope`。输出包含 `level`、`triggers`、`required_commands`、`impact_scoped`、`command_problems` 与 `passes`；影响面无法圈定或任何必需命令未通过时 `passes` 必须为 `false`。

## 4. 待激活验收测试与阶段门禁

1. Phase 0 为后续阶段预置带真实断言的验收测试，以框架原生方式跳过，原因写明 `Pending Phase N: AC-n`，并把 `测试文件::测试名` 登记到蓝图对应 Phase 的待激活验收测试。
2. 进入对应 Phase 后移除本轮测试的跳过标记，跑至通过；本轮不得遗留任何 Pending。
3. 审查中已确认的 P0/P1 未消项时不得交付；P2/P3 经确认转入 `docs/BACKLOG.md`。
4. 使用 [verify.py](../scripts/verify.py) 的 `gate` 命令核对交付快照：

```text
python skills/product-lifecycle/scripts/verify.py collect --project PROJECT --cwd PROJECT/server --ac AC-1 --kind junit --artifact REPORT.xml -- python -m pytest --junitxml=REPORT.xml
python skills/product-lifecycle/scripts/verify.py gate delivery-gate.json --project PROJECT
```

在 `required_evidence` 按证据 ID 登记蓝图要求的 `ac`、`kind` 和测试 `selector`。在 `evidence` 放相同 ID 的收据。`collect` 执行实际命令，记录命令、目录、退出码、快照、摘要及原始产物路径和 SHA-256。报告与收据放在工作树外或已忽略的目录，报告使用新的绝对路径。`command` 类型自动保存标准输出和标准错误，其余类型由测试命令生成指定报告。

`junit` 用 `classname::name` 定位用例。`playwright` 用 `外层套件::内层套件::用例标题::项目名` 定位 JSON 报告中的用例。`manual` 的原始确认记录含 `ac`、`snapshot`、`decision: approved`、`confirmed_by`、`reason`，其收据记录同一 AC 和快照、报告路径、摘要及 SHA-256。可给测试声明 `skip_approval`，引用同 AC 的必需人工确认项。

`code-snapshot PROJECT` 输出当前 Git 提交及工作树补丁标识。门禁同时检查 `scheduled_tests`、`activated_tests`、`pending_tests`、`test_results` 和 `review_findings`（有对应阶段要求时填入）。空契约、证据缺失、过期快照、失败测试、未批准跳过或已确认的阻断问题使门禁返回 1，输入错误返回 2，通过返回 0。

## 5. 蓝图 Phase 四步闭环

1. **定位**：读取活跃蓝图，取首个未勾选且依赖已满足的 Phase；用 `check.py` 与 Git 状态确认基线。
2. **实现**：按蓝图的输出与核心变更改造；删旧代码前全局排查反射、DI、动态路由、SPI、配置绑定与外部 SDK 引用。
3. **验证**：按第 3 节判定级别并执行真实命令；激活并跑通本 Phase 登记的测试。
4. **提交与回写**：产物、蓝图勾选与一行交接说明合并为一次本地提交；未经授权不推送、不发布。

## 6. 受控并行

- Phase 1~2 的公共底座由主线程串行完成；正交的上层业务模块在公共层提交后可受控并行。
- 共享文件（路由注册、DI 装配、Migration、依赖清单、全局配置）只由主线程统一修改，子任务不得触碰。
- 子 Agent 只做 V1/V2 验证，汇总后主线程必须补跑一次 V3。

## 7. 审查、审查消项与瘦身重构

- 只读审查、分级与确认后消项见[代码审查](review.md)。
- 项目瘦身、重构与证据链见[重构与瘦身](refactoring.md)。

## 8. 失败处理与熔断

- 同一原因失败前两轮只做针对性定位与修复，禁止重写无关文件。
- 第三轮仍失败或发现底层设计冲突时触发熔断：停止试错，不带着报错提交，不继续叠加补丁。
- 熔断时保留诊断、任务改动与用户原有改动；禁止全目录还原、`git reset --hard` 或无范围暂存清理他人改动。无法安全隔离时保留现场。
- 用 [verify.py](../scripts/verify.py) 的 `circuit-breaker` 记录现场快照与诊断，随后向用户给出两个具体破局方案：

```text
python skills/product-lifecycle/scripts/verify.py circuit-breaker --project <项目根目录> --reason "根因摘要" --record <诊断记录.json>
```

`snapshot` 子命令可对工作区文件做只读散列，用于对比熔断前后用户文件是否保持一致。

# 路由与加载边界

本文件决定本次任务进入哪条主流程、允许读哪些参考、允许写到哪里以及停在哪里。§2 路由表与 `../scripts/route.py` 的 `RULES` 同源，修改任意一侧须同步另一侧，并由 `tools/validate.py` 校验一致；脚本只输出 JSON 决策，不写任何文件。

## 1. 识别顺序与歧义处理

1. 用脚本的 `--request` 传当前请求，引用按条传 `--reference`。`--text` 仍是请求入口。混合文本中的 Markdown 引文、代码块和明确标记的引用段只用于理解背景。
2. 按本文件顺序匹配第一条命中的主流程，不把多个专项拼成一个越权任务。
3. 用户只给出单独的模式字母（如“A”“C”“按手册 C 执行”）或意图过于含糊时，先澄清并停止写入。旧手册的 A/C 与工程协议模式含义冲突，上下文无法辨别时不得猜测。
4. 没有命中任何已知流程时同样返回澄清请求，不凭空创建文件或执行命令。
5. 只分析请求以聊天答复结束。明确指定 Markdown 路径的整理请求把文件逐一列入写入范围。复杂任务先复述目标、范围和验收方式，影响验收的关键歧义一次确认一个。单点修复沿用一行任务契约。

## 2. 旧手册 14 个场景的主入口

| 场景 | 典型识别词 | 主流程 `primary_route` | 模式 `mode` | 专项参考 |
| --- | --- | --- | --- | --- |
| 1 0-1 全新项目 | 从零、0-1、全新项目 | `product_iteration` | `blueprint` | `references/product.md`、`references/design.md`、`assets/PRD.md`、`assets/PLAN.md` |
| 2 存量迭代/二开 | 新版本、版本迭代、存量项目 | `product_iteration` | `blueprint` | `references/product.md`、`references/design.md`、`assets/PRD.md`、`assets/PLAN.md`，蓝图写入 `docs/ITERATION_PLAN.md` |
| 3 重构/技术栈迁移 | 重构、技术栈迁移、迁移到 | `engineering` | `blueprint` | `references/refactoring.md`、`references/delivery.md`，蓝图写入 `docs/REFACTOR_PLAN.md` |
| 4 单点修 Bug | 单点修复、单点 bug、修复这个 | `maintenance` | `micro` | `references/delivery.md` |
| 5 技术预研 Spike | 预研、原型验证、spike、PoC | `engineering` | `micro` | `references/delivery.md` |
| 6 线上紧急故障 | 线上故障、hotfix、止血 | `maintenance` | `hotfix` | `references/maintenance.md`、`references/delivery.md` |
| 7 依赖/漏洞治理 | 依赖升级、漏洞、CVE | `maintenance` | `micro` | `references/maintenance.md` |
| 8 性能/可观测性 | 性能、慢查询、内存泄漏、压测 | `performance` | `micro` | `references/performance.md`、`assets/PERF_REPORT.md` |
| 9 数据库变更/数据修复 | 数据库、Schema、迁移脚本 | `engineering` | `micro` | `references/delivery.md`、`references/refactoring.md` |
| 10 接口契约/联调 | 接口契约、OpenAPI、接口参数 | `engineering` | `micro` | `references/delivery.md`、`references/design.md` |
| 11 技术债/测试/文档 | 技术债、补测试、文档治理 | `maintenance` | `micro` | `references/refactoring.md`、`references/review.md` |
| 12 受控并行/多 Agent | 受控并行、多 Agent、worktree | `engineering` | `parallel` | `references/delivery.md`、`references/refactoring.md` |
| 13 交接/遗留系统接管 | 项目交接、接管、遗留系统 | `maintenance` | `audit` | `references/review.md`、`references/refactoring.md`，报告写入 `docs/audit/ONBOARDING_REPORT.md` |
| 14 CI/CD 与工程基建 | CI/CD、流水线、工程基建 | `release` | `ci` | `references/release.md`、`references/delivery.md`，报告写入 `docs/audit/CI_REPORT.md` |

## 3. 专项请求与停止位置

| 请求 | 模式 | 允许写入 | 停止位置 |
| --- | --- | --- | --- |
| 只讨论 / 先聊需求 | `discuss` | 无 | 在聊天中讨论，不写文件 |
| 只出方案 / 只出蓝图 | `plan` | 仅 `docs/ITERATION_PLAN.md` | 等产品范围与方案确认，不写业务代码 |
| 方案通过，做到提测 | `deliver`（`product_iteration`） | 已确认蓝图授权的项目文件与测试 | 交付测试证据与人工验收清单，停在提测，不发布 |
| 只读审查 / Code Review | `review` | 仅 `docs/audit/CODE_REVIEW_REPORT.md` | 交付报告，等确认后再修复 |
| 非破坏性瘦身审计 | `slimming` | 仅 `docs/audit/SLIMMING_REPORT.md` | 区分确定与疑似死代码，未经确认不删除 |
| 发布准备 / 准备上线 | `release_prepare` | 仅发布报告 | 等明确的制品、目标与生产授权，不触发部署 |
| 断点续推 / 恢复进度 | `resume` | 仅当前活跃蓝图约定范围 | 先用 `scripts/check.py` 核对蓝图与 Git 提交 |
| 前端页面/样式修改 | `micro`（`engineering`） | 授权项目文件 | 仅在命中前端关键词时追加 `references/frontend.md` |

## 4. 参考文件可用性

当前已交付并可直接加载：

- [核心流程约定](core.md)：任务边界、项目识别、状态恢复、证据与验证。
- 本文件：意图路由、加载边界与平台分发约定。
- [产品需求与交互设计](product.md)：需求范围、交互状态、权限、验收映射与批量上传样例。
- [技术方案与架构取舍](design.md)：架构取舍、影响面、接口与数据契约、实施顺序与确认边界。
- [PRD 模板](../assets/PRD.md)、[PLAN 模板](../assets/PLAN.md)：需求与蓝图产物模板。
- [研发、测试与交付](delivery.md)：分级验证、待激活测试、阶段门禁、受控并行、失败处理与熔断。
- [代码审查](review.md)：只读审查分级 P0~P3、报告结构、确认后消项与回归验证。
- [重构与瘦身](refactoring.md)：确定与疑似结论、引用排查、重构蓝图与受控并行。
- [性能优化与实测](performance.md)、[性能报告模板](../assets/PERF_REPORT.md)：锁定口径、原始事件、时间轴与甘特图、前后对比与优化判定。
- [发布准备与上线](release.md)、[发布报告模板](../assets/RELEASE.md)：授权与制品匹配、发布前检查、阶段状态、隔离演练与回滚边界。
- [故障与反馈维护](maintenance.md)、[复盘模板](../assets/POSTMORTEM.md)：异常处置、根因证据规则、重复反馈去重、待办回流与依赖治理。
- [需求映射与写入守卫脚本](../scripts/product.py)：`check-plan` 检查需求覆盖与关键假设，`guard-write` 拦截越界写入。
- [校验与快照脚本](../scripts/verify.py)：`classify` 判定 V1/V2/V3 与命令门禁，`gate` 检查阶段交付条件，`snapshot`/`circuit-breaker` 保留现场。
- [时间轴与对比脚本](../scripts/timeline.py)：`analyze` 计算分段/重叠/等待与甘特图，`compare` 核对口径与统计并判定优化，`report` 从原始事件生成报告。
- [发布与维护脚本](../scripts/operations.py)：`release` 校验发布准备与授权并在本地替身记录隔离演练，`intake` 将故障与反馈去重写入待办，`postmortem` 渲染复盘。
- `../scripts/scan.py`、`../scripts/check.py`、`../scripts/route.py`：只读识别、恢复与路由脚本。

后续阶段交付、当前尚未可用的参考（出现在路由结果 `unavailable_references` 中时必须明确告知未交付，不得假装已执行）：

| 参考 | 用途 | 计划阶段 |
| --- | --- | --- |
| `references/frontend.md` | 前端界面状态、可访问性与视觉回归，仅在任务涉及前端时加载 | 后续阶段 |

## 5. 加载边界

- 后端或非界面任务不加载 `references/frontend.md`；只有用户消息涉及前端、页面、样式、React、Vue 等界面关键词时才追加该参考。
- 瘦身审计中置信度为 Suspected 的文件只出现在报告里，`deletes` 恒为空，未经人工确认不得自动删除；排查前须核对反射、依赖注入、动态路由、SPI 与配置映射。
- 路由本身只读；任何写入必须落在 `allowed_writes` 或 `write_scope` 允许的范围内，并停在 `stop_position`。
- 缺少运行时、未知工具链或没有 Git 时，按 [核心流程约定](core.md) 报告状态与证据缺口，不捏造命令执行或提交记录。

## 6. 同源分发与平台适配

- 源文件只维护 `skills/product-lifecycle/` 一份。打包工具 `tools/package_skill.py` 只复制运行必需文件（忽略 `__pycache__`、`.pyc`）。
- 项目级安装位置：Codex 为 `.agents/skills/product-lifecycle/`，Claude Code 为 `.claude/skills/product-lifecycle/`，两端内容散列一致。
- 分发前先 `preview` 查看差异；目标目录存在被用户修改的文件或额外文件时拒绝覆盖（非零退出且不写入）；内容一致时报告 `up_to_date`。
- 回退时只删除与当前分发包内容一致的文件，保留用户修改过的文件与额外文件。
- 显式调用分别为 `$product-lifecycle` 与 `/product-lifecycle`；默认不修改全局配置，不增加插件依赖。

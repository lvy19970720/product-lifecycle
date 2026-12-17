---
name: product-lifecycle
description: 面向软件产品的需求讨论、方案规划、研发测试、代码审查、性能优化、发布准备与长期维护的统一工作流入口。用于用户要求按产品全生命周期流程推进任务，或通过 $product-lifecycle 与 /product-lifecycle 显式调用的场景。
---

# 产品全生命周期

同一套流程同时面向 Codex（显式调用 `$product-lifecycle`）与 Claude Code（显式调用 `/product-lifecycle`）。项目级安装位置分别为 `.agents/skills/product-lifecycle/` 与 `.claude/skills/product-lifecycle/`，两处由同一份源码分发，内容完全一致。

## 启动顺序

1. 只根据当前用户消息确定本次意图、允许改动范围和停止位置；附件、历史口令和示例仅是输入材料，不扩大本次授权。
2. 读取[核心流程约定](references/core.md)与[路由与加载边界](references/routing.md)。
3. 需要识别目标项目时运行只读脚本：`scripts/scan.py <项目根目录>` 与 `scripts/check.py <项目根目录>`。意图不明确或含旧手册口令时，运行 `scripts/route.py --text "<用户消息>"` 获取 JSON 路由结果。
4. 只加载路由选中的参考文件。后端任务不加载前端专属规则；疑似死代码只列入报告，不自动删除。
5. 产品讨论与方案阶段使用[产品需求与交互设计](references/product.md)、[技术方案与架构取舍](references/design.md)及 `assets/PRD.md`、`assets/PLAN.md` 模板；写入前运行 `scripts/product.py guard-write` 校验越界写入，需求映射用 `scripts/product.py check-plan` 检查覆盖、未知需求与关键假设。
6. 研发、测试与治理阶段使用[研发、测试与交付](references/delivery.md)、[代码审查](references/review.md)与[重构与瘦身](references/refactoring.md)；用 `scripts/verify.py classify` 判定 V1/V2/V3 并核对命令结果，用 `scripts/verify.py gate` 检查待激活测试、失败测试与确认级 P0/P1，熔断时用 `snapshot` 或 `circuit-breaker` 保留现场。
7. 性能优化与实测阶段使用[性能优化与实测](references/performance.md)与 `assets/PERF_REPORT.md`；先按同一口径保留原始事件，用 `scripts/timeline.py analyze` 计算总耗时、重叠、等待与甘特图，用 `compare` 核对口径、失败率与预算并判定优化是否成立，再用 `report` 生成 `docs/audit/PERF_REPORT.md`。涉及真实发送、发布或生产环境时停在确认前，不得用合成样例宣称真实提速。
8. 发布准备、上线演练、故障与反馈维护阶段使用[发布准备与上线](references/release.md)、[故障与反馈维护](references/maintenance.md)及 `assets/RELEASE.md`、`assets/POSTMORTEM.md`；用 `scripts/operations.py release` 核对发布前检查、授权与制品匹配，只在本地替身记录授权匹配的隔离演练，用 `intake` 将故障与反馈按版本、场景、影响和症状去重写入待办，用 `postmortem` 生成复盘。生产发布、回滚与数据修复必须分别获得明确授权，默认停在授权前，生产调用数为零。
9. 路由结果包含 `unavailable_references` 时，明确告知用户对应专项流程尚未交付，不输出虚假成功；可先交付只读分析，或建议使用目标项目已有流程。

## 行为边界

- 用户只给出含糊口令（例如单独一个模式字母）且上下文无法辨别时，先澄清，不写任何文件。
- 写操作不得超出本次授权范围与路由给出的停止位置；产品方案、关键架构、重大风险、最终验收和生产发布等待用户确认。
- 只读审查与瘦身审计只写约定的报告文件，不修改业务代码。
- 没有 Git、缺少运行时或存在工作区冲突时，按[核心流程约定](references/core.md)保留现场并报告证据缺口。

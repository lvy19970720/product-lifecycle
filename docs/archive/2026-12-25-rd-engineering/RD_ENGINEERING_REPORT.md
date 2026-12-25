# 研发工程改造提测与试点记录

## 工具改造

- 基线为 `9889ac177b53d148f7cca00aabe8cb5bb68ffd57`，57 项既有测试通过。
- `a05e0e5` 建立验收用例。实际复现了引用和计划参数缺失、空门禁通过、失败测试退出码仍为 0。
- `d4da312` 支持请求与引用分离、指定文档范围、从 Git 根恢复，以及阶段区间和工作区冲突检测。
- `cae4d21` 加入命令收据、JUnit、Playwright 和人工确认，以及快照和原始产物校验。V3 复验 60 项全部通过。
- 星洲境实际蓝图还暴露了基线之后的另一迭代同名提交。提测阶段按当前蓝图路径和版本筛选，复测识别 PPT Phase 0 待推进及工作区冲突。仓外蓝图仍应使用明确的基线和阶段提交。
- 2026-12-25 复验命令为 `python -m compileall -q skills tools tests`、`ruff check .`、`ruff format --check .`、`python tools/validate.py --legacy-root ..` 和设置 `PYTHONUTF8=1` 后的 `python -m unittest discover -s tests -q`。60 项通过，0 跳过。安装预览在两端分别发现 24 个待创建文件，0 冲突。已在独立目录安装两端副本，分别验证路由和门禁 CLI 可运行。

## 星洲境项目基线与规则试点

工作区为 `D:/todesk/桌面备份/08_工作区/副业/凯哥`。独立工作树为 `D:/Temp/stellarix-rd-39846c41`，该工作树随后切换到基线 `39657a89fff11966391adbce9d50255919ea863d`，使用 `chore/rd-rule-pilot` 分支。PPT v0.3.0 保持为项目活跃蓝图。

| 复核 | 结果 | 原始证据 |
| --- | --- | --- |
| 架构边界 | 10 项通过 | `D:/Temp/stellarix-rd-39657a89-domain.xml` |
| 视频段计划与 Worker | 26 项通过，1 项因本机 PG 不可达而跳过 | `D:/Temp/stellarix-rd-39657a89-pilot.xml` |
| 单段模型上限、Worker 轮询默认值 | 两条真实 pytest 用例的收据均通过门禁。将 happywan 上限改为 34 秒、取件间隔改为 0.07 秒的进程内反例使两条断言都失败 | `D:/Temp/stellarix-rd-junit-live.xml`、`D:/Temp/stellarix-rd-junit-receipt.json`、`D:/Temp/stellarix-rd-negative.xml` |
| 旧前端静态报告 | 11 通过、3 失败。缺少部分已清理的 UI 原语，仍用的页面类命中旧类检查 | `node web/scripts/check-ac.mjs` |
| Alembic 迁移终点 | `0166`、`agent_kernel_m4` 共两个终点 | 在 `server/` 运行 `python -X utf8 -m alembic heads` |

## 规则去向与评估

| 规则 | 试点文件、触发与检查 |
| --- | --- |
| 视频段长、分镜与交付 | `docs/engineering/video.md`。视频任务按根索引读取。复用 `test_video_segment_plan.py` 与 `test_video_route_rule.py`。 |
| Worker 轮询与端到端性能 | `docs/engineering/performance.md`。取件、质检、探测或压测任务读取。复用 `test_worker.py` 和 `bench/perf_e2e.py`。 |
| 支付与 PPT | 现行约束位于根规则第 8、9 条。PPT 还受现有活跃蓝图约束。 |

Codex 的本地 `debug prompt-input` 已检出两个专项路径。Claude Code 的两次只读核验都收到网关 `ECONNRESET`，尚缺双端迁移准出证据。隔离试点保留根规则的原文与两个迁移候选，便于恢复网关后复查。

用 `o200k_base` 对 12 个脱敏任务做离线测算。假定迁移视频和性能规则，根规则由 14,097 降至 12,237 Token，常规样本规则中位数由 15,091.5 降至 13,231.5，下降 12.3%。[原始样本与计数](RD_TOKEN_PROJECTION.json)。实际模型耗时、匿名质量评分、常规任务下降 25% 的目标尚待验证。选用现有视频和性能测试验证正反例，保留用户拍板的业务例外文本。

## 接续与回退

恢复 Claude Code 网关后核对规则按需加载，再把两个候选规则迁出根文件。对照评估使用同一模型、设置和代码快照。项目侧修复历史前端检查和迁移分叉前，应先确认各自契约与变更范围。工具各阶段已独立提交，可按依赖逆序回退。项目试点分支可独立弃用，工作目录中的既有 PPT 工作仍以其蓝图为准。

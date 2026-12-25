# AI Coding Max 工程约定

源码位于 `skills/product-lifecycle/`，仓库校验工具位于 `tools/`，测试位于 `tests/`。研发工程改造的阶段和验收契约见 [工具改造归档](docs/archive/2026-12-25-rd-engineering/REFACTOR_PLAN.md)，v3 的验收登记见 [v3 归档蓝图](docs/archive/2026-12-17-product-lifecycle-v3/ITERATION_PLAN.md)。工程闭环和分级验证见上一级提示词库的 `AGENTS.md`。

| 用途 | 在仓库根目录运行 |
| --- | --- |
| 编译检查 | `python -m compileall -q skills tools tests` |
| 全部测试 | `python -X utf8 -m unittest discover -s tests -v` |
| 局部测试示例 | `python -X utf8 -m unittest tests.test_baseline -v` |
| Lint | `ruff check .` |
| 格式检查 | `ruff format --check .` |
| 修复指定文件格式 | `ruff format <文件路径>` |
| Skill 文件、引用与测试登记检查 | `python tools/validate.py` |
| 双端接续演练（AC-13，隔离目录真实调用） | `python tests/handoff_drill.py --workdir <隔离目录> --codex-bin <codex> --claude-bin <claude> --claude-model sonnet` |
| 旧提示词来源核验（同目录布局） | `python tools/validate.py --legacy-root ..` |

开发工具在 Python 3.12 与 Ruff 上验证。Windows 运行测试时需让子进程继承 UTF-8 模式（PowerShell 下先设置 `$env:PYTHONUTF8='1'`）。仓库脚本依赖 Python 标准库。单独克隆时先运行独立结构检查，有旧库快照时再执行来源核验。当前项目入口是校验 CLI，Codex 和 Claude Code 调用的证据按蓝图对应阶段登记。

- 两端共用 `skills/product-lifecycle/` 下的源码。平台专用配置与开发测试资源留在分发目录外。
- 测试仅在临时目录或指定的隔离目录操作。部署、发送和其他外部动作使用本地替身记录。验收证据的约定见 [测试说明](tests/README.md)。
- `tests/handoff_drill.py` 只在隔离目录调用真实 Codex 与 Claude Code，日志脱敏后落盘 `tests/.evidence/ac13/`；缺少任一端实测证据时 AC-13 保持未完成，不得预填成功结果。
- 收尾审查报告写入 `docs/audit/CODE_REVIEW_REPORT.md`，P2/P3 待办沉淀到 `docs/BACKLOG.md`，蓝图和报告归档至 `docs/archive/YYYY-MM-DD-<版本或主题>/`。
- 有实现证据才移除对应的 `Pending Phase N: AC-n` 跳过标记。进度勾选、验证记录和本阶段文件一起提交。

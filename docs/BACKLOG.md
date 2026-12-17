# 演进待办池（BACKLOG.md）

承接 Phase 7 只读审查中确认的 P2/P3 改进项，不阻塞当前版本交付。

| 编号 | 级别 | 来源 | 位置 | 内容与建议 |
| --- | --- | --- | --- | --- |
| CR-09 | P2 | Phase 7 审查 | `skills/product-lifecycle/scripts/timeline.py` `compare_datasets` | 改善率恰好等于阈值时被 `<= threshold` 判为无收益；应改为仅在改善率为 0 或低于阈值时拒绝，并补边界断言。 |
| CR-10 | P2 | Phase 7 审查 | `skills/product-lifecycle/scripts/timeline.py` `analyze_timeline` / `_render_gantt` | 时间轴起点非零时甘特图仍按绝对时间定位，条块可能显示为空白；渲染前应统一减去 `origin`，并补非零起点用例。 |
| CR-11 | P2 | Phase 7 审查 | `skills/product-lifecycle/scripts/timeline.py` `_render_report` | 报告只把 `timeline.measurement_contract` 传给 `analyze_timeline`，忽略顶层合同；应合并两层合同并校验 `prepared_before_start` 等标记。 |
| CR-12 | P2 | Phase 7 审查 | `tools/package_skill.py` `compare` / `install` | 目标同名路径为目录时被当作 `create`，写入抛 `IsADirectoryError` 且可能留下半安装文件；应在比较阶段识别类型冲突并保证写入原子性或失败清理。 |
| CR-13 | P2 | Phase 7 审查 | `tools/validate.py` `validate_package` | 直接调用 Python 3.12 才提供的 `Path.is_junction()`；在文档声明的通用 Python 3 环境可能报 `AttributeError`，应使用 `getattr` 回退或明确最低版本。 |
| CR-14 | P2 | Phase 7 审查 | `tests/` | 补充少量覆盖缺口：`gate` 未激活/意外激活分支、发布 `rollback`/`data_fix` 意图与目标未批准用例、复盘证据不足/问题列表非空场景、AC-10 三轮以上样本与时间预算断言。 |

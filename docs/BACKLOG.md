# 演进待办池（BACKLOG.md）

承接 Phase 7 只读审查中确认的 P2/P3 改进项，不阻塞当前版本交付。本轮六项已全部完成并随 `de3d070` 提交。

| 编号 | 级别 | 来源 | 状态 | 位置 | 内容与建议 |
| --- | --- | --- | --- | --- | --- |
| CR-09 | P2 | Phase 7 审查 | 已完成 @ de3d070 | `skills/product-lifecycle/scripts/timeline.py` `compare_datasets` | 改善率恰好等于阈值时被 `<= threshold` 判为无收益；已改为仅拒绝改善率不大于 0 或低于阈值的情况，并补边界断言。 |
| CR-10 | P2 | Phase 7 审查 | 已完成 @ de3d070 | `skills/product-lifecycle/scripts/timeline.py` `analyze_timeline` / `_render_gantt` | 渲染前统一减去 `origin`，区间与条块均按相对起点定位，并补非零起点用例。 |
| CR-11 | P2 | Phase 7 审查 | 已完成 @ de3d070 | `skills/product-lifecycle/scripts/timeline.py` `_render_report` | 合并顶层与 `timeline.measurement_contract` 两层合同并校验 `prepared_before_start`，报告与时间轴分析共用合并结果。 |
| CR-12 | P2 | Phase 7 审查 | 已完成 @ de3d070 | `tools/package_skill.py` `compare` / `install` | 比较阶段识别文件/目录类型冲突并阻断预览与安装；写入失败时回滚已创建文件与目录，返回 `install_failed`。 |
| CR-13 | P2 | Phase 7 审查 | 已完成 @ de3d070 | `tools/validate.py` `validate_package` | 通过 `getattr` 回退检测目录联接，兼容未提供 `Path.is_junction()` 的 Python 3 环境，并补回退用例。 |
| CR-14 | P2 | Phase 7 审查 | 已完成 @ de3d070 | `tests/` | 已补充 `gate` 未激活/意外激活、发布 `rollback`/`data_fix` 与目标未批准、复盘问题列表非空、AC-10 三轮样本与时间预算断言。 |

# Phase 0 验收基线

运行 `python -m unittest discover -s tests -v`。`test_baseline.py` 检查当前可用的校验工具、测试登记和隔离输入。`test_ac01` 至 `test_ac13` 按蓝图所属阶段由 `unittest` 明确标为待激活。

后续阶段为各契约接入真实证据采集，再移除对应的 `@unittest.skip`。可直接用测试调用脚本，平台或多步骤场景可使用 `tests/.evidence/acNN.json` 和 `tests/.evidence/acNN/` 下的产物。字段由断言给出，应用输出不足时由隔离执行记录补齐。工作区摘要由采集器在动作前后读取，部署记录由本地替身产生，运行结果以进程状态为准。缺少必需证据时测试失败。不得用预填的成功结果作为真实平台或发布演练的证据。

`cases.py` 提供可重用的最小工程配置与恢复场景。`fixtures/legacy_sources.json` 记录 11 份来源文件的 SHA-256，供同目录提示词库的迁移核验。仓库独立克隆后的默认检查不读取父目录。

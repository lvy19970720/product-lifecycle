# AI 工作流性能实测报告（v2.2 手动全量加载 vs product-lifecycle 按需加载）

- 日期：2026-12-17
- 流程：agent_workflow
- 环境：Windows 10 / Python 3.12.10 / 本地隔离工作流执行器
- 结论：优化通过：改善率 81.0813%（基线中位数 0.413928s → 新版中位数 0.07831s）

> 使用说明：由 `scripts/timeline.py report` 从原始事件生成，不手工改写统计数字。合成或本地样例只能验证计算与流程，不代表生产环境的真实提速；没有可比实测时结论必须写“尚未证明提速”。

## 1. 测量口径

| 口径字段 | 值 |
| --- | --- |
| `baseline_bundle` | v2.2 legacy 11-file bundle load |
| `budget` | {"max_failure_rate": 0, "max_seconds": 5.0} |
| `data_scale` | 30 repeated task instances per sample |
| `end_event` | route_ready |
| `environment` | Windows 10 / Python 3.12.10 |
| `input` | 修复这个单点 bug，接口返回空值 |
| `name` | agent_workflow_route_task |
| `start_event` | task_received |
| `temperature` | warm |
| `version` | local-workflow-executor |

## 2. 原始证据与复算方法

- `docs/audit/perf/agent_workflow.json`：前后原始事件（3 轮 × 每轮 30 次同一路由任务）
- 时间轴来源事件 ID：after-1-e1, after-1-e2

复算命令：

```text
python skills/product-lifecycle/scripts/timeline.py compare --input <原始对比输入.json>
python skills/product-lifecycle/scripts/timeline.py report --input <报告输入.json> --output <报告.md>
```

## 3. 时间轴与甘特图

- 时间轴有效性：有效
- 总耗时（终点减起点）：0.07831s
- 等待区（合并区间）：0s
- 并行重叠：无
- 来源事件 ID：after-1-e1, after-1-e2

时间轴（起点为 0s，总耗时 0.07831s；每个字符约 0.001958s；█ 工作，░ 等待）

| 事件 | 区间 | 类型 | 甘特图 |
| --- | --- | --- | --- |
| load_entry_and_references | 0–0.010523s | work | `█████···································` |
| resolve_route | 0.010523–0.07831s | work | `·····███████████████████████████████████` |

## 4. 前后对比与统计

| 数据集 | 样本数 | 有效成功轮次 | 失败率 | 成功轮次中位数 | 失败轮次 |
| --- | --- | --- | --- | --- | --- |
| before | 3 | 3 | 0.0 | 0.413928s | 无 |
| after | 3 | 3 | 0.0 | 0.07831s | 无 |

- 口径一致：是
- 改善率：81.0813%
- 优化结论：判定优化成功
- 无效原因：无
- 拒绝原因：无

### 逐轮样本

| 数据集 | run_id | 温度 | 耗时 | 正确性 | 来源事件 ID |
| --- | --- | --- | --- | --- | --- |
| before | before-1 | warm | 0.681845s | 正确 | before-1-e1, before-1-e2 |
| before | before-2 | warm | 0.375642s | 正确 | before-2-e1, before-2-e2 |
| before | before-3 | warm | 0.413928s | 正确 | before-3-e1, before-3-e2 |
| after | after-1 | warm | 0.07831s | 正确 | after-1-e1, after-1-e2 |
| after | after-2 | warm | 0.148882s | 正确 | after-2-e1, after-2-e2 |
| after | after-3 | warm | 0.065788s | 正确 | after-3-e1, after-3-e2 |

## 5. 失败轮次、副作用与边界

失败轮次：
- 无

外部副作用：
- 无（未发生真实发送、发布或外部写入）

## 6. 局限与未验证项

- 仅测量本地文档加载、上下文解析/场景匹配与按需路由解析，不包含模型推理、平台启动和网络耗时。
- 温度口径为 warm：文档在样本起始阶段读入内存，随后重复执行同一任务 30 次以放大上下文处理差异；不含首次冷盘读取。
- 基线为父目录 v2.2 的 11 份存量文档全量加载，新版为入口文件加路由选中参考的按需加载；数字仅代表本机本次隔离样例。
- 无真实发送、发布或外部写入，副作用为本地临时文件。

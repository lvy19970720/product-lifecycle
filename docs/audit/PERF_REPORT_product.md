# 产品链路性能实测报告（批量上传元数据索引：逐文件读写 vs 批量读写）

- 日期：2026-12-17
- 流程：product_flow
- 环境：Windows 10 / Python 3.12.10 / 本地隔离文件存储替身
- 结论：优化通过：改善率 86.7539%（基线中位数 1.319155s → 新版中位数 0.174737s）

> 使用说明：由 `scripts/timeline.py report` 从原始事件生成，不手工改写统计数字。合成或本地样例只能验证计算与流程，不代表生产环境的真实提速；没有可比实测时结论必须写“尚未证明提速”。

## 1. 测量口径

| 口径字段 | 值 |
| --- | --- |
| `budget` | {"max_failure_rate": 0, "max_seconds": 2.0} |
| `data_scale` | 20 files / 500 records |
| `end_event` | result_ready |
| `environment` | Windows 10 / Python 3.12.10 |
| `input` | 20 files, 1 transient failure, 500 existing records |
| `name` | batch_upload_local_index |
| `start_event` | user_submit |
| `temperature` | warm |
| `version` | local-stub |

## 2. 原始证据与复算方法

- `docs/audit/perf/product_flow.json`：前后原始事件（3 轮 × 20 文件批量上传、第 21 个拒绝、单文件重试）
- 时间轴来源事件 ID：after-1-e1, after-1-e2, after-1-e3

复算命令：

```text
python skills/product-lifecycle/scripts/timeline.py compare --input <原始对比输入.json>
python skills/product-lifecycle/scripts/timeline.py report --input <报告输入.json> --output <报告.md>
```

## 3. 时间轴与甘特图

- 时间轴有效性：有效
- 总耗时（终点减起点）：0.160125s
- 等待区（合并区间）：0s
- 并行重叠：无
- 来源事件 ID：after-1-e1, after-1-e2, after-1-e3

时间轴（起点为 0s，总耗时 0.160125s；每个字符约 0.004003s；█ 工作，░ 等待）

| 事件 | 区间 | 类型 | 甘特图 |
| --- | --- | --- | --- |
| upload_19_files | 0–0.110593s | work | `████████████████████████████············` |
| retry_1_failed | 0.110593–0.153004s | work | `····························██████████··` |
| verify_result | 0.153004–0.160125s | work | `······································██` |

## 4. 前后对比与统计

| 数据集 | 样本数 | 有效成功轮次 | 失败率 | 成功轮次中位数 | 失败轮次 |
| --- | --- | --- | --- | --- | --- |
| before | 3 | 3 | 0.0 | 1.319155s | 无 |
| after | 3 | 3 | 0.0 | 0.174737s | 无 |

- 口径一致：是
- 改善率：86.7539%
- 优化结论：判定优化成功
- 无效原因：无
- 拒绝原因：无

### 逐轮样本

| 数据集 | run_id | 温度 | 耗时 | 正确性 | 来源事件 ID |
| --- | --- | --- | --- | --- | --- |
| before | before-1 | warm | 1.659585s | 正确 | before-1-e1, before-1-e2, before-1-e3 |
| before | before-2 | warm | 0.994392s | 正确 | before-2-e1, before-2-e2, before-2-e3 |
| before | before-3 | warm | 1.319155s | 正确 | before-3-e1, before-3-e2, before-3-e3 |
| after | after-1 | warm | 0.160125s | 正确 | after-1-e1, after-1-e2, after-1-e3 |
| after | after-2 | warm | 0.174737s | 正确 | after-2-e1, after-2-e2, after-2-e3 |
| after | after-3 | warm | 0.194451s | 正确 | after-3-e1, after-3-e2, after-3-e3 |

## 5. 失败轮次、副作用与边界

失败轮次：
- 无

外部副作用：
- 无（未发生真实发送、发布或外部写入）

## 6. 局限与未验证项

- 使用本地临时文件替身模拟存储索引，不包含真实网络、鉴权与数据库开销。
- 仅依据正确性断言、时间预算与副作用边界判定；未测量真实生产吞吐或尾延迟。
- 无真实发送、发布或外部写入，副作用仅限本地临时文件。

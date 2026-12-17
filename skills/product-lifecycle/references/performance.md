# 性能优化与实测

本流程对应两类容易混淆的对象：**AI 工作流耗时**与**产品运行链路性能**。先锁定测量口径，再采集原始事件、复测对比、判断收益并交付可复算报告。任务边界、证据与分级验证服从[核心流程约定](core.md)；允许写入与停止位置服从[路由与加载边界](routing.md)。

## 1. 两类测量对象

| 维度 | AI 工作流 | 产品运行链路 |
| --- | --- | --- |
| 起点 | 收到任务并开始处理 | 真实用户首个动作 |
| 终点 | 交付可验收结果或到达约定待确认点 | 约定结果可用；涉及发送、付款或发布时止于确认前 |
| 主指标 | 端到端耗时、重复读取、工具调用、纯等待、人工往返、任务完成率 | 按业务选择延迟、吞吐、错误率、资源占用与正确性 |
| 优化手段 | 合并重复读取、按依赖并行独立操作、用完成信号替代固定等待 | 先定位影响总耗时的瓶颈，再评估索引、批处理、缓存、并发或资源加载 |
| 保护条件 | 不跳过验证、不提前准备任务数据、不隐藏人工等待或失败重试 | 同一输入、结果与授权边界，检查资源预算、重复写入与业务副作用 |

- 业务目标、预算上限、是否允许并发或引入依赖需要人确认；实现细节与测量执行可在已授权范围内连续推进。
- 涉及生产环境、真实发送、真实发布或外部账号时先停在授权点；默认在隔离环境或本地替身上测量。
- 返回路由中 `unavailable_references` 非空时不得假装已执行，只能交付只读分析并说明缺口。

## 2. 锁定测量口径

开始采集前先写入 `measurement_contract`，前后两组必须完全一致：

| 字段 | 要求 |
| --- | --- |
| `start_event` / `end_event` | 明确的起点与终点事件名称，禁止边测边改 |
| `temperature` | `cold` 或 `warm`；同一对比内不得混用，前后样本保持一致 |
| `input` / `data_scale` | 固定输入、数据规模与构造方式 |
| `environment` / `version` | 环境标识、被测版本或提交；脱敏后保留可比较标识 |
| `budget` | 时间、内存、CPU、失败率等资源预算；可选 |
| `allowed_side_effects` | 允许的副作用列表；默认空列表，表示不得有发送或外部写入 |
| `prepared_before_start` | 是否提前准备业务数据；真实对比必须为 false |

- 冷启动不得提前预热或预选数据；确实取不到真实起点时只标为局部计时，不宣称端到端结论。
- 人工等待单独列为等待事件并保留在总览中，不隐藏人工往返。
- 同一输入、结果与授权边界；若优化改变了业务语义，先回到[产品需求与交互设计](product.md)与[技术方案与架构取舍](design.md)确认。

## 3. 原始事件契约

每轮样本是一个 JSON 对象，保留原始事件，不预先汇总：

```json
{
  "run_id": "before-1",
  "temperature": "cold",
  "correct": true,
  "elapsed_seconds": 8.0,
  "events": [
    {"id": "e-a", "name": "A", "start": 0, "end": 4, "kind": "work", "status": "ok"},
    {"id": "e-b", "name": "B", "start": 1, "end": 6, "kind": "work", "status": "ok"},
    {"id": "e-c", "name": "C", "start": 6, "end": 8, "kind": "wait", "status": "ok"}
  ],
  "resources": {"peak_memory_mb": 64, "cpu_seconds": 0.2},
  "side_effects": []
}
```

- `id` 唯一，`name` 为事件或分段名，`start`/`end` 使用单调时钟换算为相对起点的秒数，`end >= start`。
- `kind` 区分 `work` 与 `wait`/`human_wait`/`idle`；等待区在甘特图中单独标识。
- 单机耗时采用单调时钟；并行区间按时间轴计算，总耗时以最晚终点减最早起点为准，不用各分段相加替代。
- 每轮保留 `run_id`、事件、结果、失败原因、资源与副作用；失败轮次不得删除。`correct` 为布尔值；提供 `elapsed_seconds` 时必须与事件推导的总耗时一致。
- `side_effects` 记录发送、通知、发布等外部动作；默认一律视为异常。

## 4. 时间轴、重叠与等待

使用 [timeline.py](../scripts/timeline.py) 的 `analyze` 子命令：

```text
python skills/product-lifecycle/scripts/timeline.py analyze --input run.json
```

输出包含 `valid`、`problems`、`segments`、`total_seconds`、`overlaps`、`overlap_seconds`、`waits`、`wait_seconds`、`gantt` 与 `source_event_ids`。固定样例 A 在 0–4 秒、B 在 1–6 秒、C 在 6–8 秒时，总耗时为 8 秒、A/B 重叠为 3 秒，甘特图区分工作与等待并标注来源事件 ID。

## 5. 前后对比与优化判定

准备对比输入 JSON：

```json
{
  "flow": "batch_upload_local",
  "baseline": {"measurement_contract": {}, "samples": []},
  "updated": {"measurement_contract": {}, "samples": []},
  "allowed_side_effects": [],
  "min_improvement_percent": 0
}
```

运行：

```text
python skills/product-lifecycle/scripts/timeline.py compare --input comparison.json
```

判定规则：

1. **口径一致**：两组 `measurement_contract` 必须完全相等；每组至少 2 轮样本、`run_id` 唯一、事件非空。
2. **不发布提升百分比**：缺少起点/终点、起点前已做业务准备、混用冷热样本、口径不一致、样本不足、结果错误或基线中位数为 0 时，`comparison_valid` 为 `false` 且 `improvement_percent` 为 `null`。
3. **统计口径**：失败率 = 失败轮次 / 总轮次；耗时中位数只取 `correct` 为 true 的成功轮次；失败原因与失败轮次完整保留。
4. **改善率**：`(基线中位数 − 新版中位数) / 基线中位数 × 100`。改善不足阈值或为 0 时结论为无收益，不判定优化成功。
5. **正确性与边界保护**：新版存在错误结果、失败率上升、超出时间/内存/CPU/网络等资源预算，或出现未允许的外部副作用（如真实发送、发布、外部写入）时，`optimization_accepted` 必须为 `false`。
6. **样本建议**：真实对比建议每组至少 3 轮，展示逐轮值、中位数、失败率和异常原因；样本少时不推断尾延迟，不挑最快一轮。达到目标、预算耗尽或连续两轮改善不足约定阈值时停止；出现业务回归或危险副作用立即停止。

## 6. 交付报告与停止条件

用 `report` 从原始事件生成 `docs/audit/PERF_REPORT.md`：

```text
python skills/product-lifecycle/scripts/timeline.py report --input perf-input.json --output docs/audit/PERF_REPORT.md
```

报告模板见 [PERF_REPORT 模板](../assets/PERF_REPORT.md)，必须包含：

- 测量口径、环境、起止事件与版本标识；脱敏后保留原始事件文件位置与复算命令。
- 秒级时间轴、并行重叠、等待区与甘特图，甘特图可追溯到来源事件 ID。
- 前后对比的逐轮值、中位数、失败率、改善率或“不发布提升百分比”的原因。
- 失败轮次、异常原因、资源预算核对与外部副作用记录。
- 结论区分“尚未证明提速”“无收益”“优化未通过”“优化通过”，不得用最快一轮或口头描述代替统计。

交付后停在报告验收点：由使用者确认测量是否符合实际等待体验。没有可比实测或环境受限时，明确列出未验证项，不宣称已经加速或已经上线监控。

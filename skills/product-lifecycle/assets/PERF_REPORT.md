# {{title}}

- 日期：{{date}}
- 流程：{{flow}}
- 环境：{{environment}}
- 结论：{{conclusion}}

> 使用说明：由 `scripts/timeline.py report` 从原始事件生成，不手工改写统计数字。合成或本地样例只能验证计算与流程，不代表生产环境的真实提速；没有可比实测时结论必须写“尚未证明提速”。

## 1. 测量口径

{{contract_table}}

## 2. 原始证据与复算方法

{{raw_evidence}}

复算命令：

```text
python skills/product-lifecycle/scripts/timeline.py compare --input <原始对比输入.json>
python skills/product-lifecycle/scripts/timeline.py report --input <报告输入.json> --output <报告.md>
```

## 3. 时间轴与甘特图

{{timeline_section}}

## 4. 前后对比与统计

{{comparison_section}}

## 5. 失败轮次、副作用与边界

{{failures_section}}

## 6. 局限与未验证项

{{limitations}}

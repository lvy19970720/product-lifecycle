#!/usr/bin/env python3
"""Analyze measured timelines, compare before/after runs, and render reports.

`analyze` validates one run's raw events and derives segments, total elapsed
time, overlaps, waits and a Markdown Gantt chart. `compare` validates two
same-contract datasets, computes median/failure statistics and only accepts an
optimization when correctness, resource budgets and side-effect boundaries all
hold. `report` renders a de-identified Markdown report from the raw events.
All commands are read-only unless `report --output` writes the requested file.
"""

import argparse
import json
import math
import statistics
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TEMPLATE = SKILL_ROOT / "assets" / "PERF_REPORT.md"
WAIT_KINDS = {"wait", "human_wait", "idle"}
PREPARATION_KINDS = {"preparation", "prep", "preload"}
BUDGET_RESOURCES = {
    "max_peak_memory_mb": "peak_memory_mb",
    "max_memory_mb": "peak_memory_mb",
    "max_cpu_seconds": "cpu_seconds",
    "max_disk_bytes": "disk_bytes",
    "max_network_bytes": "network_bytes",
}
CONTRACT_REQUIRED_FIELDS = ("start_event", "end_event", "temperature", "input")
GANTT_WIDTH = 40


def _add(items, value):
    if value and value not in items:
        items.append(value)


def _is_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _clean_number(value):
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    rounded = round(float(value), 6)
    if rounded.is_integer():
        return int(rounded)
    return rounded


def _normalize_effect(effect):
    if isinstance(effect, str):
        return effect.strip()
    if isinstance(effect, dict):
        return json.dumps(effect, ensure_ascii=False, sort_keys=True)
    return json.dumps(effect, ensure_ascii=False, sort_keys=True)


def _render_gantt(events, total, origin=None):
    if not events or total is None or total <= 0:
        return "（无法生成甘特图：时间轴不完整或总耗时不大于 0）"
    if origin is None:
        origin = min(event["start"] for event in events)
    lines = [
        (
            f"时间轴（起点为 0s，总耗时 {_clean_number(total)}s；"
            f"每个字符约 {_clean_number(total / GANTT_WIDTH)}s；█ 工作，░ 等待）"
        ),
        "",
        "| 事件 | 区间 | 类型 | 甘特图 |",
        "| --- | --- | --- | --- |",
    ]
    for event in sorted(
        events, key=lambda item: (item["start"], item["end"], item["name"])
    ):
        start = event["start"] - origin
        end = event["end"] - origin
        left = max(0, min(GANTT_WIDTH, round(start / total * GANTT_WIDTH)))
        right = max(0, min(GANTT_WIDTH, round(end / total * GANTT_WIDTH)))
        if right <= left:
            right = min(GANTT_WIDTH, left + 1)
        fill = "░" if event["kind"] in WAIT_KINDS else "█"
        bar = "·" * left + fill * (right - left) + "·" * (GANTT_WIDTH - right)
        lines.append(
            f"| {event['name']} | {_clean_number(start)}–"
            f"{_clean_number(end)}s | {event['kind']} | `{bar}` |"
        )
    return "\n".join(lines)


def analyze_timeline(sample, contract=None):
    """Validate and analyze one sample's events."""
    if not isinstance(sample, dict):
        raise TypeError("sample must be a JSON object")
    problems = []
    if sample.get("prepared_before_start") is True:
        _add(problems, "prepared_before_start")
    if isinstance(contract, dict) and contract.get("prepared_before_start") is True:
        _add(problems, "prepared_before_start")

    events = sample.get("events")
    if not isinstance(events, list) or not events:
        return {
            "valid": False,
            "problems": ["missing_events"],
            "segments": {},
            "total_seconds": None,
            "overlaps": [],
            "overlap_seconds": {},
            "wait_seconds": 0,
            "waits": [],
            "gantt": _render_gantt([], None),
            "source_event_ids": [],
        }

    normalized = []
    segments = {}
    source_ids = []
    seen_ids = set()
    seen_names = set()
    for index, raw in enumerate(events):
        if not isinstance(raw, dict):
            _add(problems, "invalid_event")
            continue
        event_id = raw.get("id")
        if not isinstance(event_id, str) or not event_id.strip():
            _add(problems, "missing_event_id")
        elif event_id in seen_ids:
            _add(problems, "duplicate_event_id")
        else:
            seen_ids.add(event_id)
            source_ids.append(event_id)

        name = raw.get("name")
        if not isinstance(name, str) or not name.strip():
            _add(problems, "missing_event_name")
            name = (
                event_id
                if isinstance(event_id, str) and event_id.strip()
                else f"event-{index}"
            )
        if name in seen_names:
            _add(problems, "duplicate_segment_name")
        else:
            seen_names.add(name)

        start = raw.get("start")
        end = raw.get("end")
        start_ok = _is_number(start)
        end_ok = _is_number(end)
        if not start_ok:
            _add(problems, "missing_start")
        if not end_ok:
            _add(problems, "missing_end")
        if start_ok and end_ok and end < start:
            _add(problems, "end_before_start")
        kind = raw.get("kind", "work")
        if not isinstance(kind, str) or not kind.strip():
            kind = "work"
        if (
            raw.get("prepared_before_start") is True
            or raw.get("before_start") is True
            or kind in PREPARATION_KINDS
        ):
            _add(problems, "prepared_before_start")

        if start_ok and end_ok and end >= start and name not in segments:
            segments[name] = [_clean_number(start), _clean_number(end)]
        if start_ok and end_ok and end >= start:
            normalized.append(
                {
                    "id": event_id if isinstance(event_id, str) else f"event-{index}",
                    "name": name,
                    "start": float(start),
                    "end": float(end),
                    "kind": kind,
                    "status": raw.get("status", "ok"),
                }
            )

    valid = not problems
    total = None
    overlaps = []
    overlap_seconds = {}
    waits = []
    wait_seconds = 0
    gantt = _render_gantt([], None)
    if valid and normalized:
        origin = min(event["start"] for event in normalized)
        finish = max(event["end"] for event in normalized)
        total = _clean_number(finish - origin)
        for first_index, first in enumerate(normalized):
            for second in normalized[first_index + 1 :]:
                overlap = min(first["end"], second["end"]) - max(
                    first["start"], second["start"]
                )
                if overlap <= 0:
                    continue
                seconds = _clean_number(overlap)
                overlaps.append(
                    {"a": first["name"], "b": second["name"], "seconds": seconds}
                )
                overlap_seconds[f"{first['name']}|{second['name']}"] = seconds
        wait_intervals = []
        for event in normalized:
            if event["kind"] not in WAIT_KINDS:
                continue
            duration = event["end"] - event["start"]
            waits.append(
                {
                    "id": event["id"],
                    "name": event["name"],
                    "start": _clean_number(event["start"] - origin),
                    "end": _clean_number(event["end"] - origin),
                    "duration_seconds": _clean_number(duration),
                }
            )
            wait_intervals.append((event["start"], event["end"]))
        if wait_intervals:
            wait_intervals.sort()
            merged = [list(wait_intervals[0])]
            for start, end in wait_intervals[1:]:
                if start <= merged[-1][1]:
                    merged[-1][1] = max(merged[-1][1], end)
                else:
                    merged.append([start, end])
            wait_seconds = _clean_number(sum(end - start for start, end in merged))
        gantt = _render_gantt(normalized, finish - origin, origin)

    return {
        "valid": valid,
        "problems": problems,
        "segments": segments,
        "total_seconds": total,
        "overlaps": overlaps,
        "overlap_seconds": overlap_seconds,
        "wait_seconds": wait_seconds,
        "waits": waits,
        "gantt": gantt,
        "source_event_ids": source_ids,
    }


def _validate_contract(contract):
    problems = []
    if not isinstance(contract, dict):
        return ["invalid_measurement_contract"]
    for field in CONTRACT_REQUIRED_FIELDS:
        value = contract.get(field)
        if not isinstance(value, str) or not value.strip():
            return ["incomplete_measurement_contract"]
    if contract.get("temperature") not in {"cold", "warm"}:
        _add(problems, "invalid_measurement_contract")
    return problems


def analyze_dataset(dataset):
    """Validate one before/after dataset and compute its statistics."""
    problems = []
    if not isinstance(dataset, dict):
        raise TypeError("dataset must be a JSON object")
    contract = dataset.get("measurement_contract")
    contract_problems = _validate_contract(contract)
    problems.extend(contract_problems)
    samples = dataset.get("samples")
    if not isinstance(samples, list) or not samples:
        return {
            "valid": False,
            "problems": _unique(problems + ["missing_samples"]),
            "measurement_contract": contract if isinstance(contract, dict) else {},
            "samples": [],
            "sample_count": 0,
            "successful_count": 0,
            "failed_run_ids": [],
            "failure_rate": None,
            "median_seconds": None,
            "source_event_ids": [],
            "external_side_effects": [],
        }

    expected_temperature = (
        contract.get("temperature") if isinstance(contract, dict) else None
    )
    seen_run_ids = set()
    seen_temperatures = set()
    normalized_samples = []
    side_effects = []
    source_event_ids = []
    for index, sample in enumerate(samples):
        if not isinstance(sample, dict):
            _add(problems, "invalid_sample")
            continue
        run_id = sample.get("run_id")
        if not isinstance(run_id, str) or not run_id.strip():
            _add(problems, "missing_run_id")
            run_id = f"run-{index}"
        elif run_id in seen_run_ids:
            _add(problems, "duplicate_run_id")
        else:
            seen_run_ids.add(run_id)

        timeline = analyze_timeline(sample, contract)
        problems.extend(timeline["problems"])
        source_event_ids.extend(timeline["source_event_ids"])

        temperature = sample.get("temperature", expected_temperature)
        if temperature not in {"cold", "warm"}:
            _add(problems, "invalid_temperature")
        else:
            seen_temperatures.add(temperature)
            if (
                expected_temperature in {"cold", "warm"}
                and temperature != expected_temperature
            ):
                _add(problems, "mixed_cold_and_warm")

        correct = sample.get("correct")
        if not isinstance(correct, bool):
            _add(problems, "invalid_correctness")
            correct = False

        supplied_elapsed = sample.get("elapsed_seconds")
        derived_elapsed = timeline["total_seconds"]
        if supplied_elapsed is not None:
            if not _is_number(supplied_elapsed) or supplied_elapsed < 0:
                _add(problems, "invalid_elapsed_seconds")
                supplied_elapsed = None
            elif (
                derived_elapsed is not None
                and abs(float(supplied_elapsed) - float(derived_elapsed)) > 1e-6
            ):
                _add(problems, "elapsed_mismatch")
        elapsed = derived_elapsed if derived_elapsed is not None else supplied_elapsed

        resources = sample.get("resources", {})
        if not isinstance(resources, dict):
            _add(problems, "invalid_resources")
            resources = {}
        raw_effects = sample.get("side_effects", [])
        if not isinstance(raw_effects, list):
            _add(problems, "invalid_side_effects")
            raw_effects = []
        for effect in raw_effects:
            normalized_effect = _normalize_effect(effect)
            side_effects.append(
                {
                    "dataset": "updated",
                    "run_id": run_id,
                    "effect": normalized_effect,
                }
            )

        normalized_samples.append(
            {
                "run_id": run_id,
                "temperature": temperature,
                "correct": correct,
                "elapsed_seconds": elapsed,
                "events": sample.get("events", []),
                "resources": resources,
                "side_effects": raw_effects,
                "failure_reason": sample.get("failure_reason"),
            }
        )

    if len(seen_temperatures) > 1:
        _add(problems, "mixed_cold_and_warm")

    failure_ids = [
        sample["run_id"] for sample in normalized_samples if not sample["correct"]
    ]
    successful = [
        sample["elapsed_seconds"]
        for sample in normalized_samples
        if sample["correct"] and sample["elapsed_seconds"] is not None
    ]
    count = len(normalized_samples)
    failure_rate = (len(failure_ids) / count) if count else None
    median_seconds = statistics.median(successful) if successful else None

    return {
        "valid": not problems,
        "problems": _unique(problems),
        "measurement_contract": dict(contract) if isinstance(contract, dict) else {},
        "samples": normalized_samples,
        "sample_count": count,
        "successful_count": len(successful),
        "failed_run_ids": failure_ids,
        "failure_rate": failure_rate,
        "median_seconds": median_seconds,
        "source_event_ids": _unique(source_event_ids),
        "external_side_effects": side_effects,
    }


def _unique(items):
    result = []
    for item in items:
        if item not in result:
            result.append(item)
    return result


def _check_budget(dataset, budget):
    rejections = []
    if not isinstance(budget, dict) or not budget:
        return rejections
    if dataset["failure_rate"] is not None:
        max_failure_rate = budget.get("max_failure_rate")
        if _is_number(max_failure_rate) and dataset["failure_rate"] > max_failure_rate:
            _add(rejections, "failure_rate_over_budget")
    max_seconds = budget.get("max_seconds")
    for sample in dataset["samples"]:
        elapsed = sample["elapsed_seconds"]
        if _is_number(max_seconds) and elapsed is not None and elapsed > max_seconds:
            _add(rejections, "exceeds_time_budget")
        resources = sample["resources"]
        for budget_key, resource_key in BUDGET_RESOURCES.items():
            limit = budget.get(budget_key)
            actual = resources.get(resource_key)
            if _is_number(limit) and _is_number(actual) and actual > limit:
                _add(rejections, f"exceeds_{resource_key}_budget")
    return rejections


def compare_datasets(payload):
    """Compare baseline and updated datasets under one measurement contract."""
    if not isinstance(payload, dict):
        raise TypeError("comparison input must be a JSON object")
    if "baseline" not in payload or "updated" not in payload:
        raise ValueError("comparison input must contain baseline and updated")

    baseline = analyze_dataset(payload["baseline"])
    updated = analyze_dataset(payload["updated"])
    # Side effects are labelled by dataset when raised from analyze_dataset.
    for effect in baseline["external_side_effects"]:
        effect["dataset"] = "baseline"
    baseline_contract = payload["baseline"].get("measurement_contract")
    updated_contract = payload["updated"].get("measurement_contract")

    reasons = []
    if not isinstance(baseline_contract, dict) or not isinstance(
        updated_contract, dict
    ):
        _add(reasons, "invalid_measurement_contract")
    elif baseline_contract != updated_contract:
        _add(reasons, "measurement_contract_mismatch")
    for problem in baseline["problems"] + updated["problems"]:
        _add(reasons, problem)
    for dataset in (baseline, updated):
        if dataset["sample_count"] < 2:
            _add(reasons, "insufficient_samples")
        if dataset["median_seconds"] is None:
            _add(reasons, "no_successful_samples")
        elif dataset["median_seconds"] <= 0:
            _add(
                reasons,
                "baseline_median_zero"
                if dataset is baseline
                else "updated_median_zero",
            )

    comparison_valid = not reasons
    improvement_percent = None
    if comparison_valid:
        improvement_percent = round(
            (baseline["median_seconds"] - updated["median_seconds"])
            / baseline["median_seconds"]
            * 100,
            4,
        )

    rejection_reasons = list(reasons)
    contract = updated["measurement_contract"]
    budget = (
        payload.get("resource_budget")
        or payload.get("budget")
        or contract.get("resource_budget")
        or contract.get("budget")
        or {}
    )
    if not isinstance(budget, dict):
        _add(rejection_reasons, "invalid_budget")
        budget = {}

    side_effects = baseline["external_side_effects"] + updated["external_side_effects"]
    allowed_raw = payload.get(
        "allowed_side_effects", contract.get("allowed_side_effects", [])
    )
    if not isinstance(allowed_raw, list):
        _add(rejection_reasons, "invalid_allowed_side_effects")
        allowed = set()
    else:
        allowed = {_normalize_effect(item) for item in allowed_raw}
    for entry in side_effects:
        if entry["effect"] not in allowed:
            _add(rejection_reasons, "unexpected_side_effect")

    if comparison_valid:
        incorrect_updated = [
            sample["run_id"] for sample in updated["samples"] if not sample["correct"]
        ]
        if incorrect_updated:
            _add(rejection_reasons, "updated_result_incorrect")
        if (
            baseline["failure_rate"] is not None
            and updated["failure_rate"] is not None
            and updated["failure_rate"] > baseline["failure_rate"]
        ):
            _add(rejection_reasons, "failure_rate_regression")
        for rejection in _check_budget(updated, budget):
            _add(rejection_reasons, rejection)
        threshold = payload.get(
            "min_improvement_percent", contract.get("min_improvement_percent", 0)
        )
        if not _is_number(threshold) or threshold < 0:
            _add(rejection_reasons, "invalid_min_improvement_percent")
            threshold = 0
        if (
            improvement_percent is None
            or improvement_percent <= 0
            or improvement_percent < threshold
        ):
            _add(rejection_reasons, "no_improvement")

    optimization_accepted = comparison_valid and not rejection_reasons
    return {
        "flow": payload.get("flow"),
        "comparison_valid": comparison_valid,
        "reasons": _unique(reasons),
        "improvement_percent": improvement_percent,
        "optimization_accepted": optimization_accepted,
        "rejection_reasons": _unique(rejection_reasons),
        "min_improvement_percent": payload.get(
            "min_improvement_percent", contract.get("min_improvement_percent", 0)
        ),
        "budget": budget,
        "baseline": baseline,
        "updated": updated,
        "external_side_effects": side_effects,
    }


def _contract_table(contract):
    if not isinstance(contract, dict) or not contract:
        return "（未提供测量口径）"
    lines = [
        "| 口径字段 | 值 |",
        "| --- | --- |",
    ]
    for key in sorted(contract):
        value = contract[key]
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False, sort_keys=True)
        lines.append(f"| `{key}` | {value} |")
    return "\n".join(lines)


def _merge_contracts(*contracts):
    merged = {}
    for contract in contracts:
        if isinstance(contract, dict):
            merged.update(contract)
    for contract in contracts:
        if isinstance(contract, dict) and contract.get("prepared_before_start") is True:
            merged["prepared_before_start"] = True
    return merged


def _timeline_section(timeline, contract=None):
    if not timeline or not timeline.get("events"):
        return "（未提供时间轴样本）"
    analysis = analyze_timeline(timeline, contract)
    source_ids = timeline.get("source_event_ids") or [
        event.get("id")
        for event in timeline.get("events", [])
        if isinstance(event, dict)
    ]
    lines = [
        f"- 时间轴有效性：{'有效' if analysis['valid'] else '无效'}",
        f"- 总耗时（终点减起点）：{analysis['total_seconds']}s",
        f"- 等待区（合并区间）：{analysis['wait_seconds']}s",
        "- 并行重叠："
        + (
            "、".join(
                f"{item['a']} × {item['b']} = {item['seconds']}s"
                for item in analysis["overlaps"]
            )
            or "无"
        ),
        f"- 来源事件 ID：{', '.join(str(item) for item in source_ids if item) or '无'}",
        "",
        analysis["gantt"],
    ]
    if analysis["waits"]:
        lines.append("")
        lines.append("| 等待事件 | 区间 | 时长 |")
        lines.append("| --- | --- | --- |")
        for wait in analysis["waits"]:
            lines.append(
                f"| {wait['name']} | {wait['start']}–{wait['end']}s | "
                f"{wait['duration_seconds']}s |"
            )
    if analysis["problems"]:
        lines.append("")
        lines.append("时间轴问题：" + ", ".join(analysis["problems"]))
    return "\n".join(lines)


def _dataset_rows(dataset):
    rows = [
        "| 数据集 | 样本数 | 有效成功轮次 | 失败率 | 成功轮次中位数 | 失败轮次 |",
        "| --- | --- | --- | --- | --- | --- |",
        (
            f"| before | {dataset['baseline']['sample_count']} | "
            f"{dataset['baseline']['successful_count']} | "
            f"{dataset['baseline']['failure_rate']} | "
            f"{dataset['baseline']['median_seconds']}s | "
            f"{', '.join(dataset['baseline']['failed_run_ids']) or '无'} |"
        ),
        (
            f"| after | {dataset['updated']['sample_count']} | "
            f"{dataset['updated']['successful_count']} | "
            f"{dataset['updated']['failure_rate']} | "
            f"{dataset['updated']['median_seconds']}s | "
            f"{', '.join(dataset['updated']['failed_run_ids']) or '无'} |"
        ),
    ]
    return "\n".join(rows)


def _round_rows(comparison):
    lines = [
        "| 数据集 | run_id | 温度 | 耗时 | 正确性 | 来源事件 ID |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for label, dataset in (
        ("before", comparison["baseline"]),
        ("after", comparison["updated"]),
    ):
        for sample in dataset["samples"]:
            event_ids = ", ".join(
                event.get("id", "")
                for event in sample["events"]
                if isinstance(event, dict)
            )
            lines.append(
                f"| {label} | {sample['run_id']} | {sample['temperature']} | "
                f"{sample['elapsed_seconds']}s | "
                f"{'正确' if sample['correct'] else '错误'} | {event_ids or '无'} |"
            )
    return "\n".join(lines)


def _comparison_section(comparison):
    if not comparison:
        return "（本次仅分析时间轴，未提供前后对比数据）"
    lines = [
        _dataset_rows(comparison),
        "",
        f"- 口径一致：{'是' if comparison['comparison_valid'] else '否'}",
        "- 改善率："
        + (
            f"{comparison['improvement_percent']}%"
            if comparison["improvement_percent"] is not None
            else "不发布（口径不一致、样本不足、结果错误或基线为零）"
        ),
        f"- 优化结论：{'判定优化成功' if comparison['optimization_accepted'] else '不得判为优化成功'}",
        f"- 无效原因：{', '.join(comparison['reasons']) or '无'}",
        f"- 拒绝原因：{', '.join(comparison['rejection_reasons']) or '无'}",
        "",
        "### 逐轮样本",
        "",
        _round_rows(comparison),
    ]
    return "\n".join(lines)


def _failures_section(comparison):
    if not comparison:
        return "（未提供前后对比数据）"
    lines = []
    failed = []
    for label, dataset in (
        ("before", comparison["baseline"]),
        ("after", comparison["updated"]),
    ):
        for sample in dataset["samples"]:
            if not sample["correct"]:
                reason = sample.get("failure_reason") or "未提供失败原因"
                failed.append(f"- {label} / {sample['run_id']}：{reason}")
    lines.append("失败轮次：")
    if failed:
        lines.extend(failed)
    else:
        lines.append("- 无")
    lines.append("")
    lines.append("外部副作用：")
    if comparison["external_side_effects"]:
        for entry in comparison["external_side_effects"]:
            lines.append(
                f"- {entry['dataset']} / {entry['run_id']}：`{entry['effect']}`"
            )
    else:
        lines.append("- 无（未发生真实发送、发布或外部写入）")
    return "\n".join(lines)


def _conclusion(comparison, timeline):
    if comparison is not None:
        if not comparison["comparison_valid"]:
            return (
                "对比无效（" + ", ".join(comparison["reasons"]) + "），不发布提升百分比"
            )
        if comparison["optimization_accepted"]:
            return (
                f"优化通过：改善率 {comparison['improvement_percent']}%"
                f"（基线中位数 {comparison['baseline']['median_seconds']}s → "
                f"新版中位数 {comparison['updated']['median_seconds']}s）"
            )
        return (
            "优化未通过："
            + ", ".join(comparison["rejection_reasons"])
            + "，不得发布为优化成功"
        )
    if timeline and timeline.get("valid") is False:
        return "时间轴无效：" + ", ".join(timeline.get("problems", []))
    return "时间轴分析有效；本报告仅包含时间轴计算，不含前后提速结论"


def _render_report(template, payload):
    timeline = payload.get("timeline")
    if timeline is None:
        comparison_probe = None
        if "baseline" in payload and "updated" in payload:
            comparison_probe = compare_datasets(payload)
            for dataset_key in ("updated", "baseline"):
                for sample in comparison_probe[dataset_key]["samples"]:
                    if sample["correct"]:
                        timeline = {
                            "id": sample["run_id"],
                            "events": sample["events"],
                            "measurement_contract": comparison_probe[dataset_key][
                                "measurement_contract"
                            ],
                        }
                        break
                if timeline is not None:
                    break
        comparison = comparison_probe
    else:
        comparison = (
            compare_datasets(payload)
            if "baseline" in payload and "updated" in payload
            else None
        )

    timeline_contract = _merge_contracts(
        payload.get("measurement_contract"),
        timeline.get("measurement_contract") if isinstance(timeline, dict) else None,
    )
    timeline_analysis = None
    if timeline is not None:
        timeline_analysis = analyze_timeline(timeline, timeline_contract)
        timeline_analysis["events"] = timeline.get("events", [])
        timeline_analysis["source_event_ids"] = [
            event.get("id")
            for event in timeline.get("events", [])
            if isinstance(event, dict) and event.get("id")
        ]
    title = payload.get("title") or "性能实测报告"
    contract = payload.get("measurement_contract")
    if contract is None and comparison is not None:
        contract = comparison["updated"]["measurement_contract"]
    raw_paths = payload.get("raw_evidence_paths") or []
    raw_lines = []
    for item in raw_paths:
        if isinstance(item, dict):
            raw_lines.append(
                f"- `{item.get('path', '')}`：{item.get('description', '原始事件')}"
            )
        else:
            raw_lines.append(f"- `{item}`")
    if not raw_lines:
        raw_lines.append("- 未登记额外原始证据文件；请保留采集输入与命令记录以便复算")
    if timeline_analysis and timeline_analysis.get("source_event_ids"):
        raw_lines.append(
            "- 时间轴来源事件 ID："
            + ", ".join(str(item) for item in timeline_analysis["source_event_ids"])
        )
    limitations = payload.get("limitations") or []
    if not limitations:
        limitations = ["本次未记录额外限制；结论仅适用于上述口径、环境与样本。"]
    substitutions = {
        "{{title}}": title,
        "{{date}}": str(payload.get("date", "")),
        "{{flow}}": str(payload.get("flow") or (comparison or {}).get("flow") or ""),
        "{{environment}}": str(payload.get("environment", "")),
        "{{contract_table}}": _contract_table(contract),
        "{{conclusion}}": _conclusion(comparison, timeline_analysis),
        "{{raw_evidence}}": "\n".join(raw_lines),
        "{{timeline_section}}": _timeline_section(timeline, timeline_contract),
        "{{comparison_section}}": _comparison_section(comparison),
        "{{failures_section}}": _failures_section(comparison),
        "{{limitations}}": "\n".join(f"- {item}" for item in limitations),
    }
    rendered = template
    for placeholder, value in substitutions.items():
        rendered = rendered.replace(placeholder, value)
    return rendered, comparison, timeline_analysis


def _load_json(path, label):
    if not path.is_file():
        raise ValueError(f"{label} not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _dump(result):
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2, sort_keys=True)
    sys.stdout.write("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    analyze_parser = commands.add_parser(
        "analyze", help="Analyze one run's raw events and render a Gantt timeline"
    )
    analyze_parser.add_argument("--input", type=Path, required=True, help="Run JSON")

    compare_parser = commands.add_parser(
        "compare", help="Compare baseline and updated datasets"
    )
    compare_parser.add_argument(
        "--input", type=Path, required=True, help="Comparison input JSON"
    )

    report_parser = commands.add_parser(
        "report", help="Render a Markdown performance report from raw events"
    )
    report_parser.add_argument(
        "--input", type=Path, required=True, help="Report input JSON"
    )
    report_parser.add_argument(
        "--template", type=Path, default=DEFAULT_TEMPLATE, help="Report template"
    )
    report_parser.add_argument("--output", type=Path, help="Markdown output path")

    args = parser.parse_args(argv)
    try:
        if args.command == "analyze":
            sample = _load_json(args.input, "run input")
            result = analyze_timeline(sample, sample.get("measurement_contract"))
        elif args.command == "compare":
            result = compare_datasets(_load_json(args.input, "comparison input"))
        else:
            if not args.template.is_file():
                raise ValueError(f"report template not found: {args.template}")
            template = args.template.read_text(encoding="utf-8")
            report, comparison, timeline = _render_report(
                template, _load_json(args.input, "report input")
            )
            if args.output is not None:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(report, encoding="utf-8")
                result = {
                    "output": str(args.output),
                    "report_source_event_ids": (
                        timeline.get("source_event_ids", []) if timeline else []
                    ),
                    "comparison": (
                        {
                            "comparison_valid": comparison["comparison_valid"],
                            "improvement_percent": comparison["improvement_percent"],
                            "optimization_accepted": comparison[
                                "optimization_accepted"
                            ],
                            "rejection_reasons": comparison["rejection_reasons"],
                        }
                        if comparison
                        else None
                    ),
                    "timeline_valid": timeline.get("valid") if timeline else None,
                }
            else:
                sys.stdout.write(report)
                return 0
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        parser.exit(2, f"ERROR: {exc}\n")
    _dump(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

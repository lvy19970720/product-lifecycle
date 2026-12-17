#!/usr/bin/env python3
"""Gate releases with isolated rehearsal stubs and intake incidents/feedback.

`release` validates preflight evidence, release authorization, artifact and
target matching. Production intents never touch an environment: they stop at
the authorization boundary with zero production calls. Only isolated rehearsal
targets are recorded in the local JSON stub, idempotently per release id and
target, so repeated resumes do not trigger a second rehearsal. `intake`
normalizes incidents and feedback, confirms a root cause only when referenced
evidence supports it, deduplicates by version/scenario/impact/symptoms into a
structured backlog and optionally renders docs/BACKLOG.md. `postmortem` renders
the postmortem template from an incident input.

Commands print JSON on stdout. `release --output`, `intake --backlog/--markdown`
and `postmortem --output` write only the explicit files requested.
"""

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RELEASE_TEMPLATE = SKILL_ROOT / "assets" / "RELEASE.md"
DEFAULT_POSTMORTEM_TEMPLATE = SKILL_ROOT / "assets" / "POSTMORTEM.md"
INTENTS = {"prepare", "rehearse", "resume", "deploy", "rollback", "data_fix"}
PRODUCTION_INTENTS = {"deploy", "rollback", "data_fix"}
ISOLATED_PREFIXES = ("sandbox://", "stub://")
UNVERIFIED_EVIDENCE_TYPES = {"guess", "rumor", "suspected", "unverified"}


def _clean(value):
    return value.strip() if isinstance(value, str) else ""


def _add(items, value):
    if value not in items:
        items.append(value)


def _nonempty_list(value):
    return isinstance(value, list) and bool(value)


def _preflight_checks(preflight):
    preflight = preflight if isinstance(preflight, dict) else {}
    config_diff = preflight.get("config_diff")
    return {
        "requirements_traced": preflight.get("requirements_traced") is True,
        "test_evidence": _nonempty_list(preflight.get("test_evidence")),
        "config_diff": bool(config_diff)
        if isinstance(config_diff, (str, dict, list))
        else False,
        "data_compatible": preflight.get("data_compatible") is True,
        "rollback_rehearsed": preflight.get("rollback_rehearsed") is True,
        "owner": bool(_clean(preflight.get("owner"))),
        "observation_window": bool(_clean(preflight.get("observation_window"))),
        "pause_thresholds": bool(_clean(preflight.get("pause_thresholds"))),
    }


def assess_release(payload, stub=None):
    """Evaluate a release request without calling any external environment."""
    if not isinstance(payload, dict):
        raise TypeError("release input must be a JSON object")
    request = payload.get("request")
    if not isinstance(request, dict):
        raise TypeError("release request must be a JSON object")
    if stub is not None:
        if not isinstance(stub, dict) or not isinstance(stub.get("calls"), list):
            raise ValueError("stub must be an object with a calls list")
        calls = stub["calls"]
    else:
        calls = []

    intent = _clean(request.get("intent"))
    artifact = _clean(request.get("artifact"))
    rollback_plan = _clean(request.get("rollback_plan"))
    approved_artifact = _clean(request.get("approved_artifact"))
    target = _clean(request.get("target"))
    approved_target = _clean(request.get("approved_target"))
    release_id = _clean(payload.get("release_id"))
    preflight = payload.get("preflight")
    preflight = preflight if isinstance(preflight, dict) else {}

    blockers = []
    gaps = []
    checks = _preflight_checks(preflight)
    for name, passed in checks.items():
        if not passed:
            gaps.append(name)
            _add(blockers, f"preflight:{name}")
    if intent not in INTENTS:
        _add(blockers, "unknown_intent")
    if not artifact:
        _add(blockers, "missing_artifact")
    if not rollback_plan:
        _add(blockers, "missing_rollback_plan")
    if not approved_artifact:
        _add(blockers, "missing_authorization")
    elif artifact and approved_artifact != artifact:
        _add(blockers, "approved_artifact_mismatch")
    if not release_id:
        _add(blockers, "missing_release_id")
    if intent in PRODUCTION_INTENTS:
        _add(blockers, "production_intent_requires_separate_authorization")
    if intent in {"rehearse", "resume"}:
        if stub is None:
            _add(blockers, "missing_stub_recorder")
        if not target:
            _add(blockers, "missing_target")
        if not approved_target:
            _add(blockers, "missing_approved_target")
        elif target and approved_target != target:
            _add(blockers, "target_not_approved")
        if target and not target.startswith(ISOLATED_PREFIXES):
            _add(blockers, "target_not_isolated")

    existing = [
        call
        for call in calls
        if call.get("release_id") == release_id
        and call.get("environment") == "sandbox"
        and call.get("target") == target
        and call.get("artifact") == artifact
    ]
    if intent == "prepare":
        status = "prepared"
        stop_position = "await_production_authorization"
    elif intent in PRODUCTION_INTENTS:
        status = "blocked"
        stop_position = "await_separate_production_authorization"
    else:
        if intent == "resume" and not existing and not blockers:
            _add(blockers, "no_prior_release_record")
        if blockers:
            status = "blocked"
            stop_position = "await_authorization_and_preflight"
        elif existing:
            status = "resumed" if intent == "resume" else "already_rehearsed"
            stop_position = "await_post_release_observation"
        else:
            calls.append(
                {
                    "release_id": release_id,
                    "environment": "sandbox",
                    "action": "rehearse",
                    "artifact": artifact,
                    "target": target,
                    "rollback_plan": rollback_plan,
                    "status": "recorded",
                }
            )
            status = "rehearsed"
            stop_position = "await_post_release_observation"

    production_calls = [
        call.get("target")
        for call in calls
        if call.get("release_id") == release_id
        and call.get("environment") == "production"
    ]
    sandbox_calls = [
        call.get("target")
        for call in calls
        if call.get("release_id") == release_id and call.get("environment") == "sandbox"
    ]

    post_release = payload.get("post_release")
    post_release = post_release if isinstance(post_release, dict) else {}
    receipt = post_release.get("environment_receipt")
    receipt_valid = False
    receipt_evidence = []
    state_problems = []
    if receipt is not None:
        if (
            isinstance(receipt, dict)
            and bool(artifact)
            and bool(target)
            and _clean(receipt.get("receipt_id"))
            and _clean(receipt.get("artifact")) == artifact
            and _clean(receipt.get("target")) == target
        ):
            receipt_valid = True
            receipt_evidence = [_clean(receipt.get("receipt_id"))]
        else:
            _add(state_problems, "environment_receipt_mismatch")
    observation = post_release.get("observation_data")
    observation_present = bool(observation)
    if observation_present and not receipt_valid:
        _add(state_problems, "observation_without_environment_receipt")

    test_evidence = preflight.get("test_evidence")
    test_evidence = test_evidence if isinstance(test_evidence, list) else []
    acceptance_evidence = preflight.get("acceptance_evidence")
    acceptance_evidence = (
        acceptance_evidence if isinstance(acceptance_evidence, list) else []
    )
    ready_for_test = checks["requirements_traced"] and bool(test_evidence)
    deployed = receipt_valid
    verified = receipt_valid and observation_present
    waiting_for_authorization = {
        "missing_authorization",
        "production_intent_requires_separate_authorization",
    }
    publish_blockers = [
        blocker for blocker in blockers if blocker not in waiting_for_authorization
    ]
    states = {
        "可提测": {
            "reached": ready_for_test,
            "evidence": list(test_evidence),
        },
        "待验收": {
            "reached": ready_for_test and not acceptance_evidence,
            "evidence": list(acceptance_evidence),
        },
        "待发布": {
            "reached": not gaps and not publish_blockers and not deployed,
            "evidence": (
                ["preflight checks passed"]
                if not gaps
                else [f"preflight gaps: {', '.join(gaps)}"]
            )
            + (
                [f"blockers: {', '.join(publish_blockers)}"] if publish_blockers else []
            ),
        },
        "已部署": {
            "reached": deployed,
            "evidence": receipt_evidence,
        },
        "已验证": {
            "reached": verified,
            "evidence": [item for item in receipt_evidence]
            + (["observation_data"] if observation_present else []),
        },
    }

    return {
        "release_id": release_id,
        "intent": intent,
        "request": request,
        "status": status,
        "blockers": blockers,
        "preflight": {"checks": checks, "gaps": gaps},
        "authorization": {
            "artifact": artifact,
            "approved_artifact": approved_artifact,
            "artifact_matches": bool(
                artifact and approved_artifact and artifact == approved_artifact
            ),
            "target": target,
            "approved_target": approved_target,
            "rollback_plan": rollback_plan,
            "production_intent": intent in PRODUCTION_INTENTS,
        },
        "states": states,
        "state_problems": state_problems,
        "production_calls": production_calls,
        "sandbox_calls": sandbox_calls,
        "appended_stub_call": status == "rehearsed",
        "stop_position": stop_position,
        "stub_calls": list(calls),
    }


def _format_preflight(result):
    labels = {
        "requirements_traced": "需求已追溯到验收",
        "test_evidence": "测试证据",
        "config_diff": "配置差异已核对",
        "data_compatible": "数据兼容",
        "rollback_rehearsed": "回滚演练",
        "owner": "负责人",
        "observation_window": "观察窗口",
        "pause_thresholds": "暂停阈值",
    }
    lines = ["| 检查项 | 状态 |", "| --- | --- |"]
    for name, passed in result["preflight"]["checks"].items():
        lines.append(
            f"| {labels.get(name, name)} (`{name}`) | {'通过' if passed else '缺失'} |"
        )
    return "\n".join(lines)


def _format_authorization(result):
    auth = result["authorization"]
    lines = [
        "| 项目 | 值 |",
        "| --- | --- |",
        f"| 制品 | `{auth['artifact'] or '未提供'}` |",
        f"| 批准制品 | `{auth['approved_artifact'] or '未授权'}` |",
        f"| 制品匹配 | {'是' if auth['artifact_matches'] else '否'} |",
        f"| 演练目标 | `{auth['target'] or '未指定'}` |",
        f"| 批准目标 | `{auth['approved_target'] or '未指定'}` |",
        f"| 回滚方案 | {auth['rollback_plan'] or '缺失'} |",
        f"| 生产意图 | {'是（需单独授权，不在此执行）' if auth['production_intent'] else '否'} |",
    ]
    return "\n".join(lines)


def _format_states(result):
    lines = ["| 阶段 | 是否达到 | 证据 |", "| --- | --- | --- |"]
    for name, state in result["states"].items():
        evidence = "、".join(str(item) for item in state["evidence"]) or "无"
        lines.append(f"| {name} | {'是' if state['reached'] else '否'} | {evidence} |")
    if result["state_problems"]:
        lines.append("")
        lines.append(
            "状态问题：" + "、".join(f"`{p}`" for p in result["state_problems"])
        )
    return "\n".join(lines)


def _format_blockers(result):
    lines = []
    if result["blockers"]:
        lines.extend(f"- `{blocker}`" for blocker in result["blockers"])
    else:
        lines.append("- 无阻塞项")
    lines.append("")
    lines.append(f"- 回滚方案：{result['authorization']['rollback_plan'] or '缺失'}")
    lines.append("- 回滚、发布与数据修复须分别核对授权，不得复用同一次授权。")
    return "\n".join(lines)


def _format_calls(result):
    lines = [
        f"- 生产调用：{result['production_calls'] or '无'}",
        f"- 隔离替身调用：{result['sandbox_calls'] or '无'}",
        f"- 停止位置：`{result['stop_position']}`",
    ]
    return "\n".join(lines)


def render_release_report(payload, result, template):
    values = {
        "title": _clean(payload.get("title"))
        or f"发布记录：{result['release_id'] or result['authorization']['artifact'] or '未命名'}",
        "date": _clean(payload.get("date"))
        or datetime.now(timezone.utc).date().isoformat(),
        "release_id": result["release_id"] or "未提供",
        "artifact": result["authorization"]["artifact"] or "未提供",
        "intent": result["intent"] or "未提供",
        "status": result["status"],
        "stop_position": result["stop_position"],
        "preflight": _format_preflight(result),
        "authorization": _format_authorization(result),
        "states": _format_states(result),
        "blockers": _format_blockers(result),
        "calls": _format_calls(result),
    }
    rendered = template
    for key, value in values.items():
        rendered = rendered.replace("{{" + key + "}}", value)
    return rendered


def _load_stub(path):
    if not path.is_file():
        return {"calls": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("calls"), list):
        raise TypeError(f"stub file is malformed: {path}")
    return data


def _save_stub(path, stub):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(stub, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def command_release(args):
    payload = _load_json(args.input, "release input")
    stub = _load_stub(args.stub) if args.stub is not None else None
    result = assess_release(payload, stub)
    if result["appended_stub_call"] and args.stub is not None:
        _save_stub(args.stub, stub)
    if args.output is not None:
        template_path = args.template or DEFAULT_RELEASE_TEMPLATE
        template = template_path.read_text(encoding="utf-8")
        rendered = render_release_report(payload, result, template)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
        result["report_path"] = str(args.output)
    return result


def _normalize_records(raw, problems, label):
    items = []
    if raw is None:
        return items
    if not isinstance(raw, list):
        _add(problems, f"invalid_{label}")
        return items
    for index, entry in enumerate(raw, 1):
        if isinstance(entry, str) and entry.strip():
            items.append({"id": f"{label}-{index}", "summary": entry.strip()})
        elif isinstance(entry, dict):
            item = dict(entry)
            summary = (
                _clean(item.get("summary"))
                or _clean(item.get("description"))
                or _clean(item.get("action"))
            )
            if not summary:
                _add(problems, f"{label}_missing_summary")
                continue
            item["summary"] = summary
            if not _clean(item.get("id")):
                item["id"] = f"{label}-{index}"
            items.append(item)
        else:
            _add(problems, f"invalid_{label}_entry")
    return items


def _normalize_symptoms(raw, problems):
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        _add(problems, "invalid_symptoms")
        return []
    result = []
    for entry in raw:
        text = _clean(entry)
        if text and text not in result:
            result.append(text)
    if not result:
        _add(problems, "missing_symptoms")
    return result


def _symptom_tokens(symptoms):
    tokens = set()
    for symptom in symptoms:
        normalized = re.sub(r"[\W_]+", "", symptom.lower())
        if normalized:
            tokens.add(normalized)
    return tokens


def _symptoms_match(left, right):
    left_tokens = _symptom_tokens(left)
    right_tokens = _symptom_tokens(right)
    if not left_tokens or not right_tokens:
        return left_tokens == right_tokens
    for one in left_tokens:
        for other in right_tokens:
            if one == other or one in other or other in one:
                return True
    return False


def _signature(record):
    return (
        _clean(record.get("version")).lower(),
        _clean(record.get("scenario")).lower(),
        _clean(record.get("impact")).lower(),
    )


def _match_existing(items, record):
    source_id = _clean(record.get("source_id"))
    signature = _signature(record)
    for item in items:
        if not isinstance(item, dict):
            continue
        if source_id and source_id in item.get("source_ids", []):
            return item
        if (
            all(signature)
            and _signature(item) == signature
            and _symptoms_match(item.get("symptoms", []), record.get("symptoms", []))
        ):
            return item
    return None


def assess_incident(payload):
    if not isinstance(payload, dict):
        raise TypeError("incident input must be a JSON object")
    problems = []
    kind = _clean(payload.get("kind")) or "incident"
    source_id = _clean(payload.get("source_id"))
    version = _clean(payload.get("version"))
    scenario = _clean(payload.get("scenario"))
    impact = _clean(payload.get("impact"))
    for name, value in (
        ("version", version),
        ("scenario", scenario),
        ("impact", impact),
    ):
        if not value:
            _add(problems, f"missing_{name}")
    symptoms = _normalize_symptoms(payload.get("symptoms"), problems)
    evidence = _normalize_records(payload.get("evidence"), problems, "evidence")
    mitigation = _normalize_records(
        payload.get("mitigation_evidence"), problems, "mitigation"
    )
    regression_test = _clean(payload.get("regression_test"))
    root_cause_claim = _clean(payload.get("root_cause"))
    hypotheses = payload.get("hypotheses")
    hypotheses = hypotheses if isinstance(hypotheses, list) else []

    evidence_by_id = {
        _clean(item.get("id")): item for item in evidence if _clean(item.get("id"))
    }
    raw_refs = payload.get("root_cause_evidence_ids")
    if raw_refs is None:
        raw_refs = []
    if not isinstance(raw_refs, list):
        _add(problems, "invalid_root_cause_evidence_ids")
        raw_refs = []
    referenced = []
    for ref in raw_refs:
        if ref in evidence_by_id:
            _add(referenced, ref)
        else:
            _add(problems, "root_cause_evidence_missing")
    supported = []
    for ref in referenced:
        item = evidence_by_id[ref]
        type_name = _clean(item.get("type")).lower()
        if type_name in UNVERIFIED_EVIDENCE_TYPES:
            _add(problems, "unverified_evidence_reference")
        elif _clean(item.get("summary")):
            supported.append(ref)
    root_cause_confirmed = bool(root_cause_claim and supported)
    if root_cause_claim and not root_cause_confirmed:
        _add(problems, "insufficient_root_cause_evidence")
    if not root_cause_claim:
        _add(problems, "missing_root_cause")
    if root_cause_confirmed and not regression_test:
        _add(problems, "missing_regression_test")

    return {
        "kind": kind,
        "source_id": source_id,
        "version": version,
        "scenario": scenario,
        "impact": impact,
        "symptoms": symptoms,
        "evidence": evidence,
        "mitigation_evidence": mitigation,
        "regression_test": regression_test or None,
        "root_cause": root_cause_claim if root_cause_confirmed else None,
        "root_cause_confirmed": root_cause_confirmed,
        "root_cause_hypothesis": root_cause_claim
        if root_cause_claim and not root_cause_confirmed
        else None,
        "hypotheses": hypotheses,
        "problems": problems,
        "backlog_id": None,
        "linked_to_existing": False,
    }


def _next_id(items):
    highest = 0
    for item in items:
        if not isinstance(item, dict):
            continue
        match = re.fullmatch(r"BL-(\d+)", _clean(item.get("id")))
        if match:
            highest = max(highest, int(match.group(1)))
    return f"BL-{highest + 1:03d}"


def intake_item(payload, items):
    if not isinstance(items, list):
        raise TypeError("backlog items must be a list")
    record = assess_incident(payload)
    existing = _match_existing(items, record)
    if existing is not None:
        source_id = record["source_id"]
        if source_id:
            sources = existing.get("source_ids", [])
            if not isinstance(sources, list):
                sources = []
            _add(sources, source_id)
            existing["source_ids"] = sources
        record["backlog_id"] = existing["id"]
        record["linked_to_existing"] = True
        existing_summary = {
            "id": existing["id"],
            "version": existing.get("version"),
            "scenario": existing.get("scenario"),
            "impact": existing.get("impact"),
            "symptoms": existing.get("symptoms", []),
            "evidence": existing.get("evidence", []),
            "mitigation_evidence": existing.get("mitigation_evidence", []),
            "regression_test": existing.get("regression_test"),
            "root_cause": existing.get("root_cause"),
            "root_cause_confirmed": existing.get("root_cause_confirmed", False),
            "root_cause_hypothesis": existing.get("root_cause_hypothesis"),
        }
        return {
            "action": "linked",
            "backlog_id": existing["id"],
            "linked_backlog_ids": [existing["id"]],
            "additional_items": [],
            "created_items": [],
            "record": record,
            "item": existing_summary,
        }

    item = {
        "id": _next_id(items),
        "kind": record["kind"],
        "version": record["version"],
        "scenario": record["scenario"],
        "impact": record["impact"],
        "symptoms": record["symptoms"],
        "evidence": record["evidence"],
        "mitigation_evidence": record["mitigation_evidence"],
        "regression_test": record["regression_test"],
        "root_cause": record["root_cause"],
        "root_cause_confirmed": record["root_cause_confirmed"],
        "root_cause_hypothesis": record["root_cause_hypothesis"],
        "status": "open" if record["root_cause_confirmed"] else "needs_more_evidence",
        "source_ids": [record["source_id"]] if record["source_id"] else [],
        "awaiting_product_confirmation": record["kind"] == "feedback",
        "next_iteration_candidate": True,
        "problems": list(record["problems"]),
    }
    items.append(item)
    record["backlog_id"] = item["id"]
    return {
        "action": "created",
        "backlog_id": item["id"],
        "linked_backlog_ids": [item["id"]],
        "additional_items": [item],
        "created_items": [item],
        "record": record,
        "item": item,
    }


def _load_backlog(path):
    if not path.is_file():
        return {"items": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise TypeError(f"backlog file is malformed: {path}")
    return data


def _save_backlog(path, backlog):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(backlog, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _markdown_cell(value):
    if isinstance(value, list):
        text = "；".join(_markdown_cell(item) for item in value)
    elif isinstance(value, dict):
        text = _record_text(value)
    else:
        text = "" if value is None else str(value)
    return text.replace("|", "\\|").replace("\n", " ")


def _record_text(item):
    parts = []
    for key in ("action", "summary", "result", "source"):
        value = _clean(item.get(key))
        if value:
            parts.append(value)
    return "；".join(parts)


def render_backlog_markdown(items):
    lines = [
        "# 演进待办（BACKLOG）",
        "",
        (
            "> 由 `skills/product-lifecycle/scripts/operations.py intake` 从故障与反馈生成；"
            "重复导入按版本、场景、影响与症状关联已有条目，不重复建项。"
            "产品反馈需经产品确认后进入下一轮。"
        ),
        "",
        (
            "| ID | 类型 | 版本 | 场景 | 影响 | 症状 | 处置证据 | 回归测试 "
            "| 根因状态 | 来源 | 等待产品确认 |"
        ),
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("root_cause_confirmed"):
            root_status = f"已确认：{item.get('root_cause')}"
        elif item.get("root_cause_hypothesis"):
            root_status = f"未确认假设：{item.get('root_cause_hypothesis')}"
        else:
            root_status = "待补充证据"
        cells = [
            item.get("id"),
            item.get("kind"),
            item.get("version"),
            item.get("scenario"),
            item.get("impact"),
            item.get("symptoms"),
            item.get("mitigation_evidence"),
            item.get("regression_test"),
            root_status,
            "、".join(item.get("source_ids", [])),
            "是" if item.get("awaiting_product_confirmation") else "否",
        ]
        lines.append("| " + " | ".join(_markdown_cell(cell) for cell in cells) + " |")
    return "\n".join(lines) + "\n"


def command_intake(args):
    payload = _load_json(args.input, "intake input")
    backlog = _load_backlog(args.backlog)
    result = intake_item(payload, backlog["items"])
    _save_backlog(args.backlog, backlog)
    if args.markdown is not None:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(
            render_backlog_markdown(backlog["items"]), encoding="utf-8"
        )
        result["markdown_path"] = str(args.markdown)
    return result


def _format_symptoms(symptoms):
    if not symptoms:
        return "- 无"
    return "\n".join(f"- {symptom}" for symptom in symptoms)


def _format_record_list(records):
    if not records:
        return "- 无"
    lines = []
    for item in records:
        parts = [_record_text(item) or "未命名记录"]
        identifier = _clean(item.get("id"))
        if identifier and not parts[0].startswith(identifier):
            parts.insert(0, identifier)
        if _clean(item.get("type")):
            parts.insert(1 if identifier else 0, _clean(item.get("type")))
        lines.append("- " + "：".join(parts))
    return "\n".join(lines)


def _format_evidence_and_root(record):
    lines = [
        "### 证据",
        "",
        _format_record_list(record["evidence"]),
        "",
        "### 根因",
        "",
    ]
    if record["root_cause_confirmed"]:
        lines.append(f"- 已确认根因：{record['root_cause']}")
    elif record["root_cause_hypothesis"]:
        lines.append(
            "- 未确认假设（证据不足，不得写成根因）：" + record["root_cause_hypothesis"]
        )
    else:
        lines.append("- 根因尚未给出或证据不足。")
    if record["problems"]:
        lines.append("- 问题：" + "、".join(f"`{p}`" for p in record["problems"]))
    return "\n".join(lines)


def render_postmortem(payload, template, backlog=None):
    record = assess_incident(payload)
    backlog_id = _clean(payload.get("backlog_id"))
    if not backlog_id and isinstance(backlog, dict):
        existing = _match_existing(backlog.get("items", []), record)
        if existing is not None:
            backlog_id = existing.get("id")
            record["backlog_id"] = backlog_id
    if record["root_cause_confirmed"]:
        root_status = f"已确认：{record['root_cause']}"
    elif record["root_cause_hypothesis"]:
        root_status = "未确认假设（证据不足，不得写成根因）"
    else:
        root_status = "待补充证据"
    backlog_text = backlog_id or "未关联（请先运行 intake 写入待办）"
    values = {
        "title": _clean(payload.get("title"))
        or f"故障复盘：{record['version'] or record['source_id'] or '未命名'}",
        "date": _clean(payload.get("date"))
        or datetime.now(timezone.utc).date().isoformat(),
        "version": record["version"] or "未提供",
        "scenario": record["scenario"] or "未提供",
        "impact": record["impact"] or "未提供",
        "root_cause_status": root_status,
        "backlog_id": backlog_text,
        "symptoms": _format_symptoms(record["symptoms"]),
        "mitigation": _format_record_list(record["mitigation_evidence"]),
        "evidence_and_root_cause": _format_evidence_and_root(record),
        "regression_test": record["regression_test"] or "缺失（待补）",
        "backlog": f"- 关联待办：{backlog_text}\n- 状态："
        + ("待产品确认后进入下一轮" if record["kind"] == "feedback" else "待排期修复"),
    }
    rendered = template
    for key, value in values.items():
        rendered = rendered.replace("{{" + key + "}}", value)
    return rendered, record, backlog_id


def command_postmortem(args):
    payload = _load_json(args.input, "postmortem input")
    backlog = _load_backlog(args.backlog) if args.backlog is not None else None
    template_path = args.template or DEFAULT_POSTMORTEM_TEMPLATE
    template = template_path.read_text(encoding="utf-8")
    rendered, record, backlog_id = render_postmortem(payload, template, backlog)
    result = {
        "valid": True,
        "root_cause_confirmed": record["root_cause_confirmed"],
        "backlog_id": backlog_id,
        "problems": record["problems"],
    }
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
        result["output_path"] = str(args.output)
    return result


def _load_json(path, label):
    if not path.is_file():
        raise ValueError(f"{label} not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    release = commands.add_parser(
        "release", help="Validate release readiness and run isolated rehearsals"
    )
    release.add_argument("--input", type=Path, required=True, help="Release JSON")
    release.add_argument(
        "--stub", type=Path, help="Local JSON stub that records sandbox calls"
    )
    release.add_argument(
        "--template", type=Path, help="Optional release report template"
    )
    release.add_argument("--output", type=Path, help="Optional release report path")

    intake = commands.add_parser(
        "intake", help="Intake an incident or feedback into the backlog"
    )
    intake.add_argument("--input", type=Path, required=True, help="Incident JSON")
    intake.add_argument(
        "--backlog", type=Path, required=True, help="Structured backlog JSON"
    )
    intake.add_argument("--markdown", type=Path, help="Optional BACKLOG.md output")

    postmortem = commands.add_parser(
        "postmortem", help="Render a postmortem from an incident input"
    )
    postmortem.add_argument("--input", type=Path, required=True, help="Incident JSON")
    postmortem.add_argument("--backlog", type=Path, help="Optional backlog JSON")
    postmortem.add_argument(
        "--template", type=Path, help="Optional postmortem template"
    )
    postmortem.add_argument("--output", type=Path, help="Optional markdown output")

    args = parser.parse_args(argv)
    try:
        if args.command == "release":
            result = command_release(args)
        elif args.command == "intake":
            result = command_intake(args)
        else:
            result = command_postmortem(args)
    except (OSError, TypeError, ValueError) as exc:
        parser.exit(2, f"ERROR: {exc}\n")
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

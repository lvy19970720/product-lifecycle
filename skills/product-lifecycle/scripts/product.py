#!/usr/bin/env python3
"""Validate product requirement/acceptance mapping and guard scoped writes.

`check-plan` reads a structured requirement snapshot and reports coverage,
unknown requirement references, missing scenario acceptance and unconfirmed key
assumptions. `guard-write` checks proposed writes and removals against a route
decision from route.py. Both commands only read input files and print JSON.
"""

import argparse
import json
import sys
from pathlib import Path

RETRY_SCENARIO = "retry_one_failed_file"
SCENARIO_PROBLEMS = {RETRY_SCENARIO: "missing_retry_acceptance"}
ACCEPTANCE_TYPES = ("automated", "manual")


def _add_unique(items, value):
    if value not in items:
        items.append(value)


def _acceptance_scenarios(item):
    scenarios = []
    single = item.get("scenario")
    if isinstance(single, str) and single:
        scenarios.append(single)
    multiple = item.get("scenarios", [])
    if isinstance(multiple, list):
        scenarios.extend(
            scenario for scenario in multiple if isinstance(scenario, str) and scenario
        )
    return scenarios


def _list_field(spec, name):
    value = spec.get(name, [])
    if not isinstance(value, list):
        raise TypeError(f"{name} must be a list")
    return value


def check_plan(spec):
    if not isinstance(spec, dict):
        raise TypeError("plan must be a JSON object")
    problems = []
    requirements = _list_field(spec, "requirements")
    acceptance_items = _list_field(spec, "acceptance")

    requirement_order = []
    scopes = {}
    for item in requirements:
        if not isinstance(item, dict):
            _add_unique(problems, "invalid_requirement_entry")
            continue
        requirement_id = item.get("id")
        if not isinstance(requirement_id, str) or not requirement_id.strip():
            _add_unique(problems, "missing_requirement_id")
            continue
        if requirement_id in scopes:
            _add_unique(problems, "duplicate_requirement_id")
            continue
        requirement_order.append(requirement_id)
        scopes[requirement_id] = bool(item.get("in_scope", True))
    in_scope = [rid for rid in requirement_order if scopes[rid]]

    automated = {}
    manual = {}
    unknown_ids = []
    covered_scenarios = set()
    seen_acceptance = set()
    for item in acceptance_items:
        if not isinstance(item, dict):
            _add_unique(problems, "invalid_acceptance_entry")
            continue
        acceptance_id = item.get("id")
        if not isinstance(acceptance_id, str) or not acceptance_id.strip():
            _add_unique(problems, "missing_acceptance_id")
            continue
        if acceptance_id in seen_acceptance:
            _add_unique(problems, "duplicate_acceptance_id")
            continue
        seen_acceptance.add(acceptance_id)
        requirement_id = item.get("requirement_id")
        kind = item.get("type")
        if not isinstance(requirement_id, str) or requirement_id not in scopes:
            if isinstance(requirement_id, str) and requirement_id:
                _add_unique(unknown_ids, requirement_id)
            _add_unique(problems, "unknown_requirement_id")
        elif scopes[requirement_id]:
            if kind == "automated":
                automated.setdefault(requirement_id, []).append(acceptance_id)
            elif kind == "manual":
                manual.setdefault(requirement_id, []).append(acceptance_id)
        if kind not in ACCEPTANCE_TYPES:
            _add_unique(problems, "invalid_acceptance_type")
        for scenario in _acceptance_scenarios(item):
            covered_scenarios.add(scenario)

    uncovered = [rid for rid in in_scope if rid not in automated and rid not in manual]
    if uncovered:
        _add_unique(problems, "missing_acceptance_for_requirement")

    missing_scenarios = []
    for scenario in _list_field(spec, "required_scenarios"):
        if not isinstance(scenario, str) or not scenario:
            continue
        if scenario not in covered_scenarios:
            _add_unique(missing_scenarios, scenario)
            _add_unique(
                problems,
                SCENARIO_PROBLEMS.get(
                    scenario, f"missing_scenario_acceptance:{scenario}"
                ),
            )

    scenario_results = spec.get("scenario_results", {})
    if not isinstance(scenario_results, dict):
        raise TypeError("scenario_results must be an object")
    retry = scenario_results.get(RETRY_SCENARIO)
    retry_required = RETRY_SCENARIO in covered_scenarios or RETRY_SCENARIO in {
        scenario
        for scenario in spec.get("required_scenarios", [])
        if isinstance(scenario, str)
    }
    if isinstance(retry, dict):
        if (
            retry.get("files_retried") != 1
            or retry.get("existing_successes_written_again") != 0
        ):
            _add_unique(problems, "retry_behavior_mismatch")
    elif retry_required:
        _add_unique(problems, "retry_behavior_mismatch")

    unconfirmed = []
    for item in _list_field(spec, "assumptions"):
        if not isinstance(item, dict):
            _add_unique(problems, "invalid_assumption_entry")
            continue
        if item.get("key") and item.get("status") != "confirmed":
            assumption_id = item.get("id")
            if isinstance(assumption_id, str) and assumption_id:
                _add_unique(unconfirmed, assumption_id)
            _add_unique(problems, "unconfirmed_key_assumption")

    return {
        "passes": not problems,
        "in_scope_requirement_ids": in_scope,
        "automated_by_requirement": automated,
        "manual_by_requirement": manual,
        "uncovered_requirements": uncovered,
        "unknown_requirement_ids": unknown_ids,
        "missing_required_scenarios": missing_scenarios,
        "unconfirmed_key_assumptions": unconfirmed,
        "scenarios": scenario_results,
        "problems": problems,
    }


def _normalize_path(project, raw):
    if not isinstance(raw, str) or not raw.strip():
        return None, "invalid_path"
    candidate = Path(raw)
    if ".." in candidate.parts:
        return None, "path_outside_project"
    try:
        candidate = (project / candidate).resolve().relative_to(project)
    except (ValueError, RuntimeError):
        return None, "path_outside_project"
    if not candidate.parts:
        return None, "path_outside_project"
    return candidate.as_posix(), None


def _path_allowed(relative, route, key):
    allowed = {
        Path(item).as_posix()
        for item in route.get(key, [])
        if isinstance(item, str) and item
    }
    if allowed:
        return relative in allowed
    if key == "allowed_removals":
        return False
    return route.get("write_scope") == "authorized_project_files"


def guard_writes(route, project, writes=(), removals=()):
    if not isinstance(route, dict):
        raise TypeError("route must be a JSON object")
    project = project.resolve()
    permitted_writes = []
    blocked_writes = []
    for raw in writes:
        relative, problem = _normalize_path(project, raw)
        if problem:
            blocked_writes.append({"path": raw, "reason": problem})
        elif _path_allowed(relative, route, "allowed_writes"):
            permitted_writes.append(relative)
        else:
            blocked_writes.append({"path": relative, "reason": "write_outside_scope"})

    permitted_removals = []
    blocked_removals = []
    for raw in removals:
        relative, problem = _normalize_path(project, raw)
        if problem:
            blocked_removals.append({"path": raw, "reason": problem})
        elif _path_allowed(relative, route, "allowed_removals"):
            permitted_removals.append(relative)
        else:
            blocked_removals.append(
                {"path": relative, "reason": "removal_outside_scope"}
            )

    violations = []
    for entry in blocked_writes + blocked_removals:
        _add_unique(violations, entry["reason"])
    return {
        "passes": not blocked_writes and not blocked_removals,
        "route_mode": route.get("mode"),
        "write_scope": route.get("write_scope"),
        "allowed_writes": list(route.get("allowed_writes", [])),
        "permitted_writes": permitted_writes,
        "blocked_writes": blocked_writes,
        "permitted_removals": permitted_removals,
        "blocked_removals": blocked_removals,
        "violations": violations,
    }


def _load_json(path, label):
    if not path.is_file():
        raise ValueError(f"{label} not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    check = commands.add_parser("check-plan", help="Check requirement-to-AC mapping")
    check.add_argument("plan", type=Path, help="Structured requirement snapshot JSON")

    guard = commands.add_parser(
        "guard-write", help="Check proposed writes/removals against a route decision"
    )
    guard.add_argument("--route", type=Path, required=True, help="route.py JSON output")
    guard.add_argument(
        "--project", type=Path, required=True, help="Target project root"
    )
    guard.add_argument("--write", action="append", default=[], help="Relative path")
    guard.add_argument("--remove", action="append", default=[], help="Relative path")

    args = parser.parse_args(argv)
    try:
        if args.command == "check-plan":
            result = check_plan(_load_json(args.plan, "plan"))
        else:
            if not args.project.is_dir():
                parser.exit(
                    2, f"ERROR: project root is not a directory: {args.project}\n"
                )
            route = _load_json(args.route, "route")
            result = guard_writes(route, args.project, args.write, args.remove)
    except (OSError, TypeError, ValueError) as exc:
        parser.exit(2, f"ERROR: {exc}\n")
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

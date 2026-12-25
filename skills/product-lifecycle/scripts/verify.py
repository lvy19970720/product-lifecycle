#!/usr/bin/env python3
"""Classify validation levels, gate delivery, and snapshot workspaces.

`classify` inspects a structured change set and optional command results to
derive V1/V2/V3, trigger reasons and delivery verdict. `gate` checks phase
delivery conditions: activated acceptance tests, remaining pending tests,
failed tests and confirmed P0/P1 findings. `snapshot` hashes workspace files
without modifying them. `circuit-breaker` records diagnostics and preserves
the workspace instead of performing destructive cleanup.

All commands print JSON on stdout. Only `circuit-breaker --record` writes the
explicit diagnostics file.
"""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from evidence import code_snapshot, collect, verify_evidence

VALID_SCOPES = {"internal", "public", "shared", "unknown"}
SAFE_KINDS = {"style", "docs", "comment", "internal"}
V3_KIND_TRIGGERS = {
    "migration": "migration",
    "shared_contract": "shared_contract",
    "contract": "shared_contract",
    "build_config": "build_config",
    "dependency_manifest": "dependency_manifest",
    "global_config": "global_config",
    "startup_chain": "startup_chain",
}
V3_TRIGGERS = {
    "migration",
    "shared_contract",
    "shared_base",
    "build_config",
    "dependency_manifest",
    "global_config",
    "startup_chain",
    "uncertain_impact",
}
V2_KINDS = {
    "public_symbol": "direct_callers",
    "test_fixture": "test_fixture",
    "entrypoint": "external_entrypoint",
}
MANIFEST_FILES = {
    "package.json",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "uv.lock",
    "Cargo.toml",
    "Cargo.lock",
    "go.mod",
    "go.sum",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "requirements.txt",
    "pyproject.toml",
}
BUILD_FILES = {
    "Makefile",
    "Dockerfile",
    "tsconfig.json",
    "vite.config.js",
    "vite.config.ts",
    "webpack.config.js",
    "webpack.config.ts",
    "jest.config.js",
    "jest.config.ts",
    "pytest.ini",
    "tox.ini",
}
REQUIRED_COMMANDS = {
    "V1": (
        ("build", "project"),
        ("test", "changed"),
        ("lint", "changed"),
        ("format", "changed"),
    ),
    "V2": (
        ("build", "project"),
        ("test", "related"),
        ("lint", "changed"),
        ("format", "changed"),
    ),
    "V3": (
        ("build", "project"),
        ("test", "all"),
        ("lint", "all"),
        ("format", "all"),
    ),
}
FAILED_STATUSES = {"failed", "error"}
NOT_EXECUTED_STATUSES = {
    "not_executed",
    "pending",
    "planned",
    "missing",
    "skipped",
    "running",
}
BLOCKED_STATUSES = {"blocked"}


def _unique(items):
    result = []
    for item in items:
        if item not in result:
            result.append(item)
    return result


def _normalize_path(raw):
    if not isinstance(raw, str) or not raw.strip():
        return None
    candidate = Path(raw)
    if candidate.is_absolute() or ".." in candidate.parts:
        return None
    if not candidate.parts:
        return None
    return candidate.as_posix()


def _path_triggers(path, kind):
    triggers = []
    parts = [part.lower() for part in Path(path).parts]
    name = Path(path).name
    lower_name = name.lower()
    if kind == "migration" or lower_name.endswith(".sql"):
        triggers.append("migration")
    if any(part in {"migration", "migrations"} for part in parts):
        triggers.append("migration")
    if name in MANIFEST_FILES:
        triggers.append("dependency_manifest")
    if (
        name in BUILD_FILES
        or lower_name.startswith(("vite.config.", "webpack.config.", "jest.config."))
        or ".github/workflows" in Path(path).as_posix().lower()
    ):
        triggers.append("build_config")
    if lower_name.startswith(".env") or name in {
        "application.yml",
        "application.yaml",
        "application.properties",
        "settings.json",
    }:
        triggers.append("global_config")
    if kind == "startup_chain":
        triggers.append("startup_chain")
    if parts and parts[0] in {"router", "routers", "middleware", "middlewares"}:
        triggers.append("startup_chain")
    return triggers


def _infer_kind(path):
    parsed = Path(path)
    name = parsed.name.lower()
    parts = [part.lower() for part in parsed.parts]
    if name.endswith((".md", ".txt")) or (parts and parts[0] == "docs"):
        return "docs"
    if name.endswith((".css", ".scss", ".less")):
        return "style"
    if "fixtures" in parts and parts and parts[0] == "tests":
        return "test_fixture"
    return None


def _evaluate_change(change, problems, reasons):
    if not isinstance(change, dict):
        _add(problems, "invalid_change_entry")
        reasons.append("change entry is not an object")
        return {"triggers": {"uncertain_impact"}, "invalid": True}

    raw_path = change.get("path")
    path = _normalize_path(raw_path)
    if path is None:
        _add(problems, "invalid_change_path")
        reasons.append(f"invalid change path: {raw_path!r}")
        return {"triggers": {"uncertain_impact"}, "invalid": True}

    kind = change.get("kind")
    if kind is None:
        kind = _infer_kind(path)
    scope = change.get("scope")
    layer = change.get("layer")
    callers = change.get("callers", [])
    if not isinstance(callers, list) or any(
        not isinstance(item, str) or not item.strip() for item in callers
    ):
        _add(problems, "invalid_callers")
        reasons.append(f"invalid callers for {path}")
        return {"triggers": {"uncertain_impact"}, "invalid": True}

    triggers = set()
    if kind in V3_KIND_TRIGGERS:
        triggers.add(V3_KIND_TRIGGERS[kind])
        reasons.append(f"{path}: kind={kind} triggers {V3_KIND_TRIGGERS[kind]}")
    for trigger in _path_triggers(path, kind):
        triggers.add(trigger)
        reasons.append(f"{path}: path rule triggers {trigger}")
    if scope == "shared":
        triggers.add("shared_contract")
        reasons.append(f"{path}: shared scope triggers shared_contract")
    if layer in {"level0", "level1"} and kind not in SAFE_KINDS:
        triggers.add("shared_base")
        reasons.append(f"{path}: layer={layer} triggers shared_base")
    if change.get("dynamic_references") is True or change.get("impact") == "unknown":
        triggers.add("uncertain_impact")
        reasons.append(f"{path}: dynamic or unknown impact cannot be scoped")

    if scope is not None and scope not in VALID_SCOPES:
        triggers.add("uncertain_impact")
        reasons.append(f"{path}: invalid scope {scope!r}")
        scope = None
    elif scope == "unknown":
        triggers.add("uncertain_impact")
        reasons.append(f"{path}: unknown scope cannot be scoped")
        scope = None
    if scope is None:
        if kind in SAFE_KINDS:
            scope = "internal"
        elif kind in V2_KINDS:
            scope = "public"
        elif triggers & V3_TRIGGERS:
            scope = "shared"
        else:
            triggers.add("uncertain_impact")
            reasons.append(f"{path}: missing scope triggers uncertain_impact")
            scope = "unknown"

    if kind in V2_KINDS:
        triggers.add(V2_KINDS[kind])
        reasons.append(f"{path}: kind={kind} triggers {V2_KINDS[kind]}")
    if callers and scope != "internal":
        triggers.add("direct_callers")
        reasons.append(f"{path}: callers reference this change")
    if scope == "public" and kind not in V2_KINDS and not callers:
        triggers.add("public_symbol")
        reasons.append(f"{path}: public scope without caller list")

    if not triggers and scope == "internal" and kind not in SAFE_KINDS:
        _add(problems, "unclassified_change")
        triggers.add("uncertain_impact")
        reasons.append(f"{path}: internal change without safe kind cannot be scoped")

    return {"triggers": triggers, "invalid": False, "path": path}


def _add(items, value):
    if value not in items:
        items.append(value)


def _check_commands(required, results):
    if results is None:
        return ["verification_commands_missing"], []
    if not isinstance(results, dict):
        raise TypeError("command results must be a JSON object")
    commands = results.get("commands")
    if not isinstance(commands, list):
        raise TypeError("command results must contain a commands list")

    by_name = {}
    problems = []
    for item in commands:
        if not isinstance(item, dict):
            _add(problems, "invalid_command_result")
            continue
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            _add(problems, "invalid_command_result")
            continue
        if name in by_name:
            _add(problems, "duplicate_command_result")
        by_name[name] = item

    for name, expected_scope in required:
        item = by_name.get(name)
        if item is None:
            _add(problems, f"command_not_executed:{name}")
            continue
        status = item.get("status")
        exit_code = item.get("exit_code")
        if status in NOT_EXECUTED_STATUSES or status is None:
            _add(problems, f"command_not_executed:{name}")
        elif status in BLOCKED_STATUSES:
            _add(problems, f"command_blocked:{name}")
        elif status in FAILED_STATUSES or status != "passed":
            _add(problems, f"command_failed:{name}")
        elif not isinstance(exit_code, int) or isinstance(exit_code, bool):
            _add(problems, f"invalid_exit_code:{name}")
        elif exit_code != 0:
            _add(problems, f"command_failed:{name}")
        scope = item.get("scope")
        if scope != expected_scope:
            _add(problems, f"command_scope_mismatch:{name}")
    return problems, [{"name": name, "scope": scope} for name, scope in required]


def classify(spec, results=None):
    if not isinstance(spec, dict):
        raise TypeError("change set must be a JSON object")
    changes = spec.get("changes")
    if not isinstance(changes, list):
        raise TypeError("change set must contain a changes list")

    if not changes:
        raise ValueError("change set must contain at least one change")

    problems = []
    reasons = []
    if spec.get("impact_scoped") is False or spec.get("known_impact") is False:
        _add(problems, "impact_cannot_be_scoped")
        reasons.append("top-level input declares impact as unscoped")

    triggers = set()
    if spec.get("impact_scoped") is False or spec.get("known_impact") is False:
        triggers.add("uncertain_impact")
    for change in changes:
        evaluated = _evaluate_change(change, problems, reasons)
        triggers.update(evaluated["triggers"])

    if any(trigger in V3_TRIGGERS for trigger in triggers):
        level = "V3"
    elif triggers:
        level = "V2"
    else:
        level = "V1"

    impact_scoped = "uncertain_impact" not in triggers and not any(
        problem.startswith("invalid_") for problem in problems
    )
    if not impact_scoped:
        _add(problems, "impact_cannot_be_scoped")

    required = REQUIRED_COMMANDS[level]
    command_problems, required_output = _check_commands(required, results)
    for problem in command_problems:
        _add(problems, problem)
    ordered_problems = _unique(problems)
    return {
        "level": level,
        "triggers": sorted(triggers),
        "reasons": _unique(reasons),
        "required_commands": required_output,
        "impact_scoped": impact_scoped,
        "commands_checked": results is not None,
        "command_problems": _unique(command_problems),
        "problems": ordered_problems,
        "passes": not ordered_problems,
    }


def _string_list(payload, field, problems):
    value = payload.get(field, [])
    if not isinstance(value, list):
        _add(problems, f"invalid_{field}")
        return []
    result = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            _add(problems, f"invalid_{field}")
            continue
        result.append(item)
    if len(set(result)) != len(result):
        _add(problems, f"duplicate_{field}")
    return result


def gate_delivery(payload):
    if not isinstance(payload, dict):
        raise TypeError("delivery snapshot must be a JSON object")
    problems = []
    scheduled = _string_list(payload, "scheduled_tests", problems)
    activated = _string_list(payload, "activated_tests", problems)
    pending = _string_list(payload, "pending_tests", problems)

    scheduled_set = set(scheduled)
    activated_set = set(activated)
    missing_activation = [item for item in scheduled if item not in activated_set]
    unexpected_activation = [item for item in activated if item not in scheduled_set]
    if missing_activation:
        _add(problems, "unactivated_scheduled_tests")
    if unexpected_activation:
        _add(problems, "unexpected_activated_tests")
    if pending:
        _add(problems, "pending_tests_remaining")

    test_results = payload.get("test_results", [])
    if not isinstance(test_results, list):
        raise TypeError("test_results must be a list")
    results_by_id = {}
    for item in test_results:
        if not isinstance(item, dict):
            _add(problems, "invalid_test_result")
            continue
        test_id = item.get("id")
        status = item.get("status")
        if not isinstance(test_id, str) or not test_id.strip():
            _add(problems, "invalid_test_result")
            continue
        if test_id in results_by_id:
            _add(problems, "duplicate_test_result")
        results_by_id[test_id] = status
    failed_tests = []
    unfinished_tests = []
    for test_id, status in results_by_id.items():
        if status == "passed":
            continue
        if status in FAILED_STATUSES:
            failed_tests.append(test_id)
        else:
            unfinished_tests.append(test_id)
    if failed_tests:
        _add(problems, "failed_tests")
    if unfinished_tests:
        _add(problems, "unfinished_tests")
    missing_results = [item for item in scheduled if item not in results_by_id]
    if missing_results:
        _add(problems, "missing_test_results")

    findings = payload.get("review_findings", [])
    if not isinstance(findings, list):
        raise TypeError("review_findings must be a list")
    blocking_findings = []
    for item in findings:
        if not isinstance(item, dict):
            _add(problems, "invalid_review_finding")
            continue
        severity = str(item.get("severity", "")).upper()
        status = str(item.get("status", "open")).lower()
        if (
            item.get("confirmed") is True
            and severity in {"P0", "P1"}
            and status not in {"fixed", "closed", "resolved"}
        ):
            finding_id = item.get("id")
            if isinstance(finding_id, str) and finding_id:
                blocking_findings.append(finding_id)
            else:
                _add(problems, "invalid_review_finding")
    if blocking_findings:
        _add(problems, "confirmed_blocking_findings")

    ordered_problems = _unique(problems)
    return {
        "passes": not ordered_problems,
        "problems": ordered_problems,
        "activated_tests": list(activated),
        "scheduled_tests": list(scheduled),
        "unactivated_tests": missing_activation,
        "unexpected_activated_tests": unexpected_activation,
        "pending_tests": list(pending),
        "failed_tests": failed_tests,
        "unfinished_tests": unfinished_tests,
        "missing_test_results": missing_results,
        "blocking_findings": blocking_findings,
        "activation_complete": not missing_activation and not unexpected_activation,
    }


def snapshot_tree(root):
    root = root.resolve()
    files = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(root)
        if ".git" in relative.parts:
            continue
        files[relative.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return {"root": str(root), "files": files}


def circuit_breaker(project, reason, attempts=3):
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("circuit-breaker reason must not be empty")
    if not isinstance(attempts, int) or attempts < 1:
        raise ValueError("circuit-breaker attempts must be a positive integer")
    snapshot = snapshot_tree(project)
    return {
        "status": "circuit_breaker_open",
        "action": "preserve_workspace_and_report",
        "workspace_preserved": True,
        "attempts": attempts,
        "reason": reason,
        "next_step": "stop_and_offer_two_options",
        "snapshot": snapshot["files"],
    }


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

    classify_parser = commands.add_parser(
        "classify", help="Classify change set into V1/V2/V3 and gate results"
    )
    classify_parser.add_argument(
        "--changes", type=Path, required=True, help="Change set JSON"
    )
    classify_parser.add_argument(
        "--results", type=Path, help="Observed command results JSON"
    )

    gate_parser = commands.add_parser(
        "gate", help="Check phase delivery gate snapshot JSON"
    )
    gate_parser.add_argument("snapshot", type=Path, help="Delivery snapshot JSON")
    gate_parser.add_argument("--project", type=Path, help="Git worktree under test")

    identify = commands.add_parser("code-snapshot", help="Identify the code under test")
    identify.add_argument("project", type=Path)

    collector = commands.add_parser(
        "collect", help="Run a command and capture its evidence"
    )
    collector.add_argument("--project", required=True, type=Path)
    collector.add_argument("--cwd", type=Path)
    collector.add_argument("--ac", required=True)
    collector.add_argument(
        "--kind", choices=("command", "junit", "playwright"), required=True
    )
    collector.add_argument("--artifact", required=True, type=Path)
    collector.add_argument("argv", nargs=argparse.REMAINDER)

    snapshot_parser = commands.add_parser(
        "snapshot", help="Hash workspace files without modifying them"
    )
    snapshot_parser.add_argument("project", type=Path, help="Target project root")

    breaker_parser = commands.add_parser(
        "circuit-breaker", help="Record diagnostics and preserve the workspace"
    )
    breaker_parser.add_argument(
        "--project", type=Path, required=True, help="Target project root"
    )
    breaker_parser.add_argument("--reason", required=True, help="Diagnosed reason")
    breaker_parser.add_argument(
        "--attempts", type=int, default=3, help="Consecutive failed attempts"
    )
    breaker_parser.add_argument(
        "--record", type=Path, help="Optional JSON diagnostics output path"
    )

    args = parser.parse_args(argv)
    try:
        if args.command == "classify":
            spec = _load_json(args.changes, "change set")
            results = (
                _load_json(args.results, "command results")
                if args.results is not None
                else None
            )
            result = classify(spec, results)
        elif args.command == "gate":
            payload = _load_json(args.snapshot, "delivery snapshot")
            result = gate_delivery(payload)
            problems, checked = verify_evidence(payload, args.project)
            result["problems"].extend(problems)
            result["passes"] = not result["problems"]
            result["evidence_status"] = checked
        elif args.command == "code-snapshot":
            result = {"snapshot": code_snapshot(args.project)}
        elif args.command == "collect":
            command = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
            result = collect(
                args.project,
                args.cwd or args.project,
                args.kind,
                args.artifact,
                command,
            )
            result["ac"] = args.ac
        elif args.command == "snapshot":
            if not args.project.is_dir():
                parser.exit(
                    2, f"ERROR: project root is not a directory: {args.project}\n"
                )
            result = snapshot_tree(args.project)
        else:
            if not args.project.is_dir():
                parser.exit(
                    2, f"ERROR: project root is not a directory: {args.project}\n"
                )
            result = circuit_breaker(args.project, args.reason, args.attempts)
            if args.record is not None:
                args.record.parent.mkdir(parents=True, exist_ok=True)
                args.record.write_text(
                    json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)
                    + "\n",
                    encoding="utf-8",
                )
    except (OSError, TypeError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"ERROR: {exc}\n")
    _dump(result)
    if args.command == "gate":
        return 0 if result["passes"] else 1
    if args.command == "collect":
        return 0 if result["exit_code"] == 0 else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

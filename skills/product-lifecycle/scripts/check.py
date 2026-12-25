#!/usr/bin/env python3
"""Read-only progress and recovery check for a blueprinted project.

Reads docs/ITERATION_PLAN.md or docs/REFACTOR_PLAN.md, compares completed
phase checkboxes with local Git history when a repository is present, reports
working-tree conflicts, and suggests the next resumable phase. The check never
writes to the target project. Results are printed as JSON on stdout.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

PLAN_FILES = ("docs/ITERATION_PLAN.md", "docs/REFACTOR_PLAN.md")
PHASE_HEADING = re.compile(r"(?m)^- \[([ xX])\] \*{0,2}Phase\s+(\d+)\b[^\n]*$")
DEPENDENCY_LINE = re.compile(
    r"(?m)^[ \t]*(?:-\s+)?\*{0,2}前置依赖[：:]?\*{0,2}[：:]?[ \t]*([^\n]*)"
)
BASELINE_LINE = re.compile(
    r"(?mi)^(?:>\s*)?[^\n]*?(?:立项基线|基线提交|baseline commit)"
    r"\*{0,2}[ \t]*[:：]?[ \t]*\x60?([0-9a-f]{7,64})\b"
)
PHASE_COMMIT_LINE = re.compile(
    r"(?mi)^[ \t]*(?:[-*]\s+)?\*{0,2}(?:阶段提交|交付提交)"
    r"\*{0,2}[ \t]*[:：][ \t]*\x60?([0-9a-f]{7,64})\b"
)
DEPENDENCY_ITEM = re.compile(
    r"(?:Phase\s*)?(\d+)(?:\s*[-–—~～至]\s*(?:Phase\s*)?(\d+))?", re.IGNORECASE
)
DEPENDENCY_SEPARATOR = re.compile(r"\s*[,，、及和与]\s*")
COMMIT_PHASE = re.compile(r"^[\w-]+\(phase-(\d+)\):", re.IGNORECASE)


def parse_dependencies(text):
    text = text.strip().replace("\x60", "").rstrip(".。")
    if not text or re.match(r"^无(?:[。\s]|$)", text):
        return []
    dependencies = set()
    for token in DEPENDENCY_SEPARATOR.split(text):
        match = DEPENDENCY_ITEM.fullmatch(token.strip())
        if match is None:
            raise ValueError(f"invalid phase dependency: {text}")
        first = int(match.group(1))
        last = int(match.group(2) or first)
        if last < first or last - first > 1000:
            raise ValueError(f"invalid phase range: {token}")
        dependencies.update(range(first, last + 1))
    return sorted(dependencies)


def parse_plan(text):
    headings = list(PHASE_HEADING.finditer(text))
    phases = {}
    for index, match in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        body = text[match.end() : end]
        dependency_match = DEPENDENCY_LINE.search(body)
        recorded = PHASE_COMMIT_LINE.findall(body)
        number = int(match.group(2))
        if number in phases or len(recorded) > 1:
            raise ValueError(f"ambiguous records for Phase {number}")
        phases[number] = {
            "checked": match.group(1).lower() == "x",
            "dependencies": parse_dependencies(dependency_match.group(1))
            if dependency_match
            else [],
            "recorded_commit": recorded[0] if recorded else None,
        }
    for number, phase in phases.items():
        if any(
            dependency not in phases or dependency >= number
            for dependency in phase["dependencies"]
        ):
            raise ValueError(
                f"Phase {number} depends on an undefined or non-preceding phase"
            )
    return phases


def git_run(root, *arguments):
    return subprocess.run(
        ["git", "--no-optional-locks", "-C", str(root), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def phase_commits(root, revision=None, plan_path=None, plan_baseline=None):
    log = git_run(
        root,
        "log",
        *(["--full-history"] if plan_path else ["--first-parent"]),
        "--format=%H%x09%s",
        *([revision] if revision else []),
        *(["--", plan_path] if plan_path else []),
    )
    if log.returncode != 0:
        return None
    referenced = {}
    for line in log.stdout.splitlines():
        oid, _, subject = line.partition("\t")
        match = COMMIT_PHASE.match(subject)
        if match:
            if plan_path and plan_baseline:
                plan = git_run(root, "show", f"{oid}:{plan_path}")
                if plan.returncode or plan_baseline not in BASELINE_LINE.findall(
                    plan.stdout.split("## 4.", 1)[0]
                ):
                    continue
            referenced.setdefault(int(match.group(1)), []).append(oid)
    return referenced


def working_tree_entries(root):
    status = git_run(root, "status", "--porcelain")
    if status.returncode != 0:
        return None
    return [line for line in status.stdout.splitlines() if line.strip()]


def next_resumable_phase(phases, completed):
    for number in sorted(phases):
        phase = phases[number]
        if phase["checked"]:
            continue
        if all(dependency in completed for dependency in phase["dependencies"]):
            return number
        return None
    return None


def check_project(root, plan=None, baseline=None):
    requested_root = root.resolve()
    blockers = []
    details = {}
    warnings = []
    try:
        git_root = git_run(requested_root, "rev-parse", "--show-toplevel")
    except FileNotFoundError:
        git_root = None
    git_present = git_root is not None and git_root.returncode == 0
    root = Path(git_root.stdout.strip()).resolve() if git_present else requested_root
    if not git_present and any(
        (parent / ".git").exists() for parent in (root, *root.parents)
    ):
        details["git_unavailable"] = {"reason": "could not identify Git worktree"}
    candidates = {
        (root / name).resolve() for name in PLAN_FILES if (root / name).is_file()
    }
    if plan is not None:
        explicit = (root / plan).resolve()
        if not explicit.is_file():
            details["missing_plan"] = {"searched": [str(explicit)]}
        else:
            candidates.add(explicit)
    elif git_present and requested_root != root and not candidates:
        details["plan_scope_unclear"] = {
            "reason": "specify the outer blueprint with --plan"
        }
    labels = {
        path: path.relative_to(root).as_posix()
        if path.is_relative_to(root)
        else str(path)
        for path in candidates
    }
    plans_found = sorted(labels.values())
    active_plan = None
    phases = {}
    recorded_baseline = None
    if len(candidates) > 1:
        details["multiple_active_plans"] = {"plans": plans_found}
    elif not candidates:
        if "plan_scope_unclear" not in details:
            details.setdefault("missing_plan", {"searched": list(PLAN_FILES)})
    elif "missing_plan" not in details:
        path = next(iter(candidates))
        try:
            content = path.read_text(encoding="utf-8-sig")
            phases = parse_plan(content)
            if not phases:
                raise ValueError("no phase headings")
            baselines = set(BASELINE_LINE.findall(content.split("## 4.", 1)[0]))
            if len(baselines) > 1:
                raise ValueError("multiple baseline commits")
            recorded_baseline = next(iter(baselines), None)
            active_plan = labels[path]
        except (OSError, ValueError) as exc:
            phases = {}
            details["invalid_plan_format"] = {"plans": plans_found, "reason": str(exc)}

    completed = sorted(number for number, phase in phases.items() if phase["checked"])
    baseline_commit = head_commit = branch = None
    if git_present:
        head = git_run(root, "rev-parse", "--verify", "HEAD")
        head_commit = head.stdout.strip() if head.returncode == 0 else None
        branch_result = git_run(root, "symbolic-ref", "-q", "--short", "HEAD")
        branch = branch_result.stdout.strip() or None
        if active_plan and head_commit:
            baseline_commit = validate_history(
                root,
                phases,
                active_plan,
                baseline,
                recorded_baseline,
                details,
                warnings,
            )
        elif active_plan:
            details["git_unavailable"] = {"reason": "HEAD has no commit"}
        entries = working_tree_entries(root)
        if entries is None:
            details.setdefault("git_unavailable", {"reason": "git status failed"})
        elif entries:
            details["working_tree_conflict"] = {"entries": entries}
    elif baseline or recorded_baseline:
        details["plan_scope_unclear"] = {
            "reason": "Git required to verify the stated baseline"
        }

    next_phase = next_resumable_phase(phases, set(completed))
    if next_phase is None and any(not phase["checked"] for phase in phases.values()):
        details["phase_dependencies_incomplete"] = {"completed": completed}
    inconsistent = [
        number
        for number in completed
        if set(phases[number]["dependencies"]) - set(completed)
    ]
    if inconsistent:
        details["phase_dependencies_incomplete"] = {
            "checked_with_pending_dependencies": inconsistent
        }
    blockers = list(details)
    can_write = not blockers
    if blockers:
        next_action = "stop_writes_and_resolve_blockers"
    elif next_phase is None:
        next_action = "no_pending_phase"
    else:
        next_action = f"resume_phase_{next_phase}"

    return {
        "root": str(root),
        "active_plan": active_plan,
        "plans_found": plans_found,
        "git_present": git_present,
        "head_commit": head_commit,
        "branch": branch,
        "baseline_commit": baseline_commit,
        "phases": phases,
        "warnings": warnings,
        "completed_phases": completed,
        "next_phase": next_phase,
        "blockers": blockers,
        "blocker_details": details,
        "can_write": can_write,
        "next_action": next_action,
    }


def resolve_commit(root, value):
    if not re.fullmatch(r"[0-9a-f]{7,64}", value, re.IGNORECASE):
        return None
    result = git_run(root, "rev-parse", "--verify", f"{value}^{{commit}}")
    return result.stdout.strip() if result.returncode == 0 else None


def validate_history(
    root, phases, active_plan, baseline, recorded_baseline, details, warnings
):
    baseline_commit = None
    if baseline or recorded_baseline:
        baseline_commit = resolve_commit(root, baseline or recorded_baseline)
        if (
            not baseline_commit
            or (
                recorded_baseline
                and resolve_commit(root, recorded_baseline) != baseline_commit
            )
            or git_run(
                root, "merge-base", "--is-ancestor", baseline_commit, "HEAD"
            ).returncode
        ):
            details["plan_scope_unclear"] = {
                "reason": "invalid or conflicting iteration baseline"
            }
            return None
    else:
        warnings.append("legacy_plan_without_iteration_baseline")
    tracked_plan = (
        active_plan
        if baseline_commit
        and not Path(active_plan).is_absolute()
        and git_run(root, "cat-file", "-e", f"HEAD:{active_plan}").returncode == 0
        else None
    )
    referenced = phase_commits(
        root,
        f"{baseline_commit}..HEAD" if baseline_commit else None,
        tracked_plan,
        recorded_baseline,
    )
    if referenced is None:
        details["git_unavailable"] = {"reason": "git log failed"}
        return baseline_commit
    mismatch = {
        "checked_without_commit": [],
        "unchecked_with_commit": [],
        "recorded_commit_invalid": [],
    }
    for number, phase in phases.items():
        commits = referenced.get(number, [])
        recorded = phase["recorded_commit"]
        if recorded and (
            not phase["checked"] or resolve_commit(root, recorded) not in commits
        ):
            mismatch["recorded_commit_invalid"].append(number)
        if phase["checked"] and not commits:
            mismatch["checked_without_commit"].append(number)
        if not phase["checked"] and commits:
            mismatch["unchecked_with_commit"].append(number)
    if any(mismatch.values()):
        details["plan_commit_mismatch"] = mismatch
    return baseline_commit


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", help="Starting directory")
    parser.add_argument("--project", type=Path, help="Explicit project directory")
    parser.add_argument(
        "--plan",
        type=Path,
        help="Explicit blueprint path, relative to Git root or absolute",
    )
    parser.add_argument("--baseline", help="Explicit iteration baseline commit")
    args = parser.parse_args(argv)
    project = args.project or args.root or Path.cwd()
    if not project.is_dir():
        parser.exit(2, f"ERROR: project root is not a directory: {project}\n")
    result = check_project(project, args.plan, args.baseline)
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

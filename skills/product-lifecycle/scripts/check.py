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
DEPENDENCY_LINE = re.compile(r"(?:\*\*前置依赖\*\*|前置依赖)\s*[:：]?\s*([^\n]*)")
COMMIT_PHASE = re.compile(r"\bphase[-_ ]?(\d+)\b", re.IGNORECASE)


def parse_plan(text):
    headings = list(PHASE_HEADING.finditer(text))
    phases = {}
    for index, match in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        body = text[match.end() : end]
        dependency_match = DEPENDENCY_LINE.search(body)
        dependencies = []
        if dependency_match:
            dependencies = [
                int(number)
                for number in re.findall(r"Phase\s*(\d+)", dependency_match.group(1))
            ]
        phases[int(match.group(2))] = {
            "checked": match.group(1).lower() == "x",
            "dependencies": dependencies,
        }
    return phases


def git_run(root, *arguments):
    return subprocess.run(
        ["git", "-C", str(root), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def commit_phase_set(root):
    log = git_run(root, "log", "--format=%s")
    if log.returncode != 0:
        return None
    referenced = set()
    for subject in log.stdout.splitlines():
        referenced.update(int(number) for number in COMMIT_PHASE.findall(subject))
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


def check_project(root):
    root = root.resolve()
    existing_plans = [
        relative for relative in PLAN_FILES if (root / relative).is_file()
    ]
    plans_found = []
    parsed = {}
    unparseable = []
    for relative in existing_plans:
        path = root / relative
        phases = parse_plan(path.read_text(encoding="utf-8", errors="replace"))
        if phases:
            plans_found.append(relative)
            parsed[relative] = phases
        else:
            unparseable.append(relative)

    blockers = []
    details = {}
    git_present = (root / ".git").exists()

    if not existing_plans:
        blockers.append("missing_plan")
        details["missing_plan"] = {"searched": list(PLAN_FILES)}
    elif len(existing_plans) > 1:
        blockers.append("multiple_active_plans")
        details["multiple_active_plans"] = {"plans": existing_plans}
    elif not plans_found:
        blockers.append("invalid_plan_format")
        details["invalid_plan_format"] = {"plans": unparseable}

    active_plan = (
        plans_found[0] if len(existing_plans) == 1 and len(plans_found) == 1 else None
    )
    phases = parsed[active_plan] if active_plan else {}
    completed = sorted(number for number, phase in phases.items() if phase["checked"])

    mismatch = {}
    if git_present:
        referenced = commit_phase_set(root)
        if referenced is None:
            blockers.append("git_unavailable")
            details["git_unavailable"] = {"reason": "git log failed"}
        else:
            missing_commits = [
                number for number in completed if number not in referenced
            ]
            unchecked_with_commit = [
                number
                for number, phase in sorted(phases.items())
                if not phase["checked"] and number in referenced
            ]
            if missing_commits or unchecked_with_commit:
                mismatch["checked_without_commit"] = missing_commits
                mismatch["unchecked_with_commit"] = unchecked_with_commit
                blockers.append("plan_commit_mismatch")
                details["plan_commit_mismatch"] = mismatch

        entries = working_tree_entries(root)
        if entries is None:
            if "git_unavailable" not in blockers:
                blockers.append("git_unavailable")
            details.setdefault("git_unavailable", {"reason": "git status failed"})
        elif entries:
            blockers.append("working_tree_conflict")
            details["working_tree_conflict"] = {"entries": entries}

    next_phase = next_resumable_phase(phases, set(completed))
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
        "completed_phases": completed,
        "next_phase": next_phase,
        "blockers": blockers,
        "blocker_details": details,
        "can_write": can_write,
        "next_action": next_action,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Target project root directory")
    args = parser.parse_args(argv)
    if not args.root.is_dir():
        parser.exit(2, f"ERROR: project root is not a directory: {args.root}\n")
    result = check_project(args.root)
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

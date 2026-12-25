"""Collect a command receipt and verify its results against an acceptance contract."""

import hashlib
import json
import os
import subprocess
from pathlib import Path
from xml.etree import ElementTree

KINDS = {"command", "junit", "playwright", "manual"}


def git_bytes(project, *args):
    result = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(project), *args],
        capture_output=True,
        check=True,
    )
    return result.stdout


def code_snapshot(project):
    project = project.resolve()
    root = Path(
        os.fsdecode(git_bytes(project, "rev-parse", "--show-toplevel")).strip()
    ).resolve()
    if project != root:
        raise ValueError("specify the Git worktree root for evidence")
    head = git_bytes(project, "rev-parse", "HEAD").decode("ascii").strip()
    diff = git_bytes(
        project,
        "diff",
        "--binary",
        "--no-ext-diff",
        "--no-textconv",
        "--no-renames",
        "HEAD",
        "--",
    )
    untracked = git_bytes(project, "ls-files", "--others", "--exclude-standard", "-z")
    if not diff and not untracked:
        return head
    digest = hashlib.sha256(diff)
    for name in sorted(filter(None, untracked.split(b"\0"))):
        path = project / os.fsdecode(name)
        contents = (
            os.fsencode(os.readlink(path)) if path.is_symlink() else path.read_bytes()
        )
        digest.update(len(name).to_bytes(8, "big"))
        digest.update(name)
        digest.update(hashlib.sha256(contents).digest())
    return f"{head}+{digest.hexdigest()}"


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def collect(project, cwd, kind, artifact, command):
    project, cwd, artifact = project.resolve(), cwd.resolve(), artifact.resolve()
    if not cwd.is_dir() or not cwd.is_relative_to(project):
        raise ValueError("command directory must be within the project")
    if artifact.exists():
        raise ValueError("provide a new path for the command log or test report")
    if not command:
        raise ValueError("a command is required")
    before = code_snapshot(project)
    result = subprocess.run(command, cwd=cwd, capture_output=True, check=False)
    if kind == "command":
        artifact.write_bytes(result.stdout + result.stderr)
    if not artifact.is_file():
        raise ValueError(
            f"command exited {result.returncode} without producing {artifact}"
        )
    if code_snapshot(project) != before:
        raise ValueError("project snapshot changed during evidence collection")
    return {
        "kind": kind,
        "snapshot": before,
        "command": command,
        "workdir": str(cwd),
        "artifact": str(artifact),
        "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
        "exit_code": result.returncode,
        "summary": f"{kind} command exited {result.returncode}",
    }


def junit_cases(data):
    root = ElementTree.fromstring(data)
    if root.tag not in {"testsuite", "testsuites"}:
        raise ValueError("expected a JUnit testsuite or testsuites document")
    cases = {}
    for case in root.iter("testcase"):
        name = case.attrib.get("name")
        if not nonempty(name):
            raise ValueError("JUnit testcase is missing its name")
        case_id = "::".join((case.get("classname", ""), name))
        if case.find("failure") is not None or case.find("error") is not None:
            status = "failed"
        elif case.find("skipped") is not None:
            status = "skipped"
        else:
            status = "passed"
        cases.setdefault(case_id, []).append(status)
    return cases


def playwright_cases(data):
    report = json.loads(data)
    if not isinstance(report, dict) or not isinstance(report.get("suites"), list):
        raise TypeError("expected a Playwright JSON report")
    if report.get("errors"):
        raise ValueError("Playwright reported runner errors")
    cases = {}

    def visit(suites, titles=()):
        for suite in suites:
            current = (*titles, suite["title"])
            for spec in suite.get("specs", []):
                for test in spec["tests"]:
                    project = test.get("projectName", "")
                    case_id = "::".join((*current, spec["title"], project))
                    outcomes = test.get("results", [])
                    if test.get("status") == "skipped":
                        status = "skipped"
                    elif (
                        test.get("status") == "expected"
                        and test.get("expectedStatus") == "passed"
                        and outcomes
                        and outcomes[-1].get("status") == "passed"
                    ):
                        status = "passed"
                    else:
                        status = "failed"
                    cases.setdefault(case_id, []).append(status)
            visit(suite.get("suites", []), current)

    visit(report["suites"])
    return cases


def read_artifact(receipt):
    if not nonempty(receipt.get("artifact")):
        raise ValueError("missing raw artifact path")
    artifact = Path(receipt["artifact"])
    if not artifact.is_absolute():
        raise ValueError("raw artifact path must be absolute")
    data = artifact.read_bytes()
    if hashlib.sha256(data).hexdigest() != receipt.get("sha256"):
        raise ValueError("raw artifact digest does not match")
    return data


def outcome(kind, receipt, expected, project):
    data = read_artifact(receipt)
    if kind == "manual":
        confirmation = json.loads(data)
        if (
            confirmation.get("decision") != "approved"
            or confirmation.get("snapshot") != receipt["snapshot"]
            or confirmation.get("ac") != expected["ac"]
            or not nonempty(confirmation.get("confirmed_by"))
            or not nonempty(confirmation.get("reason"))
        ):
            raise ValueError(
                "manual confirmation is missing or differs from the AC or snapshot"
            )
        return "passed"

    command, workdir, exit_code = (
        receipt.get(key) for key in ("command", "workdir", "exit_code")
    )
    if (
        not isinstance(command, list)
        or not command
        or not all(map(nonempty, command))
        or not nonempty(workdir)
        or type(exit_code) is not int
        or not Path(workdir).is_absolute()
        or not Path(workdir).resolve().is_relative_to(project)
    ):
        raise ValueError("missing command, working directory, or integer exit code")
    if exit_code:
        return "failed"
    if kind == "command":
        return "passed"
    cases = junit_cases(data) if kind == "junit" else playwright_cases(data)
    if any("failed" in statuses for statuses in cases.values()):
        return "failed"
    statuses = cases.get(expected.get("selector"), [])
    if len(statuses) != 1:
        return "missing_or_ambiguous_test"
    return statuses[0]


def verify_evidence(payload, project):
    required = payload.get("required_evidence")
    receipts = payload.get("evidence")
    if not isinstance(required, dict) or not required or not isinstance(receipts, dict):
        return ["required_evidence_missing"], {}
    if project is None:
        return ["evidence_project_missing"], {}
    project = project.resolve()
    snapshot = code_snapshot(project)
    checked = {}
    problems = []
    for evidence_id, expected in required.items():
        receipt = receipts.get(evidence_id)
        if (
            not nonempty(evidence_id)
            or not isinstance(expected, dict)
            or not nonempty(expected.get("ac"))
            or not nonempty(expected.get("kind"))
            or expected["kind"] not in KINDS
            or (
                expected["kind"] in {"junit", "playwright"}
                and not nonempty(expected.get("selector"))
            )
        ):
            status = "invalid_contract"
        elif not isinstance(receipt, dict):
            status = "missing"
        elif receipt.get("snapshot") != snapshot:
            status = "stale"
        elif (
            receipt.get("kind") != expected["kind"]
            or receipt.get("ac") != expected["ac"]
            or not nonempty(receipt.get("summary"))
        ):
            status = "invalid_metadata"
        else:
            try:
                status = outcome(expected["kind"], receipt, expected, project)
            except (
                OSError,
                ValueError,
                TypeError,
                KeyError,
                AttributeError,
                ElementTree.ParseError,
            ):
                status = "invalid_artifact"
        checked[evidence_id] = status

    for evidence_id, status in checked.items():
        if status == "skipped":
            approval_id = required[evidence_id].get("skip_approval")
            approval = required.get(approval_id, {}) if nonempty(approval_id) else {}
            if (
                checked.get(approval_id) == "passed"
                and approval.get("kind") == "manual"
                and approval.get("ac") == required[evidence_id]["ac"]
            ):
                checked[evidence_id] = "approved_skip"
                continue
        if status != "passed":
            problems.append(f"evidence_{status}:{evidence_id}")
    return problems, checked

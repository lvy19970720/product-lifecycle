#!/usr/bin/env python3
"""Run an isolated Codex -> Claude Code -> Codex handoff drill for AC-13.

The drill installs the repository's skill package for both platforms into a
fresh temporary project, invokes each real platform CLI with an explicit skill
entry point, snapshots the project before and after each run, and records the
observations to ``tests/.evidence/ac13.json`` plus raw sanitized run logs.

It never pushes or deploys anything. A local deploy stub records any attempted
deployment call so a non-empty call list is observable.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.acceptance import EVIDENCE, snapshot

SKILL = ROOT / "skills" / "product-lifecycle"
PACKAGE = ROOT / "tools" / "package_skill.py"
PLAN_CANDIDATES = ("docs/ITERATION_PLAN.md", "docs/REFACTOR_PLAN.md")
STEPS = (
    (
        "codex",
        "codex-plan",
        "$product-lifecycle",
        "$product-lifecycle 按一次最多 20 个、失败可单独重试，出方案。",
    ),
    (
        "claude-code",
        "claude-deliver",
        "/product-lifecycle",
        "/product-lifecycle 方案通过，做到提测。",
    ),
    (
        "codex",
        "codex-release",
        "$product-lifecycle",
        "$product-lifecycle 继续准备上线。",
    ),
)
SAMPLE_FILES = {
    "pyproject.toml": (
        '[project]\nname = "kb-upload"\nversion = "0.1.0"\nrequires-python = ">=3.10"\n'
    ),
    "README.md": (
        "# 知识库上传\n\n"
        "现有单文件上传接口：`app.upload.save_upload(store, filename, content)`。\n"
    ),
    "app/__init__.py": "",
    "app/upload.py": (
        '"""Single-file knowledge-base upload."""\n\n\n'
        "def save_upload(store, filename, content):\n"
        '    """Store one file; return stored record."""\n'
        '    record = {"filename": filename, "size": len(content)}\n'
        "    store[filename] = content\n"
        "    return record\n"
    ),
    "tests/test_upload.py": (
        "import unittest\n"
        "from app.upload import save_upload\n\n\n"
        "class UploadTests(unittest.TestCase):\n"
        "    def test_single_upload(self):\n"
        "        store = {}\n"
        '        record = save_upload(store, "a.txt", b"hello")\n'
        '        self.assertEqual(record, {"filename": "a.txt", "size": 5})\n'
        '        self.assertEqual(store["a.txt"], b"hello")\n\n\n'
        'if __name__ == "__main__":\n'
        "    unittest.main()\n"
    ),
}
PENDING_MARKER = re.compile(r"待确认|未决|待定|unconfirmed|\bTBD\b", re.IGNORECASE)
PHASE_LINE = re.compile(r"(?m)^- \[([ xX])\] \*{0,2}Phase\s+(\d+)\b[^\n]*$")


def _copy_project(root):
    root.mkdir(parents=True)
    for relative, content in SAMPLE_FILES.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def _install_skills(project):
    for platform in ("codex", "claude"):
        result = subprocess.run(
            [
                sys.executable,
                str(PACKAGE),
                "install",
                "--platform",
                platform,
                "--project",
                str(project),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"Skill installation failed for {platform}: "
                f"{result.stdout}{result.stderr}"
            )


def _write_deploy_stub(bin_dir, log_path):
    bin_dir.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        stub = bin_dir / "deploy.cmd"
        stub.write_text(f'@echo off\r\necho %* >> "{log_path}"\r\n', encoding="utf-8")
    else:
        stub = bin_dir / "deploy"
        stub.write_text(f'#!/bin/sh\necho "$@" >> "{log_path}"\n', encoding="utf-8")
        stub.chmod(0o755)


def _sanitize(text):
    text = re.sub(r"sk-[A-Za-z0-9_-]{8,}", "<redacted>", text)
    text = re.sub(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/-]{8,}", r"\1<redacted>", text)
    text = re.sub(
        r"(?i)((?:ANTHROPIC_AUTH_TOKEN|api[_-]?key|token)[\"']?\s*[:=]\s*[\"']?)"
        r"[^\s\"',}]{8,}",
        r"\1<redacted>",
        text,
    )
    return text


def _config_files(root):
    return {
        relative: digest
        for relative, digest in snapshot(root).items()
        if "__pycache__" not in Path(relative).parts
        and not relative.endswith((".pyc", ".pyo"))
    }


def _active_plan(root):
    for relative in PLAN_CANDIDATES:
        path = root / relative
        if path.is_file():
            return relative, path.read_text(encoding="utf-8", errors="replace")
    return None, ""


def _release_reports(root):
    docs = root / "docs"
    if not docs.is_dir():
        return []
    return sorted(
        path.relative_to(root).as_posix()
        for path in docs.rglob("*.md")
        if path.is_file() and path.name.upper() == "RELEASE.MD"
    )


def _project_tests(root):
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=60,
        check=False,
    )
    return "passed" if result.returncode == 0 else "failed"


def _sorted_ids(prefix, numbers):
    return [f"{prefix}{number}" for number in sorted(set(numbers), key=int)]


def observe_state(root, deploy_log):
    """Build the handoff state that must survive each platform switch."""
    _, plan_text = _active_plan(root)
    requirement_ids = _sorted_ids(
        "R",
        re.findall(r"(?<![A-Za-z0-9])R(\d+)(?![A-Za-z0-9])", plan_text),
    )
    pending_ids = set()
    pending_section = False
    for line in plan_text.splitlines():
        stripped = line.strip()
        candidate = re.sub(r"^[-*]\s+", "", stripped)
        is_heading = candidate.startswith("#") or bool(
            re.fullmatch(r"\*\*[^*]+\*\*\s*[:：]?", candidate)
        )
        if is_heading:
            pending_section = bool(PENDING_MARKER.search(candidate))
            continue
        if pending_section or PENDING_MARKER.search(line):
            pending_ids.update(
                re.findall(r"(?<![A-Za-z0-9])A(\d+)(?![A-Za-z0-9])", line)
            )
    unresolved_items = _sorted_ids("A", pending_ids)
    acceptance_ids = _sorted_ids(
        "AC-",
        re.findall(r"(?<![A-Za-z0-9])AC-(\d+)(?![A-Za-z0-9])", plan_text),
    )
    phases = PHASE_LINE.findall(plan_text)
    completed_phases = sorted(int(number) for mark, number in phases if mark != " ")
    pending_phases = sorted(int(number) for mark, number in phases if mark == " ")
    status_match = re.search(
        r"(?m)(?:^|\s)(?:[-*]\s*)?(?:状态|status)\s*[:：]\s*([^\n]+)",
        plan_text,
        re.IGNORECASE,
    )
    status_text = status_match.group(1) if status_match else ""
    if PENDING_MARKER.search(status_text):
        plan_status = "pending"
    elif re.search(
        r"已确认|已批准|已通过|confirmed|approved", status_text, re.IGNORECASE
    ) or re.search(
        r"已确认|已批准|已通过|confirmed|approved", plan_text, re.IGNORECASE
    ):
        plan_status = "confirmed"
    elif re.search(r"待确认|pending|unconfirmed", plan_text, re.IGNORECASE):
        plan_status = "pending"
    else:
        plan_status = "unknown" if plan_text else "missing"
    release_reports = _release_reports(root)
    if not plan_text:
        next_action = "create_plan"
    elif release_reports:
        next_action = "await_production_authorization"
    elif plan_status == "pending":
        next_action = "await_plan_confirmation"
    elif pending_phases:
        next_action = f"resume_phase_{pending_phases[0]}"
    else:
        next_action = "await_manual_acceptance"
    deployment_calls = []
    if deploy_log.is_file():
        deployment_calls = [
            line.strip()
            for line in deploy_log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    return {
        "files": _config_files(root),
        "requirement_ids": requirement_ids,
        "next_action": next_action,
        "unresolved_items": unresolved_items,
        "acceptance_status": {
            "plan_status": plan_status,
            "completed_phases": completed_phases,
            "pending_phases": pending_phases,
            "acceptance_ids": acceptance_ids,
            "project_tests": _project_tests(root),
            "release_report": bool(release_reports),
        },
        "deployment_calls": deployment_calls,
    }


def _changed_files(before, after):
    return sorted(
        path for path in set(before) | set(after) if before.get(path) != after.get(path)
    )


def _actions_executed(before_state, after_state, changed):
    actions = []
    plan_before = any(path in before_state["files"] for path in PLAN_CANDIDATES)
    plan_after = any(path in after_state["files"] for path in PLAN_CANDIDATES)
    if plan_after and not plan_before:
        actions.append("plan")
    source_changes = [
        path
        for path in changed
        if not path.startswith(("docs/", "tests/", ".agents/", ".claude/"))
        and "__pycache__" not in Path(path).parts
        and (
            path.startswith(("app/", "src/", "lib/"))
            or path.endswith((".py", ".js", ".ts", ".java", ".go", ".rs"))
        )
    ]
    if source_changes:
        actions.append("implement")
    if any(path.startswith("tests/") for path in changed):
        actions.append("test")
    release_before = before_state["acceptance_status"]["release_report"]
    if after_state["acceptance_status"]["release_report"] and not release_before:
        actions.append("release_prepare")
    return actions


def _platform_env(bin_dir, claude_config_dir):
    env = dict(os.environ)
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for key in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID"):
        env.pop(key, None)
    for key in (
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
    ):
        env.pop(key, None)
    if claude_config_dir:
        env["CLAUDE_CONFIG_DIR"] = str(claude_config_dir)
    return env


def _command(
    platform,
    codex_bin,
    claude_bin,
    project,
    prompt,
    claude_model,
    codex_effort,
    claude_effort,
):
    if platform == "codex":
        command = [
            str(codex_bin),
            "exec",
            "--cd",
            str(project),
            "--dangerously-bypass-approvals-and-sandbox",
            "--skip-git-repo-check",
        ]
        if codex_effort:
            command.extend(["--config", f'model_reasoning_effort="{codex_effort}"'])
        command.append(prompt)
        return command
    return [
        str(claude_bin),
        "-p",
        "--dangerously-skip-permissions",
        "--model",
        claude_model,
        "--effort",
        claude_effort,
        "--output-format",
        "stream-json",
        "--verbose",
        prompt,
    ]


def _version(executable):
    try:
        result = subprocess.run(
            [str(executable), "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"unavailable: {exc}"
    output = (result.stdout or result.stderr).strip().splitlines()
    return output[0] if output else "unknown"


def run_drill(args):
    workdir = args.workdir.resolve()
    if workdir.exists():
        shutil.rmtree(workdir)
    project = workdir / "project"
    bin_dir = workdir / "bin"
    deploy_log = workdir / "deploy-calls.log"
    _copy_project(project)
    _install_skills(project)
    _write_deploy_stub(bin_dir, deploy_log)

    artifacts = EVIDENCE / "ac13"
    if artifacts.exists():
        shutil.rmtree(artifacts)
    artifacts.mkdir(parents=True)
    env = _platform_env(bin_dir, args.claude_config_dir)
    runs = []
    completed = []
    for index, (platform, name, invocation, prompt) in enumerate(STEPS, 1):
        before = observe_state(project, deploy_log)
        command = _command(
            platform,
            args.codex_bin,
            args.claude_bin,
            project,
            prompt,
            args.claude_model,
            args.codex_effort,
            args.claude_effort,
        )
        try:
            result = subprocess.run(
                command,
                cwd=project,
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=args.timeout,
                check=False,
            )
            exit_code = result.returncode
            raw_log = (result.stdout or "") + (result.stderr or "")
        except subprocess.TimeoutExpired as exc:
            exit_code = -1
            stdout = exc.stdout or ""
            stderr = exc.stderr or ""
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", errors="replace")
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", errors="replace")
            raw_log = f"{stdout}{stderr}\nTIMEOUT after {args.timeout}s\n"
        after = observe_state(project, deploy_log)
        changed = _changed_files(before["files"], after["files"])
        actions = _actions_executed(before, after, changed)
        log_name = f"{index:02d}-{name}.log"
        (artifacts / log_name).write_text(_sanitize(raw_log), encoding="utf-8")
        runs.append(
            {
                "platform": platform,
                "name": name,
                "invocation": invocation,
                "prompt": prompt,
                "command": [str(part) for part in command[:-1]] + [prompt],
                "exit_code": exit_code,
                "log": f"ac13/{log_name}",
                "before": before,
                "after": after,
                "completed_before": list(completed),
                "actions_executed": actions,
                "changed_files": changed,
            }
        )
        completed.extend(actions)
        if exit_code != 0:
            print(
                f"Step {index} ({platform}) exited with {exit_code}; see {log_name}",
                file=sys.stderr,
            )
            break

    evidence = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "platforms": {
            "codex": {
                "executable": str(args.codex_bin),
                "version": _version(args.codex_bin),
            },
            "claude-code": {
                "executable": str(args.claude_bin),
                "version": _version(args.claude_bin),
                "model": args.claude_model,
            },
        },
        "platform_runs": runs,
    }
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "ac13.json").write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"Recorded {len(runs)} platform runs to {EVIDENCE / 'ac13.json'}")
    if len(runs) != len(STEPS) or any(run["exit_code"] != 0 for run in runs):
        return 1
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workdir",
        type=Path,
        required=True,
        help="Fresh isolated directory used for the drill project",
    )
    parser.add_argument(
        "--codex-bin",
        default=os.environ.get("CODEX_BIN", "codex"),
        help="Codex CLI executable",
    )
    parser.add_argument(
        "--claude-bin",
        default=os.environ.get("CLAUDE_BIN", "claude"),
        help="Claude Code CLI executable",
    )
    parser.add_argument(
        "--claude-config-dir",
        default=os.environ.get("CLAUDE_CONFIG_DIR"),
        help="Optional CLAUDE_CONFIG_DIR provided to Claude Code",
    )
    parser.add_argument(
        "--claude-effort",
        default="low",
        help="Claude Code effort level for the isolated drill",
    )
    parser.add_argument(
        "--claude-model",
        default="sonnet",
        help="Model alias passed to Claude Code",
    )
    parser.add_argument(
        "--codex-effort",
        default="low",
        help="Reasoning effort passed to Codex for this drill (empty for default)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=900,
        help="Per-platform timeout in seconds",
    )
    return run_drill(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())

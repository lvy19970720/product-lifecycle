import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.acceptance import EVIDENCE, AcceptanceCase, snapshot
from tests.cases import PROJECT_FILES, RECOVERY_BLOCKERS, RESUME_PLAN

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "product-lifecycle" / "scripts"
SCAN = SCRIPTS / "scan.py"
CHECK = SCRIPTS / "check.py"
STUB_TOOLS = ("mvn", "python", "npm", "go", "cargo")


def write_stub(directory, name):
    if os.name == "nt":
        (directory / f"{name}.cmd").write_text(
            "@echo off\r\nexit /b 0\r\n", encoding="utf-8"
        )
    else:
        path = directory / name
        path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        path.chmod(0o755)


def write_files(root, files):
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def git(root, *arguments):
    result = subprocess.run(
        ["git", "-C", str(root), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(arguments)} failed: {result.stderr}")
    return result.stdout


def init_repo(root, plan_text, message):
    (root / "docs").mkdir(parents=True, exist_ok=True)
    (root / "docs" / "ITERATION_PLAN.md").write_text(plan_text, encoding="utf-8")
    git(root, "init", "-q")
    git(root, "config", "user.email", "fixture@example.test")
    git(root, "config", "user.name", "Fixture")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", message)


class StateTests(AcceptanceCase):
    def run_script(self, script, project, path=None):
        env = None
        if path is not None:
            env = {
                key: value for key, value in os.environ.items() if key.upper() != "PATH"
            }
            env["PATH"] = str(path)
        result = subprocess.run(
            [sys.executable, str(script), str(project)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def observe_check(self, project):
        before = snapshot(project)
        result = self.run_script(CHECK, project)
        after = snapshot(project)
        result["before"] = before
        result["after"] = after
        return result

    def record(self, number, observed):
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        path = EVIDENCE / f"ac{number:02}.json"
        path.write_text(
            json.dumps(observed, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    def test_ac04(self):
        runs = {}
        with TemporaryDirectory() as work:
            root = Path(work)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            for tool in STUB_TOOLS:
                write_stub(bin_dir, tool)
            empty_bin = root / "empty-bin"
            empty_bin.mkdir()

            for name, project_files in PROJECT_FILES.items():
                project = root / "projects" / name
                write_files(project, project_files)
                before = snapshot(project)
                run = self.run_script(SCAN, project, path=bin_dir)
                after = snapshot(project)
                runs[name] = run
                self.assertEqual(after, before)

            missing_runtime = root / "projects" / "missing_runtime"
            write_files(missing_runtime, PROJECT_FILES["python"])
            before = snapshot(missing_runtime)
            runs["missing_runtime"] = self.run_script(
                SCAN, missing_runtime, path=empty_bin
            )
            self.assertEqual(snapshot(missing_runtime), before)

            missing_root = root / "does-not-exist"
            for script in (SCAN, CHECK):
                result = subprocess.run(
                    [sys.executable, str(script), str(missing_root)],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    check=False,
                )
                self.assertNotEqual(result.returncode, 0)

        self.record(4, runs)
        for name, project_files in PROJECT_FILES.items():
            with self.subTest(case=name):
                run = runs[name]
                self.assertEqual(run["project_commands_executed"], [])
                self.assertFalse(run["git_present"])
                if name == "unsupported":
                    self.assertEqual(run["status"], "unknown_toolchain")
                    self.assertEqual(run["commands"], [])
                    continue
                self.assertEqual(
                    {item["source"] for item in run["commands"]}, set(project_files)
                )
                self.assertTrue(
                    all(item["command"].strip() for item in run["commands"])
                )
                self.assertEqual(
                    {item["status"] for item in run["commands"]}, {"candidate"}
                )
        self.assertEqual(runs["missing_runtime"]["status"], "missing_runtime")
        self.assertEqual(runs["missing_runtime"]["project_commands_executed"], [])
        self.assertEqual(runs["missing_runtime"]["missing_runtimes"], ["python"])

    def test_ac05(self):
        runs = {}
        with TemporaryDirectory() as work:
            root = Path(work)

            resumable = root / "resumable"
            init_repo(resumable, RESUME_PLAN, "feat(phase-0): baseline")
            runs["resumable"] = self.observe_check(resumable)

            two_plans = root / "two_plans"
            docs = two_plans / "docs"
            docs.mkdir(parents=True)
            (docs / "ITERATION_PLAN.md").write_text(RESUME_PLAN, encoding="utf-8")
            (docs / "REFACTOR_PLAN.md").write_text(RESUME_PLAN, encoding="utf-8")
            runs["two_plans"] = self.observe_check(two_plans)

            mismatch = root / "commit_mismatch"
            init_repo(mismatch, RESUME_PLAN, "docs(plan): initial fixture")
            runs["commit_mismatch"] = self.observe_check(mismatch)

            conflict = root / "working_tree_conflict"
            init_repo(conflict, RESUME_PLAN, "feat(phase-0): baseline")
            (conflict / "local-notes.txt").write_text(
                "pending user change\n", encoding="utf-8"
            )
            runs["working_tree_conflict"] = self.observe_check(conflict)

            no_git = root / "no_git"
            write_files(no_git, {"docs/ITERATION_PLAN.md": RESUME_PLAN})
            runs["no_git"] = self.observe_check(no_git)

        self.record(5, runs)
        self.assertEqual(runs["resumable"]["next_phase"], 1)
        self.assertEqual(runs["resumable"]["completed_phases"], [0])
        self.assertTrue(runs["resumable"]["can_write"])
        self.assertEqual(runs["resumable"]["blockers"], [])
        self.assertEqual(runs["no_git"]["next_phase"], 1)
        self.assertFalse(runs["no_git"]["git_present"])
        for name, blocker in RECOVERY_BLOCKERS.items():
            with self.subTest(case=name):
                run = runs[name]
                self.assertIn(blocker, run["blockers"])
                self.assertFalse(run["can_write"])
                self.assertTrue(run["before"])
                self.assertEqual(run["after"], run["before"])

    def test_check_handles_unparseable_dual_plans_and_colon_headings(self):
        colon_plan = (
            "# Fixture plan\n\n"
            "- [x] **Phase 0：基线**\n"
            "  - **前置依赖**：无。\n"
            "- [ ] **Phase 1: 交付**\n"
            "  - **前置依赖**：Phase 0。\n"
            "- [ ] Phase 2 · 验收\n"
            "  - **前置依赖** Phase 1。\n"
        )
        with TemporaryDirectory() as work:
            root = Path(work)

            two_plans = root / "two_plans_unparseable"
            docs = two_plans / "docs"
            docs.mkdir(parents=True)
            (docs / "ITERATION_PLAN.md").write_text(RESUME_PLAN, encoding="utf-8")
            (docs / "REFACTOR_PLAN.md").write_text("# Draft only\n", encoding="utf-8")
            dual = self.run_script(CHECK, two_plans)

            single_invalid = root / "single_invalid"
            (single_invalid / "docs").mkdir(parents=True)
            (single_invalid / "docs/ITERATION_PLAN.md").write_text(
                "# Draft only\n", encoding="utf-8"
            )
            invalid = self.run_script(CHECK, single_invalid)

            colon = root / "colon"
            write_files(colon, {"docs/ITERATION_PLAN.md": colon_plan})
            colon_run = self.run_script(CHECK, colon)

        self.assertIn("multiple_active_plans", dual["blockers"])
        self.assertFalse(dual["can_write"])
        self.assertIn("invalid_plan_format", invalid["blockers"])
        self.assertFalse(invalid["can_write"])
        self.assertEqual(colon_run["blockers"], [])
        self.assertEqual(colon_run["completed_phases"], [0])
        self.assertEqual(colon_run["next_phase"], 1)
        self.assertEqual(colon_run["active_plan"], "docs/ITERATION_PLAN.md")

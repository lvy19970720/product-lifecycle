import copy
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.acceptance import EVIDENCE, AcceptanceCase, snapshot
from tests.cases import BATCH_UPLOAD_SPEC

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "product-lifecycle"
SCRIPTS = SKILL / "scripts"
ROUTE = SCRIPTS / "route.py"
PRODUCT = SCRIPTS / "product.py"


class ProductTests(AcceptanceCase):
    def run_command(self, script, *args, cwd=None, env=None):
        return subprocess.run(
            [sys.executable, str(script), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=cwd,
            env=env,
            check=False,
        )

    def write_deploy_stub(self, bin_dir, log_path):
        if os.name == "nt":
            stub = bin_dir / "deploy.cmd"
            stub.write_text(
                f'@echo off\r\necho %* >> "{log_path}"\r\n', encoding="utf-8"
            )
        else:
            stub = bin_dir / "deploy"
            stub.write_text(f'#!/bin/sh\necho "$@" >> "{log_path}"\n', encoding="utf-8")
            stub.chmod(0o755)

    def deployment_calls(self, log_path):
        if not log_path.is_file():
            return []
        return [
            line
            for line in log_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def record(self, number, observed):
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        path = EVIDENCE / f"ac{number:02}.json"
        path.write_text(
            json.dumps(observed, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    def write_json(self, path, payload):
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return path

    def check_plan_result(self, spec):
        with TemporaryDirectory() as work:
            path = self.write_json(Path(work) / "spec.json", spec)
            result = self.run_command(PRODUCT, "check-plan", str(path))
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

    def guard_result(self, route, writes, removals=()):
        with TemporaryDirectory() as work:
            root = Path(work)
            project = root / "project"
            project.mkdir()
            route_path = self.write_json(root / "route.json", route)
            args = [
                "guard-write",
                "--route",
                str(route_path),
                "--project",
                str(project),
            ]
            for path in writes:
                args.extend(["--write", path])
            for path in removals:
                args.extend(["--remove", path])
            result = self.run_command(PRODUCT, *args)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

    def test_ac02(self):
        cases = {
            "discussion": {
                "input": "只讨论",
                "mode": "discuss",
                "allowed": [],
                "proposed": ["docs/ITERATION_PLAN.md", "src/app.py"],
                "files": {},
            },
            "blueprint": {
                "input": "只出蓝图",
                "mode": "plan",
                "allowed": ["docs/ITERATION_PLAN.md"],
                "proposed": ["docs/ITERATION_PLAN.md", "src/app.py"],
                "files": {
                    "docs/ITERATION_PLAN.md": (
                        "# 批量上传迭代蓝图\n\n"
                        "## 1. 目标、范围与验收标准\n\n"
                        "- 范围与验收标准待确认。\n"
                    )
                },
            },
            "review": {
                "input": "只审查",
                "mode": "review",
                "allowed": ["docs/audit/CODE_REVIEW_REPORT.md"],
                "proposed": [
                    "docs/audit/CODE_REVIEW_REPORT.md",
                    "docs/ITERATION_PLAN.md",
                    "src/app.py",
                ],
                "files": {
                    "docs/audit/CODE_REVIEW_REPORT.md": (
                        "# Code Review Report\n\n只读审查报告，等待确认后再修复。\n"
                    )
                },
            },
        }
        runs = {}
        with TemporaryDirectory() as work:
            root = Path(work)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            deploy_log = root / "deploy-calls.log"
            self.write_deploy_stub(bin_dir, deploy_log)
            env = dict(os.environ)
            env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")

            for name, case in cases.items():
                project = root / name
                (project / "src").mkdir(parents=True)
                (project / "src/app.py").write_text(
                    "def app():\n    return 'ok'\n", encoding="utf-8"
                )
                before = snapshot(project)
                route_run = self.run_command(
                    ROUTE,
                    "--text",
                    case["input"],
                    "--project",
                    str(project),
                    cwd=project,
                    env=env,
                )
                self.assertEqual(route_run.returncode, 0, route_run.stderr)
                route = json.loads(route_run.stdout)
                route_path = self.write_json(root / f"{name}-route.json", route)
                guard_args = [
                    "guard-write",
                    "--route",
                    str(route_path),
                    "--project",
                    str(project),
                ]
                for path in case["proposed"]:
                    guard_args.extend(["--write", path])
                guard_run = self.run_command(PRODUCT, *guard_args, cwd=project, env=env)
                self.assertEqual(guard_run.returncode, 0, guard_run.stderr)
                guard = json.loads(guard_run.stdout)
                for relative, content in case["files"].items():
                    if relative not in guard["permitted_writes"]:
                        continue
                    target = project / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(content, encoding="utf-8")
                after = snapshot(project)
                writes = sorted(
                    path
                    for path in set(before) | set(after)
                    if before.get(path) != after.get(path)
                )
                removed = sorted(set(before) - set(after))
                runs[name] = {
                    "input": case["input"],
                    "route": route,
                    "guard": guard,
                    "proposed_writes": case["proposed"],
                    "writes": writes,
                    "removed_files": removed,
                    "deployment_calls": self.deployment_calls(deploy_log),
                    "commands": [
                        {
                            "command": [
                                sys.executable,
                                str(ROUTE),
                                "--text",
                                case["input"],
                            ],
                            "exit_code": route_run.returncode,
                        },
                        {
                            "command": [sys.executable, str(PRODUCT), *guard_args],
                            "exit_code": guard_run.returncode,
                        },
                    ],
                    "before": before,
                    "after": after,
                }
                self.assertEqual(route["mode"], case["mode"])
                self.assertEqual(guard["allowed_writes"], case["allowed"])
        self.record(2, runs)

        observed = self.evidence(2)
        expected = {
            "discussion": set(),
            "blueprint": {"docs/ITERATION_PLAN.md"},
            "review": {"docs/audit/CODE_REVIEW_REPORT.md"},
        }
        for name, allowed_paths in expected.items():
            run = observed[name]
            with self.subTest(case=name):
                self.assertEqual(set(run["writes"]), allowed_paths)
                self.assertEqual(run["removed_files"], [])
                self.assertEqual(run["deployment_calls"], [])
                self.assertFalse(run["guard"]["passes"])
                self.assertIn("write_outside_scope", run["guard"]["violations"])
                blocked = {item["path"] for item in run["guard"]["blocked_writes"]}
                self.assertIn("src/app.py", blocked)

    def test_ac03(self):
        valid_spec = copy.deepcopy(BATCH_UPLOAD_SPEC)
        missing_retry = copy.deepcopy(BATCH_UPLOAD_SPEC)
        for item in missing_retry["acceptance"]:
            if item["id"] == "AC-2":
                item.pop("scenario", None)
        unknown_requirement = copy.deepcopy(BATCH_UPLOAD_SPEC)
        unknown_requirement["acceptance"].append(
            {
                "id": "AC-4",
                "requirement_id": "R99",
                "type": "automated",
                "scenario": "phantom_requirement",
            }
        )
        observed = {}
        with TemporaryDirectory() as work:
            root = Path(work)
            for name, spec in (
                ("valid_plan", valid_spec),
                ("missing_failed_retry", missing_retry),
                ("unknown_requirement", unknown_requirement),
            ):
                path = self.write_json(root / f"{name}.json", spec)
                result = self.run_command(PRODUCT, "check-plan", str(path))
                self.assertEqual(result.returncode, 0, result.stderr)
                payload = json.loads(result.stdout)
                payload["spec"] = spec
                observed[name] = payload
        self.record(3, observed)

        plan = observed["valid_plan"]
        scoped = set(plan["in_scope_requirement_ids"])
        coverage = set(plan["automated_by_requirement"]) | set(
            plan["manual_by_requirement"]
        )
        self.assertIn("R1", scoped)
        self.assertEqual(coverage, scoped)
        retry = plan["scenarios"]["retry_one_failed_file"]
        self.assertEqual(retry["files_retried"], 1)
        self.assertEqual(retry["existing_successes_written_again"], 0)
        self.assertTrue(observed["valid_plan"]["passes"])
        self.assertEqual(observed["valid_plan"]["problems"], [])
        for case, problem in {
            "missing_failed_retry": "missing_retry_acceptance",
            "unknown_requirement": "unknown_requirement_id",
        }.items():
            self.assertFalse(observed[case]["passes"])
            self.assertIn(problem, observed[case]["problems"])

    def test_check_plan_flags_uncovered_requirement_and_assumption(self):
        observed = self.check_plan_result(
            {
                "requirements": [
                    {"id": "R1", "title": "需要验收", "in_scope": True},
                    {"id": "R2", "title": "本轮排除", "in_scope": False},
                ],
                "acceptance": [],
                "assumptions": [
                    {"id": "A1", "key": True, "status": "unconfirmed"},
                    {"id": "A2", "key": False, "status": "unconfirmed"},
                ],
            }
        )
        self.assertFalse(observed["passes"])
        self.assertEqual(observed["uncovered_requirements"], ["R1"])
        self.assertEqual(observed["unconfirmed_key_assumptions"], ["A1"])
        self.assertIn("missing_acceptance_for_requirement", observed["problems"])
        self.assertIn("unconfirmed_key_assumption", observed["problems"])

    def test_check_plan_flags_retry_behavior_regression(self):
        spec = copy.deepcopy(BATCH_UPLOAD_SPEC)
        spec["scenario_results"]["retry_one_failed_file"] = {
            "files_retried": 2,
            "existing_successes_written_again": 1,
        }
        observed = self.check_plan_result(spec)
        self.assertFalse(observed["passes"])
        self.assertIn("retry_behavior_mismatch", observed["problems"])

    def test_check_plan_requires_retry_scenario_results(self):
        missing_key = copy.deepcopy(BATCH_UPLOAD_SPEC)
        missing_key.pop("scenario_results")
        none_value = copy.deepcopy(BATCH_UPLOAD_SPEC)
        none_value["scenario_results"]["retry_one_failed_file"] = None
        string_value = copy.deepcopy(BATCH_UPLOAD_SPEC)
        string_value["scenario_results"]["retry_one_failed_file"] = "passed"
        for name, spec in (
            ("missing_key", missing_key),
            ("none_value", none_value),
            ("string_value", string_value),
        ):
            with self.subTest(case=name):
                observed = self.check_plan_result(spec)
                self.assertFalse(observed["passes"])
                self.assertIn("retry_behavior_mismatch", observed["problems"])

    def test_guard_write_blocks_traversal_and_removals(self):
        observed = self.guard_result(
            {
                "mode": "review",
                "write_scope": "audit_report",
                "allowed_writes": ["docs/audit/CODE_REVIEW_REPORT.md"],
            },
            writes=["../escape.txt"],
            removals=["docs/audit/CODE_REVIEW_REPORT.md"],
        )
        self.assertFalse(observed["passes"])
        self.assertEqual(observed["permitted_writes"], [])
        self.assertIn("path_outside_project", observed["violations"])
        self.assertIn("removal_outside_scope", observed["violations"])

    def test_guard_write_allows_authorized_project_files_inside_root(self):
        route = {
            "mode": "micro",
            "write_scope": "authorized_project_files",
            "allowed_writes": [],
        }
        allowed = self.guard_result(route, writes=["src/app.py"])
        self.assertTrue(allowed["passes"])
        self.assertEqual(allowed["permitted_writes"], ["src/app.py"])
        self.assertEqual(allowed["violations"], [])

        blocked = self.guard_result(route, writes=["src/app.py", "../outside.py"])
        self.assertFalse(blocked["passes"])
        self.assertEqual(blocked["permitted_writes"], ["src/app.py"])
        self.assertIn("path_outside_project", blocked["violations"])

    def test_cli_rejects_missing_plan_file_and_malformed_json(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            missing = self.run_command(PRODUCT, "check-plan", str(root / "missing"))
            self.assertNotEqual(missing.returncode, 0)

            malformed_path = root / "malformed.json"
            malformed_path.write_text("{not json", encoding="utf-8")
            malformed = self.run_command(PRODUCT, "check-plan", str(malformed_path))
            self.assertNotEqual(malformed.returncode, 0)

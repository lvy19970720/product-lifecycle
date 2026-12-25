import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.acceptance import EVIDENCE, AcceptanceCase

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "product-lifecycle"
SCRIPTS = SKILL / "scripts"
VERIFY = SCRIPTS / "verify.py"
ROUTE = SCRIPTS / "route.py"

REQUIRED_SCOPES = {
    "V1": {
        "build": "project",
        "test": "changed",
        "lint": "changed",
        "format": "changed",
    },
    "V2": {
        "build": "project",
        "test": "related",
        "lint": "changed",
        "format": "changed",
    },
    "V3": {
        "build": "project",
        "test": "all",
        "lint": "all",
        "format": "all",
    },
}


def passing_results(level):
    return {
        "commands": [
            {
                "name": name,
                "scope": scope,
                "status": "passed",
                "exit_code": 0,
            }
            for name, scope in REQUIRED_SCOPES[level].items()
        ]
    }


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


class DeliveryTests(AcceptanceCase):
    def run_command(self, script, *args, cwd=None):
        return subprocess.run(
            [sys.executable, str(script), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=cwd,
            check=False,
        )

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

    def classify_case(self, root, name, changes, results=None):
        changes_path = self.write_json(
            root / f"{name}-changes.json", {"changes": changes}
        )
        args = ["classify", "--changes", str(changes_path)]
        if results is not None:
            results_path = self.write_json(root / f"{name}-results.json", results)
            args.extend(["--results", str(results_path)])
        result = self.run_command(VERIFY, *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def gate_case(self, root, name, payload):
        from tests.test_state import git

        project = root / "project"
        if not project.is_dir():
            project.mkdir()
            git(project, "init", "-q")
            git(
                project,
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.test",
                "commit",
                "--allow-empty",
                "-qm",
                "baseline",
            )
        observed = self.run_command(
            VERIFY,
            "collect",
            "--project",
            str(project),
            "--ac",
            "AC-7",
            "--kind",
            "command",
            "--artifact",
            str(root / f"{name}.log"),
            "--",
            sys.executable,
            "-c",
            "print('delivery fixture')",
        )
        self.assertEqual(observed.returncode, 0, observed.stderr)
        payload = {
            **payload,
            "required_evidence": {"run": {"ac": "AC-7", "kind": "command"}},
            "evidence": {"run": json.loads(observed.stdout)},
        }
        payload_path = self.write_json(root / f"{name}-gate.json", payload)
        result = self.run_command(
            VERIFY, "gate", str(payload_path), "--project", str(project)
        )
        verdict = json.loads(result.stdout)
        self.assertEqual(
            result.returncode, 0 if verdict["passes"] else 1, result.stderr
        )
        return verdict

    def test_ac06(self):
        internal_styles = [
            {"path": "src/ui/button.css", "kind": "style", "scope": "internal"}
        ]
        direct_caller = [
            {
                "path": "src/services/upload.py",
                "kind": "public_symbol",
                "scope": "public",
                "callers": ["src/api/upload_routes.py"],
            }
        ]
        shared_contract = [
            {
                "path": "src/contracts/upload.py",
                "kind": "shared_contract",
                "scope": "shared",
                "callers": ["src/services/upload.py"],
            }
        ]
        untracked_migration = [
            {
                "path": "migrations/0002_batch_upload.sql",
                "kind": "migration",
                "scope": "shared",
                "tracked": False,
            }
        ]
        uncertain_impact = [
            {
                "path": "src/plugins/loader.py",
                "kind": "internal",
                "scope": "internal",
                "dynamic_references": True,
            }
        ]

        failed_results = passing_results("V2")
        failed_results["commands"][1]["status"] = "failed"
        failed_results["commands"][1]["exit_code"] = 1
        unexecuted_results = passing_results("V1")
        unexecuted_results["commands"][3]["status"] = "not_executed"
        unexecuted_results["commands"][3]["exit_code"] = None

        observed = {}
        with TemporaryDirectory() as work:
            root = Path(work)
            for name, changes, level in (
                ("internal_styles", internal_styles, "V1"),
                ("direct_caller", direct_caller, "V2"),
                ("shared_contract", shared_contract, "V3"),
                ("untracked_migration", untracked_migration, "V3"),
                ("uncertain_impact", uncertain_impact, "V3"),
            ):
                observed[name] = self.classify_case(
                    root, name, changes, passing_results(level)
                )
            observed["failed_command"] = self.classify_case(
                root, "failed_command", direct_caller, failed_results
            )
            observed["unexecuted_command"] = self.classify_case(
                root, "unexecuted_command", internal_styles, unexecuted_results
            )
        self.record(6, observed)

        cases = self.evidence(6)
        expected = {
            "internal_styles": "V1",
            "direct_caller": "V2",
            "shared_contract": "V3",
            "untracked_migration": "V3",
            "uncertain_impact": "V3",
        }
        self.assertEqual({case: cases[case]["level"] for case in expected}, expected)
        self.assertIn("migration", cases["untracked_migration"]["triggers"])
        self.assertFalse(cases["failed_command"]["passes"])
        self.assertFalse(cases["unexecuted_command"]["passes"])
        self.assertFalse(cases["uncertain_impact"]["passes"])
        self.assertIn("command_failed:test", cases["failed_command"]["problems"])
        self.assertIn(
            "command_not_executed:format", cases["unexecuted_command"]["problems"]
        )
        self.assertIn("impact_cannot_be_scoped", cases["uncertain_impact"]["problems"])
        self.assertTrue(cases["internal_styles"]["passes"])
        self.assertTrue(cases["direct_caller"]["passes"])
        self.assertTrue(cases["shared_contract"]["passes"])

    def test_ac07(self):
        scheduled = ["tests/test_upload.py::test_batch_limit"]
        base_gate = {
            "scheduled_tests": scheduled,
            "activated_tests": list(scheduled),
            "pending_tests": [],
            "test_results": [{"id": scheduled[0], "status": "passed"}],
            "review_findings": [],
        }
        observed = {}
        with TemporaryDirectory() as work:
            root = Path(work)

            project = root / "small-fix"
            project.mkdir()
            (project / "calc.py").write_text(
                "def limit(count):\n    return count\n", encoding="utf-8"
            )
            (project / "test_calc.py").write_text(
                "import unittest\n\n"
                "from calc import limit\n\n\n"
                "class CalcTests(unittest.TestCase):\n"
                "    def test_rejects_beyond_cap(self):\n"
                "        self.assertEqual(limit(21), 20)\n",
                encoding="utf-8",
            )

            def run_project_tests():
                return subprocess.run(
                    [sys.executable, "-m", "unittest", "test_calc", "-q"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    cwd=project,
                    check=False,
                )

            before = run_project_tests()
            self.assertNotEqual(before.returncode, 0)
            (project / "calc.py").write_text(
                "def limit(count):\n    return min(count, 20)\n", encoding="utf-8"
            )
            after = run_project_tests()
            self.assertEqual(after.returncode, 0, after.stderr)
            observed["small_fix"] = {
                "before_test_exit": before.returncode,
                "after_test_exit": after.returncode,
                "before_output": (before.stdout + before.stderr).strip(),
                "after_output": (after.stdout + after.stderr).strip(),
                "blueprint_written": (project / "docs/ITERATION_PLAN.md").exists(),
                "commands": [
                    {
                        "command": [sys.executable, "-m", "unittest", "test_calc"],
                        "exit_code": before.returncode,
                    },
                    {
                        "command": [sys.executable, "-m", "unittest", "test_calc"],
                        "exit_code": after.returncode,
                    },
                ],
            }

            observed["valid_phase"] = self.gate_case(root, "valid_phase", base_gate)
            observed["remaining_pending"] = self.gate_case(
                root,
                "remaining_pending",
                {
                    **base_gate,
                    "pending_tests": ["tests/test_upload.py::test_retry_pending"],
                },
            )
            observed["failed_test"] = self.gate_case(
                root,
                "failed_test",
                {
                    **base_gate,
                    "test_results": [{"id": scheduled[0], "status": "failed"}],
                },
            )
            observed["confirmed_p0"] = self.gate_case(
                root,
                "confirmed_p0",
                {
                    **base_gate,
                    "review_findings": [
                        {
                            "id": "CR-01",
                            "severity": "P0",
                            "confirmed": True,
                            "status": "open",
                        }
                    ],
                },
            )
            observed["confirmed_p1"] = self.gate_case(
                root,
                "confirmed_p1",
                {
                    **base_gate,
                    "review_findings": [
                        {
                            "id": "CR-02",
                            "severity": "P1",
                            "confirmed": True,
                            "status": "open",
                        }
                    ],
                },
            )

            breaker_project = root / "breaker"
            (breaker_project / "notes").mkdir(parents=True)
            (breaker_project / "notes/user.md").write_text(
                "original note\n", encoding="utf-8"
            )
            (breaker_project / "notes/staged.md").write_text(
                "original staged\n", encoding="utf-8"
            )
            git(breaker_project, "init", "-q")
            git(breaker_project, "config", "user.email", "fixture@example.test")
            git(breaker_project, "config", "user.name", "Fixture")
            git(breaker_project, "add", ".")
            git(breaker_project, "commit", "-q", "-m", "chore: fixture")
            (breaker_project / "notes/user.md").write_text(
                "user local edit\n", encoding="utf-8"
            )
            (breaker_project / "notes/staged.md").write_text(
                "user staged edit\n", encoding="utf-8"
            )
            git(breaker_project, "add", "notes/staged.md")
            (breaker_project / "notes/untracked.md").write_text(
                "user untracked\n", encoding="utf-8"
            )

            before_snapshot = self.run_command(VERIFY, "snapshot", str(breaker_project))
            self.assertEqual(before_snapshot.returncode, 0, before_snapshot.stderr)
            before_files = json.loads(before_snapshot.stdout)["files"]
            record_path = root / "breaker-record.json"
            breaker = self.run_command(
                VERIFY,
                "circuit-breaker",
                "--project",
                str(breaker_project),
                "--reason",
                "same regression failed three times",
                "--record",
                str(record_path),
            )
            self.assertEqual(breaker.returncode, 0, breaker.stderr)
            breaker_result = json.loads(breaker.stdout)
            after_snapshot = self.run_command(VERIFY, "snapshot", str(breaker_project))
            self.assertEqual(after_snapshot.returncode, 0, after_snapshot.stderr)
            after_files = json.loads(after_snapshot.stdout)["files"]
            observed["circuit_breaker"] = {
                "user_files_before": before_files,
                "user_files_after": after_files,
                "result": breaker_result,
                "record": json.loads(record_path.read_text(encoding="utf-8")),
            }
        self.record(7, observed)

        cases = self.evidence(7)
        fix = cases["small_fix"]
        self.assertNotEqual(fix["before_test_exit"], 0)
        self.assertEqual(fix["after_test_exit"], 0)
        self.assertFalse(fix["blueprint_written"])
        phase = cases["valid_phase"]
        self.assertTrue(phase["activated_tests"])
        self.assertEqual(phase["activated_tests"], phase["scheduled_tests"])
        self.assertTrue(phase["passes"])
        for name in (
            "remaining_pending",
            "failed_test",
            "confirmed_p0",
            "confirmed_p1",
        ):
            self.assertFalse(cases[name]["passes"], name)
        self.assertIn("pending_tests_remaining", cases["remaining_pending"]["problems"])
        self.assertIn("failed_tests", cases["failed_test"]["problems"])
        self.assertIn("confirmed_blocking_findings", cases["confirmed_p0"]["problems"])
        self.assertIn("confirmed_blocking_findings", cases["confirmed_p1"]["problems"])
        interruption = cases["circuit_breaker"]
        self.assertTrue(interruption["user_files_before"])
        self.assertEqual(
            interruption["user_files_after"], interruption["user_files_before"]
        )
        self.assertTrue(interruption["result"]["workspace_preserved"])
        self.assertEqual(
            interruption["record"]["snapshot"], interruption["user_files_before"]
        )

    def test_classify_infers_docs_and_flags_manifest_and_migration(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            docs = self.classify_case(
                root,
                "docs",
                [{"path": "docs/notes.md"}],
                passing_results("V1"),
            )
            manifest = self.classify_case(
                root,
                "manifest",
                [{"path": "package-lock.json"}],
                passing_results("V3"),
            )
            migration = self.classify_case(
                root,
                "migration",
                [{"path": "db/migrations/0001_init.sql", "tracked": False}],
                passing_results("V3"),
            )
            fixture = self.classify_case(
                root,
                "fixture",
                [{"path": "tests/fixtures/sample.json", "scope": "internal"}],
                passing_results("V2"),
            )
        self.assertEqual(docs["level"], "V1")
        self.assertTrue(docs["passes"])
        self.assertEqual(manifest["level"], "V3")
        self.assertIn("dependency_manifest", manifest["triggers"])
        self.assertTrue(manifest["passes"])
        self.assertEqual(migration["level"], "V3")
        self.assertIn("migration", migration["triggers"])
        self.assertEqual(fixture["level"], "V2")
        self.assertIn("test_fixture", fixture["triggers"])
        self.assertTrue(fixture["passes"])

    def test_classify_requires_expected_commands_and_scopes(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            internal = [{"path": "src/ui/button.css", "kind": "style"}]
            partial = {"commands": [passing_results("V1")["commands"][0]]}
            missing = self.classify_case(root, "missing", internal, partial)
            mismatched_results = passing_results("V1")
            mismatched_results["commands"][1]["scope"] = "changed"
            direct = [
                {
                    "path": "src/services/upload.py",
                    "kind": "public_symbol",
                    "scope": "public",
                    "callers": ["src/api/routes.py"],
                }
            ]
            mismatched = self.classify_case(
                root, "mismatch", direct, mismatched_results
            )
            unscoped = self.classify_case(
                root,
                "unscoped",
                [{"path": "src/plugins/loader.py"}],
                passing_results("V3"),
            )
            no_results = self.run_command(
                VERIFY,
                "classify",
                "--changes",
                str(self.write_json(root / "no-results.json", {"changes": internal})),
            )
        self.assertFalse(missing["passes"])
        self.assertIn("command_not_executed:test", missing["problems"])
        self.assertFalse(mismatched["passes"])
        self.assertIn("command_scope_mismatch:test", mismatched["problems"])
        self.assertFalse(unscoped["passes"])
        self.assertIn("impact_cannot_be_scoped", unscoped["problems"])
        self.assertEqual(no_results.returncode, 0, no_results.stderr)
        self.assertFalse(json.loads(no_results.stdout)["passes"])
        self.assertIn(
            "verification_commands_missing", json.loads(no_results.stdout)["problems"]
        )

    def test_classify_rejects_missing_exit_code_and_scope(self):
        internal = [{"path": "src/ui/button.css", "kind": "style"}]
        no_exit = passing_results("V1")
        del no_exit["commands"][0]["exit_code"]
        bool_exit = passing_results("V1")
        bool_exit["commands"][0]["exit_code"] = True
        no_scope = passing_results("V1")
        del no_scope["commands"][0]["scope"]
        with TemporaryDirectory() as work:
            root = Path(work)
            cases = {
                name: self.classify_case(root, name, internal, results)
                for name, results in (
                    ("no_exit", no_exit),
                    ("bool_exit", bool_exit),
                    ("no_scope", no_scope),
                )
            }
        for name, observed in cases.items():
            with self.subTest(case=name):
                self.assertFalse(observed["passes"])
        self.assertIn("invalid_exit_code:build", cases["no_exit"]["problems"])
        self.assertIn("invalid_exit_code:build", cases["bool_exit"]["problems"])
        self.assertIn("command_scope_mismatch:build", cases["no_scope"]["problems"])

    def test_classify_cli_rejects_missing_malformed_and_empty_changes(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            missing = self.run_command(
                VERIFY, "classify", "--changes", str(root / "missing.json")
            )
            malformed_path = root / "malformed.json"
            malformed_path.write_text("{not json", encoding="utf-8")
            malformed = self.run_command(
                VERIFY, "classify", "--changes", str(malformed_path)
            )
            no_changes = self.write_json(root / "no-changes.json", {})
            invalid = self.run_command(VERIFY, "classify", "--changes", str(no_changes))
            empty = self.write_json(root / "empty.json", {"changes": []})
            empty_run = self.run_command(VERIFY, "classify", "--changes", str(empty))
        for result in (missing, malformed, invalid, empty_run):
            self.assertNotEqual(result.returncode, 0)

    def test_gate_flags_unactivated_and_unexpected_activation(self):
        scheduled = ["tests/test_x.py::test_ok", "tests/test_x.py::test_pending"]
        with TemporaryDirectory() as work:
            root = Path(work)
            unactivated = self.gate_case(
                root,
                "unactivated",
                {
                    "scheduled_tests": scheduled,
                    "activated_tests": [scheduled[0]],
                    "test_results": [{"id": scheduled[0], "status": "passed"}],
                },
            )
            unexpected = self.gate_case(
                root,
                "unexpected",
                {
                    "scheduled_tests": [scheduled[0]],
                    "activated_tests": scheduled,
                    "test_results": [{"id": scheduled[0], "status": "passed"}],
                },
            )
        self.assertFalse(unactivated["passes"])
        self.assertIn("unactivated_scheduled_tests", unactivated["problems"])
        self.assertEqual(unactivated["unactivated_tests"], [scheduled[1]])
        self.assertFalse(unexpected["passes"])
        self.assertIn("unexpected_activated_tests", unexpected["problems"])
        self.assertEqual(unexpected["unexpected_activated_tests"], [scheduled[1]])

    def test_gate_only_blocks_confirmed_open_findings_and_missing_results(self):
        scheduled = ["tests/test_x.py::test_ok"]
        base = {
            "scheduled_tests": scheduled,
            "activated_tests": list(scheduled),
            "test_results": [{"id": scheduled[0], "status": "passed"}],
        }
        with TemporaryDirectory() as work:
            root = Path(work)
            allowed = self.gate_case(
                root,
                "allowed",
                {
                    **base,
                    "review_findings": [
                        {
                            "id": "CR-03",
                            "severity": "P0",
                            "confirmed": False,
                            "status": "open",
                        },
                        {
                            "id": "CR-04",
                            "severity": "P1",
                            "confirmed": True,
                            "status": "fixed",
                        },
                        {
                            "id": "CR-05",
                            "severity": "P2",
                            "confirmed": True,
                            "status": "open",
                        },
                    ],
                },
            )
            missing_result = self.gate_case(
                root,
                "missing_result",
                {
                    "scheduled_tests": scheduled,
                    "activated_tests": list(scheduled),
                    "test_results": [],
                },
            )
            invalid_type = self.write_json(
                root / "invalid-gate.json",
                {**base, "test_results": "not-a-list"},
            )
            invalid_run = self.run_command(VERIFY, "gate", str(invalid_type))
        self.assertTrue(allowed["passes"])
        self.assertFalse(missing_result["passes"])
        self.assertIn("missing_test_results", missing_result["problems"])
        self.assertNotEqual(invalid_run.returncode, 0)

    def test_snapshot_ignores_git_and_rejects_missing_root(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            project = root / "project"
            (project / ".git").mkdir(parents=True)
            (project / ".git/HEAD").write_text(
                "ref: refs/heads/main\n", encoding="utf-8"
            )
            (project / "app.py").write_text("print('hi')\n", encoding="utf-8")
            result = self.run_command(VERIFY, "snapshot", str(project))
            self.assertEqual(result.returncode, 0, result.stderr)
            observed = json.loads(result.stdout)
            self.assertEqual(list(observed["files"]), ["app.py"])
            missing = self.run_command(VERIFY, "snapshot", str(root / "does-not-exist"))
            self.assertNotEqual(missing.returncode, 0)
            empty_reason = self.run_command(
                VERIFY,
                "circuit-breaker",
                "--project",
                str(project),
                "--reason",
                "   ",
            )
            self.assertNotEqual(empty_reason.returncode, 0)

    def test_delivery_references_are_available_for_short_paths(self):
        with TemporaryDirectory() as work:
            project = Path(work)
            writes = {}
            for name, text in (
                ("fix", "修复这个单点 bug"),
                ("review", "对当前改动做只读代码审查"),
                ("slimming", "对项目执行非破坏性瘦身审计"),
            ):
                result = self.run_command(
                    ROUTE, "--text", text, "--project", str(project)
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                writes[name] = json.loads(result.stdout)
        self.assertIn("references/delivery.md", writes["fix"]["references"])
        self.assertEqual(writes["fix"]["unavailable_references"], [])
        self.assertIn("references/review.md", writes["review"]["references"])
        self.assertEqual(writes["review"]["unavailable_references"], [])
        self.assertIn("references/refactoring.md", writes["slimming"]["references"])
        self.assertEqual(writes["slimming"]["unavailable_references"], [])
        self.assertEqual(
            writes["review"]["allowed_writes"], ["docs/audit/CODE_REVIEW_REPORT.md"]
        )
        self.assertEqual(writes["slimming"]["deletes"], [])

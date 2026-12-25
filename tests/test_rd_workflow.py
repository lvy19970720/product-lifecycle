import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.test_state import git

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/product-lifecycle/scripts"


def run(script, *args, cwd=None):
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPTS / script), *map(str, args)],
        cwd=cwd,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


class ResearchWorkflowTests(unittest.TestCase):
    def output(self, script, *args, cwd=None):
        result = run(script, *args, cwd=cwd)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_rd_ac1(self):
        read_only = self.output(
            "route.py",
            "--request",
            "分析一下对于我们工程是否有帮助",
            "--reference",
            "性能优化，发布准备，做到提测，修改前端页面",
        )
        self.assertEqual(read_only["write_scope"], "none")
        self.assertFalse(read_only["needs_clarification"])
        self.assertNotIn("references/frontend.md", read_only["references"])
        with TemporaryDirectory() as work:
            root = Path(work)
            route = self.output(
                "route.py",
                "--request",
                "只整理 docs/a.md 和 docs/b.md",
                "--reference",
                "上线发布并修改服务端代码",
            )
            self.assertEqual(route["allowed_writes"], ["docs/a.md", "docs/b.md"])
            route_path = root / "route.json"
            route_path.write_text(json.dumps(route), encoding="utf-8")
            verdict = run(
                "product.py",
                "guard-write",
                "--route",
                route_path,
                "--project",
                root,
                "--write",
                "docs/a.md",
                "--write",
                "docs/c.md",
            )
            guard = json.loads(verdict.stdout)
            self.assertEqual(guard["permitted_writes"], ["docs/a.md"])
            self.assertFalse(guard["passes"])
        micro = self.output("route.py", "--text", "单点修复上传失败")
        self.assertEqual(micro["mode"], "micro")

    def test_rd_ac2(self):
        with TemporaryDirectory() as work:
            outer = Path(work)
            project = outer / "project"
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
                "feat(phase-6): previous iteration",
            )
            baseline = git(project, "rev-parse", "HEAD").strip()
            plan = outer / "active.md"
            plan.write_text(
                f"**基线提交**：`{baseline}`\n\n"
                + "".join(
                    f"- [ ] **Phase {number} · Work**\n" for number in range(1, 7)
                )
                + "- [ ] **Phase 7 · Release**\n  - **前置依赖**：Phase 1～6。\n",
                encoding="utf-8",
            )
            inner = self.output("check.py", project, "--plan", plan, cwd=project)
            external = self.output(
                "check.py", outer, "--project", project, "--plan", plan
            )
            self.assertEqual(inner["next_phase"], external["next_phase"])
            self.assertEqual(inner["baseline_commit"], baseline)
            self.assertEqual(inner["phases"]["7"]["dependencies"], [1, 2, 3, 4, 5, 6])
            self.assertNotIn("plan_commit_mismatch", inner["blockers"])
            tracked = project / "docs" / "REFACTOR_PLAN.md"
            tracked.parent.mkdir()
            tracked.write_text(plan.read_text(encoding="utf-8"), encoding="utf-8")
            git(project, "add", "docs/REFACTOR_PLAN.md")
            identity = (
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.test",
            )
            git(project, *identity, "commit", "-qm", "docs(plan): start new iteration")
            git(
                project,
                *identity,
                "commit",
                "--allow-empty",
                "-qm",
                "feat(phase-1): unrelated iteration",
            )
            current = self.output("check.py", tracked.parent)
            self.assertEqual(current["next_phase"], 1)
            self.assertTrue(current["can_write"])
            pending = project / "user.txt"
            pending.write_text("keep local changes", encoding="utf-8")
            dirty = self.output("check.py", project)
            self.assertIn("working_tree_conflict", dirty["blockers"])
            self.assertEqual(pending.read_text(encoding="utf-8"), "keep local changes")

    def test_rd_ac3(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            project = root / "project"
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
            spec = root / "gate.json"

            def gate(payload, expected_code):
                spec.write_text(json.dumps(payload), encoding="utf-8")
                response = run("verify.py", "gate", spec, "--project", project)
                self.assertEqual(response.returncode, expected_code, response.stderr)
                verdict = json.loads(response.stdout)
                self.assertEqual(verdict["passes"], expected_code == 0)
                return verdict

            for payload in ({}, {"test_results": [{"id": "test", "status": "failed"}]}):
                with self.subTest(payload=payload):
                    gate(payload, 1)

            contract = {
                "suite": {"ac": "RD-AC3", "kind": "junit", "selector": "tests::test_ok"}
            }
            for name, testcase, code, expected in (
                ("passed", '<testcase classname="tests" name="test_ok"/>', 0, "passed"),
                (
                    "missing",
                    '<testcase classname="tests" name="test_other"/>',
                    1,
                    "missing_or_ambiguous_test",
                ),
                (
                    "skipped",
                    '<testcase classname="tests" name="test_ok"><skipped/></testcase>',
                    1,
                    "skipped",
                ),
                (
                    "failed",
                    '<testcase classname="tests" name="test_ok"><failure/></testcase>',
                    1,
                    "failed",
                ),
            ):
                artifact = root / f"{name}.xml"
                xml = f"<testsuites><testsuite>{testcase}</testsuite></testsuites>"
                receipt = self.output(
                    "verify.py",
                    "collect",
                    "--project",
                    project,
                    "--kind",
                    "junit",
                    "--ac",
                    "RD-AC3",
                    "--artifact",
                    artifact,
                    "--",
                    sys.executable,
                    "-c",
                    f"from pathlib import Path; Path({str(artifact)!r}).write_text({xml!r})",
                )
                payload = {
                    "required_evidence": contract,
                    "evidence": {"suite": receipt},
                }
                verdict = gate(payload, code)
                self.assertEqual(verdict["evidence_status"]["suite"], expected)

            playwright = root / "playwright.json"
            report = {
                "suites": [
                    {
                        "title": "demo.spec.ts",
                        "specs": [
                            {
                                "title": "renders",
                                "tests": [
                                    {
                                        "projectName": "chromium",
                                        "expectedStatus": "passed",
                                        "status": "expected",
                                        "results": [{"status": "passed"}],
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
            playwright_receipt = self.output(
                "verify.py",
                "collect",
                "--project",
                project,
                "--kind",
                "playwright",
                "--ac",
                "RD-AC3",
                "--artifact",
                playwright,
                "--",
                sys.executable,
                "-c",
                f"from pathlib import Path; Path({str(playwright)!r}).write_text({json.dumps(report)!r})",
            )
            browser_gate = {
                "required_evidence": {
                    "browser": {
                        "kind": "playwright",
                        "ac": "RD-AC3",
                        "selector": "demo.spec.ts::renders::chromium",
                    }
                },
                "evidence": {"browser": playwright_receipt},
            }
            gate(browser_gate, 0)
            playwright.write_text("{}", encoding="utf-8")
            self.assertEqual(
                gate(browser_gate, 1)["evidence_status"]["browser"], "invalid_artifact"
            )

            failed = run(
                "verify.py",
                "collect",
                "--project",
                project,
                "--kind",
                "command",
                "--ac",
                "RD-AC3",
                "--artifact",
                root / "failure.log",
                "--",
                sys.executable,
                "-c",
                "raise SystemExit(7)",
            )
            self.assertEqual(failed.returncode, 1)
            self.assertEqual(json.loads(failed.stdout)["exit_code"], 7)

            receipt = json.loads(run("verify.py", "code-snapshot", project).stdout)
            manual = root / "manual.json"
            manual.write_text(
                json.dumps(
                    {
                        "decision": "approved",
                        "ac": "RD-AC3",
                        "snapshot": receipt["snapshot"],
                        "confirmed_by": "fixture",
                        "reason": "reviewed in acceptance fixture",
                    }
                ),
                encoding="utf-8",
            )
            evidence = {
                "snapshot": receipt["snapshot"],
                "kind": "manual",
                "ac": "RD-AC3",
                "summary": "manual review",
                "artifact": str(manual),
                "sha256": hashlib.sha256(manual.read_bytes()).hexdigest(),
            }
            payload = {
                "required_evidence": {"manual": {"kind": "manual", "ac": "RD-AC3"}},
                "evidence": {"manual": evidence},
            }
            gate(payload, 0)
            (project / "local.txt").write_text("changed patch", encoding="utf-8")
            self.assertEqual(gate(payload, 1)["evidence_status"]["manual"], "stale")
            self.assertEqual(
                gate({**payload, "evidence": {}}, 1)["evidence_status"]["manual"],
                "missing",
            )

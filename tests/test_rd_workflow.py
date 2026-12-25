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

    @unittest.skip("Pending Phase 1: RD-AC1")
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

    @unittest.skip("Pending Phase 1: RD-AC2")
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
            pending = project / "user.txt"
            pending.write_text("keep local changes", encoding="utf-8")
            dirty = self.output("check.py", project, "--plan", plan)
            self.assertIn("working_tree_conflict", dirty["blockers"])
            self.assertEqual(pending.read_text(encoding="utf-8"), "keep local changes")

    @unittest.skip("Pending Phase 2: RD-AC3")
    def test_rd_ac3(self):
        with TemporaryDirectory() as work:
            spec = Path(work) / "gate.json"
            for payload in ({}, {"test_results": [{"id": "test", "status": "failed"}]}):
                with self.subTest(payload=payload):
                    spec.write_text(json.dumps(payload), encoding="utf-8")
                    result = run("verify.py", "gate", spec)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(json.loads(result.stdout)["passes"])

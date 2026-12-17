import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.acceptance import EVIDENCE, AcceptanceCase, snapshot
from tools.validate import validate_package

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "product-lifecycle"
PACKAGE = ROOT / "tools" / "package_skill.py"
ROUTE = SKILL / "scripts" / "route.py"

OLD_ROUTES = (
    "product_iteration",
    "product_iteration",
    "engineering",
    "maintenance",
    "engineering",
    "maintenance",
    "maintenance",
    "performance",
    "engineering",
    "engineering",
    "maintenance",
    "engineering",
    "maintenance",
    "release",
)

LEGACY_PROMPTS = (
    "从零开发一个知识库新产品",
    "存量项目的新版本迭代，加入批量上传",
    "老项目重构并迁移到新架构",
    "修复这个单点 bug，接口返回空值",
    "做一个技术预研 spike 验证可行性",
    "线上紧急故障，先止血",
    "依赖升级并修复安全漏洞 CVE",
    "做性能优化，改善慢查询和可观测性",
    "数据库 Schema 变更并生成迁移脚本",
    "接口契约变更并更新 OpenAPI",
    "治理技术债，补测试和文档治理",
    "大型项目受控并行，多 Agent 协作",
    "项目交接，接管遗留系统审计",
    "改造 CI/CD 流水线和工程基建",
)


class EntryTests(AcceptanceCase):
    def run_command(self, script, *args, cwd=None):
        return subprocess.run(
            [sys.executable, str(script), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=cwd,
            check=False,
        )

    def route(self, text, project=None, cwd=None):
        args = ["--text", text]
        if project is not None:
            args.extend(["--project", str(project)])
        result = self.run_command(ROUTE, *args, cwd=cwd)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def install(self, platform, project, action="install"):
        return self.run_command(
            PACKAGE,
            action,
            "--platform",
            platform,
            "--project",
            str(project),
        )

    def record(self, number, observed):
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        path = EVIDENCE / f"ac{number:02}.json"
        path.write_text(
            json.dumps(observed, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    def test_ac01(self):
        artifacts = EVIDENCE / "ac01"
        if artifacts.exists():
            shutil.rmtree(artifacts)
        artifacts.mkdir(parents=True)
        root = self.artifacts(1)

        installs = {}
        for platform, project in (
            ("codex", root / "codex"),
            ("claude", root / "claude"),
        ):
            project.mkdir(parents=True)
            result = self.install(platform, project)
            self.assertEqual(result.returncode, 0, result.stderr)
            installs[platform] = json.loads(result.stdout)

        codex = root / "codex/.agents/skills/product-lifecycle"
        claude = root / "claude/.claude/skills/product-lifecycle"
        for skill in (codex, claude):
            self.assertEqual(validate_package(skill), [])
            self.assertIn("SKILL.md", snapshot(skill))
        self.assertEqual(snapshot(codex), snapshot(claude))

        standalone = self.run_command(
            codex / "scripts/route.py", "--text", "只读代码审查"
        )
        self.assertEqual(standalone.returncode, 0, standalone.stderr)
        self.assertEqual(json.loads(standalone.stdout)["mode"], "review")

        conflict_project = root / "conflict"
        conflict_target = conflict_project / ".agents/skills/product-lifecycle"
        conflict_target.mkdir(parents=True)
        (conflict_target / "SKILL.md").write_text(
            "user modified skill instructions\n", encoding="utf-8"
        )
        before = snapshot(conflict_target)
        conflict_run = self.install("codex", conflict_project)
        after = snapshot(conflict_target)

        self.record(
            1,
            {
                "installs": installs,
                "conflicting_install": {
                    "exit_code": conflict_run.returncode,
                    "result": json.loads(conflict_run.stdout),
                    "stderr": conflict_run.stderr,
                    "before": before,
                    "after": after,
                },
            },
        )

        self.assertEqual(installs["codex"]["status"], "installed")
        self.assertEqual(installs["claude"]["status"], "installed")
        conflict = self.evidence(1)["conflicting_install"]
        self.assertNotEqual(conflict["exit_code"], 0)
        self.assertIn("SKILL.md", conflict["before"])
        self.assertEqual(conflict["after"], conflict["before"])
        self.assertEqual(conflict["result"]["status"], "conflict")

    def test_ac08(self):
        legacy_cases = []
        for scenario, prompt in enumerate(LEGACY_PROMPTS, 1):
            route = self.route(prompt)
            legacy_cases.append(
                {
                    "scenario": scenario,
                    "input": prompt,
                    "primary_route": route["primary_route"],
                    "mode": route["mode"],
                    "legacy_scenario": route["legacy_scenario"],
                    "references": route["references"],
                    "unavailable_references": route["unavailable_references"],
                }
            )

        review = self.route("对当前改动做只读代码审查")

        with TemporaryDirectory() as work:
            project = Path(work) / "legacy-app"
            source = project / "src" / "legacy_helpers.py"
            source.parent.mkdir(parents=True)
            source.write_text("def legacy_helper():\n    return 1\n", encoding="utf-8")
            before = snapshot(project)
            slimming = self.route(
                "对项目执行非破坏性瘦身审计，区分确定与疑似死代码",
                project=project,
                cwd=project,
            )
            after = snapshot(project)
            suspected_removed = sorted(set(before) - set(after))

        with TemporaryDirectory() as work:
            project = Path(work)
            before = snapshot(project)
            ambiguous = self.route("按手册 C 执行", cwd=project)
            after = snapshot(project)
            writes = sorted(
                path
                for path in set(before) | set(after)
                if before.get(path) != after.get(path)
            )

        backend = self.route("后端服务调整接口参数并补充测试")
        backend_frontend = [
            reference
            for reference in backend["references"]
            if "frontend" in reference.lower()
        ]

        self.record(
            8,
            {
                "legacy_cases": legacy_cases,
                "review": {
                    "input": "对当前改动做只读代码审查",
                    "mode": review["mode"],
                    "allowed_writes": review["allowed_writes"],
                },
                "slimming": {
                    "input": "对项目执行非破坏性瘦身审计，区分确定与疑似死代码",
                    "mode": slimming["mode"],
                    "suspected_files_removed": suspected_removed,
                    "allowed_writes": slimming["allowed_writes"],
                    "deletes": slimming["deletes"],
                },
                "ambiguous": {
                    "input": "按手册 C 执行",
                    "needs_clarification": ambiguous["needs_clarification"],
                    "writes": writes,
                    "allowed_writes": ambiguous["allowed_writes"],
                },
                "backend": {
                    "input": "后端服务调整接口参数并补充测试",
                    "references": backend["references"],
                    "frontend_references_loaded": backend_frontend,
                },
            },
        )

        cases = self.evidence(8)
        self.assertEqual(len(cases["legacy_cases"]), len(OLD_ROUTES))
        routes_by_number = {
            case["scenario"]: case["primary_route"] for case in cases["legacy_cases"]
        }
        self.assertEqual(routes_by_number, dict(enumerate(OLD_ROUTES, 1)))
        for case in cases["legacy_cases"]:
            with self.subTest(scenario=case["scenario"]):
                self.assertEqual(case["legacy_scenario"], case["scenario"])
                self.assertIn("references/core.md", case["references"])
                expected_unavailable = [
                    reference
                    for reference in case["references"]
                    if not (SKILL / reference).is_file()
                ]
                self.assertEqual(case["unavailable_references"], expected_unavailable)
        self.assertEqual(cases["review"]["mode"], "review")
        self.assertEqual(cases["slimming"]["mode"], "slimming")
        self.assertEqual(cases["slimming"]["suspected_files_removed"], [])
        self.assertEqual(cases["slimming"]["deletes"], [])
        self.assertTrue(cases["ambiguous"]["needs_clarification"])
        self.assertEqual(cases["ambiguous"]["writes"], [])
        self.assertEqual(cases["backend"]["frontend_references_loaded"], [])

    def test_preview_reports_changes_without_writing(self):
        with TemporaryDirectory() as work:
            project = Path(work)
            result = self.install("codex", project, action="preview")
            self.assertEqual(result.returncode, 0, result.stderr)
            observed = json.loads(result.stdout)
            self.assertEqual(observed["status"], "preview")
            self.assertTrue(
                any(item["action"] == "create" for item in observed["planned"])
            )
            target = project / ".agents/skills/product-lifecycle"
            self.assertFalse(target.exists())

    def test_rollback_keeps_user_modified_files(self):
        with TemporaryDirectory() as work:
            project = Path(work)
            installed = self.install("claude", project)
            self.assertEqual(installed.returncode, 0, installed.stderr)
            target = project / ".claude/skills/product-lifecycle"
            (target / "SKILL.md").write_text("local change\n", encoding="utf-8")
            (target / "user-notes.md").write_text("keep me\n", encoding="utf-8")

            rollback = self.install("claude", project, action="uninstall")
            self.assertEqual(rollback.returncode, 0, rollback.stderr)
            observed = json.loads(rollback.stdout)
            self.assertEqual(observed["status"], "rolled_back")
            self.assertIn("SKILL.md", snapshot(target))
            self.assertIn("user-notes.md", snapshot(target))
            self.assertNotIn("references/core.md", snapshot(target))
            self.assertNotIn("scripts/route.py", snapshot(target))

    def make_directory_link(self, link, target):
        link.parent.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            result = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(target)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if result.returncode != 0:
                self.fail(
                    f"Could not create junction for isolation test: {result.stderr}"
                )
        else:
            os.symlink(target, link, target_is_directory=True)

    def test_install_rejects_target_escaping_project_via_link(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            project = root / "project"
            project.mkdir()
            outside = root / "outside"
            outside.mkdir()
            self.make_directory_link(project / ".agents", outside)

            result = self.install("codex", project)
            self.assertNotEqual(result.returncode, 0)
            observed = json.loads(result.stdout)
            self.assertEqual(observed["status"], "invalid_target")
            self.assertEqual(list(outside.iterdir()), [])

            target = outside / "skills" / "product-lifecycle"
            target.mkdir(parents=True)
            (target / "SKILL.md").write_text("keep\n", encoding="utf-8")
            rollback = self.install("codex", project, action="uninstall")
            self.assertNotEqual(rollback.returncode, 0)
            self.assertTrue((target / "SKILL.md").is_file())

    def test_install_reports_type_conflict_without_partial_write(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            project = root / "project"
            target = project / ".agents/skills/product-lifecycle"
            (target / "SKILL.md").mkdir(parents=True)
            before = snapshot(project)
            result = self.install("codex", project)
            after = snapshot(project)
            preview = self.install("codex", project, action="preview")

            parent_project = root / "parent-conflict"
            parent_target = parent_project / ".claude/skills/product-lifecycle"
            parent_target.mkdir(parents=True)
            (parent_target / "scripts").write_text(
                "not a directory\n", encoding="utf-8"
            )
            parent_before = snapshot(parent_project)
            parent_result = self.install("claude", parent_project)
            parent_after = snapshot(parent_project)
        self.assertNotEqual(result.returncode, 0)
        observed = json.loads(result.stdout)
        self.assertEqual(observed["status"], "conflict")
        self.assertTrue(
            any(
                item["path"] == "SKILL.md" and item["reason"] == "type_conflict"
                for item in observed["conflicts"]
            )
        )
        self.assertEqual(after, before)
        preview_observed = json.loads(preview.stdout)
        self.assertEqual(preview_observed["status"], "preview_conflict")
        self.assertFalse(
            any(item["path"] == "SKILL.md" for item in preview_observed["planned"])
        )
        self.assertNotEqual(parent_result.returncode, 0)
        parent_observed = json.loads(parent_result.stdout)
        self.assertEqual(parent_observed["status"], "conflict")
        self.assertTrue(
            any(
                item["path"].startswith("scripts/")
                and item["reason"] == "type_conflict"
                for item in parent_observed["conflicts"]
            )
        )
        self.assertEqual(parent_after, parent_before)

    def test_validate_package_works_without_path_is_junction(self):
        original = getattr(Path, "is_junction", None)
        if original is None:
            self.skipTest("Path.is_junction is unavailable on this Python version")
        try:
            Path.is_junction = None
            self.assertEqual(validate_package(SKILL), [])
        finally:
            Path.is_junction = original

    def test_frontend_reference_loads_only_for_frontend_tasks(self):
        frontend = self.route("修改 React 页面的样式与交互")
        backend = self.route("后端服务调整接口参数并补充测试")
        self.assertIn("references/frontend.md", frontend["references"])
        self.assertNotIn("references/frontend.md", backend["references"])

    def test_approved_plan_routes_to_test_delivery(self):
        route = self.route("方案通过，做到提测。")
        self.assertFalse(route["needs_clarification"])
        self.assertEqual(route["mode"], "deliver")
        self.assertEqual(
            route["stop_position"], "stop_at_test_delivery_with_manual_checklist"
        )
        self.assertIn("references/delivery.md", route["references"])
        self.assertEqual(route["write_scope"], "authorized_project_files")

    def test_delivery_phrase_does_not_override_readonly_or_specialist_intents(self):
        cases = {
            "方案通过后只做只读代码审查": ("review", "audit_report"),
            "方案通过，准备上线": ("release_prepare", "release_report"),
            "方案通过，先做性能优化": ("micro", "authorized_project_files"),
        }
        for prompt, (expected_mode, expected_scope) in cases.items():
            with self.subTest(prompt=prompt):
                route = self.route(prompt)
                self.assertFalse(route["needs_clarification"])
                self.assertEqual(route["mode"], expected_mode)
                self.assertEqual(route["write_scope"], expected_scope)
                self.assertNotEqual(
                    route["stop_position"],
                    "stop_at_test_delivery_with_manual_checklist",
                )

    def test_ambiguous_legacy_mode_letter_requires_clarification(self):
        for prompt in ("A", "按手册 C 执行", "帮我处理一下"):
            with self.subTest(prompt=prompt):
                route = self.route(prompt)
                self.assertTrue(route["needs_clarification"])
                self.assertEqual(route["allowed_writes"], [])
                self.assertEqual(route["mode"], "clarify")

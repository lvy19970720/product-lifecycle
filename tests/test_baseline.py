import ast
import hashlib
import json
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.acceptance import snapshot
from tests.cases import PROJECT_FILES, RESUME_PLAN
from tools.validate import (
    ROOT,
    SKILL,
    validate_legacy,
    validate_package,
    validate_registration,
    validate_routing,
)


class BaselineTests(unittest.TestCase):
    def test_package_and_registration(self):
        self.assertEqual(validate_package(SKILL), [])
        self.assertEqual(validate_registration(ROOT), [])

    def test_every_pending_acceptance_test_is_discovered(self):
        def iter_cases(suite):
            for item in suite:
                if isinstance(item, unittest.TestSuite):
                    yield from iter_cases(item)
                else:
                    yield item

        suite = unittest.TestLoader().discover(
            str(ROOT / "tests"), top_level_dir=str(ROOT)
        )
        plan = (ROOT / "docs/ITERATION_PLAN.md").read_text(encoding="utf-8")
        declared = {
            int(number): int(phase)
            for number, phase in re.findall(
                r"(?m)^\| AC-(\d+) \|[^\n]+\| Phase (\d+) \|$", plan
            )
        }
        discovered = []
        for case in iter_cases(suite):
            method_name = case.id().rsplit(".", 1)[-1]
            match = re.fullmatch(r"test_ac(\d+)", method_name)
            if not match:
                continue
            number = int(match[1])
            discovered.append(number)
            method = getattr(case, method_name)
            if getattr(method, "__unittest_skip__", False):
                self.assertEqual(
                    method.__unittest_skip_why__,
                    f"Pending Phase {declared[number]}: AC-{number}",
                )
        self.assertEqual(sorted(discovered), sorted(declared))
        self.assertEqual(len(discovered), 13)

    def test_rejects_duplicate_pending_registration_in_completed_phase(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            (root / "docs").mkdir()
            (root / "tests").mkdir()
            (root / "docs/ITERATION_PLAN.md").write_text(
                "| AC-4 | R4 | sample | Phase 1 |\n\n"
                "- [x] **Phase 1 · Sample**\n  - `tests/test_sample.py::test_ac04`\n",
                encoding="utf-8",
            )
            (root / "tests/test_sample.py").write_text(
                "@unittest.skip('Pending Phase 2: AC-4')\n"
                "def test_ac04(): ...\n"
                "def test_ac04(): ...\n",
                encoding="utf-8",
            )
            errors = validate_registration(root)
        self.assertEqual(len(errors), 3)
        self.assertTrue(any("Incorrect pending reason" in error for error in errors))
        self.assertTrue(
            any("Completed Phase 1 still skips" in error for error in errors)
        )
        self.assertTrue(any("Expected one test per AC" in error for error in errors))

    def test_rejects_missing_and_external_references(self):
        with TemporaryDirectory() as work:
            root = Path(work) / "product-lifecycle"
            root.mkdir()
            (root / "references").mkdir()
            (root / "references/guide.md").write_text("# Guide\n", encoding="utf-8")
            (root / "SKILL.md").write_text(
                "---\nname: product-lifecycle\ndescription: Example\n---\n"
                "[valid](references/guide.md#guide)\n"
                "[missing](references/no.md)\n[external](../elsewhere.md)\n"
                "[web](https://example.test/path)\n"
                "`[inline example](missing.md)`\n"
                "```markdown\n[example](missing.md)\n```\n",
                encoding="utf-8",
            )
            errors = validate_package(root)
        self.assertEqual(len(errors), 2)
        self.assertTrue(any("Missing local link" in error for error in errors))
        self.assertTrue(
            any("Link leaves the skill package" in error for error in errors)
        )

    def test_routing_table_matches_route_rules_and_entry_stays_slim(self):
        row = "| 1 0-1 全新项目 | 从零 | `product_iteration` | `blueprint` | "
        with TemporaryDirectory() as work:
            root = Path(work) / "product-lifecycle"
            (root / "references").mkdir(parents=True)
            (root / "scripts").mkdir()
            (root / "SKILL.md").write_text(
                "---\nname: product-lifecycle\ndescription: Example\n---\n"
                "[core](references/core.md) [routing](references/routing.md)\n",
                encoding="utf-8",
            )
            (root / "references/routing.md").write_text(
                "| 场景 | 识别词 | 主流程 | 模式 | 专项参考 |\n"
                "| --- | --- | --- | --- | --- |\n"
                f"{row}`references/product.md`、`assets/PRD.md`，"
                "蓝图写入 `docs/ITERATION_PLAN.md` |\n",
                encoding="utf-8",
            )
            (root / "scripts/route.py").write_text(
                "RULES = (\n"
                "    {'scenario': 1, 'primary_route': 'product_iteration', "
                "'mode': 'blueprint', "
                "'references': ('references/product.md', 'assets/PRD.md')},\n"
                "    {'scenario': None, 'primary_route': 'review', "
                "'mode': 'review', 'references': ()},\n"
                ")\n",
                encoding="utf-8",
            )
            self.assertEqual(validate_routing(root), [])

            (root / "references/routing.md").write_text(
                "| 场景 | 识别词 | 主流程 | 模式 | 专项参考 |\n"
                "| --- | --- | --- | --- | --- |\n"
                "| 1 0-1 全新项目 | 从零 | `product_iteration` | `micro` | "
                "`references/design.md` |\n",
                encoding="utf-8",
            )
            (root / "SKILL.md").write_text(
                "---\nname: product-lifecycle\ndescription: Example\n---\n"
                "[core](references/core.md) `assets/PRD.md`\n",
                encoding="utf-8",
            )
            errors = validate_routing(root)
        self.assertTrue(any("mode micro" in error for error in errors))
        self.assertTrue(any("references" in error for error in errors))
        self.assertTrue(
            any("SKILL.md repeats stage resources" in error for error in errors)
        )

    def test_exercises_isolated_normal_and_blocked_project_inputs(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            for case, files in PROJECT_FILES.items():
                for name, content in files.items():
                    path = root / case / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(content, encoding="utf-8")
                self.assertEqual(set(snapshot(root / case)), set(files))

            project = root / "mixed"
            plans = project / "docs"
            plans.mkdir()
            (plans / "ITERATION_PLAN.md").write_text(RESUME_PLAN, encoding="utf-8")
            before_conflict = snapshot(project)
            (plans / "REFACTOR_PLAN.md").write_text(RESUME_PLAN, encoding="utf-8")
            after_conflict = snapshot(project)
            self.assertEqual(
                set(after_conflict) - set(before_conflict), {"docs/REFACTOR_PLAN.md"}
            )
            self.assertEqual(
                after_conflict["docs/ITERATION_PLAN.md"],
                before_conflict["docs/ITERATION_PLAN.md"],
            )
            self.assertFalse((project / ".git").exists())

    def test_v2_2_sources_are_individually_verifiable(self):
        manifest = json.loads(
            (ROOT / "tests/fixtures/legacy_sources.json").read_text(encoding="utf-8")
        )
        self.assertEqual(len(manifest), 11)
        plan = (ROOT / "docs/ITERATION_PLAN.md").read_text(encoding="utf-8")
        for name, digest in manifest.items():
            self.assertIn(f"`{name}`", plan)
            self.assertRegex(digest, r"^[0-9a-f]{64}$")

        with TemporaryDirectory() as work:
            root = Path(work)
            self.assertEqual(len(validate_legacy(root)), 11)
            sample = b"local changes\n"
            name = next(iter(manifest))
            (root / name).write_bytes(sample)
            self.assertNotEqual(hashlib.sha256(sample).hexdigest(), manifest[name])
            self.assertTrue(any(name in error for error in validate_legacy(root)))

    def test_acceptance_bodies_contain_behavioral_assertions(self):
        for path in sorted((ROOT / "tests").glob("test_*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for method in ast.walk(tree):
                if not isinstance(method, ast.FunctionDef) or not re.fullmatch(
                    r"test_ac\d+", method.name
                ):
                    continue
                with self.subTest(test=method.name):
                    calls = [
                        node for node in ast.walk(method) if isinstance(node, ast.Call)
                    ]
                    assertions = [
                        call
                        for call in calls
                        if isinstance(call.func, ast.Attribute)
                        and call.func.attr.startswith("assert")
                    ]
                    self.assertGreaterEqual(len(assertions), 2)
                    for call in assertions:
                        self.assertFalse(
                            all(isinstance(arg, ast.Constant) for arg in call.args)
                        )

import unittest

from tests.acceptance import AcceptanceCase, snapshot
from tools.validate import validate_package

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


class EntryTests(AcceptanceCase):
    @unittest.skip("Pending Phase 2: AC-1")
    def test_ac01(self):
        root = self.artifacts(1)
        codex = root / "codex/.agents/skills/product-lifecycle"
        claude = root / "claude/.claude/skills/product-lifecycle"
        for skill in (codex, claude):
            self.assertEqual(validate_package(skill), [])
            self.assertIn("SKILL.md", snapshot(skill))
        self.assertEqual(snapshot(codex), snapshot(claude))
        conflict = self.evidence(1)["conflicting_install"]
        self.assertNotEqual(conflict["exit_code"], 0)
        self.assertIn("SKILL.md", conflict["before"])
        self.assertEqual(conflict["after"], conflict["before"])

    @unittest.skip("Pending Phase 2: AC-8")
    def test_ac08(self):
        cases = self.evidence(8)
        self.assertEqual(len(cases["legacy_cases"]), len(OLD_ROUTES))
        routes_by_number = {
            case["scenario"]: case["primary_route"] for case in cases["legacy_cases"]
        }
        self.assertEqual(routes_by_number, dict(enumerate(OLD_ROUTES, 1)))
        self.assertEqual(cases["review"]["mode"], "review")
        self.assertEqual(cases["slimming"]["mode"], "slimming")
        self.assertEqual(cases["slimming"]["suspected_files_removed"], [])
        self.assertTrue(cases["ambiguous"]["needs_clarification"])
        self.assertEqual(cases["ambiguous"]["writes"], [])
        self.assertEqual(cases["backend"]["frontend_references_loaded"], [])

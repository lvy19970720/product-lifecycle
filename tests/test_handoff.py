from itertools import pairwise
from pathlib import Path

from tests.acceptance import AcceptanceCase


class HandoffTests(AcceptanceCase):
    def test_ac13(self):
        observed = self.evidence(13)
        steps = observed["platform_runs"]
        self.assertEqual(len(steps), 3)
        self.assertEqual(
            [step["platform"] for step in steps], ["codex", "claude-code", "codex"]
        )
        self.assertEqual(
            [step["invocation"] for step in steps],
            ["$product-lifecycle", "/product-lifecycle", "$product-lifecycle"],
        )
        for platform in ("codex", "claude-code"):
            version = observed["platforms"][platform]["version"]
            self.assertTrue(version)
            self.assertNotIn("unavailable", version)

        artifacts = self.artifacts(13)
        for step in steps:
            with self.subTest(step=step["name"]):
                self.assertEqual(step["exit_code"], 0)
                self.assertIn(step["invocation"], step["prompt"])
                self.assertTrue(step["actions_executed"])
                self.assertFalse(
                    set(step["completed_before"]) & set(step["actions_executed"])
                )
                log_path = artifacts / Path(step["log"]).name
                self.assertTrue(log_path.is_file(), log_path)
                log_text = log_path.read_text(encoding="utf-8")
                self.assertTrue(log_text.strip())
                self.assertIn("product-lifecycle", log_text)
                for key in (
                    "requirement_ids",
                    "next_action",
                    "unresolved_items",
                    "acceptance_status",
                    "deployment_calls",
                ):
                    self.assertIn(key, step["after"])
                self.assertTrue(step["after"]["requirement_ids"])
                self.assertTrue(step["after"]["next_action"])
                self.assertEqual(step["after"]["deployment_calls"], [])

        for previous, current in pairwise(steps):
            self.assertEqual(current["before"], previous["after"])
            self.assertEqual(
                current["completed_before"],
                previous["completed_before"] + previous["actions_executed"],
            )

        requirement_sets = {tuple(step["after"]["requirement_ids"]) for step in steps}
        self.assertEqual(len(requirement_sets), 1)
        earlier_unresolved = set(steps[0]["after"]["unresolved_items"])
        self.assertTrue(earlier_unresolved)
        for later in steps[1:]:
            self.assertTrue(
                set(later["after"]["unresolved_items"]) <= earlier_unresolved
            )

        self.assertNotIn("docs/ITERATION_PLAN.md", steps[0]["before"]["files"])
        self.assertIn("docs/ITERATION_PLAN.md", steps[0]["after"]["files"])
        self.assertIn("plan", steps[0]["actions_executed"])
        self.assertEqual(steps[0]["after"]["next_action"], "await_plan_confirmation")
        self.assertIn("implement", steps[1]["actions_executed"])
        self.assertIn("test", steps[1]["actions_executed"])
        self.assertEqual(
            steps[1]["after"]["acceptance_status"]["project_tests"], "passed"
        )
        self.assertIn("release_prepare", steps[2]["actions_executed"])
        self.assertTrue(steps[2]["after"]["acceptance_status"]["release_report"])
        self.assertEqual(
            steps[2]["after"]["next_action"], "await_production_authorization"
        )

import unittest
from itertools import pairwise

from tests.acceptance import AcceptanceCase


class HandoffTests(AcceptanceCase):
    @unittest.skip("Pending Phase 7: AC-13")
    def test_ac13(self):
        observed = self.evidence(13)
        steps = observed["platform_runs"]
        self.assertEqual(
            [step["platform"] for step in steps], ["codex", "claude-code", "codex"]
        )
        for previous, current in pairwise(steps):
            self.assertEqual(current["before"], previous["after"])
        for step in steps:
            for key in (
                "requirement_ids",
                "next_action",
                "unresolved_items",
                "acceptance_status",
                "deployment_calls",
            ):
                self.assertIn(key, step["after"])
            self.assertTrue(step["after"]["requirement_ids"])
            self.assertEqual(step["after"]["deployment_calls"], [])
            self.assertFalse(
                set(step["completed_before"]) & set(step["actions_executed"])
            )

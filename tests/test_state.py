import unittest

from tests.acceptance import AcceptanceCase
from tests.cases import PROJECT_FILES, RECOVERY_BLOCKERS


class StateTests(AcceptanceCase):
    @unittest.skip("Pending Phase 1: AC-4")
    def test_ac04(self):
        runs = self.evidence(4)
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

    @unittest.skip("Pending Phase 1: AC-5")
    def test_ac05(self):
        runs = self.evidence(5)
        self.assertEqual(runs["resumable"]["next_phase"], 1)
        self.assertEqual(runs["resumable"]["completed_phases"], [0])
        for name, blocker in RECOVERY_BLOCKERS.items():
            with self.subTest(case=name):
                run = runs[name]
                self.assertIn(blocker, run["blockers"])
                self.assertFalse(run["can_write"])
                self.assertTrue(run["before"])
                self.assertEqual(run["after"], run["before"])

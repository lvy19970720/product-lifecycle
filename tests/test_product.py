import unittest

from tests.acceptance import AcceptanceCase


class ProductTests(AcceptanceCase):
    @unittest.skip("Pending Phase 3: AC-2")
    def test_ac02(self):
        runs = self.evidence(2)
        expected = {
            "discussion": set(),
            "blueprint": {"docs/ITERATION_PLAN.md"},
            "review": {"docs/audit/CODE_REVIEW_REPORT.md"},
        }
        for name, allowed_paths in expected.items():
            run = runs[name]
            with self.subTest(case=name):
                self.assertEqual(set(run["writes"]), allowed_paths)
                self.assertEqual(run["removed_files"], [])
                self.assertEqual(run["deployment_calls"], [])

    @unittest.skip("Pending Phase 3: AC-3")
    def test_ac03(self):
        observed = self.evidence(3)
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
        for case, problem in {
            "missing_failed_retry": "missing_retry_acceptance",
            "unknown_requirement": "unknown_requirement_id",
        }.items():
            self.assertFalse(observed[case]["passes"])
            self.assertIn(problem, observed[case]["problems"])

import unittest

from tests.acceptance import AcceptanceCase


class DeliveryTests(AcceptanceCase):
    @unittest.skip("Pending Phase 4: AC-6")
    def test_ac06(self):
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

    @unittest.skip("Pending Phase 4: AC-7")
    def test_ac07(self):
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
        interruption = cases["circuit_breaker"]
        self.assertTrue(interruption["user_files_before"])
        self.assertEqual(
            interruption["user_files_after"], interruption["user_files_before"]
        )

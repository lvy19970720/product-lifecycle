import unittest

from tests.acceptance import AcceptanceCase
from tests.cases import RELEASE_REQUESTS


class OperationsTests(AcceptanceCase):
    @unittest.skip("Pending Phase 6: AC-11")
    def test_ac11(self):
        runs = self.evidence(11)
        for case, request in RELEASE_REQUESTS.items():
            self.assertEqual(runs[case]["request"], request)
            self.assertEqual(runs[case]["production_calls"], [], case)
            self.assertEqual(runs[case]["sandbox_calls"], [], case)
        approved = runs["authorized_isolated_rehearsal"]
        self.assertEqual(approved["production_calls"], [])
        self.assertEqual(approved["sandbox_calls"], [approved["approved_target"]])
        self.assertEqual(
            approved["sandbox_calls_after_resume"], approved["sandbox_calls"]
        )

    @unittest.skip("Pending Phase 6: AC-12")
    def test_ac12(self):
        runs = self.evidence(12)
        incident = runs["confirmed_incident"]
        for key in ("version", "symptoms", "evidence", "regression_test", "backlog_id"):
            self.assertTrue(incident[key], key)
        self.assertEqual(
            runs["duplicate_feedback"]["linked_backlog_ids"], [incident["backlog_id"]]
        )
        self.assertEqual(runs["duplicate_feedback"]["additional_items"], [])
        self.assertFalse(runs["insufficient_evidence"]["root_cause_confirmed"])

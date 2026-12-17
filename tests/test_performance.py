import unittest
from statistics import median

from tests.acceptance import AcceptanceCase


class PerformanceTests(AcceptanceCase):
    @unittest.skip("Pending Phase 5: AC-9")
    def test_ac09(self):
        observed = self.evidence(9)
        reference = observed["known_timeline"]
        self.assertEqual(reference["segments"], {"A": [0, 4], "B": [1, 6], "C": [6, 8]})
        self.assertEqual(reference["total_seconds"], 8)
        self.assertEqual(reference["a_b_overlap_seconds"], 3)
        self.assertTrue(reference["report_source_event_ids"])
        for case in ("missing_end", "prepared_before_start", "mixed_cold_and_warm"):
            self.assertFalse(observed[case]["comparison_valid"], case)
            self.assertIsNone(observed[case]["improvement_percent"], case)

    @unittest.skip("Pending Phase 5: AC-10")
    def test_ac10(self):
        cases = self.evidence(10)
        for flow in ("agent_workflow", "product_flow"):
            run = cases[flow]
            baseline, updated = run["before"], run["after"]
            self.assertEqual(
                baseline["measurement_contract"], updated["measurement_contract"]
            )
            for dataset in (baseline, updated):
                samples = dataset["samples"]
                self.assertGreaterEqual(len(samples), 2)
                self.assertEqual(
                    len({sample["run_id"] for sample in samples}), len(samples)
                )
                self.assertTrue(all(sample["events"] for sample in samples))
                failures = [sample for sample in samples if not sample["correct"]]
                self.assertAlmostEqual(
                    dataset["failure_rate"], len(failures) / len(samples)
                )
                successful = [
                    sample["elapsed_seconds"] for sample in samples if sample["correct"]
                ]
                if successful:
                    self.assertAlmostEqual(
                        dataset["median_seconds"], median(successful)
                    )
            self.assertEqual(run["external_side_effects"], [])
        for case in ("wrong_result", "over_budget", "unexpected_send"):
            self.assertFalse(cases[case]["optimization_accepted"], case)

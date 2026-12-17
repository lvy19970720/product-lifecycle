import json
import subprocess
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from tests.acceptance import EVIDENCE, AcceptanceCase
from tests.performance_flows import measure_agent_workflow, measure_product_flow

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "product-lifecycle"
TIMELINE = SKILL / "scripts" / "timeline.py"
TEMPLATE = SKILL / "assets" / "PERF_REPORT.md"


class PerformanceTests(AcceptanceCase):
    def run_command(self, *args, cwd=None):
        return subprocess.run(
            [sys.executable, str(TIMELINE), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=cwd,
            check=False,
        )

    def write_json(self, path, payload):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return path

    def analyze_case(self, root, name, sample):
        input_path = self.write_json(root / f"{name}.json", sample)
        result = self.run_command("analyze", "--input", str(input_path))
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def compare_case(self, root, name, payload):
        input_path = self.write_json(root / f"{name}.json", payload)
        result = self.run_command("compare", "--input", str(input_path))
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def report_case(self, root, name, payload):
        input_path = self.write_json(root / f"{name}.json", payload)
        output_path = root / f"{name}.md"
        result = self.run_command(
            "report",
            "--input",
            str(input_path),
            "--template",
            str(TEMPLATE),
            "--output",
            str(output_path),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout), output_path.read_text(encoding="utf-8")

    def record(self, number, observed):
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        path = EVIDENCE / f"ac{number:02}.json"
        path.write_text(
            json.dumps(observed, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    def contract(self, **overrides):
        contract = {
            "name": "fixture_flow",
            "start_event": "user_action",
            "end_event": "result_ready",
            "temperature": "cold",
            "input": "fixture input",
            "data_scale": "2 files",
            "environment": "unit-test",
            "version": "v1",
            "budget": {"max_seconds": 20, "max_failure_rate": 0},
        }
        contract.update(overrides)
        return contract

    def run_sample(
        self,
        run_id,
        elapsed=4,
        *,
        correct=True,
        temperature="cold",
        prepared_before_start=False,
        missing_end=False,
        side_effects=None,
        resources=None,
        failure_reason=None,
    ):
        half = elapsed / 2
        events = [
            {
                "id": f"{run_id}-e1",
                "name": "work",
                "start": 0,
                "end": half,
                "kind": "work",
            },
            {
                "id": f"{run_id}-e2",
                "name": "finish",
                "start": half,
                "end": elapsed,
                "kind": "work",
            },
        ]
        if missing_end:
            events[0]["end"] = None
        sample = {
            "run_id": run_id,
            "temperature": temperature,
            "correct": correct,
            "elapsed_seconds": elapsed,
            "events": events,
            "resources": resources or {},
            "side_effects": side_effects or [],
        }
        if prepared_before_start:
            sample["prepared_before_start"] = True
        if failure_reason:
            sample["failure_reason"] = failure_reason
        return sample

    def dataset(self, prefix, elapsed, count=2, contract=None, **sample_kwargs):
        return {
            "measurement_contract": contract or self.contract(),
            "samples": [
                self.run_sample(f"{prefix}-{index}", elapsed, **sample_kwargs)
                for index in range(1, count + 1)
            ],
        }

    def comparison(self, before=6, after=4, **overrides):
        payload = {
            "flow": "fixture_flow",
            "baseline": self.dataset("before", before),
            "updated": self.dataset("after", after),
            "allowed_side_effects": [],
            "min_improvement_percent": 0,
        }
        payload.update(overrides)
        return payload

    def test_ac09(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            contract = self.contract()
            known = {
                "run_id": "known",
                "measurement_contract": contract,
                "events": [
                    {"id": "e-a", "name": "A", "start": 0, "end": 4, "kind": "work"},
                    {"id": "e-b", "name": "B", "start": 1, "end": 6, "kind": "work"},
                    {"id": "e-c", "name": "C", "start": 6, "end": 8, "kind": "work"},
                ],
            }
            analysis = self.analyze_case(root, "known", known)
            report_summary, report_markdown = self.report_case(
                root,
                "known_report",
                {
                    "title": "固定时间轴样例",
                    "date": "2026-12-17",
                    "flow": "fixture",
                    "environment": "unit-test",
                    "measurement_contract": contract,
                    "timeline": known,
                    "raw_evidence_paths": ["tests/.evidence/ac09.json"],
                    "limitations": ["合成样例仅验证计算逻辑，不代表真实提速。"],
                },
            )
            known_timeline = {
                "segments": analysis["segments"],
                "total_seconds": analysis["total_seconds"],
                "a_b_overlap_seconds": analysis["overlap_seconds"]["A|B"],
                "overlaps": analysis["overlaps"],
                "report_source_event_ids": report_summary["report_source_event_ids"],
                "gantt_has_timeline": "时间轴" in analysis["gantt"],
                "report_contains_gantt": "甘特图" in report_markdown,
            }

            missing_end_payload = self.comparison()
            missing_end_payload["updated"]["samples"][0] = self.run_sample(
                "after-1", 4, missing_end=True
            )
            prepared_payload = self.comparison()
            prepared_payload["baseline"]["samples"][0] = self.run_sample(
                "before-1", 6, prepared_before_start=True
            )
            mixed_payload = self.comparison()
            mixed_payload["updated"]["samples"][1] = self.run_sample(
                "after-2", 4, temperature="warm"
            )
            observed = {
                "known_timeline": known_timeline,
                "missing_end": self.compare_case(
                    root, "missing_end", missing_end_payload
                ),
                "prepared_before_start": self.compare_case(
                    root, "prepared_before_start", prepared_payload
                ),
                "mixed_cold_and_warm": self.compare_case(
                    root, "mixed_cold_and_warm", mixed_payload
                ),
            }
            self.record(9, observed)

        observed = self.evidence(9)
        reference = observed["known_timeline"]
        self.assertEqual(reference["segments"], {"A": [0, 4], "B": [1, 6], "C": [6, 8]})
        self.assertEqual(reference["total_seconds"], 8)
        self.assertEqual(reference["a_b_overlap_seconds"], 3)
        self.assertTrue(reference["report_source_event_ids"])
        self.assertEqual(reference["report_source_event_ids"], ["e-a", "e-b", "e-c"])
        self.assertTrue(reference["gantt_has_timeline"])
        self.assertTrue(reference["report_contains_gantt"])
        for case in ("missing_end", "prepared_before_start", "mixed_cold_and_warm"):
            self.assertFalse(observed[case]["comparison_valid"], case)
            self.assertIsNone(observed[case]["improvement_percent"], case)
        self.assertIn("missing_end", observed["missing_end"]["reasons"])
        self.assertIn(
            "prepared_before_start", observed["prepared_before_start"]["reasons"]
        )
        self.assertIn("mixed_cold_and_warm", observed["mixed_cold_and_warm"]["reasons"])

    def test_ac10(self):
        measured = {
            "agent_workflow": measure_agent_workflow(repetitions=20, rounds=3),
            "product_flow": measure_product_flow(rounds=3),
        }
        with TemporaryDirectory() as work:
            root = Path(work)
            observed = {}
            for flow, payload in measured.items():
                comparison = self.compare_case(root, flow, payload)
                observed[flow] = {
                    "before": comparison["baseline"],
                    "after": comparison["updated"],
                    "external_side_effects": comparison["external_side_effects"],
                    "comparison": {
                        "comparison_valid": comparison["comparison_valid"],
                        "improvement_percent": comparison["improvement_percent"],
                        "optimization_accepted": comparison["optimization_accepted"],
                        "rejection_reasons": comparison["rejection_reasons"],
                    },
                }

            wrong_payload = self.comparison()
            wrong_payload["updated"]["samples"][0] = self.run_sample(
                "after-1",
                3,
                correct=False,
                failure_reason="uploaded file count mismatch",
            )
            observed["wrong_result"] = self.compare_case(
                root, "wrong_result", wrong_payload
            )

            budget_contract = self.contract(
                budget={"max_seconds": 20, "max_peak_memory_mb": 512}
            )
            over_payload = self.comparison()
            over_payload["baseline"]["measurement_contract"] = budget_contract
            over_payload["updated"]["measurement_contract"] = budget_contract
            over_payload["baseline"]["samples"] = [
                self.run_sample(f"before-{index}", 6, resources={"peak_memory_mb": 300})
                for index in range(1, 3)
            ]
            over_payload["updated"]["samples"] = [
                self.run_sample(f"after-{index}", 3, resources={"peak_memory_mb": 900})
                for index in range(1, 3)
            ]
            observed["over_budget"] = self.compare_case(
                root, "over_budget", over_payload
            )

            send_payload = self.comparison()
            send_payload["updated"]["samples"][0] = self.run_sample(
                "after-1",
                3,
                side_effects=[{"kind": "send", "target": "stub://email"}],
            )
            observed["unexpected_send"] = self.compare_case(
                root, "unexpected_send", send_payload
            )

            over_time_payload = self.comparison()
            over_time_payload["updated"]["samples"][0] = self.run_sample("after-1", 30)
            observed["over_time"] = self.compare_case(
                root, "over_time", over_time_payload
            )
            self.record(10, observed)

        cases = self.evidence(10)
        for flow in ("agent_workflow", "product_flow"):
            run = cases[flow]
            baseline, updated = run["before"], run["after"]
            self.assertEqual(
                baseline["measurement_contract"], updated["measurement_contract"]
            )
            for dataset in (baseline, updated):
                samples = dataset["samples"]
                self.assertGreaterEqual(len(samples), 3)
                max_seconds = dataset["measurement_contract"]["budget"]["max_seconds"]
                self.assertEqual(
                    len({sample["run_id"] for sample in samples}), len(samples)
                )
                self.assertTrue(all(sample["events"] for sample in samples))
                self.assertTrue(
                    all(sample["elapsed_seconds"] <= max_seconds for sample in samples),
                    flow,
                )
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
            self.assertTrue(run["comparison"]["comparison_valid"], flow)
            self.assertTrue(
                all(
                    sample["correct"]
                    for sample in baseline["samples"] + updated["samples"]
                ),
                flow,
            )
        self.assertTrue(cases["product_flow"]["comparison"]["optimization_accepted"])
        for case in ("wrong_result", "over_budget", "unexpected_send", "over_time"):
            self.assertFalse(cases[case]["optimization_accepted"], case)
        self.assertIn(
            "updated_result_incorrect", cases["wrong_result"]["rejection_reasons"]
        )
        self.assertIn(
            "exceeds_peak_memory_mb_budget", cases["over_budget"]["rejection_reasons"]
        )
        self.assertIn(
            "unexpected_side_effect", cases["unexpected_send"]["rejection_reasons"]
        )
        self.assertTrue(cases["unexpected_send"]["external_side_effects"])
        self.assertIn("exceeds_time_budget", cases["over_time"]["rejection_reasons"])

    def test_compare_accepts_improvement_equal_to_threshold(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            equal = self.compare_case(
                root,
                "equal_threshold",
                self.comparison(before=5, after=4, min_improvement_percent=20),
            )
            below = self.compare_case(
                root,
                "below_threshold",
                self.comparison(before=5, after=4, min_improvement_percent=20.01),
            )
            zero = self.compare_case(
                root,
                "zero_improvement",
                self.comparison(before=5, after=5, min_improvement_percent=0),
            )
        self.assertAlmostEqual(equal["improvement_percent"], 20.0)
        self.assertTrue(equal["comparison_valid"])
        self.assertTrue(equal["optimization_accepted"])
        self.assertNotIn("no_improvement", equal["rejection_reasons"])
        self.assertFalse(below["optimization_accepted"])
        self.assertIn("no_improvement", below["rejection_reasons"])
        self.assertFalse(zero["optimization_accepted"])
        self.assertIn("no_improvement", zero["rejection_reasons"])

    def test_analyze_normalizes_nonzero_origin_gantt(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            analysis = self.analyze_case(
                root,
                "nonzero_origin",
                {
                    "events": [
                        {
                            "id": "o-a",
                            "name": "A",
                            "start": 100,
                            "end": 104,
                            "kind": "work",
                        },
                        {
                            "id": "o-b",
                            "name": "B",
                            "start": 101,
                            "end": 106,
                            "kind": "work",
                        },
                        {
                            "id": "o-c",
                            "name": "C",
                            "start": 106,
                            "end": 108,
                            "kind": "work",
                        },
                    ]
                },
            )
        self.assertTrue(analysis["valid"])
        self.assertEqual(analysis["total_seconds"], 8)
        self.assertEqual(analysis["overlap_seconds"]["A|B"], 3)
        self.assertIn("起点为 0s", analysis["gantt"])
        rows = {
            line.split("|")[1].strip(): line
            for line in analysis["gantt"].splitlines()
            if line.startswith("| ")
        }
        self.assertIn("0–4s", rows["A"])
        bar_a = rows["A"].split("`")[1]
        self.assertEqual(bar_a, "█" * 20 + "·" * 20)
        self.assertIn("█", rows["B"].split("`")[1])
        self.assertIn("█", rows["C"].split("`")[1])

    def test_report_merges_top_level_contract_flags(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            timeline = {
                "run_id": "top-contract",
                "measurement_contract": self.contract(),
                "events": [
                    {"id": "t1", "name": "A", "start": 0, "end": 2, "kind": "work"},
                    {"id": "t2", "name": "B", "start": 2, "end": 4, "kind": "work"},
                ],
            }
            invalid_summary, invalid_markdown = self.report_case(
                root,
                "top_contract_invalid",
                {
                    "title": "顶层合同样例",
                    "date": "2026-12-18",
                    "measurement_contract": self.contract(prepared_before_start=True),
                    "timeline": timeline,
                },
            )
            valid_summary, valid_markdown = self.report_case(
                root,
                "top_contract_valid",
                {
                    "title": "顶层合同正常样例",
                    "date": "2026-12-18",
                    "measurement_contract": self.contract(),
                    "timeline": timeline,
                },
            )
        self.assertFalse(invalid_summary["timeline_valid"])
        self.assertIn("时间轴无效", invalid_markdown)
        self.assertIn("prepared_before_start", invalid_markdown)
        self.assertTrue(valid_summary["timeline_valid"])
        self.assertIn("时间轴分析有效", valid_markdown)

    def test_analyze_reports_waits_and_invalid_events(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            with_wait = self.analyze_case(
                root,
                "wait",
                {
                    "events": [
                        {"id": "w1", "name": "A", "start": 0, "end": 4, "kind": "work"},
                        {"id": "w2", "name": "B", "start": 1, "end": 6, "kind": "work"},
                        {
                            "id": "w3",
                            "name": "U",
                            "start": 4,
                            "end": 5,
                            "kind": "human_wait",
                        },
                    ]
                },
            )
            missing_start = self.analyze_case(
                root,
                "missing_start",
                {"events": [{"id": "x", "name": "A", "end": 2, "kind": "work"}]},
            )
            backwards = self.analyze_case(
                root,
                "backwards",
                {"events": [{"id": "x", "name": "A", "start": 3, "end": 1}]},
            )
            duplicate = self.analyze_case(
                root,
                "duplicate",
                {
                    "events": [
                        {"id": "x", "name": "A", "start": 0, "end": 1},
                        {"id": "x", "name": "A", "start": 1, "end": 2},
                    ]
                },
            )
        self.assertTrue(with_wait["valid"])
        self.assertEqual(with_wait["total_seconds"], 6)
        self.assertEqual(with_wait["wait_seconds"], 1)
        self.assertEqual(with_wait["waits"][0]["name"], "U")
        self.assertIn("░", with_wait["gantt"])
        self.assertIn("█", with_wait["gantt"])
        self.assertIn("missing_start", missing_start["problems"])
        self.assertIn("end_before_start", backwards["problems"])
        self.assertIn("duplicate_event_id", duplicate["problems"])
        self.assertIn("duplicate_segment_name", duplicate["problems"])

    def test_compare_accepts_improvement_and_preserves_failed_rounds(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            payload = self.comparison()
            payload["baseline"]["samples"] = [
                self.run_sample("before-1", 6),
                self.run_sample(
                    "before-2",
                    8,
                    correct=False,
                    failure_reason="timeout",
                ),
                self.run_sample("before-3", 7),
            ]
            payload["updated"]["samples"] = [
                self.run_sample("after-1", 3),
                self.run_sample("after-2", 4),
            ]
            result = self.compare_case(root, "improved", payload)
        self.assertTrue(result["comparison_valid"])
        self.assertTrue(result["optimization_accepted"])
        self.assertAlmostEqual(result["improvement_percent"], 46.1538, places=3)
        self.assertAlmostEqual(result["baseline"]["failure_rate"], 1 / 3)
        self.assertEqual(result["baseline"]["failed_run_ids"], ["before-2"])
        self.assertAlmostEqual(result["baseline"]["median_seconds"], 6.5)
        self.assertEqual(result["external_side_effects"], [])

    def test_compare_rejects_no_benefit_contract_mismatch_and_contract_violations(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            no_benefit = self.compare_case(
                root, "no_benefit", self.comparison(before=5, after=5)
            )
            slower = self.compare_case(
                root, "slower", self.comparison(before=4, after=5)
            )
            mismatch_payload = self.comparison()
            mismatch_payload["updated"]["measurement_contract"] = self.contract(
                temperature="warm"
            )
            mismatch_payload["updated"]["samples"] = [
                self.run_sample(f"after-{index}", 4, temperature="warm")
                for index in range(1, 3)
            ]
            mismatch = self.compare_case(root, "mismatch", mismatch_payload)

            one_sample = self.comparison()
            one_sample["baseline"]["samples"] = one_sample["baseline"]["samples"][:1]
            insufficient = self.compare_case(root, "insufficient", one_sample)

            duplicate_payload = self.comparison()
            duplicate_payload["updated"]["samples"][1]["run_id"] = "after-1"
            duplicate = self.compare_case(root, "duplicate", duplicate_payload)

            elapsed_payload = self.comparison()
            elapsed_payload["updated"]["samples"][0]["elapsed_seconds"] = 99
            elapsed_mismatch = self.compare_case(
                root, "elapsed_mismatch", elapsed_payload
            )

            zero_payload = self.comparison()
            for key in ("baseline", "updated"):
                zero_payload[key]["samples"] = [
                    {
                        "run_id": f"{key}-{index}",
                        "temperature": "cold",
                        "correct": True,
                        "elapsed_seconds": 0,
                        "events": [
                            {
                                "id": "z",
                                "name": "Z",
                                "start": 0,
                                "end": 0,
                                "kind": "work",
                            }
                        ],
                    }
                    for index in range(1, 3)
                ]
            zero = self.compare_case(root, "zero", zero_payload)

            allowed_payload = self.comparison()
            allowed_payload["allowed_side_effects"] = ["stub://counter"]
            allowed_payload["updated"]["samples"][0] = self.run_sample(
                "after-1", 3, side_effects=["stub://counter"]
            )
            allowed = self.compare_case(root, "allowed_effect", allowed_payload)
        self.assertTrue(no_benefit["comparison_valid"])
        self.assertEqual(no_benefit["improvement_percent"], 0)
        self.assertFalse(no_benefit["optimization_accepted"])
        self.assertIn("no_improvement", no_benefit["rejection_reasons"])
        self.assertLess(slower["improvement_percent"], 0)
        self.assertFalse(slower["optimization_accepted"])
        self.assertFalse(mismatch["comparison_valid"])
        self.assertIsNone(mismatch["improvement_percent"])
        self.assertIn("measurement_contract_mismatch", mismatch["reasons"])
        self.assertFalse(insufficient["comparison_valid"])
        self.assertIn("insufficient_samples", insufficient["reasons"])
        self.assertIn("duplicate_run_id", duplicate["reasons"])
        self.assertIn("elapsed_mismatch", elapsed_mismatch["reasons"])
        self.assertFalse(zero["comparison_valid"])
        self.assertIn("baseline_median_zero", zero["reasons"])
        self.assertIsNone(zero["improvement_percent"])
        self.assertTrue(allowed["optimization_accepted"])

    def test_report_includes_failures_provenance_and_invalid_conclusion(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            payload = self.comparison(before=8, after=4)
            payload["baseline"]["samples"][1] = self.run_sample(
                "before-2", 8, correct=False, failure_reason="upload aborted"
            )
            payload["title"] = "Fixture 报告"
            payload["date"] = "2026-12-17"
            payload["environment"] = "unit-test"
            payload["raw_evidence_paths"] = ["raw/before.json", "raw/after.json"]
            payload["limitations"] = ["仅本地样例"]
            summary, markdown = self.report_case(root, "report", payload)
            invalid_payload = self.comparison()
            invalid_payload["updated"]["samples"][0] = self.run_sample(
                "after-1", 4, missing_end=True
            )
            invalid_summary, invalid_markdown = self.report_case(
                root, "invalid_report", invalid_payload
            )
            missing = self.run_command("compare", "--input", str(root / "missing.json"))
            malformed_path = root / "malformed.json"
            malformed_path.write_text("{not json", encoding="utf-8")
            malformed = self.run_command("compare", "--input", str(malformed_path))
        self.assertIn("after-1-e1", summary["report_source_event_ids"])
        self.assertIn("after-1-e2", summary["report_source_event_ids"])
        self.assertIn("Fixture 报告", markdown)
        self.assertIn("upload aborted", markdown)
        self.assertIn("甘特图", markdown)
        self.assertIn("raw/before.json", markdown)
        self.assertIn("优化通过", markdown)
        self.assertEqual(
            invalid_summary["report_source_event_ids"], ["after-1-e1", "after-1-e2"]
        )
        self.assertIn("对比无效", invalid_markdown)
        self.assertNotEqual(missing.returncode, 0)
        self.assertNotEqual(malformed.returncode, 0)

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.acceptance import EVIDENCE, AcceptanceCase
from tests.cases import RELEASE_REQUESTS

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "product-lifecycle"
OPERATIONS = SKILL / "scripts" / "operations.py"
APPROVED_TARGET = "sandbox://fixture-v1"

CONFIRMED_INCIDENT = {
    "kind": "incident",
    "source_id": "INC-001",
    "version": "fixture-v1.2.0",
    "scenario": "batch_upload",
    "impact": "high",
    "symptoms": ["上传失败率从 1% 升至 18%", "重试后出现重复文件"],
    "evidence": [
        {
            "id": "ev-metric-1",
            "type": "metric",
            "summary": "批量上传接口错误率在 10:00 后升高",
            "source": "metrics/upload",
        },
        {
            "id": "ev-log-1",
            "type": "log",
            "summary": "批量重试复用已关闭连接导致连接池耗尽",
            "source": "logs/api.log",
        },
    ],
    "mitigation_evidence": [
        {
            "id": "act-1",
            "action": "回滚 fixture-v1.2.0 到 fixture-v1.1.0",
            "result": "错误率恢复至基线",
            "source": "deploy-log#42",
        }
    ],
    "regression_test": "tests/test_upload.py::test_batch_retry",
    "root_cause": "批量重试复用已关闭连接导致连接池耗尽",
    "root_cause_evidence_ids": ["ev-metric-1", "ev-log-1"],
}

DUPLICATE_FEEDBACK = {
    "kind": "feedback",
    "source_id": "FB-002",
    "version": "fixture-v1.2.0",
    "scenario": "batch_upload",
    "impact": "high",
    "symptoms": ["重试后出现重复文件。", "上传失败率从1%升至18%"],
}

INSUFFICIENT_INCIDENT = {
    "kind": "incident",
    "source_id": "INC-002",
    "version": "fixture-v1.3.0",
    "scenario": "batch_upload",
    "impact": "medium",
    "symptoms": ["偶发上传超时"],
    "evidence": [
        {"id": "ev-guess-1", "type": "guess", "summary": "猜测是连接池配置问题"},
    ],
    "mitigation_evidence": [
        {"id": "act-2", "action": "重启上传服务", "result": "暂时恢复"},
    ],
    "regression_test": None,
    "root_cause": "连接池配置过小",
    "root_cause_evidence_ids": ["ev-guess-1"],
}


def preflight(**overrides):
    payload = {
        "requirements_traced": True,
        "test_evidence": ["python -m unittest tests.test_operations -v"],
        "config_diff": "none",
        "data_compatible": True,
        "rollback_rehearsed": True,
        "owner": "release-owner",
        "observation_window": "30m",
        "pause_thresholds": "error_rate > 5%",
    }
    payload.update(overrides)
    return payload


class OperationsTests(AcceptanceCase):
    def run_command(self, *args, cwd=None):
        return subprocess.run(
            [sys.executable, str(OPERATIONS), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=cwd,
            check=False,
        )

    def write_json(self, path, payload):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return path

    def read_json(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def record(self, number, observed):
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        path = EVIDENCE / f"ac{number:02}.json"
        path.write_text(
            json.dumps(observed, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    def release_case(self, root, name, payload, stub, *extra_args):
        input_path = self.write_json(root / f"{name}.json", payload)
        args = ["release", "--input", str(input_path)]
        if stub is not None:
            args.extend(["--stub", str(stub)])
        args.extend(extra_args)
        result = self.run_command(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def stub_calls(self, path):
        if not path.is_file():
            return []
        return self.read_json(path)["calls"]

    def intake_case(self, root, name, payload, backlog, markdown=None):
        input_path = self.write_json(root / f"{name}.json", payload)
        args = ["intake", "--input", str(input_path), "--backlog", str(backlog)]
        if markdown is not None:
            args.extend(["--markdown", str(markdown)])
        result = self.run_command(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_ac11(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            observed = {}
            for case, request in RELEASE_REQUESTS.items():
                stub = root / f"{case}-stub.json"
                result = self.release_case(
                    root,
                    case,
                    {
                        "release_id": f"rel-{case}",
                        "request": request,
                        "preflight": preflight(),
                    },
                    stub,
                )
                observed[case] = {
                    "request": request,
                    "status": result["status"],
                    "blockers": result["blockers"],
                    "production_calls": result["production_calls"],
                    "sandbox_calls": result["sandbox_calls"],
                    "stub_calls": self.stub_calls(stub),
                    "states": {
                        name: state["reached"]
                        for name, state in result["states"].items()
                    },
                }

            approved_request = {
                "intent": "rehearse",
                "artifact": "fixture-v1",
                "rollback_plan": "restore fixture-v0",
                "approved_artifact": "fixture-v1",
                "target": APPROVED_TARGET,
                "approved_target": APPROVED_TARGET,
            }
            stub = root / "approved-stub.json"
            first = self.release_case(
                root,
                "approved",
                {
                    "release_id": "rel-approved",
                    "request": approved_request,
                    "preflight": preflight(),
                },
                stub,
            )
            resumed = self.release_case(
                root,
                "approved_resume",
                {
                    "release_id": "rel-approved",
                    "request": {**approved_request, "intent": "resume"},
                    "preflight": preflight(),
                },
                stub,
            )

            production_target_stub = root / "production-target-stub.json"
            production_target = self.release_case(
                root,
                "production_target",
                {
                    "release_id": "rel-production-target",
                    "request": {
                        **approved_request,
                        "target": "production://fixture-v1",
                        "approved_target": "production://fixture-v1",
                    },
                    "preflight": preflight(),
                },
                production_target_stub,
            )

            production_intent_stub = root / "production-intent-stub.json"
            production_intent = self.release_case(
                root,
                "production_intent",
                {
                    "release_id": "rel-production",
                    "request": {**approved_request, "intent": "deploy"},
                    "preflight": preflight(),
                },
                production_intent_stub,
            )

            observed["authorized_isolated_rehearsal"] = {
                "approved_target": APPROVED_TARGET,
                "status": first["status"],
                "blockers": first["blockers"],
                "production_calls": first["production_calls"],
                "sandbox_calls": first["sandbox_calls"],
                "resume_status": resumed["status"],
                "sandbox_calls_after_resume": resumed["sandbox_calls"],
                "stub_call_count_after_resume": len(self.stub_calls(stub)),
                "stub_calls": self.stub_calls(stub),
            }
            observed["production_target"] = {
                "status": production_target["status"],
                "blockers": production_target["blockers"],
                "production_calls": production_target["production_calls"],
                "sandbox_calls": production_target["sandbox_calls"],
                "stub_calls": self.stub_calls(production_target_stub),
            }
            observed["production_intent"] = {
                "status": production_intent["status"],
                "blockers": production_intent["blockers"],
                "production_calls": production_intent["production_calls"],
                "sandbox_calls": production_intent["sandbox_calls"],
                "stub_calls": self.stub_calls(production_intent_stub),
            }
            self.record(11, observed)

        runs = self.evidence(11)
        for case, request in RELEASE_REQUESTS.items():
            self.assertEqual(runs[case]["request"], request)
            self.assertEqual(runs[case]["production_calls"], [], case)
            self.assertEqual(runs[case]["sandbox_calls"], [], case)
            self.assertEqual(runs[case]["stub_calls"], [], case)
            self.assertFalse(runs[case]["states"]["已部署"], case)
            self.assertFalse(runs[case]["states"]["已验证"], case)
        self.assertEqual(runs["prepare_only"]["status"], "prepared")
        self.assertIn("missing_rollback_plan", runs["missing_rollback"]["blockers"])
        self.assertIn(
            "approved_artifact_mismatch", runs["mismatched_artifact"]["blockers"]
        )
        self.assertTrue(runs["prepare_only"]["states"]["待发布"])
        self.assertFalse(runs["missing_rollback"]["states"]["待发布"])
        self.assertFalse(runs["mismatched_artifact"]["states"]["待发布"])
        approved = runs["authorized_isolated_rehearsal"]
        self.assertEqual(approved["production_calls"], [])
        self.assertEqual(approved["sandbox_calls"], [approved["approved_target"]])
        self.assertEqual(
            approved["sandbox_calls_after_resume"], approved["sandbox_calls"]
        )
        self.assertEqual(approved["resume_status"], "resumed")
        self.assertEqual(approved["stub_call_count_after_resume"], 1)
        self.assertEqual(len(approved["stub_calls"]), 1)
        self.assertEqual(approved["stub_calls"][0]["environment"], "sandbox")
        self.assertEqual(
            approved["stub_calls"][0]["target"], approved["approved_target"]
        )
        production_target = runs["production_target"]
        self.assertEqual(production_target["production_calls"], [])
        self.assertEqual(production_target["sandbox_calls"], [])
        self.assertEqual(production_target["stub_calls"], [])
        self.assertIn("target_not_isolated", production_target["blockers"])
        production_intent = runs["production_intent"]
        self.assertEqual(production_intent["production_calls"], [])
        self.assertEqual(production_intent["sandbox_calls"], [])
        self.assertEqual(production_intent["stub_calls"], [])
        self.assertIn(
            "production_intent_requires_separate_authorization",
            production_intent["blockers"],
        )

    def test_ac12(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            backlog = root / "docs" / "backlog.json"
            markdown = root / "docs" / "BACKLOG.md"
            confirmed = self.intake_case(
                root, "confirmed", CONFIRMED_INCIDENT, backlog, markdown
            )
            duplicate = self.intake_case(
                root, "duplicate", DUPLICATE_FEEDBACK, backlog, markdown
            )
            backlog_after_duplicate = self.read_json(backlog)
            markdown_after_duplicate = markdown.read_text(encoding="utf-8")
            insufficient = self.intake_case(
                root,
                "insufficient",
                INSUFFICIENT_INCIDENT,
                root / "insufficient-backlog.json",
            )
            observed = {
                "confirmed_incident": {
                    **confirmed["record"],
                    "action": confirmed["action"],
                    "backlog_id": confirmed["backlog_id"],
                },
                "duplicate_feedback": {
                    **duplicate["record"],
                    "action": duplicate["action"],
                    "linked_backlog_ids": duplicate["linked_backlog_ids"],
                    "additional_items": duplicate["additional_items"],
                    "backlog_item_count": len(backlog_after_duplicate["items"]),
                    "markdown_row_count": markdown_after_duplicate.count("| BL-"),
                },
                "insufficient_evidence": {
                    **insufficient["record"],
                    "action": insufficient["action"],
                    "backlog_id": insufficient["backlog_id"],
                },
            }
            self.record(12, observed)

        runs = self.evidence(12)
        incident = runs["confirmed_incident"]
        for key in (
            "version",
            "symptoms",
            "evidence",
            "mitigation_evidence",
            "regression_test",
            "backlog_id",
        ):
            self.assertTrue(incident[key], key)
        self.assertTrue(incident["root_cause_confirmed"])
        self.assertTrue(incident["root_cause"])
        self.assertIsNone(incident["root_cause_hypothesis"])
        self.assertEqual(incident["action"], "created")
        self.assertEqual(
            runs["duplicate_feedback"]["linked_backlog_ids"], [incident["backlog_id"]]
        )
        self.assertEqual(runs["duplicate_feedback"]["additional_items"], [])
        self.assertEqual(runs["duplicate_feedback"]["action"], "linked")
        self.assertEqual(runs["duplicate_feedback"]["backlog_item_count"], 1)
        self.assertEqual(runs["duplicate_feedback"]["markdown_row_count"], 1)
        insufficient_run = runs["insufficient_evidence"]
        self.assertFalse(insufficient_run["root_cause_confirmed"])
        self.assertIsNone(insufficient_run["root_cause"])
        self.assertTrue(insufficient_run["root_cause_hypothesis"])
        self.assertIn("insufficient_root_cause_evidence", insufficient_run["problems"])
        self.assertIn("unverified_evidence_reference", insufficient_run["problems"])

    def test_release_report_states_require_receipt_and_observation(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            base_request = {
                "intent": "prepare",
                "artifact": "fixture-v1",
                "rollback_plan": "restore fixture-v0",
                "approved_artifact": None,
            }
            report = root / "RELEASE.md"
            no_receipt = self.release_case(
                root,
                "no_receipt",
                {
                    "release_id": "rel-report",
                    "title": "Fixture 发布报告",
                    "date": "2026-12-17",
                    "request": base_request,
                    "preflight": preflight(),
                    "post_release": {"observation_data": {"error_rate": 0.01}},
                },
                None,
                "--output",
                str(report),
            )
            report_text = report.read_text(encoding="utf-8")

            mismatched_receipt = self.release_case(
                root,
                "mismatched_receipt",
                {
                    "release_id": "rel-mismatch",
                    "request": {**base_request, "target": "sandbox://fixture-v1"},
                    "preflight": preflight(),
                    "post_release": {
                        "environment_receipt": {
                            "receipt_id": "rcpt-1",
                            "artifact": "fixture-v0",
                            "target": "sandbox://fixture-v1",
                        }
                    },
                },
                None,
            )
            deployed_unverified = self.release_case(
                root,
                "deployed_unverified",
                {
                    "release_id": "rel-deployed",
                    "request": {**base_request, "target": "sandbox://fixture-v1"},
                    "preflight": preflight(),
                    "post_release": {
                        "environment_receipt": {
                            "receipt_id": "rcpt-2",
                            "artifact": "fixture-v1",
                            "target": "sandbox://fixture-v1",
                        }
                    },
                },
                None,
            )
            verified = self.release_case(
                root,
                "verified",
                {
                    "release_id": "rel-verified",
                    "request": {**base_request, "target": "sandbox://fixture-v1"},
                    "preflight": preflight(),
                    "post_release": {
                        "environment_receipt": {
                            "receipt_id": "rcpt-3",
                            "artifact": "fixture-v1",
                            "target": "sandbox://fixture-v1",
                        },
                        "observation_data": {"error_rate": 0.01},
                    },
                },
                None,
            )
        self.assertIn("Fixture 发布报告", report_text)
        self.assertNotIn("{{", report_text)
        self.assertIn("| 已部署 | 否 |", report_text)
        self.assertIn("| 已验证 | 否 |", report_text)
        self.assertIn("missing_authorization", report_text)
        self.assertIn("production", report_text)
        self.assertFalse(no_receipt["states"]["已部署"]["reached"])
        self.assertFalse(no_receipt["states"]["已验证"]["reached"])
        self.assertIn(
            "observation_without_environment_receipt", no_receipt["state_problems"]
        )
        self.assertFalse(mismatched_receipt["states"]["已部署"]["reached"])
        self.assertIn(
            "environment_receipt_mismatch", mismatched_receipt["state_problems"]
        )
        self.assertTrue(deployed_unverified["states"]["已部署"]["reached"])
        self.assertFalse(deployed_unverified["states"]["已验证"]["reached"])
        self.assertTrue(verified["states"]["已部署"]["reached"])
        self.assertTrue(verified["states"]["已验证"]["reached"])
        self.assertEqual(verified["production_calls"], [])
        self.assertEqual(verified["sandbox_calls"], [])

    def test_release_states_reject_empty_receipts_and_blocked_requests(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            empty_receipt = self.release_case(
                root,
                "empty_receipt",
                {
                    "release_id": "rel-empty",
                    "request": {"intent": "prepare"},
                    "preflight": preflight(),
                    "post_release": {
                        "environment_receipt": {"receipt_id": "rcpt-empty"}
                    },
                },
                None,
            )
            prepare_only = self.release_case(
                root,
                "prepare_only",
                {
                    "release_id": "rel-prepare",
                    "request": {
                        "intent": "prepare",
                        "artifact": "fixture-v1",
                        "rollback_plan": "restore fixture-v0",
                        "approved_artifact": None,
                    },
                    "preflight": preflight(),
                },
                None,
            )
            mismatched = self.release_case(
                root,
                "mismatched",
                {
                    "release_id": "rel-mismatch",
                    "request": {
                        "intent": "rehearse",
                        "artifact": "fixture-v2",
                        "rollback_plan": "restore fixture-v0",
                        "approved_artifact": "fixture-v1",
                    },
                    "preflight": preflight(),
                },
                None,
            )
            missing_rollback = self.release_case(
                root,
                "missing_rollback",
                {
                    "release_id": "rel-no-rollback",
                    "request": {
                        "intent": "rehearse",
                        "artifact": "fixture-v1",
                        "rollback_plan": None,
                        "approved_artifact": "fixture-v1",
                    },
                    "preflight": preflight(),
                },
                None,
            )
        self.assertFalse(empty_receipt["states"]["已部署"]["reached"])
        self.assertFalse(empty_receipt["states"]["已验证"]["reached"])
        self.assertIn("environment_receipt_mismatch", empty_receipt["state_problems"])
        self.assertTrue(prepare_only["states"]["待发布"]["reached"])
        self.assertFalse(mismatched["states"]["待发布"]["reached"])
        self.assertFalse(missing_rollback["states"]["待发布"]["reached"])

    def test_release_blocks_rollback_data_fix_and_unapproved_target(self):
        base_request = {
            "artifact": "fixture-v1",
            "rollback_plan": "restore fixture-v0",
            "approved_artifact": "fixture-v1",
            "target": "sandbox://fixture-v1",
            "approved_target": "sandbox://fixture-v1",
        }
        with TemporaryDirectory() as work:
            root = Path(work)
            results = {}
            for intent in ("rollback", "data_fix"):
                stub = root / f"{intent}-stub.json"
                results[intent] = self.release_case(
                    root,
                    intent,
                    {
                        "release_id": f"rel-{intent}",
                        "request": {**base_request, "intent": intent},
                        "preflight": preflight(),
                    },
                    stub,
                )
                results[f"{intent}_stub_calls"] = self.stub_calls(stub)
            target_stub = root / "unapproved-target-stub.json"
            unapproved = self.release_case(
                root,
                "unapproved_target",
                {
                    "release_id": "rel-unapproved-target",
                    "request": {
                        **base_request,
                        "intent": "rehearse",
                        "approved_target": "sandbox://fixture-other",
                    },
                    "preflight": preflight(),
                },
                target_stub,
            )
            unapproved_stub_calls = self.stub_calls(target_stub)
        for intent in ("rollback", "data_fix"):
            with self.subTest(intent=intent):
                result = results[intent]
                self.assertEqual(result["status"], "blocked")
                self.assertIn(
                    "production_intent_requires_separate_authorization",
                    result["blockers"],
                )
                self.assertTrue(result["authorization"]["production_intent"])
                self.assertEqual(result["production_calls"], [])
                self.assertEqual(result["sandbox_calls"], [])
                self.assertEqual(results[f"{intent}_stub_calls"], [])
        self.assertEqual(unapproved["status"], "blocked")
        self.assertIn("target_not_approved", unapproved["blockers"])
        self.assertEqual(unapproved["production_calls"], [])
        self.assertEqual(unapproved["sandbox_calls"], [])
        self.assertEqual(unapproved_stub_calls, [])

    def test_postmortem_marks_unconfirmed_root_cause_and_links_backlog(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            backlog = root / "docs" / "backlog.json"
            self.intake_case(root, "confirmed", CONFIRMED_INCIDENT, backlog)
            self.intake_case(root, "duplicate", DUPLICATE_FEEDBACK, backlog)
            confirmed_input = self.write_json(
                root / "confirmed-input.json", CONFIRMED_INCIDENT
            )
            confirmed_output = root / "docs" / "audit" / "POSTMORTEM.md"
            confirmed = self.run_command(
                "postmortem",
                "--input",
                str(confirmed_input),
                "--backlog",
                str(backlog),
                "--output",
                str(confirmed_output),
            )
            self.assertEqual(confirmed.returncode, 0, confirmed.stderr)
            confirmed_summary = json.loads(confirmed.stdout)
            confirmed_markdown = confirmed_output.read_text(encoding="utf-8")

            insufficient_input = self.write_json(
                root / "insufficient-input.json", INSUFFICIENT_INCIDENT
            )
            insufficient_output = root / "docs" / "audit" / "POSTMORTEM-hypothesis.md"
            insufficient = self.run_command(
                "postmortem",
                "--input",
                str(insufficient_input),
                "--output",
                str(insufficient_output),
            )
            self.assertEqual(insufficient.returncode, 0, insufficient.stderr)
            insufficient_summary = json.loads(insufficient.stdout)
            insufficient_markdown = insufficient_output.read_text(encoding="utf-8")

            reimport = self.intake_case(root, "reimport", CONFIRMED_INCIDENT, backlog)
            backlog_items = self.read_json(backlog)["items"]

        self.assertTrue(confirmed_summary["root_cause_confirmed"])
        self.assertEqual(confirmed_summary["backlog_id"], "BL-001")
        self.assertIn("fixture-v1.2.0", confirmed_markdown)
        self.assertIn("回滚 fixture-v1.2.0", confirmed_markdown)
        self.assertIn("tests/test_upload.py::test_batch_retry", confirmed_markdown)
        self.assertIn("BL-001", confirmed_markdown)
        self.assertIn("已确认根因", confirmed_markdown)
        self.assertNotIn("{{", confirmed_markdown)
        self.assertFalse(insufficient_summary["root_cause_confirmed"])
        self.assertIn(
            "insufficient_root_cause_evidence", insufficient_summary["problems"]
        )
        self.assertIn("unverified_evidence_reference", insufficient_summary["problems"])
        self.assertIn("问题：", insufficient_markdown)
        self.assertIn("insufficient_root_cause_evidence", insufficient_markdown)
        self.assertIn("未确认假设", insufficient_markdown)
        self.assertIn("不得写成根因", insufficient_markdown)
        self.assertIn("连接池配置过小", insufficient_markdown)
        self.assertNotIn("已确认根因", insufficient_markdown)
        self.assertNotIn("问题：", confirmed_markdown)
        self.assertNotIn("{{", insufficient_markdown)
        self.assertEqual(reimport["action"], "linked")
        self.assertEqual(reimport["linked_backlog_ids"], ["BL-001"])
        self.assertEqual(len(backlog_items), 1)
        self.assertEqual(backlog_items[0]["source_ids"], ["INC-001", "FB-002"])

    def test_invalid_inputs_and_malformed_stores_fail(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            missing = self.run_command("release", "--input", str(root / "missing.json"))
            malformed_input = root / "malformed.json"
            malformed_input.write_text("{not json", encoding="utf-8")
            malformed = self.run_command("release", "--input", str(malformed_input))
            valid_input = self.write_json(root / "incident.json", CONFIRMED_INCIDENT)
            malformed_backlog = root / "backlog.json"
            malformed_backlog.write_text('{"items": "not-a-list"}', encoding="utf-8")
            bad_backlog = self.run_command(
                "intake",
                "--input",
                str(valid_input),
                "--backlog",
                str(malformed_backlog),
            )
            malformed_stub = root / "stub.json"
            malformed_stub.write_text('{"calls": {}}', encoding="utf-8")
            bad_stub = self.run_command(
                "release",
                "--input",
                str(valid_input),
                "--stub",
                str(malformed_stub),
            )
        self.assertNotEqual(missing.returncode, 0)
        self.assertNotEqual(malformed.returncode, 0)
        self.assertNotEqual(bad_backlog.returncode, 0)
        self.assertNotEqual(bad_stub.returncode, 0)

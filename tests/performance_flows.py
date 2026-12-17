"""Isolated, reproducible local workflows used by performance tests and reports.

The measurements cover local document loading/routing and a local batch-upload
stub. They deliberately exclude model inference, network latency and platform
startup so the numbers are reproducible and comparable.
"""

import argparse
import hashlib
import importlib.util
import json
import platform
import time
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "product-lifecycle"
ROUTE = SKILL / "scripts" / "route.py"

AGENT_TASK = "修复这个单点 bug，接口返回空值"
EXPECTED_SCENARIO = 4
LEGACY_BUNDLE = (
    "AGENTS.md",
    "Agent Skill 标准化开发规范与创建手册.md",
    "Code-Review.md",
    "Project-Slimming.md",
    "README.md",
    "VibeCoding开发手册.md",
    "step-1-brainstorm.md",
    "step-2-write-plan.md",
    "step-3-goal-execute.md",
    "前端开发总则.md",
    "前端架构设计B+C.md",
)
MAX_BATCH = 20


def _environment():
    return (
        f"{platform.system()} {platform.release()} / Python {platform.python_version()}"
    )


def _load_route_module():
    spec = importlib.util.spec_from_file_location("perf_route_module", ROUTE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _manual_bundle_files(manual_root):
    if manual_root is not None:
        root = Path(manual_root)
        return [root / name for name in LEGACY_BUNDLE if (root / name).is_file()]
    return [path for path in sorted(SKILL.rglob("*.md"))]


def _process_context(texts):
    """Parse loaded context and match the scenario table row for the task."""
    lines = []
    for text in texts:
        lines.extend(line.strip() for line in text.splitlines() if line.strip())
    best_score = -1
    scenario = None
    tokens = ("单点", "修复", "bug")
    headings = 0
    for line in lines:
        if line.startswith("#"):
            headings += 1
        if not line.startswith("|"):
            continue
        score = sum(1 for token in tokens if token in line.lower())
        if score <= best_score:
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if not cells:
            continue
        digits = ""
        for char in cells[0]:
            if char.isdigit():
                digits += char
            elif digits:
                break
        if digits:
            best_score = score
            scenario = int(digits)
    return scenario, len(lines), headings


def _load_bundle_texts(paths):
    return [path.read_text(encoding="utf-8", errors="replace") for path in paths]


def _load_on_demand_texts(route_module):
    route = route_module.resolve(AGENT_TASK)
    relative_paths = ["SKILL.md"]
    for reference in route["references"]:
        if reference not in relative_paths:
            relative_paths.append(reference)
    texts = []
    for relative in relative_paths:
        path = SKILL / relative
        if path.is_file():
            texts.append(path.read_text(encoding="utf-8"))
    return route["legacy_scenario"], texts


def _finish_events(phases, prefix):
    events = []
    for index, (name, kind, end) in enumerate(phases):
        events.append(
            {
                "id": f"{prefix}-e{index + 1}",
                "name": name,
                "start": 0.0 if index == 0 else phases[index - 1][2],
                "end": end,
                "kind": kind,
                "status": "ok",
            }
        )
    return events


def agent_workflow_sample(mode, run_id, repetitions=20, manual_root=None):
    """Measure the same routing task under full-load and on-demand workflows."""
    route_module = _load_route_module()
    bundle_paths = _manual_bundle_files(manual_root)
    started = time.perf_counter()
    correct = True
    failure_reason = None
    phases = []
    if mode == "before":
        texts = _load_bundle_texts(bundle_paths)
        phases.append(("load_full_bundle", "work", time.perf_counter() - started))
        for _ in range(repetitions):
            scenario, _, _ = _process_context(texts)
            if scenario != EXPECTED_SCENARIO:
                correct = False
                failure_reason = "full bundle scenario match differed from expected"
        phases.append(("resolve_scenario", "work", time.perf_counter() - started))
    else:
        scenario, texts = _load_on_demand_texts(route_module)
        phases.append(
            ("load_entry_and_references", "work", time.perf_counter() - started)
        )
        for _ in range(repetitions):
            scenario, _, _ = _process_context(texts)
            if scenario != EXPECTED_SCENARIO:
                correct = False
                failure_reason = "routed scenario differed from expected"
        phases.append(("resolve_route", "work", time.perf_counter() - started))
    finished = time.perf_counter() - started
    phases[-1] = (phases[-1][0], phases[-1][1], round(finished, 6))
    events = _finish_events(phases, run_id)
    events[-1]["end"] = max(events[-1]["end"], events[-2]["end"])
    return {
        "run_id": run_id,
        "temperature": "warm",
        "correct": correct,
        "failure_reason": failure_reason,
        "elapsed_seconds": round(events[-1]["end"] - events[0]["start"], 6),
        "events": events,
        "resources": {},
        "side_effects": [],
    }


def _agent_contract(manual_root=None, repetitions=20):
    return {
        "name": "agent_workflow_route_task",
        "start_event": "task_received",
        "end_event": "route_ready",
        "temperature": "warm",
        "input": AGENT_TASK,
        "data_scale": f"{repetitions} repeated task instances per sample",
        "environment": _environment(),
        "version": "local-workflow-executor",
        "baseline_bundle": (
            "v2.2 legacy 11-file bundle load"
            if manual_root is not None
            else "full skill package load"
        ),
        "budget": {"max_seconds": 5.0, "max_failure_rate": 0},
    }


def measure_agent_workflow(manual_root=None, repetitions=20, rounds=3):
    contract = _agent_contract(manual_root, repetitions)
    baseline_samples = [
        agent_workflow_sample(
            "before",
            f"before-{index}",
            repetitions=repetitions,
            manual_root=manual_root,
        )
        for index in range(1, rounds + 1)
    ]
    updated_samples = [
        agent_workflow_sample("after", f"after-{index}", repetitions=repetitions)
        for index in range(1, rounds + 1)
    ]
    return {
        "flow": "agent_workflow",
        "baseline": {"measurement_contract": contract, "samples": baseline_samples},
        "updated": {"measurement_contract": contract, "samples": updated_samples},
        "allowed_side_effects": [],
        "min_improvement_percent": 0,
    }


class _LocalStore:
    """Local file store stub: no network, no external sends, tracks writes."""

    def __init__(self, path, initial):
        self.path = path
        self.writes = []
        self.path.write_text(json.dumps(initial), encoding="utf-8")

    def _load(self):
        with self.path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    def _save(self, records):
        with self.path.open("w", encoding="utf-8") as handle:
            json.dump(records, handle)

    def add_one(self, item):
        """Before path: read-modify-write the whole index for one file."""
        records = self._load()
        self.writes.append(item["name"])
        records.append(
            {
                "name": item["name"],
                "content": item["content"],
                "size": len(item["content"]),
            }
        )
        self._save(records)

    def add_batch(self, items):
        """After path: read-modify-write the index once for a validated batch."""
        records = self._load()
        for item in items:
            self.writes.append(item["name"])
            records.append(
                {
                    "name": item["name"],
                    "content": item["content"],
                    "size": len(item["content"]),
                }
            )
        self._save(records)

    def records(self):
        return self._load()


def _upload_files():
    files = []
    for index in range(20):
        content = f"document-{index}-" + hashlib.sha256(str(index).encode()).hexdigest()
        files.append(
            {
                "name": f"upload-{index}.txt",
                "content": content,
                "fail_once": index == 7,
            }
        )
    return files


def _validate_limit(candidates):
    """Reject files beyond the 20-file batch cap before any write."""
    accepted = candidates[:MAX_BATCH]
    rejected = candidates[MAX_BATCH:]
    return accepted, rejected


def product_flow_sample(mode, run_id, existing_count=500):
    files = _upload_files()
    candidates = files + [{"name": "upload-20.txt", "content": "over-limit"}]
    accepted, rejected = _validate_limit(candidates)
    rejected_21st = len(accepted) == MAX_BATCH and len(rejected) == 1
    with TemporaryDirectory() as work:
        initial = [
            {"name": f"existing-{index}.txt", "content": "x" * 16, "size": 16}
            for index in range(existing_count)
        ]
        store = _LocalStore(Path(work) / "store.json", initial)
        started = time.perf_counter()
        phases = []
        failed = [item for item in files if item["fail_once"]]
        to_upload = [item for item in accepted[:MAX_BATCH] if not item["fail_once"]]

        if mode == "before":
            for item in to_upload:
                store.add_one(item)
            phases.append(("upload_19_files", "work", time.perf_counter() - started))
            retry_start = len(store.writes)
            for item in failed:
                store.add_one(item)
            phases.append(("retry_1_failed", "work", time.perf_counter() - started))
        else:
            store.add_batch(to_upload)
            phases.append(("upload_19_files", "work", time.perf_counter() - started))
            retry_start = len(store.writes)
            store.add_batch(failed)
            phases.append(("retry_1_failed", "work", time.perf_counter() - started))

        retry_writes = store.writes[retry_start:]
        existing_successes_written_again = sum(
            1 for name in retry_writes if name not in {item["name"] for item in failed}
        )
        retried = len(retry_writes)
        records = store.records()
        expected_names = [entry["name"] for entry in initial] + [
            item["name"] for item in files
        ]
        actual_names = [entry["name"] for entry in records]
        names_match = len(actual_names) == len(expected_names) and set(
            actual_names
        ) == set(expected_names)
        by_name = {record["name"]: record for record in records}
        content_ok = all(
            by_name[item["name"]]["content"] == item["content"] for item in files
        )
        correct = (
            names_match
            and content_ok
            and rejected_21st
            and "upload-20.txt" not in actual_names
            and retried == 1
            and existing_successes_written_again == 0
        )
        failure_reason = None
        if not correct:
            failure_reason = (
                f"names_match={names_match}, content_ok={content_ok}, "
                f"rejected={rejected_21st}, retried={retried}, "
                f"existing_rewritten={existing_successes_written_again}"
            )
        phases.append(("verify_result", "work", time.perf_counter() - started))
        finished = round(time.perf_counter() - started, 6)
        phases[-1] = (phases[-1][0], phases[-1][1], finished)
        events = _finish_events(phases, run_id)
        events[-1]["end"] = max(events[-1]["end"], events[-2]["end"])
        return {
            "run_id": run_id,
            "temperature": "warm",
            "correct": correct,
            "failure_reason": failure_reason,
            "elapsed_seconds": round(events[-1]["end"] - events[0]["start"], 6),
            "events": events,
            "resources": {},
            "side_effects": [],
        }


def _product_contract():
    return {
        "name": "batch_upload_local_index",
        "start_event": "user_submit",
        "end_event": "result_ready",
        "temperature": "warm",
        "input": "20 files, 1 transient failure, 500 existing records",
        "data_scale": "20 files / 500 records",
        "environment": _environment(),
        "version": "local-stub",
        "budget": {"max_seconds": 2.0, "max_failure_rate": 0},
    }


def measure_product_flow(rounds=3, existing_count=500):
    contract = _product_contract()
    baseline_samples = [
        product_flow_sample("before", f"before-{index}", existing_count=existing_count)
        for index in range(1, rounds + 1)
    ]
    updated_samples = [
        product_flow_sample("after", f"after-{index}", existing_count=existing_count)
        for index in range(1, rounds + 1)
    ]
    return {
        "flow": "product_flow",
        "baseline": {"measurement_contract": contract, "samples": baseline_samples},
        "updated": {"measurement_contract": contract, "samples": updated_samples},
        "allowed_side_effects": [],
        "min_improvement_percent": 0,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("flow", choices=("agent_workflow", "product_flow"))
    parser.add_argument("--manual-root", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    payload = (
        measure_agent_workflow(manual_root=args.manual_root)
        if args.flow == "agent_workflow"
        else measure_product_flow()
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    raise SystemExit(main())

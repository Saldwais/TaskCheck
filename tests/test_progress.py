import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest

from taskcheck import evaluate

ROOT = Path(__file__).resolve().parents[1]

def prefix(n):
    data = json.loads((ROOT / "examples/recovered.json").read_text())
    data["events"] = data["events"][:n]
    return data

def states(report):
    return {s["step"]: s for s in report["progress"]["steps"]}

class ProgressTests(unittest.TestCase):
    def test_initial_partial_and_handoff_states(self):
        initial = evaluate(prefix(0), include_progress=True)
        self.assertEqual(initial["progress"]["ready_steps"], ["draft"])
        self.assertEqual(states(initial)["draft"]["unfinished_descendants"], 2)
        waiting = states(evaluate(prefix(4), include_progress=True))
        self.assertEqual(waiting["review"]["state"], "waiting_for_handoff")
        self.assertEqual(waiting["publish-preview"]["missing_dependencies"], ["review"])
        ready = evaluate(prefix(5), include_progress=True)
        self.assertEqual(ready["progress"]["ready_steps"], ["review"])

    def test_open_attempt_is_not_suggested_for_retry(self):
        out = evaluate(prefix(1), include_progress=True)["progress"]
        self.assertEqual(out["ready_steps"], [])
        draft = out["steps"][0]
        self.assertEqual(draft["state"], "open_attempt")
        self.assertEqual(draft["open_attempt"]["attempt"], "a1")

    def test_exhausted_attempts_and_budget_holds(self):
        data = prefix(2)
        data["plan"]["steps"][0]["max_attempts"] = 1
        data["plan"]["max_cost_microusd"] = 500
        out = evaluate(data, include_progress=True)["progress"]
        self.assertEqual(out["steps"][0]["state"], "attempts_exhausted")
        self.assertEqual(out["budget_holds"], ["recorded_cost_exceeds_limit"])
        self.assertEqual(out["remaining_recorded_cost_microusd"], 0)

    def test_completed_run_and_original_report_unchanged(self):
        data = prefix(100)
        original = copy.deepcopy(data)
        report = evaluate(data, include_progress=True)
        self.assertTrue(all(s["state"] == "completed" for s in report["progress"]["steps"]))
        del report["progress"]
        self.assertEqual(report, evaluate(data))
        self.assertEqual(data, original)

    def test_cli_keeps_incomplete_exit_code(self):
        p = subprocess.run([sys.executable, "taskcheck.py", "-", "--progress"],
                           input=json.dumps(prefix(5)), cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(json.loads(p.stdout)["progress"]["ready_steps"], ["review"])

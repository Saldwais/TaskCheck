import copy
import json
import unittest
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from unittest.mock import patch
import taskcheck

FIXTURE = json.loads("{\"plan\":{\"run_id\":\"demo-run\",\"max_cost_microusd\":100000,\"max_elapsed_ms\":60000,\"steps\":[{\"id\":\"draft\",\"agent\":\"writer\",\"depends_on\":[],\"required\":true,\"evidence_required\":true,\"max_attempts\":2,\"max_duration_ms\":12000},{\"id\":\"review\",\"agent\":\"reviewer\",\"depends_on\":[\"draft\"],\"required\":true,\"evidence_required\":true,\"max_attempts\":2,\"max_duration_ms\":12000},{\"id\":\"publish-preview\",\"agent\":\"reviewer\",\"depends_on\":[\"review\"],\"required\":true,\"evidence_required\":true,\"max_attempts\":1,\"max_duration_ms\":12000}]},\"events\":[{\"id\":\"e1\",\"run_id\":\"demo-run\",\"time_ms\":0,\"type\":\"start\",\"step\":\"draft\",\"agent\":\"writer\",\"attempt\":\"a1\"},{\"id\":\"e2\",\"run_id\":\"demo-run\",\"time_ms\":500,\"type\":\"failure\",\"step\":\"draft\",\"agent\":\"writer\",\"attempt\":\"a1\",\"cost_microusd\":1000,\"reason\":\"synthetic timeout\"},{\"id\":\"e3\",\"run_id\":\"demo-run\",\"time_ms\":700,\"type\":\"start\",\"step\":\"draft\",\"agent\":\"writer\",\"attempt\":\"a2\"},{\"id\":\"e4\",\"run_id\":\"demo-run\",\"time_ms\":1200,\"type\":\"success\",\"step\":\"draft\",\"agent\":\"writer\",\"attempt\":\"a2\",\"cost_microusd\":2000,\"evidence_refs\":[\"demo:draft\"]},{\"id\":\"e5\",\"run_id\":\"demo-run\",\"time_ms\":1250,\"type\":\"handoff\",\"step\":\"draft\",\"agent\":\"writer\",\"target_step\":\"review\",\"target_agent\":\"reviewer\",\"reference\":\"demo:handoff\"},{\"id\":\"e6\",\"run_id\":\"demo-run\",\"time_ms\":1300,\"type\":\"start\",\"step\":\"review\",\"agent\":\"reviewer\",\"attempt\":\"a3\"},{\"id\":\"e7\",\"run_id\":\"demo-run\",\"time_ms\":2000,\"type\":\"success\",\"step\":\"review\",\"agent\":\"reviewer\",\"attempt\":\"a3\",\"cost_microusd\":3000,\"evidence_refs\":[\"demo:review\"]},{\"id\":\"e8\",\"run_id\":\"demo-run\",\"time_ms\":2300,\"type\":\"start\",\"step\":\"publish-preview\",\"agent\":\"reviewer\",\"attempt\":\"a4\"},{\"id\":\"e9\",\"run_id\":\"demo-run\",\"time_ms\":2500,\"type\":\"success\",\"step\":\"publish-preview\",\"agent\":\"reviewer\",\"attempt\":\"a4\",\"cost_microusd\":1000,\"evidence_refs\":[\"demo:preview\"]}]}")

class TaskCheckTests(unittest.TestCase):
    def fixture(self):
        return copy.deepcopy(FIXTURE)
    def codes(self, b):
        return [f["code"] for f in taskcheck.evaluate(b)["findings"]]
    def assert_code(self, b, code):
        self.assertIn(code, self.codes(b))
    def test_clean_retry_and_handoff(self):
        r = taskcheck.evaluate(self.fixture())
        self.assertEqual((r["required_completed"], r["required_steps"]), (3,3))
        self.assertEqual(r["status"], "LOG_CONSISTENT")
        self.assertEqual(r["logged_terminal_cost_microusd"], 7000)
        self.assertEqual(r["recorded_elapsed_ms"], 2500)
        self.assertEqual(r["recovered_steps"], ["draft"])
        self.assertEqual(r["recorded_attempts"], 4)
        self.assertEqual(r["handoffs"], 1)
    def test_empty_log(self):
        b = self.fixture()
        b["events"] = []
        r = taskcheck.evaluate(b)
        self.assertEqual(r["required_completed"], 0)
        self.assertEqual(r["blockers"], 3)
    def test_cycle(self):
        b = self.fixture()
        b["plan"]["steps"][0]["depends_on"] = ["publish-preview"]
        with self.assertRaises(taskcheck.InputError):
            taskcheck.evaluate(b)
    def test_unknown_dependency(self):
        b = self.fixture()
        b["plan"]["steps"][1]["depends_on"] = ["unknown"]
        with self.assertRaises(taskcheck.InputError):
            taskcheck.evaluate(b)
    def test_duplicate_dependency(self):
        b = self.fixture()
        b["plan"]["steps"][1]["depends_on"].append("draft")
        with self.assertRaises(taskcheck.InputError):
            taskcheck.evaluate(b)
    def test_duplicate_step(self):
        b = self.fixture()
        b["plan"]["steps"].append(copy.deepcopy(b["plan"]["steps"][0]))
        with self.assertRaises(taskcheck.InputError):
            taskcheck.evaluate(b)
    def test_no_required_steps(self):
        b = self.fixture()
        for s in b["plan"]["steps"]:
            s["required"] = False
        with self.assertRaises(taskcheck.InputError):
            taskcheck.evaluate(b)
    def test_timestamp_order(self):
        b = self.fixture()
        b["events"].reverse()
        with self.assertRaises(taskcheck.InputError):
            taskcheck.evaluate(b)
    def test_same_timestamp_preserves_order(self):
        b = self.fixture()
        for e in b["events"]:
            e["time_ms"] = 0
        self.assertEqual(taskcheck.evaluate(b)["blockers"], 0)
    def test_mixed_run(self):
        b = self.fixture()
        b["events"][1]["run_id"] = "different"
        with self.assertRaises(taskcheck.InputError):
            taskcheck.evaluate(b)
    def test_duplicate_event(self):
        b = self.fixture()
        b["events"][1]["id"] = b["events"][0]["id"]
        with self.assertRaises(taskcheck.InputError):
            taskcheck.evaluate(b)
    def test_missing_handoff(self):
        b = self.fixture()
        b["events"].pop(4)
        self.assert_code(b, "HANDOFF_MISSING")
        self.assertEqual(taskcheck.evaluate(b)["required_completed"], 1)
    def test_wrong_handoff_receiver(self):
        b = self.fixture()
        b["events"][4]["target_agent"] = "other"
        self.assert_code(b, "INVALID_HANDOFF")
    def test_duplicate_handoff(self):
        b = self.fixture()
        duplicate = copy.deepcopy(b["events"][4]); duplicate["id"] = "extra"
        b["events"].insert(5, duplicate)
        r = taskcheck.evaluate(b)
        self.assertEqual(r["status"], "REVIEW_WARNINGS")
        self.assertEqual(r["handoffs"], 1)
    def test_dependency_not_met(self):
        b = self.fixture()
        b["events"][3]["type"] = "failure"
        b["events"][3]["reason"] = "synthetic fail"
        self.assert_code(b, "DEPENDENCY_NOT_MET")
    def test_wrong_agent_start(self):
        b = self.fixture()
        b["events"][0]["agent"] = "other"
        self.assert_code(b, "WRONG_AGENT")
    def test_terminal_mismatch(self):
        b = self.fixture()
        b["events"][1]["agent"] = "other"
        self.assert_code(b, "ATTEMPT_MISMATCH")
        self.assert_code(b, "OPEN_ATTEMPT")
    def test_orphan_terminal(self):
        b = self.fixture()
        b["events"].pop(0)
        self.assert_code(b, "ORPHAN_TERMINAL")
    def test_duplicate_terminal(self):
        b = self.fixture()
        e = copy.deepcopy(b["events"][3]); e["id"] = "duplicate"
        b["events"].insert(4, e)
        self.assert_code(b, "DUPLICATE_TERMINAL")
        self.assertEqual(taskcheck.evaluate(b)["logged_terminal_cost_microusd"], 9000)
    def test_reused_attempt(self):
        b = self.fixture()
        b["events"][2]["attempt"] = "a1"
        self.assert_code(b, "ATTEMPT_REUSED")
    def test_overlapping_attempt(self):
        b = self.fixture()
        b["events"].pop(1)
        self.assert_code(b, "OVERLAPPING_ATTEMPT")
        self.assert_code(b, "OPEN_ATTEMPT")
    def test_repeated_successful_step(self):
        b = self.fixture()
        e = copy.deepcopy(b["events"][2])
        e.update(id="later", time_ms=3000, attempt="a5")
        b["events"].append(e)
        self.assert_code(b, "REPEATED_SUCCESSFUL_STEP")
    def test_attempt_limit(self):
        b = self.fixture()
        b["plan"]["steps"][0]["max_attempts"] = 1
        self.assert_code(b, "ATTEMPT_LIMIT")
    def test_step_time_limit(self):
        b = self.fixture()
        b["plan"]["steps"][0]["max_duration_ms"] = 100
        self.assert_code(b, "STEP_TIME_LIMIT")
    def test_cost_limit(self):
        b = self.fixture()
        b["plan"]["max_cost_microusd"] = 6999
        self.assert_code(b, "COST_LIMIT")
    def test_run_time_limit(self):
        b = self.fixture()
        b["plan"]["max_elapsed_ms"] = 2499
        self.assert_code(b, "RUN_TIME_LIMIT")
    def test_budget_boundary(self):
        b = self.fixture()
        b["plan"]["max_elapsed_ms"] = 2500
        b["plan"]["max_cost_microusd"] = 7000
        self.assertEqual(taskcheck.evaluate(b)["blockers"], 0)
    def test_evidence_missing(self):
        b = self.fixture()
        b["events"][3]["evidence_refs"] = []
        self.assert_code(b, "EVIDENCE_MISSING")
    def test_evidence_optional(self):
        b = self.fixture()
        b["events"][3]["evidence_refs"] = []
        b["plan"]["steps"][0]["evidence_required"] = False
        self.assertEqual(taskcheck.evaluate(b)["blockers"], 0)
    def test_duplicate_evidence(self):
        b = self.fixture()
        b["events"][3]["evidence_refs"].append("demo:draft")
        with self.assertRaises(taskcheck.InputError):
            taskcheck.evaluate(b)
    def test_unknown_step(self):
        b = self.fixture()
        b["events"][0]["step"] = "extra"
        self.assert_code(b, "UNKNOWN_STEP")
    def test_unknown_event_type(self):
        b = self.fixture()
        b["events"][0]["type"] = "mystery"
        with self.assertRaises(taskcheck.InputError):
            taskcheck.evaluate(b)
    def test_invalid_budget_input(self):
        for v in (-1, True, 0.01, float("inf"), 10**19):
            with self.subTest(v=v):
                b = self.fixture()
                b["events"][1]["cost_microusd"] = v
                with self.assertRaises(taskcheck.InputError):
                    taskcheck.evaluate(b)
    def test_unfinished_optional_step_warns(self):
        b = self.fixture()
        b["events"] = b["events"][:-2]
        b["plan"]["steps"][-1]["required"] = False
        self.assertEqual(taskcheck.evaluate(b)["status"], "REVIEW_WARNINGS")
    def test_parallel_unrelated_steps(self):
        b = self.fixture()
        b["plan"]["steps"].append({"id":"parallel","agent":"writer","depends_on":[],"required":True,"evidence_required":False,"max_attempts":1,"max_duration_ms":1000})
        base = copy.deepcopy(b["events"][0]); base.update(id="p1",step="parallel",attempt="p")
        b["events"].insert(1,base)
        b["events"].insert(2,{**base,"id":"p2","type":"success","time_ms":100,"cost_microusd":0,"evidence_refs":[]})
        self.assertEqual(taskcheck.evaluate(b)["required_completed"], 4)
    def test_large_dag(self):
        b = self.fixture()
        b["events"] = []
        for i in range(1100):
            b["plan"]["steps"].append({"id":f"s{i}","agent":"writer","depends_on":[f"s{i-1}"] if i else [],"required":True,"evidence_required":False,"max_attempts":1,"max_duration_ms":1})
        self.assertEqual(taskcheck.evaluate(b)["required_steps"],1103)
    def test_deterministic_report(self):
        b = self.fixture()
        self.assertEqual(taskcheck.evaluate(b),taskcheck.evaluate(copy.deepcopy(b)))
    def test_cli(self):
        for scenario, expected in (("clean",0),("block",1),("warning",3)):
            b = self.fixture()
            if scenario == "block":
                b["events"].pop(4)
            if scenario == "warning":
                b["plan"]["steps"][-1]["required"] = False
                b["events"] = b["events"][:-2]
            out, err = StringIO(), StringIO()
            with patch("sys.stdin",StringIO(json.dumps(b))),redirect_stdout(out),redirect_stderr(err):
                self.assertEqual(taskcheck.main(["-"]),expected)
            self.assertIn("required_completed",json.loads(out.getvalue()))
    def test_cli_duplicate_json(self):
        with patch("sys.stdin",StringIO('{"plan":{},"plan":{}}')), redirect_stderr(StringIO()):
            self.assertEqual(taskcheck.main(["-"]),2)

if __name__ == "__main__":
    unittest.main()

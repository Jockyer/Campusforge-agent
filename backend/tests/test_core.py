import copy
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from campusforge.core import Agent, specification


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def example(name):
    return json.loads((EXAMPLES / f"{name}.json").read_text(encoding="utf-8"))


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "test.sqlite3"
        self.agent = Agent(self.db)

    def test_hit_and_persistence(self):
        request = example("schedule")
        result = self.agent.submit(request)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual([e["state"] for e in result["trace"]], ["received", "interpreting", "searching", "executing", "succeeded"])
        members = {m["id"]: m for m in request["data"]["members"]}
        slots = {s["id"]: s for s in request["data"]["slots"]}
        counts, occupied = Counter(), set()
        for assignment in result["output"]["assignments"]:
            m, s = members[assignment["member_id"]], slots[assignment["slot_id"]]
            self.assertIn(s["time"], m["available_times"])
            self.assertIn(s["role"], m["roles"])
            self.assertNotIn((m["id"], s["time"]), occupied)
            occupied.add((m["id"], s["time"]))
            counts[m["id"]] += 1
        self.assertEqual(Counter(a["slot_id"] for a in result["output"]["assignments"]), {s["id"]: s["required"] for s in slots.values()})
        self.assertTrue(all(n <= 1 for n in counts.values()))
        self.assertEqual(Agent(self.db).get_task(result["task_id"]), result)

    def test_miss_never_executes(self):
        for request in (example("schedule"), example("table_summary")):
            result = Agent(self.db, seed_demo=False).submit(request)
            self.assertEqual(result["status"], "awaiting_tool")
            self.assertIsNone(result["output"])
            self.assertEqual(result["tool_spec"], specification(result["task_type"]))
            self.assertFalse(any(result["tool_spec"]["permissions"].values()))
            self.assertEqual(result["task_input"], {"data": request["data"], "constraints": request["constraints"]})
            self.assertNotIn("executing", [e["state"] for e in result["trace"]])
        self.assertEqual(self.agent.submit(example("table_summary"))["status"], "awaiting_tool")

    def test_infeasible_schedule(self):
        request = example("schedule_conflict")
        result = self.agent.submit(request)
        self.assertEqual(result["status"], "infeasible")
        self.assertEqual(result["error"]["code"], "NO_FEASIBLE_SCHEDULE")
        self.assertIsNone(result["output"])
        self.assertEqual(result["classification_source"], "explicit")

    def test_role_and_shift_limit(self):
        request = example("schedule")
        request["data"]["members"][2]["roles"] = ["front"]
        self.assertEqual(self.agent.submit(request)["status"], "infeasible")
        request = example("schedule")
        request["data"]["members"] = [{"id": "m1", "available_times": ["09:00", "10:00"], "roles": ["front", "support"]}]
        request["data"]["slots"] = [request["data"]["slots"][0], request["data"]["slots"][2]]
        self.assertEqual(self.agent.submit(request)["status"], "infeasible")
        request["constraints"]["max_shifts_per_member"] = 2
        self.assertEqual(self.agent.submit(request)["status"], "succeeded")

    def test_invalid_fields(self):
        for change in (lambda r: r.pop("constraints"), lambda r: r["constraints"].update(max_shifts_per_member=True), lambda r: r["data"]["slots"].append(copy.deepcopy(r["data"]["slots"][0])), lambda r: r["constraints"].update(extra=True)):
            request = example("schedule")
            change(request)
            with self.subTest(request=request):
                self.assertEqual(self.agent.submit(request)["status"], "invalid_input")
        request = example("table_summary")
        request["data"]["rows"][0]["hours"] = "not numeric"
        self.assertEqual(self.agent.submit(request)["status"], "invalid_input")

    def test_unknown_and_classifier_failure(self):
        request = {"goal": "其他不支持的需求", "data": {}, "constraints": {}}
        self.assertEqual(self.agent.submit(request)["status"], "needs_clarification")

        def broken(goal, mode):
            raise RuntimeError("secret should not leak")

        result = Agent(self.db, mode="deepseek", classifier=broken).submit(request)
        self.assertEqual(result["status"], "failed")
        self.assertNotIn("secret", str(result))

    def test_classifier_receives_only_goal(self):
        calls = []

        def classifier(goal, mode):
            calls.append((goal, mode))
            return "schedule"

        request = example("schedule")
        agent = Agent(self.db, mode="deepseek", classifier=classifier)
        self.assertEqual(agent.submit(request)["status"], "succeeded")
        self.assertEqual(calls, [(request["goal"], "deepseek")])


if __name__ == "__main__":
    unittest.main()

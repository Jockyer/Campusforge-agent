"""Round-one B acceptance using real A+B routes and an independent temporary DB."""
import copy
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing

from fastapi.testclient import TestClient
from campusforge.api import create_app
from campusforge.core import Agent, specification
from campusforge.b_vetted_tools import assert_schedule


class Round1Acceptance(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.db = Path(self.folder.name) / "round1.sqlite"
        self.client = TestClient(
            create_app(Agent(self.db, mode="mock", seed_demo=False), stage="B"),
            client=("127.0.0.1", 50000),
        )
        self.addCleanup(self.client.close)
        self.roster = json.loads(
            (Path(__file__).parents[1] / "examples" / "schedule.json").read_text(encoding="utf-8")
        )
        self.roster["task_type"] = "schedule"

    def submit(self, req):
        response = self.client.post("/tasks", json=req)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def approve(self, task, yes=True):
        return self.client.post(f"/tasks/{task['task_id']}/approval", json={"approved": yes})

    def result(self, req):
        task = self.submit(req)
        if task["status"] == "awaiting_tool":
            response = self.approve(task)
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()
        return task

    def check_success(self, req, result):
        self.assertEqual(result["status"], "succeeded", result)
        assert_schedule(req["data"], req["constraints"], result["output"]["assignments"])

    def check_infeasible(self, req):
        result = self.result(req)
        self.assertEqual(result["status"], "infeasible", result)
        self.assertIsNone(result["output"])
        self.assertEqual(result["error"]["code"], "NO_FEASIBLE_SCHEDULE")
        return result

    def test_normal_and_multi_seat(self):
        self.check_success(self.roster, self.result(self.roster))
        req = copy.deepcopy(self.roster)
        req["data"] = {
            "members": [{"id": k, "available_times": ["x"], "roles": ["a"]} for k in ("m1","m2")],
            "slots": [{"id": "s", "time": "x", "role": "a", "required": 2}],
        }
        result = self.result(req)
        self.check_success(req, result)
        self.assertEqual({r["member_id"] for r in result["output"]["assignments"]}, {"m1","m2"})

    def test_qualification(self):
        req = copy.deepcopy(self.roster)
        for m in req["data"]["members"]:
            m["roles"] = ["unqualified"]
        self.check_infeasible(req)

    def test_headcount(self):
        req = copy.deepcopy(self.roster)
        req["data"]["slots"][0]["required"] = 16
        self.check_infeasible(req)

    def test_time_conflict(self):
        req = copy.deepcopy(self.roster)
        req["constraints"]["max_shifts_per_member"] = 2
        req["data"] = {
            "members": [{"id": "m", "available_times": ["x"], "roles": ["a","b"]}],
            "slots": [{"id": "s1", "time": "x", "role": "a", "required": 1},
                      {"id": "s2", "time": "x", "role": "b", "required": 1}],
        }
        self.check_infeasible(req)
        req["data"]["slots"][1]["time"] = "y"
        self.check_infeasible(req)
        req["data"]["members"][0]["available_times"].append("y")
        self.check_success(req, self.result(req))

    def test_shift_limit(self):
        req = copy.deepcopy(self.roster)
        req["data"] = {
            "members": [{"id": "m", "available_times": ["x","y"], "roles": ["a"]}],
            "slots": [{"id": t, "time": t, "role": "a", "required": 1} for t in ["x","y"]],
        }
        req["constraints"]["max_shifts_per_member"] = 1
        self.check_infeasible(req)
        req["constraints"]["max_shifts_per_member"] = 2
        self.check_success(req, self.result(req))

    def test_invalid_input_not_approved(self):
        req = copy.deepcopy(self.roster)
        req["data"]["members"][1]["id"] = req["data"]["members"][0]["id"]
        rejected = self.submit(req)
        self.assertEqual(rejected["status"], "invalid_input")
        self.assertEqual(self.approve(rejected).status_code, 409)
        self.assertEqual(self.client.get("/tools").json(), {"tools":[]})

    def test_approval_registry_and_changed_input(self):
        before = self.submit(self.roster)
        self.assertEqual(before["status"], "awaiting_tool")
        self.assertEqual(before["tool_spec"], specification("schedule"))
        self.assertEqual(self.client.get("/tools").json(), {"tools":[]})
        granted = self.approve(before).json()
        self.check_success(self.roster, granted)
        self.assertEqual(self.approve(before).json(), granted)
        self.assertEqual(self.approve(before, False).status_code, 409)
        tools = self.client.get("/tools").json()["tools"]
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0]["implementation"], "vetted_fixed")
        self.assertEqual(tools[0]["permissions"], {"network":False,"filesystem":False,"system_operations":False})
        changed = copy.deepcopy(self.roster)
        changed["data"]["members"][0]["id"] = "changed_member"
        old_time = changed["data"]["slots"][0]["time"]
        for m in changed["data"]["members"]:
            m["available_times"] = ["new_time" if t == old_time else t for t in m["available_times"]]
        for s in changed["data"]["slots"]:
            if s["time"] == old_time:
                s["time"] = "new_time"
        reused = self.submit(changed)
        self.check_success(changed, reused)
        self.assertNotEqual(granted["task_id"], reused["task_id"])
        self.assertEqual(granted["version"], reused["version"])
        self.assertIn("changed_member", {r["member_id"] for r in reused["output"]["assignments"]})
        self.assertTrue(any("复用" in e["message"] for e in reused["trace"]))
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM b_tools WHERE approved=1").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM b_approval").fetchone()[0], 1)

    def test_denial_does_not_execute(self):
        pending = self.submit(self.roster)
        denied = self.approve(pending, False).json()
        self.assertIsNone(denied["output"])
        self.assertEqual(denied["error"]["code"], "TOOL_REJECTED")
        self.assertNotIn("executing", [e["state"] for e in denied["trace"]])
        self.assertEqual(self.approve(pending, False).json(), denied)
        self.assertEqual(self.approve(pending, True).status_code, 409)
        self.assertEqual(self.client.get("/tools").json(), {"tools":[]})
        self.assertEqual(self.submit(self.roster)["status"], "awaiting_tool")


if __name__ == "__main__":
    unittest.main()

"""03.2 §3.1 — through the actual B HTTP service, using a disposable database."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from round1_http import server


class ScheduleLimits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = cls.enterClassContext(TemporaryDirectory())
        call, _ = cls.enterClassContext(server(Path(folder) / "limits.sqlite"))
        cls.api = staticmethod(call)
        times = [f"{h:02}:00" for h in range(8, 20)]
        cls.base = {
            "goal": "值班排班边界复验", "task_type": "schedule",
            "data": {
                "members": [{"id": f"m{i}", "available_times": times, "roles": ["front"]}
                            for i in range(16)],
                "slots": [{"id": f"s{i}", "time": t, "role": "front", "required": 2}
                          for i, t in enumerate(times)],
            },
            "constraints": {"max_shifts_per_member": 2},
        }

    def test_16_members_12_slots_24_places(self):
        task = self.api("limits", "/tasks", self.base, 201)
        self.assertEqual(task["status"], "awaiting_tool")
        result = self.api("approve", f"/tasks/{task['task_id']}/approval", {"approved": True})
        self.assertEqual(result["status"], "succeeded")
        members = {m["id"]: m for m in self.base["data"]["members"]}
        slots = {s["id"]: s for s in self.base["data"]["slots"]}
        filled, loads, busy = Counter(), Counter(), set()
        for row in result["output"]["assignments"]:
            m, s = members[row["member_id"]], slots[row["slot_id"]]
            self.assertIn(s["time"], m["available_times"])
            self.assertIn(s["role"], m["roles"])
            key = m["id"], s["time"]
            self.assertNotIn(key, busy)
            busy.add(key)
            filled[s["id"]] += 1
            loads[m["id"]] += 1
        self.assertEqual(filled, {sid: 2 for sid in slots})
        self.assertLessEqual(max(loads.values()), 2)

    def check_invalid(self, request, message):
        result = self.api("over", "/tasks", request, 201)
        self.assertEqual(result["status"], "invalid_input")
        self.assertEqual(result["error"], {"code": "INVALID_INPUT", "message": message})
        self.assertIsNone(result["output"])
        self.assertNotIn("executing", [e["state"] for e in result["trace"]])

    def test_17_members(self):
        req = deepcopy(self.base)
        people = req["data"]["members"]
        people.append(dict(people[0], id="m16"))
        self.check_invalid(req, "成员数量需在 1–16 之间")

    def test_13_slots_24_places(self):
        req = deepcopy(self.base)
        slots = req["data"]["slots"]
        slots[0]["required"] = 1
        slots.append(dict(slots[0], id="s12"))
        self.check_invalid(req, "岗位时段数量需在 1–12 之间")

    def test_25_places(self):
        req = deepcopy(self.base)
        req["data"]["slots"][0]["required"] = 3
        self.check_invalid(req, "A 阶段最多支持 24 个排班位置")

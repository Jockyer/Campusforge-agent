"""Exercise the real B handlers across separate processes using synthetic A."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


SCENARIO = r"""
import copy
import json
import sqlite3
from pathlib import Path
import sys
from fastapi.testclient import TestClient
from test_stage_b import ROSTER, SyntheticA, spec
from campusforge.api import app as real_app, create_app
from campusforge.b_stage import StageB

db, mode, step, *prev = sys.argv[1:]
connect = lambda: sqlite3.connect(db, timeout=5)
if mode == "real":
    app = real_app
    fixture = "table_summary" if step == "table" else "schedule"
    request = json.loads(Path(f"examples/{fixture}.json").read_text(encoding="utf-8"))
else:
    app = create_app(StageB(SyntheticA(connect), spec, connect=connect), stage="B")
    request = copy.deepcopy(ROSTER)
with TestClient(app, client=("127.0.0.1", 50000)) as http:
    if step == "resume":
        request["data"]["members"][0]["id"] = "member_after_restart"
        existing = http.get("/tasks/" + prev[0])
        assert existing.status_code == 200, existing.text
        assert existing.json()["status"] == "succeeded", existing.text
        assert len(http.get("/tools").json()["tools"]) == 1
    created = http.post("/tasks", json=request)
    assert created.status_code == 201, created.text
    result = created.json()
    if step in ("seed", "table"):
        assert result["status"] == "awaiting_tool" and result["output"] is None, result
        approval = http.post("/tasks/" + result["task_id"] + "/approval", json={"approved": True})
        assert approval.status_code == 200, approval.text
        assert approval.json()["trace_id"] == result["trace_id"]
        result = approval.json()
    assert result["status"] == "succeeded", result
    print(json.dumps(result))
"""


class TestDiskRestart(unittest.TestCase):
    def test_approval_and_version_survive_process_restart(self):
        self._assert_restart("synthetic")

    def test_actual_a_plus_b_in_mock_classification_mode(self):
        self._assert_restart("real")

    def _assert_restart(self, mode):
        backend = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as folder:
            db = str(Path(folder) / "replay.sqlite")
            def run(*args):
                result = subprocess.run([sys.executable, "-c", SCENARIO, db, mode, *args],
                    cwd=backend, env={**os.environ,
                    "PYTHONPATH": os.pathsep.join((str(backend), str(backend / "tests"))),
                    "CAMPUSFORGE_STAGE": "B", "CAMPUSFORGE_MODE": "mock",
                    "CAMPUSFORGE_DEMO_TOOL": "0",
                    "CAMPUSFORGE_DB": db if mode == "real" else str(Path(folder) / "bootstrap.sqlite")}, capture_output=True,
                    text=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr)
                return json.loads(result.stdout)
            original = run("seed")
            restarted = run("resume", original["task_id"])
            self.assertNotEqual(original["task_id"], restarted["task_id"])
            self.assertEqual(original["version"], restarted["version"])
            self.assertIn("复用", restarted["trace"][-2]["message"])
            assignments = {r["slot_id"]: r["member_id"] for r in restarted["output"]["assignments"]}
            self.assertEqual(assignments["s1"], "member_after_restart")
            if mode == "real":
                table = run("table")
                self.assertEqual(table["classification_source"], "mock")
                self.assertEqual(table["output"], {"groups": [
                    {"group":"arts", "value":1}, {"group":"sports", "value":5}]})

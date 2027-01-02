"""Public synthetic fixtures only. The workbench tests substitute C's session dependency."""
from contextlib import closing
from importlib.util import find_spec
import json
from pathlib import Path
import time
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from campusforge.api import create_app
from campusforge.core import Agent, specification
from campusforge.trial_rules import Registry, Conflict
from campusforge.workbench import interview_router

ROOT = Path(__file__).resolve().parents[2]
WITH_B = find_spec("campusforge.b_interview_solver") is not None
RULES = find_spec("campusforge.b_rule_engine") is not None


def sample(name):
    return json.loads((ROOT / "docs/a-round1/interview" / (name + ".json")).read_text(encoding="utf-8"))


class InterviewTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.agent = Agent(Path(temp.name) / "isolated.db", seed_demo=False)
        self.api = TestClient(create_app(self.agent, stage="B"), client=("127.0.0.1", 50000))

    def test_A201_A202_contract_and_dispatch(self):
        self.assertIn("candidates", str(specification("interview_schedule")["input_schema"]))
        body = sample("I01")
        self.assertEqual(self.agent.submit(dict(body, task_type="other"))["status"], "needs_clarification")
        self.assertEqual(self.agent.submit(dict(body, data={"members": []}))["status"], "invalid_input")
        bad = self.agent.submit(sample("I02"))
        self.assertIn("s9", bad["error"]["message"])
        self.assertEqual(bad["error"]["path"], "data.candidates[1].available_slots[0]")
        for change in (lambda r: r.update(owner="spoof"), lambda r: r.update(goal=" " * 5),
                       lambda r: r["data"].update(candidates=[]),
                       lambda r: r["data"].update(candidates=r["data"]["candidates"] * 13),
                       lambda r: r["data"].update(interviewers=r["data"]["interviewers"] * 13),
                       lambda r: r["data"].update(slots=r["data"]["slots"] * 13),
                       lambda r: r["data"]["slots"][0].update(end="09:21"),
                       lambda r: r["data"]["slots"][0].update(start="9:00"),
                       lambda r: r["data"]["slots"][0].update(id="s2"),
                       lambda r: r["data"]["candidates"][0].update(id="i1"),
                       lambda r: r["data"]["candidates"][0].update(id=" c1"),
                       lambda r: r["data"]["candidates"][0].update(available_slots=["s1", "s1"]),
                       lambda r: r["constraints"].update(panel_size=True),
                       lambda r: r["constraints"].update(panel_size=4),
                       lambda r: r["constraints"].update(max_interviews_per_interviewer=25)):
            request = sample("I01")
            change(request)
            task = self.agent.submit(request)
            self.assertEqual(task["status"], "invalid_input", task)
            self.assertIsNone(task["output"])
            self.assertTrue(task["error"]["path"])
        good = self.agent.submit(body)
        if WITH_B:
            self.assertEqual(good["output"], sample("I01.output"))
        else:
            self.assertEqual(good["error"]["code"], "INTERVIEW_SOLVER_UNAVAILABLE")

    @unittest.skipUnless(WITH_B, "requires B2-01")
    def test_J02_no_partial_budget_and_stale_result(self):
        for name in ("I03", "I04"):
            task = self.agent.submit(sample(name))
            self.assertEqual(task["status"], "infeasible")
            self.assertEqual(task["error"]["code"], "NO_FEASIBLE_INTERVIEW")
            self.assertIsNone(task["output"])
        with patch.dict("campusforge.interview.BUDGET", max_steps=0):
            task = self.agent.submit(sample("I01"))
            self.assertEqual(task["status"], "failed")
            self.assertIsNone(task["output"])
            self.assertEqual(task["error"]["code"], "INTERVIEW_BUDGET_EXHAUSTED")
        stale = dict(status="succeeded", diagnostics={}, output=sample("I01.output"))
        with patch("campusforge.b_interview_solver.solve_interview", return_value=stale):
            task = self.agent.submit(sample("I05"))
            self.assertEqual(task["error"]["code"], "INTERVIEW_EXECUTION_ERROR")
            self.assertIsNone(task["output"])

    @unittest.skipUnless(WITH_B, "requires B2-01")
    def test_J08_offline_fixed_tools(self):
        with patch("campusforge.deepseek.urlopen", side_effect=AssertionError("offline")):
            for kind in ("schedule", "table_summary"):
                body = json.loads((ROOT / "backend/examples" / (kind + ".json")).read_text(encoding="utf-8"))
                task = self.api.post("/tasks", json=body).json()
                self.assertEqual(task["status"], "awaiting_tool")
                path = "/tasks/" + task["task_id"] + "/approval"
                self.assertEqual(self.api.post(path, json={"approved": True}).json()["status"], "succeeded")
                self.assertEqual(self.api.post("/tasks", json=body).json()["status"], "succeeded")
            self.assertEqual(self.api.post("/tasks", json=sample("I01")).json()["status"], "succeeded")
            self.assertEqual(len(self.api.get("/tools").json()["tools"]), 2)


def session(request: Request):
    roles = {"alice": "officer", "bob": "officer", "m": "member", "root": "admin"}
    uid = request.cookies.get("test_session")
    return {"id": uid, "role": roles[uid]} if uid in roles else None


@unittest.skipUnless(WITH_B, "requires B2-01")
class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "accounts-test.db"
        self.start()
        self.first = self.submit(sample("I01"))
        self.path = "/api/events/e1/interviews/" + self.first["task_id"]

    def start(self):
        self.agent = Agent(self.db, seed_demo=False)
        self.registry = Registry(self.agent)
        app = FastAPI()
        owners = {"e1": "alice", "e2": "bob", "e3": "alice"}
        app.include_router(interview_router(self.agent, session, lambda u, e: owners.get(e) == u))
        self.web = TestClient(app)
        self.login("alice")

    def login(self, uid):
        self.web.cookies.set("test_session", uid)

    def submit(self, body, event="e1"):
        resp = self.web.post(f"/api/events/{event}/interviews", json=body)
        self.assertEqual(resp.status_code, 201, resp.text)
        return resp.json()

    def test_J01_J03_recompute_restart_and_atomic_write_failure(self):
        second = self.submit(sample("I05"))
        self.assertNotEqual(self.first["task_id"], second["task_id"])
        self.assertEqual(second["output"], sample("I05.output"))
        bad = self.submit(sample("I03"))
        self.assertIsNone(bad["output"])
        self.assertEqual(self.web.get("/api/events/e1/interviews/" + bad["task_id"] + "/export").status_code, 409)
        self.start()
        self.assertEqual(self.web.get(self.path).json(), self.first)
        self.assertEqual(self.web.get(self.path + "/export").json()["output"], sample("I01.output"))
        with closing(self.registry.connect()) as db:
            db.execute("""CREATE TRIGGER fail BEFORE INSERT ON interview_scope
                          BEGIN SELECT RAISE(ABORT,'simulate storage failure'); END""")
            failure = self.web.post("/api/events/e1/interviews", json=sample("I05"))
            self.assertEqual(failure.status_code, 503)
            self.assertNotIn("assignments", failure.text)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 3)
        self.assertEqual(self.web.get(self.path).json(), self.first)

    def test_J04_ownership_and_export(self):
        self.assertNotIn("trace", self.first)
        self.login("bob")
        other = self.submit(sample("I05"), "e2")
        self.assertEqual(self.check(self.first).status_code, 404)
        self.assertEqual(self.web.post("/api/events/e1/interviews", json=sample("I01")).status_code, 404)
        for suffix in ("", "/export"):
            for user, expected in (("bob", 404), ("m", 403), ("root", 403), ("unknown", 401)):
                self.login(user)
                resp = self.web.get(self.path + suffix, headers={"X-Role": "admin"})
                self.assertEqual(resp.status_code, expected)
                self.assertNotIn("candidates", resp.text)
            self.login("alice")
            for event, task in (("e2", other), ("e3", self.first)):
                path = f"/api/events/{event}/interviews/" + task["task_id"] + suffix
                self.assertEqual(self.web.get(path).status_code, 404)
        self.assertEqual(self.web.get("/api/tasks").status_code, 404)
        self.assertEqual(self.web.post("/tasks", json=sample("I01")).status_code, 404)

    def propose(self, version="1.0.0", room=False, tree=None):
        from test_b_i2_v05 import synthetic_tree
        return self.registry.propose(self.first["task_id"], tree or synthetic_tree(room),
                                     "room_change" if room else "all_adjacent", version,
                                     expires_at=time.time() + 3600)

    def decision(self, rid, yes=True, fingerprint=None):
        return self.web.post(f"/api/rules/{rid}/decision", json={
            "approved": yes, "fingerprint": fingerprint or self.registry.review(rid)["fingerprint"]})

    def check(self, task, **changes):
        intent = dict(operation="read_only_check", input_version="interview.snapshot.v1", target="interviewer",
                      group_by="interviewer_id", filter="all_adjacent", parameter="minimum_gap", minutes=10)
        intent.update(changes)
        return self.web.post("/api/events/e1/checks", json={"task_id": task["task_id"], "intent": intent})

    @unittest.skipUnless(RULES, "requires B rule engine")
    def test_R01_R02_R03_R04_synthetic_tree_and_three_recomputations(self):
        from test_b_i2_v05 import snapshot
        rid = self.propose()
        self.assertEqual(self.check(self.first).json()["action"], "generate")
        self.login("root")
        self.assertEqual(self.web.get("/api/rules/" + rid).json()["report"]["failed"], 0)
        accepted = self.decision(rid)
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertEqual(self.decision(rid).json(), accepted.json())
        self.assertEqual(self.decision(rid, False).status_code, 409)
        self.start()
        row, = self.check(self.first).json()["rows"]
        self.assertEqual((row["interviewer_id"], row["actual_gap"], row["shortfall"]), ("i1", 0, 10))
        for gap in (9, 10, 11):
            result = self.check(self.submit(snapshot(gap)[0])).json()
            self.assertEqual(result["rule_id"], rid)
            self.assertEqual([r["shortfall"] for r in result["rows"]], [1] if gap == 9 else [])
        with closing(self.registry.connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(DISTINCT task_id), COUNT(DISTINCT rule_id) FROM trial_calls").fetchone(), (4, 1))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM trial_rules WHERE decision=1").fetchone()[0], 1)
        self.assertEqual(self.check(self.first, minutes=15).json()["rule_id"], rid)
        self.assertEqual(self.check(self.first, minutes=None).json()["action"], "clarify")
        self.assertEqual(self.check(self.first, filter="room_change", minutes=15).json()["action"], "generate")
        g2 = self.propose(room=True)
        self.login("root")
        self.assertEqual(self.decision(g2).status_code, 200)
        self.login("alice")
        for room in ("R1", "R2"):
            answer = self.check(self.submit(snapshot(12, room)[0]), filter="room_change", minutes=15).json()
            self.assertEqual(answer["rule_id"], g2)
            self.assertEqual(len(answer["rows"]), int(room == "R2"))

    @unittest.skipUnless(RULES, "requires B rule engine")
    def test_R05_order_by_time_before_registration(self):
        from test_b_i2_v05 import synthetic_tree
        for scope, minutes in (("all_adjacent", 10), ("room_change", 15)):
            with self.subTest(scope=scope):
                room = scope == "room_change"
                wrong = synthetic_tree(room)
                next(step for step in wrong["steps"] if step["op"] == "sort")["by"] = ["slot_id"]
                with self.assertRaisesRegex(Conflict, "^RULE_VALIDATION_FAILED$"):
                    self.propose(room=room, tree=wrong)
                rid = self.propose(room=room)  # Failed admission must leave 1.0.0 free.
                self.login("root")
                report = self.registry.review(rid)["report"]
                self.assertEqual([c["warnings"] for c in report["cases"]
                                  if c["chronological_slots"] == ["Z", "A"]], [0, 1])
                if find_spec("campusforge.b_rule_trials"):
                    from campusforge import b_rule_trials
                    self.assertEqual(report["independent"]["suite_version"], "interview-public-v2")
                    error = b_rule_trials.PublicValidationError("public check failed")
                    with patch.object(b_rule_trials, "validate_public_candidate", side_effect=error):
                        self.assertEqual(self.decision(rid).status_code, 409)
                self.assertEqual(self.decision(rid).status_code, 200)
                self.login("alice")
                for gap in (15, minutes - 1):
                    data = sample("I01")
                    rows = data["data"]
                    rows["slots"][0]["id"] = "Z"
                    rows["slots"][1].update(id="A", room_id="R2", start=f"09:{20 + gap}", end="09:55")
                    rows["slots"].reverse()
                    for candidate, sid in zip(rows["candidates"], ("Z", "A")):
                        candidate["available_slots"] = [sid]
                    rows["interviewers"][0]["available_slots"] = ["A", "Z"]
                    answer = self.check(self.submit(data), filter=scope, minutes=minutes).json()
                    self.assertEqual(answer["rule_id"], rid)
                    expected = [] if gap >= minutes else [
                        dict(interviewer_id="i1", previous_slot="Z", next_slot="A",
                             actual_gap=gap, required_gap=minutes, shortfall=minutes-gap)]
                    self.assertEqual(answer["rows"], expected)

    @unittest.skipUnless(RULES, "requires B rule engine")
    def test_R05_old_trial_grant_is_retained_but_not_reused(self):
        with patch("campusforge.trial_rules.PUBLIC_TRIAL_REVISION", 1):
            old = self.propose()
            self.login("root")
            self.assertEqual(self.decision(old).status_code, 200)
            self.login("alice")
            self.assertEqual(self.check(self.first).json()["rule_id"], old)
        self.start()
        self.assertEqual(self.check(self.first).json()["action"], "generate")
        with closing(self.registry.connect()) as db:
            self.assertEqual(db.execute("SELECT decision FROM trial_rules WHERE id=?", (old,)).fetchone(), (1,))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM trial_calls WHERE rule_id=?", (old,)).fetchone(), (1,))
        new = self.propose("1.0.1")
        self.assertEqual(self.check(self.first).json()["action"], "generate")
        self.login("root")
        self.assertEqual(self.decision(new).status_code, 200)
        self.login("alice")
        self.assertEqual(self.check(self.first).json()["rule_id"], new)

    @unittest.skipUnless(RULES, "requires B rule engine")
    def test_R05_reject_invalid_unauthorized_stale_and_expired(self):
        from test_b_i2_v05 import synthetic_tree
        from campusforge.b_rule_engine import RuleBudgetError
        for op in ("unknown", "write"):
            tree = synthetic_tree()
            tree["steps"][0]["op"] = op
            with self.assertRaises(ValueError):
                self.propose(tree=tree)
        tree = synthetic_tree()
        tree["steps"] *= 2
        with self.assertRaises(ValueError):
            self.propose(tree=tree)
        with self.assertRaises(Conflict):
            self.propose(tree=synthetic_tree(True))
        rid = self.propose()
        for who in ("alice", "bob", "m"):
            self.login(who)
            self.assertEqual(self.decision(rid).status_code, 403)
            self.assertEqual(self.web.get("/api/rules/" + rid).status_code, 403)
        self.login("root")
        self.assertEqual(self.decision(rid, fingerprint="old").status_code, 409)
        self.assertEqual(self.decision(rid, 1).status_code, 422)
        rejected = self.decision(rid, False)
        self.assertEqual(rejected.status_code, 200)
        self.assertEqual(self.decision(rid, False).json(), rejected.json())
        self.assertEqual(self.decision(rid).status_code, 409)
        self.login("alice")
        self.assertEqual(self.check(self.first).json()["action"], "generate")
        with self.assertRaises(Conflict):
            self.propose()
        new = self.propose("1.0.1")
        self.login("root")
        fp = self.registry.review(new)["fingerprint"]
        with patch("campusforge.trial_rules.implementation", return_value="changed"):
            self.assertEqual(self.decision(new, fingerprint=fp).status_code, 409)
        self.assertEqual(self.decision(new).status_code, 200)
        self.login("alice")
        for changes, action in (({"operation": "edit"}, "reject"), ({"minutes": 61}, "generate"),
                                ({"version": "1.0.0"}, "generate"), ({"minutes": -1}, "clarify")):
            self.assertEqual(self.check(self.first, **changes).json()["action"], action)
        self.assertEqual(self.check(self.first, approved=True).status_code, 409)
        with patch("campusforge.b_rule_engine.run_rule", side_effect=RuleBudgetError("budget")):
            answer = self.check(self.first).json()
            self.assertEqual(answer["error"], "RULE_BUDGET_EXHAUSTED")
            self.assertNotIn("rows", answer)
        with patch("campusforge.trial_rules.implementation", return_value="changed"):
            self.assertEqual(self.check(self.first).json()["action"], "generate")
        pending = self.propose("1.0.2")
        fp = self.registry.review(pending)["fingerprint"]
        with patch("campusforge.trial_rules.time.time", return_value=time.time() + 7200):
            self.assertEqual(self.check(self.first).json()["action"], "generate")
            self.login("root")
            self.assertEqual(self.decision(pending, fingerprint=fp).status_code, 409)
        self.login("alice")
        self.assertEqual(self.web.get(self.path).json(), self.first)

    @unittest.skipUnless(RULES, "requires B rule engine")
    def test_R05_invalidated_report_and_ambiguous_version(self):
        first, second = self.propose(), self.propose("1.1.0")
        self.login("root")
        self.assertEqual(self.decision(first).status_code, 200)
        self.assertEqual(self.decision(second).status_code, 200)
        self.login("alice")
        self.assertEqual(self.check(self.first).json()["action"], "clarify")
        self.assertEqual(self.check(self.first, version="1.1.0").json()["rule_id"], second)
        with closing(self.registry.connect()) as db, db:
            body = json.loads(db.execute("SELECT body FROM trial_rules WHERE id=?", (second,)).fetchone()[0])
            body["report"]["failed"] = 1
            db.execute("UPDATE trial_rules SET body=? WHERE id=?", (json.dumps(body), second))
        self.assertEqual(self.check(self.first, version="1.1.0").json()["action"], "generate")
        self.assertEqual(self.check(self.first).json()["rule_id"], first)

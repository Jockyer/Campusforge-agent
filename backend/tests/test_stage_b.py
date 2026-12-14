"""B HTTP integration tests with a frozen-contract A replacement."""
import copy
import itertools
import json
import random
import sqlite3
import unittest
from contextlib import closing
from uuid import uuid4
from fastapi.testclient import TestClient
from campusforge.api import create_app
from campusforge.b_stage import StageB
from campusforge.b_vetted_tools import schedule

TABLE = {"goal":"统计校园社团活动分类", "task_type":"table_summary",
         "data":{"rows":[{"category":"sports","hours":2},{"category":"arts","hours":1},{"category":"sports","hours":3}]},
         "constraints":{"operation":"sum","group_by":"category","field":"hours"}}
ROSTER = {"goal":"帮社团安排周五值班", "task_type":"schedule",
          "data":{"members":[{"id":"m1","available_times":["09:00","10:00"],"roles":["front"]},
                             {"id":"m2","available_times":["09:00"],"roles":["front","support"]},
                             {"id":"m3","available_times":["10:00"],"roles":["support"]}],
                  "slots":[{"id":"s1","time":"09:00","role":"front","required":1},
                           {"id":"s2","time":"09:00","role":"support","required":1},
                           {"id":"s3","time":"10:00","role":"support","required":1}]},
          "constraints":{"max_shifts_per_member":1}}
FIELDS = set("task_id trace_id status task_type task_input output tool_id version tool_spec error duration_ms mode classification_source trace".split())


def spec(kind):
    return {"tool_id":"campus."+kind,"version":"1.0.0","task_type":kind,"description":"测试固定规格",
            "input_schema":{"type":"object"},"output_schema":{"type":"object"},"applicability":[],"test_cases":[],
            "permissions":{"network":False,"filesystem":False,"system_operations":False}}


class SyntheticA:
    mode = "mock"

    def __init__(self, connect):
        self.connect = connect
        with closing(connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, result TEXT NOT NULL)")

    def submit(self, req):
        kind, uid = req["task_type"], str(uuid4())
        result = {"task_id":uid,"trace_id":uid,"status":"awaiting_tool","task_type":kind,
                  "task_input":{k:req[k] for k in ("data","constraints")},"output":None,
                  "tool_id":"campus."+kind,"version":"1.0.0","tool_spec":spec(kind),"error":None,
                  "duration_ms":0,"mode":"mock","classification_source":"explicit",
                  "trace":[{"state":"awaiting_tool","message":"A fixture missed","elapsed_ms":0}]}
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO tasks VALUES(?,?)",(uid,json.dumps(result)))
        return result

    def get_task(self, uid):
        with closing(self.connect()) as db:
            row = db.execute("SELECT result FROM tasks WHERE id=?",(uid,)).fetchone()
        return json.loads(row[0]) if row else None

    def tools(self):
        return []


class TestHTTP(unittest.TestCase):
    def setUp(self):
        uri = f"file:{uuid4()}?mode=memory&cache=shared"
        self.connect = lambda: sqlite3.connect(uri, uri=True)
        keeper = self.connect()
        self.addCleanup(keeper.close)
        self.a = SyntheticA(self.connect)
        self.app = self.new_app()
        self.client = TestClient(self.app,client=("127.0.0.1",50000))
        self.addCleanup(self.client.close)

    def new_app(self):
        return create_app(StageB(SyntheticA(self.connect),spec,connect=self.connect),stage="B")

    def submit(self, case, client=None):
        resp = (client or self.client).post("/tasks",json=case)
        self.assertEqual(resp.status_code,201,resp.text)
        self.assertEqual(set(resp.json()),FIELDS)
        return resp.json()

    def approve(self, row, yes, client=None):
        return (client or self.client).post("/tasks/"+row["task_id"]+"/approval",json={"approved":yes})

    def test_table_and_approval_gate(self):
        self.assertEqual(self.client.get("/health").json(),{"status":"ok","mode":"mock","stage":"B"})
        pending=self.submit(TABLE)
        self.assertEqual(pending["status"],"awaiting_tool")
        self.assertIsNone(pending["output"])
        self.assertEqual(self.client.get("/tools").json(),{"tools":[]})
        self.assertEqual(self.approve(pending,"yes").status_code,422)
        ok=self.approve(pending,True)
        self.assertEqual(ok.status_code,200,ok.text)
        result=ok.json()
        self.assertEqual(set(result),FIELDS)
        for field in ("task_id","trace_id"): self.assertEqual(result[field],pending[field])
        self.assertEqual(result["output"],{"groups":[{"group":"arts","value":1},{"group":"sports","value":5}]})
        self.assertEqual(result["status"],"succeeded")
        self.assertEqual(self.client.get("/tasks/"+result["task_id"]).json(),result)
        self.assertEqual(self.client.get("/tools").json()["tools"][0]["implementation"],"vetted_fixed")
        self.assertEqual(self.approve(pending,True).json(),result)
        self.assertEqual(self.approve(pending,False).status_code,409)

    def test_roster_and_reuse_in_new_app(self):
        result=self.approve(self.submit(ROSTER),True).json()
        self.assertEqual({x["slot_id"]:x["member_id"] for x in result["output"]["assignments"]},{"s1":"m1","s2":"m2","s3":"m3"})
        with TestClient(self.new_app(),client=("127.0.0.1",50000)) as client:
            changed=copy.deepcopy(ROSTER)
            changed["data"]["members"][0]["id"]="new_id"
            reused=self.submit(changed,client)
            self.assertEqual(reused["status"],"succeeded")
            self.assertNotEqual(reused["task_id"],result["task_id"])
            self.assertEqual(reused["version"],result["version"])
            self.assertEqual({x["slot_id"]:x["member_id"] for x in reused["output"]["assignments"]}["s1"],"new_id")
            self.assertIn("复用",reused["trace"][-2]["message"])

    def test_rejection_does_not_execute(self):
        pending=self.submit(ROSTER)
        result=self.approve(pending,False).json()
        self.assertEqual(result["error"]["code"],"TOOL_REJECTED")
        self.assertEqual(self.client.get("/tools").json(),{"tools":[]})
        self.assertNotIn("executing",[e["state"] for e in result["trace"]])
        self.assertEqual(self.approve(pending,True).status_code,409)
        self.assertEqual(self.submit(ROSTER)["status"],"awaiting_tool")

    def test_remote_and_unknown_approval(self):
        pending=self.submit(TABLE)
        with TestClient(self.app,client=("192.0.2.20",50000)) as remote:
            self.assertEqual(self.approve(pending,True,remote).status_code,403)
        self.assertEqual(self.client.post("/tasks/unknown/approval",json={"approved":True}).status_code,404)
        self.assertEqual(self.client.get("/tasks/"+pending["task_id"]).json()["status"],"awaiting_tool")

    def test_stage_a_still_returns_409(self):
        with TestClient(create_app(self.a,stage="A")) as client:
            self.assertEqual(self.approve(self.submit(TABLE,client),True,client).status_code,409)


class TestScheduling(unittest.TestCase):
    def test_200_small_against_exhaustive_search(self):
        rng=random.Random(322)
        for _ in range(200):
            members=[{"id":str(m),"available_times":[t for t in "xy" if rng.randrange(2)],
                      "roles":[r for r in "ab" if rng.randrange(2)]} for m in range(4)]
            slots=[{"id":"s"+str(s),"time":rng.choice("xy"),
                    "role":rng.choice("ab"),"required":1} for s in range(4)]
            limit=rng.randint(1,3)

            def works(assignment):
                busy=set()
                for m,s in zip(assignment,slots):
                    k=m["id"],s["time"]
                    if s["time"] not in m["available_times"] or s["role"] not in m["roles"] or k in busy:
                        return False
                    busy.add(k)
                return all(sum(m["id"]==k["id"] for m in assignment)<=limit for k in members)

            expected=any(works(seq) for seq in itertools.product(members,repeat=len(slots)))
            self.assertEqual(schedule({"members":members,"slots":slots},
                             {"max_shifts_per_member":limit}) is not None,expected)

    def test_two_seats_one_slot_and_shift_limit(self):
        data={"members":[{"id":k,"available_times":["x","y"],"roles":["a"]} for k in "ab"],
              "slots":[{"id":t,"time":t,"role":"a","required":2} for t in "xy"]}
        self.assertIsNone(schedule(data,{"max_shifts_per_member":1}))
        self.assertEqual(len(schedule(data,{"max_shifts_per_member":2})["assignments"]),4)

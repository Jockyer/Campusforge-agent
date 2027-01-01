"""B 版真实 HTTP 验收。只使用临时库和虚构数据，不访问模型或已有服务。"""
import argparse
from contextlib import closing, contextmanager
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.request import build_opener, ProxyHandler, Request
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parent
local = build_opener(ProxyHandler({}))
events = []


def check(condition, name):
    if not condition:
        raise AssertionError(name)
    print("PASS", name, flush=True)


def read(name):
    return json.loads((ROOT / "examples" / (name + ".json")).read_text(encoding="utf-8"))


def record(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@contextmanager
def server(db):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    env = dict(os.environ, CAMPUSFORGE_STAGE="B", CAMPUSFORGE_MODE="mock",
               CAMPUSFORGE_DEMO_TOOL="0", CAMPUSFORGE_DB=str(db), PYTHONUTF8="1")
    cmd = [sys.executable, "-m", "uvicorn", "campusforge.api:app", "--host", "127.0.0.1",
           "--port", str(port), "--no-proxy-headers", "--log-level", "warning"]
    proc = subprocess.Popen(cmd, env=env, cwd=ROOT)
    print("START", db.name, proc.pid, base, flush=True)

    def call(label, path, body=None, expected=200):
        request = Request(base + path, None if body is None else json.dumps(body).encode(),
                          {"Content-Type": "application/json"})
        try:
            response = local.open(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            value = json.load(response)
        if response.status != expected:
            raise AssertionError((label, response.status, value))
        events.append(dict(case=label, db=db.name, pid=proc.pid, method=request.get_method(),
                           path=path, request=body, http=response.status, response=value))
        return value

    try:
        for _ in range(300):
            if proc.poll() is not None:
                raise RuntimeError("Uvicorn exited before /health")
            try:
                health = call("health", "/health")
                check(health == {"mode": "mock", "stage": "B", "status": "ok"}, "health B/mock")
                break
            except (URLError, TimeoutError):
                time.sleep(.1)
        else:
            raise TimeoutError("Uvicorn")
        yield call, base
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=15)
        print("STOP", proc.pid, flush=True)


def result(task, expected):
    return (task["status"] == "succeeded" and task["error"] is None
            and task["tool_spec"] is None and task["tool_id"] == "campus.schedule"
            and task["version"] == "1.0.0"
            and sorted((a["slot_id"], a["member_id"]) for a in task["output"]["assignments"])
            == [("s1", expected[0]), ("s2", expected[1]), ("s3", expected[2])])


def states(task):
    return [e["state"] for e in task["trace"]]


def counts(db):
    with closing(sqlite3.connect(db)) as con:
        return [con.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]
                for table in ("tasks", "b_tools", "b_approval")]


def run(folder, web):
    db = folder / "main.sqlite"
    raw = dict(read("schedule"), goal="迎新咨询台值班排班", task_type="schedule")
    changed = deepcopy(raw)
    changed["data"]["members"][0]["roles"] = ["support"]
    with server(db) as (api, _):
        check(api("T01-empty", "/tools") == {"tools": []}, "T01 empty database")
        t = api("T01", "/tasks", raw, 201)
        path = "/tasks/" + t["task_id"]
        approval = path + "/approval"
        yes, no = {"approved": True}, {"approved": False}
        check(t["status"] == "awaiting_tool" and t["output"] is None and t["tool_spec"]
              and "executing" not in states(t) and not api("T01-pending", "/tools")["tools"],
              "T01 verified candidate only")
        check(api("E422-bool", approval, {"approved": 1}, 422)["detail"] == "INVALID_APPROVAL_REQUEST"
              and api("E422-extra", approval, {**yes, "note": ""}, 422)["detail"] == "INVALID_APPROVAL_REQUEST"
              and api("E422-body", "/tasks", [], 422)["detail"] and api("E422-stable", path) == t,
              "E422 exact boolean, no extra fields, object body")
        first = api("T01-approved", approval, yes)
        check(result(first, ["m1", "m2", "m3"]) and states(first).count("executing") == 1
              and (first["task_id"], first["trace_id"]) == (t["task_id"], t["trace_id"]),
              "T01 approved, same task and trace, s1=m1 s2=m2 s3=m3")
        tools = api("T01-tools", "/tools")["tools"]
        check(len(tools) == 1 and tools[0] == dict(t["tool_spec"], status="approved",
              implementation="vetted_fixed"), "T01 approved tool visible")
        second = api("T02", "/tasks", changed, 201)
        check(result(second, ["m2", "m1", "m3"]) and second["task_id"] != t["task_id"]
              and "复用" in second["trace"][-2]["message"], "T02 reuse with changed roles, s1=m2 s2=m1 s3=m3")
        check(api("E409", "/tasks/" + second["task_id"] + "/approval", yes, 409)["detail"]
              == "TASK_NOT_AWAITING_APPROVAL", "E409 unneeded approval")
        fewer = deepcopy(raw)
        fewer["data"]["members"].pop()
        for name, body in [("T03-short", fewer), ("T03-conflict", read("schedule_conflict"))]:
            r = api(name, "/tasks", body, 201)
            check(r["status"] == "infeasible" and r["error"]["code"] == "NO_FEASIBLE_SCHEDULE"
                  and r["output"] is None, name)
        dup, missing, over = [deepcopy(raw) for _ in range(3)]
        dup["data"]["members"][1]["id"] = "m1"
        del missing["data"]["slots"][0]["role"]
        for s in over["data"]["slots"][:2]:
            s["required"] = 12
        for name, body, msg in [("T04", dup, "成员或岗位 ID 重复"),
                                ("T05-role", missing, "岗位需要 id、time、role、required"),
                                ("T05-limit", over, "A 阶段最多支持 24 个排班位置")]:
            r = api(name, "/tasks", body, 201)
            check(r["status"] == "invalid_input" and r["error"] == {"code": "INVALID_INPUT", "message": msg}
                  and "executing" not in states(r) and r["task_input"] is None, name)
        check(api("T07-same", approval, yes) == first and
              api("T07-opposite", approval, no, 409)["detail"] == "APPROVAL_ALREADY_DECIDED"
              and api("T07-after", path) == first and counts(db) == [7, 1, 1],
              "T07 same response, opposite 409, rows tasks/tools/decisions = 7/1/1")
        print("T01 task_id", t["task_id"])
    with server(db) as (api, _):
        check(api("T08-get", path) == first and api("T08-tools", "/tools")["tools"] == tools,
              "T08 full task and registry restored after restart")
        again = api("T08-reuse", "/tasks", changed, 201)
        check(result(again, ["m2", "m1", "m3"]) and "复用" in again["trace"][-2]["message"]
              and again["task_id"] not in (t["task_id"], second["task_id"]) and counts(db) == [8, 1, 1],
              "T08 reused without another decision, rows = 8/1/1")
        check(api("T10-get", path) == first and
              api("T10-unknown", "/tasks/unknown", expected=404)["detail"] == "TASK_NOT_FOUND"
              and api("E404", "/tasks/unknown/approval", yes, 404)["detail"] == "TASK_NOT_FOUND"
              and counts(db) == [8, 1, 1], "T10 GET only, 404 does not create tasks")
        check(api("future", "/tasks", dict(raw, task_type="unknown_type"), 201)["status"]
              == "needs_clarification", "unknown type")
        check(api("mislabeled", "/tasks", dict(raw, task_type="interview_schedule"), 201)["status"]
              == "invalid_input", "schedule is not interview data")
        fixtures = ROOT.parent / "docs" / "a-round1" / "interview"
        history = {}
        for case in ("I01", "I02", "I03", "I04", "I05"):
            body = json.loads((fixtures / (case + ".json")).read_text(encoding="utf-8"))
            task = api(case, "/tasks", body, 201)
            history[case] = task
            if case == "I02":
                check(task["status"] == "invalid_input" and "s9" in task["error"]["message"]
                      and task["error"]["path"] == "data.candidates[1].available_slots[0]", case)
            elif not (ROOT / "campusforge" / "b_interview_solver.py").exists():
                check(task["status"] == "failed" and task["error"]["code"] == "INTERVIEW_SOLVER_UNAVAILABLE", case)
            elif case in ("I03", "I04"):
                check(task["status"] == "infeasible" and task["output"] is None, case)
            else:
                expected = json.loads((fixtures / (case + ".output.json")).read_text(encoding="utf-8"))
                check(task["status"] == "succeeded" and task["output"] == expected, case)
            check(api(case + "-read", "/tasks/" + task["task_id"]) == task, case + " snapshot")
        table = api("sum", "/tasks", read("table_summary"), 201)
        check(table["status"] == "awaiting_tool" and
              api("sum-approved", "/tasks/" + table["task_id"] + "/approval", yes)["output"] ==
              {"groups": [{"group": "arts", "value": 1}, {"group": "sports", "value": 5}]},
              "sum approval independent from schedule")
    with server(db) as (api, _):
        check(history["I01"]["task_id"] != history["I05"]["task_id"], "J03 new version")
        for case in ("I01", "I05"):
            original = history[case]
            check(api(case + "-restart", "/tasks/" + original["task_id"]) == original,
                  "J03 " + case + " unchanged across process restart")
    with server(folder / "reject.sqlite") as (api, _):
        pending = api("T06", "/tasks", raw, 201)
        path = "/tasks/" + pending["task_id"] + "/approval"
        rejected = api("T06-rejected", path, no)
        check(rejected["status"] == "failed" and rejected["error"]["code"] == "TOOL_REJECTED"
              and rejected["output"] is None and "executing" not in states(rejected)
              and not api("T06-tools", "/tools")["tools"] and api("T06-same", path, no) == rejected
              and api("T06-opposite", path, yes, 409)["detail"] == "APPROVAL_ALREADY_DECIDED"
              and api("T06-retry", "/tasks", raw, 201)["status"] == "awaiting_tool",
              "T06 reject, no execution, idempotent, resubmission pending")
    if web:
        with server(folder / "web.sqlite") as (_, url):
            subprocess.run(["node", str(ROOT.parent / "docs" / "a-round1" / "web" / "probe.mjs"), url],
                           check=True, cwd=ROOT, timeout=35)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence", type=Path, help="创建新的证据目录")
    parser.add_argument("--web", action="store_true", help="同时运行 Node.js 前端请求样例")
    opts = parser.parse_args()
    print(datetime.now().astimezone().isoformat(), "Python", sys.version.split()[0], "SQLite", sqlite3.sqlite_version)
    with TemporaryDirectory() as folder:
        run(Path(folder), opts.web)
    if opts.evidence:
        opts.evidence.mkdir(parents=True, exist_ok=False)
        record(opts.evidence / "http.json", events)
        for e in events:
            if e["path"] == "/tasks" and e["case"] in ("T01", "T02", "T03-short", "T03-conflict", "T04", "T05-role", "T05-limit"):
                record(opts.evidence / (e["case"] + ".json"), e["request"])
    print("OK", len(events), "HTTP records (Python only)", datetime.now().astimezone().isoformat())

"""CampusForge Stage B adapter; preserves Stage A routes and TaskResult fields."""
from contextlib import closing
from hashlib import sha256
import json
import sqlite3
import time
from .b_vetted_tools import HANDLERS, IMPLEMENTATION, verify


class ApprovalConflict(ValueError):
    pass


def _encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":"))


def _event(result, state, message, started):
    elapsed = result["duration_ms"] + round((time.monotonic() - started) * 1000)
    result["status"] = state
    result["trace"].append({"state": state, "message": message, "elapsed_ms": elapsed})


class StageB:
    def __init__(self, stage_a, spec_for_kind, *, connect=None):
        self.a = stage_a
        self.mode = stage_a.mode
        self.spec_for_kind = spec_for_kind
        self.connect = connect or (lambda: sqlite3.connect(self.a.db_path, timeout=5))
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS b_tools (
                digest TEXT PRIMARY KEY, tool_id TEXT NOT NULL, version TEXT NOT NULL,
                spec TEXT NOT NULL, approved INTEGER NOT NULL DEFAULT 0 CHECK(approved IN (0,1)),
                UNIQUE(tool_id, version))""")
            db.execute("""CREATE TABLE IF NOT EXISTS b_approval (
                task_id TEXT PRIMARY KEY, digest TEXT NOT NULL,
                accepted INTEGER NOT NULL CHECK(accepted IN (0,1)))""")

    def _identity(self, result):
        kind = result["task_type"]
        spec = result["tool_spec"]
        if (kind not in HANDLERS or spec != self.spec_for_kind(kind)
                or result["tool_id"] != spec["tool_id"] or result["version"] != spec["version"]
                or any(v is not False for v in spec["permissions"].values())):
            raise ApprovalConflict("TOOL_SPEC_NOT_TRUSTED")
        encoded = _encode(spec)
        return kind, spec, sha256(encoded.encode()).hexdigest(), encoded

    @staticmethod
    def _save(db, result):
        db.execute("UPDATE tasks SET result=? WHERE id=?", (_encode(result), result["task_id"]))

    @staticmethod
    def _finish(result, started):
        result["duration_ms"] += round((time.monotonic() - started) * 1000)

    def get_task(self, task_id):
        return self.a.get_task(task_id)

    def tools(self):
        tools = {(t["tool_id"], t["version"]): t for t in self.a.tools()}
        with closing(self.connect()) as db:
            for row in db.execute("SELECT spec FROM b_tools WHERE approved=1 ORDER BY tool_id, version"):
                spec = json.loads(row[0])
                entry = {**spec, "status": "approved", "implementation": IMPLEMENTATION}
                tools[spec["tool_id"], spec["version"]] = entry
        return list(tools.values())

    def _run(self, result, kind, message, started):
        _event(result, "executing", message, started)
        inp = result["task_input"]
        out = HANDLERS[kind](inp["data"], inp["constraints"])
        result["tool_spec"] = None
        if out is None:
            result["error"] = {"code": "NO_FEASIBLE_SCHEDULE", "message": "给定约束下无可行排班"}
            _event(result, "infeasible", "给定约束下无可行排班", started)
        else:
            result["output"] = out
            result["error"] = None
            _event(result, "succeeded", "固定白名单工具执行成功", started)

    def submit(self, request):
        result = self.a.submit(request)
        if result["status"] != "awaiting_tool":
            return result
        started = time.monotonic()
        kind, spec, digest, encoded = self._identity(result)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT digest, approved FROM b_tools WHERE tool_id=? AND version=?",
                             (spec["tool_id"], spec["version"])).fetchone()
            if row is not None and row[0] != digest:
                result["tool_spec"] = None
                result["error"] = {"code": "VERSION_ALREADY_BOUND", "message": "版本已绑定不同规格"}
                _event(result, "failed", "版本已绑定不同规格，需明确提升版本", started)
            elif row is not None and row[1] == 1:
                self._run(result, kind, "命中已批准固定工具，复用相同规格和版本", started)
            else:
                if row is None:
                    verify(kind)
                    db.execute("INSERT INTO b_tools(digest,tool_id,version,spec) VALUES(?,?,?,?)",
                               (digest, spec["tool_id"], spec["version"], encoded))
                _event(result, "awaiting_tool", "固定白名单候选已验证，待人工审批；未调用代码生成模型", started)
            self._finish(result, started)
            self._save(db, result)
        return result

    def approve(self, task_id, accepted):
        if type(accepted) is not bool:
            raise ValueError("INVALID_APPROVAL_REQUEST")
        started = time.monotonic()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT result FROM tasks WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise KeyError(task_id)
            result = json.loads(row[0])
            prior = db.execute("SELECT accepted FROM b_approval WHERE task_id=?", (task_id,)).fetchone()
            if prior is not None:
                if bool(prior[0]) is accepted:
                    return result
                raise ApprovalConflict("APPROVAL_ALREADY_DECIDED")
            if result["status"] != "awaiting_tool":
                raise ApprovalConflict("TASK_NOT_AWAITING_APPROVAL")
            kind, spec, digest, _ = self._identity(result)
            candidate = db.execute("SELECT approved FROM b_tools WHERE digest=?", (digest,)).fetchone()
            if candidate is None:
                raise ApprovalConflict("VERIFIED_CANDIDATE_NOT_FOUND")
            if accepted:
                db.execute("UPDATE b_tools SET approved=1 WHERE digest=?", (digest,))
                self._run(result, kind, "人工批准，执行已验证固定工具", started)
            else:
                result["tool_spec"] = None
                result["error"] = {"code": "TOOL_REJECTED", "message": "审批拒绝，未执行工具"}
                _event(result, "failed", "审批拒绝，未执行工具", started)
            db.execute("INSERT INTO b_approval VALUES(?,?,?)", (task_id, digest, int(accepted)))
            self._finish(result, started)
            self._save(db, result)
        return result

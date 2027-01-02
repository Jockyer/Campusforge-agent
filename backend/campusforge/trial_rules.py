"""A2-04/05. Backend-only admission, no browser-supplied tree or approval state."""
from contextlib import closing
from hashlib import sha256
from importlib.util import find_spec
import json
from pathlib import Path
import re
import sqlite3
import time
from uuid import uuid4

from .interview import SNAPSHOT, digest

# Changing the admission suite invalidates grants without deleting the audit trail.
PUBLIC_TRIAL_REVISION = 2
if find_spec(__package__ + ".b_rule_trials") is not None:
    from . import b_rule_trials
else:
    b_rule_trials = None


class Conflict(ValueError):
    pass


def snapshot_key(task):
    if (not task or task["status"] != "succeeded" or task["task_type"] != "interview_schedule"
            or task.get("input_version") != SNAPSHOT or digest(task["task_input"]) != task["input_sha256"]):
        raise Conflict("SUCCESSFUL_INTERVIEW_REQUIRED")
    return digest([task["task_id"], task["input_sha256"], task["version"], task["output"]])


def implementation():
    # Invalidate old grants when the running interpreter package is replaced.
    from . import b_rule_engine, b_rule_matching, b_interview_validation
    modules = [b_rule_engine, b_rule_matching, b_interview_validation]
    if b_rule_trials is not None:
        modules.append(b_rule_trials)
    return digest([PUBLIC_TRIAL_REVISION, [sha256(Path(m.__file__).read_bytes()).hexdigest()
                                           for m in modules]])


def public_trials(tree, scope, rule_hash):
    from .b_rule_engine import run_rule
    report = []
    domain = tree["parameters"]["minimum_gap"]
    base = 10 if scope == "all_adjacent" else 15
    if not domain["min"] <= base <= domain["max"]:
        raise Conflict("PUBLIC_THRESHOLD_REQUIRED")
    trials = (
        (0, "A", base, "x", "y"), (base - 1, "B", base, "x", "y"),
        (base, "B", base, "x", "y"), (base + 1, "B", base, "x", "y"),
        (12, "A", 15, "x", "y"), (12, "B", 15, "x", "y"),
        (5, "B", domain["min"], "x", "y"), (5, "B", domain["max"], "x", "y"),
        (15, "B", base, "Z", "A"), (base - 1, "B", base, "Z", "A"),
    )
    for gap, room, threshold, first, second in trials:
        if not domain["min"] <= threshold <= domain["max"]:
            continue
        slots = [{"id": first, "room_id": "A", "start": "09:00", "end": "09:20"},
                 {"id": second, "room_id": room, "start": f"09:{20 + gap:02}", "end": "09:59"}]
        if first > second:
            slots.reverse()  # Neither input order nor ID order is chronological.
        req = {"goal": "public trial", "task_type": "interview_schedule",
               "data": {"slots": slots,
                        "candidates": [{"id": "c" + k, "department": "D", "available_slots": [k]}
                                       for k in (first, second)],
                        "interviewers": [{"id": "i", "departments": ["D"], "available_slots": [first, second]}]},
               "constraints": {"panel_size": 1, "max_interviews_per_interviewer": 2}}
        out = {"assignments": [{"candidate_id": "c" + s["id"], "slot_id": s["id"],
                                "room_id": s["room_id"], "interviewer_ids": ["i"]} for s in slots]}
        actual = run_rule(tree, req, out, {"minimum_gap": threshold}, expected_rule_sha256=rule_hash)
        warning = gap < threshold and (scope == "all_adjacent" or room != "A")
        expected = [{"interviewer_id": "i", "previous_slot": first, "next_slot": second, "actual_gap": gap,
                     "required_gap": threshold, "shortfall": threshold - gap}] if warning else []
        if actual["rows"] != expected:
            raise Conflict("RULE_VALIDATION_FAILED")
        report.append(dict(minutes=threshold, gap=gap, different_room=room != "A",
                           chronological_slots=[first, second], warnings=len(expected)))
    result = {"revision": PUBLIC_TRIAL_REVISION, "cases": report, "failed": 0}
    if b_rule_trials is not None:
        try:
            independent = b_rule_trials.validate_public_candidate(tree, scope)
        except b_rule_trials.PublicValidationError as exc:
            raise Conflict("RULE_VALIDATION_FAILED") from exc
        if (independent["failed"] or independent["rule_sha256"] != rule_hash
                or independent["scope"] != scope or independent["suite_version"] != b_rule_trials.PUBLIC_SUITE_VERSION):
            raise Conflict("RULE_VALIDATION_FAILED")
        result["independent"] = independent
    return result


def verified(entry):
    from .b_rule_engine import compile_rule
    meta = compile_rule(entry["tree"])
    domain = entry["tree"]["parameters"]
    if set(domain) != {"minimum_gap"}:
        raise Conflict("INVALID_RULE_PARAMETERS")
    report = public_trials(entry["tree"], entry["descriptor"]["filter"], meta["rule_sha256"])
    return {**entry, **meta, "implementation_sha256": implementation(),
            "permissions": ["read_interview_snapshot"], "report": report,
            "validation_report_sha256": digest(report)}


class Registry:
    def __init__(self, agent):
        self.agent = agent
        with closing(self.connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS interview_scope (
                    task_id TEXT PRIMARY KEY, event_id TEXT NOT NULL, submitter TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS trial_rules (
                    id TEXT PRIMARY KEY, tool_id TEXT NOT NULL, version TEXT NOT NULL,
                    body TEXT NOT NULL, fingerprint TEXT NOT NULL, decision INTEGER,
                    reviewer TEXT, decided_at REAL, UNIQUE(tool_id,version));
                CREATE TABLE IF NOT EXISTS trial_calls (
                    id TEXT PRIMARY KEY, task_id TEXT NOT NULL, snapshot_sha256 TEXT NOT NULL,
                    rule_id TEXT NOT NULL, fingerprint TEXT NOT NULL, minutes INTEGER NOT NULL,
                    result TEXT NOT NULL, called_at REAL NOT NULL);
            """)

    def connect(self):
        return sqlite3.connect(self.agent.db_path)

    def propose(self, task_id, tree, scope, version, *, expires_at):
        """Trusted B handoff. Only synthetic public data is used before approval."""
        key = snapshot_key(self.agent.get_task(task_id))
        if (scope not in ("all_adjacent", "room_change") or type(version) is not str
                or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
                or type(expires_at) not in (int, float)
                or not time.time() < expires_at < float("inf")):
            raise Conflict("INVALID_RULE_METADATA")
        entry = verified({"source_task": task_id, "source_snapshot": key, "tree": tree,
                          "version": version, "tool_id": "interview." + scope, "expires_at": expires_at,
                          "descriptor": {"input_version": SNAPSHOT, "target": "interviewer",
                                         "group_by": "interviewer_id", "filter": scope,
                                         "parameter": "minimum_gap"}})
        rid = str(uuid4())
        with closing(self.connect()) as db, db:
            try:
                db.execute("INSERT INTO trial_rules(id,tool_id,version,body,fingerprint) VALUES(?,?,?,?,?)",
                           (rid, entry["tool_id"], version, json.dumps(entry), digest(entry)))
            except sqlite3.IntegrityError:
                raise Conflict("VERSION_ALREADY_BOUND") from None
        return rid

    @staticmethod
    def _entry(row, *, review=False):
        rid, tool_id, version, body, fingerprint, decision, reviewer, decided = row
        entry = json.loads(body)
        if (digest(entry) != fingerprint or entry["tool_id"] != tool_id or entry["version"] != version
                or entry["implementation_sha256"] != implementation()
                or entry["expires_at"] <= time.time() or entry["permissions"] != ["read_interview_snapshot"]
                or digest(entry["report"]) != entry["validation_report_sha256"] or entry["report"]["failed"]):
            raise Conflict("RULE_EXPIRED_OR_CHANGED")
        if review and digest(verified(entry)) != fingerprint:
            raise Conflict("RULE_REVALIDATION_FAILED")
        return dict(entry, id=rid, fingerprint=fingerprint, approved=decision == 1,
                    status={None: "pending", 0: "rejected", 1: "approved"}[decision])

    def review(self, rid):
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM trial_rules WHERE id=?", (rid,)).fetchone()
        if not row:
            raise KeyError(rid)
        entry = self._entry(row)
        return {k: v for k, v in entry.items() if k not in ("source_task", "source_snapshot")}

    def decide(self, rid, fingerprint, approved, reviewer):
        if type(approved) is not bool or not reviewer:
            raise Conflict("INVALID_DECISION")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM trial_rules WHERE id=?", (rid,)).fetchone()
            if not row:
                raise KeyError(rid)
            if fingerprint != row[4]:
                raise Conflict("STALE_REVIEW")
            if row[5] is not None:
                if row[5] != approved:
                    raise Conflict("ALREADY_DECIDED")
                return {"id": rid, "approved": approved, "decided_at": row[7]}
            entry = self._entry(row, review=True)
            if snapshot_key(self.agent.get_task(entry["source_task"])) != entry["source_snapshot"]:
                raise Conflict("SOURCE_CHANGED")
            now = time.time()
            db.execute("UPDATE trial_rules SET decision=?, reviewer=?, decided_at=? WHERE id=?",
                       (approved, reviewer, now, rid))
            return {"id": rid, "approved": approved, "decided_at": now}

    def check(self, task, intent):
        from .b_rule_engine import run_rule, RuleBudgetError
        from .b_rule_matching import route_rule
        key = snapshot_key(task)
        if type(intent) is not dict or set(intent) - {
                "operation", "input_version", "target", "group_by", "filter", "parameter", "minutes", "version"}:
            raise Conflict("INVALID_INTENT")
        with closing(self.connect()) as db, db:
            entries = []
            for row in db.execute("SELECT * FROM trial_rules WHERE decision=1"):
                try:
                    entries.append(self._entry(row))
                except Conflict:
                    continue
            choice = route_rule(intent, entries)
            if choice["action"] != "reuse":
                return {"action": choice["action"], "reason": choice["reason"]}
            entry = next(e for e in entries if (e["tool_id"], e["version"]) ==
                         (choice["tool_id"], choice["version"]))
            try:
                result = run_rule(entry["tree"], task["task_input"], task["output"], choice["parameters"],
                                  expected_rule_sha256=entry["rule_sha256"])
            except Exception as exc:
                code = "RULE_BUDGET_EXHAUSTED" if isinstance(exc, RuleBudgetError) else "RULE_EXECUTION_FAILED"
                result = {"error": code}
            call_id = str(uuid4())
            db.execute("INSERT INTO trial_calls VALUES(?,?,?,?,?,?,?,?)",
                       (call_id, task["task_id"], key, entry["id"], entry["fingerprint"], intent["minutes"],
                        json.dumps(result), time.time()))
        return {"call_id": call_id, "task_id": task["task_id"], "version": entry["version"],
                "rule_id": entry["id"], "action": "failed" if "error" in result else "reuse",
                **{k: result[k] for k in ("rows", "error") if k in result}}

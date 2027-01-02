"""Mount on C's authenticated app only. C supplies session and current event ownership."""
from contextlib import closing, contextmanager
import sqlite3

from fastapi import APIRouter, Depends, HTTPException

from .trial_rules import Conflict, Registry, snapshot_key


@contextmanager
def boundary():
    try:
        yield
    except sqlite3.Error:
        raise HTTPException(503, "TASK_STORAGE_UNAVAILABLE") from None
    except ImportError:
        raise HTTPException(503, "RULE_ENGINE_UNAVAILABLE") from None
    except KeyError:
        raise HTTPException(404, "NOT_FOUND") from None
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from None


def interview_router(agent, current_user, owns_event):
    registry = Registry(agent)
    router = APIRouter(prefix="/api")

    def principal(user, role):
        if not user or not user.get("id"):
            raise HTTPException(401, "LOGIN_REQUIRED")
        if user.get("role") != role:
            raise HTTPException(403, "FORBIDDEN")
        return user["id"]

    def owner(event_id: str, user=Depends(current_user)):
        uid = principal(user, "officer")
        if not owns_event(uid, event_id):
            raise HTTPException(404, "NOT_FOUND")
        return uid

    def admin(user=Depends(current_user)):
        return principal(user, "admin")

    def load(uid, event_id, task_id):
        with closing(registry.connect()) as db:
            found = db.execute("SELECT 1 FROM interview_scope WHERE task_id=? AND event_id=? AND submitter=?",
                               (task_id, event_id, uid)).fetchone()
        task = agent.get_task(task_id) if found else None
        if not task:
            raise HTTPException(404, "NOT_FOUND")
        return task

    def view(task):
        return {k: task[k] for k in ("task_id", "status", "task_input", "output", "version",
                                     "input_version", "input_sha256", "error") if k in task}

    @router.post("/events/{event_id}/interviews", status_code=201)
    def submit(event_id: str, body: dict, uid=Depends(owner)):
        if body.get("task_type") != "interview_schedule":
            raise HTTPException(422, "INTERVIEW_TYPE_REQUIRED")
        with boundary():
            return view(agent.submit(body, interview_scope=(event_id, uid)))

    @router.get("/events/{event_id}/interviews/{task_id}")
    def read(event_id: str, task_id: str, uid=Depends(owner)):
        with boundary():
            return view(load(uid, event_id, task_id))

    @router.get("/events/{event_id}/interviews/{task_id}/export")
    def export(event_id: str, task_id: str, uid=Depends(owner)):
        with boundary():
            task = load(uid, event_id, task_id)
            snapshot_key(task)
            return view(task)  # C renders Excel from this specific version.

    @router.post("/events/{event_id}/checks")
    def check(event_id: str, body: dict, uid=Depends(owner)):
        if set(body) != {"task_id", "intent"} or type(body["task_id"]) is not str:
            raise HTTPException(422, "INVALID_CHECK")
        with boundary():
            return registry.check(load(uid, event_id, body["task_id"]), body["intent"])

    @router.get("/rules/{rule_id}")
    def review(rule_id: str, uid=Depends(admin)):
        with boundary():
            return registry.review(rule_id)

    @router.post("/rules/{rule_id}/decision")
    def decide(rule_id: str, body: dict, uid=Depends(admin)):
        if set(body) != {"fingerprint", "approved"} or type(body["approved"]) is not bool:
            raise HTTPException(422, "INVALID_DECISION")
        with boundary():
            return registry.decide(rule_id, body["fingerprint"], body["approved"], uid)

    return router

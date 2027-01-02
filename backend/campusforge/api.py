import ipaddress
import os
import sqlite3
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request

from .b_stage import ApprovalConflict, StageB
from .core import Agent, specification


def _is_loopback(request):
    if request.client is None:
        return False
    try:
        return ipaddress.ip_address(request.client.host).is_loopback
    except ValueError:
        return False


def create_app(agent=None, *, stage=None):
    stage = stage or os.environ.get("CAMPUSFORGE_STAGE", "B")
    if stage not in ("A", "B"):
        raise ValueError("CAMPUSFORGE_STAGE must be A or B")
    if agent is None:
        agent = Agent(
            Path(os.environ.get("CAMPUSFORGE_DB", "data/campusforge.sqlite3")),
            mode=os.environ.get("CAMPUSFORGE_MODE", "mock"),
            seed_demo=os.environ.get("CAMPUSFORGE_DEMO_TOOL", "0" if stage == "B" else "1") == "1",
        )
    if stage == "B" and not isinstance(agent, StageB):
        agent = StageB(agent, specification)
    app = FastAPI(title=f"CampusForge {stage}", version="0.2.0" if stage == "B" else "0.1.0")

    @app.get("/health")
    def health():
        return {"status": "ok", "mode": agent.mode, "stage": stage}

    @app.post("/tasks", status_code=201)
    def submit(request: dict = Body(...)):
        try:
            return agent.submit(request)
        except sqlite3.Error:
            raise HTTPException(503, "TASK_STORAGE_UNAVAILABLE") from None

    @app.get("/tasks/{task_id}")
    def get_task(task_id: str):
        result = agent.get_task(task_id)
        if result is None:
            raise HTTPException(404, "TASK_NOT_FOUND")
        return result

    @app.get("/tools")
    def tools():
        return {"tools": agent.tools()}

    @app.post("/tasks/{task_id}/approval")
    def approve(task_id: str, request: Request, decision: dict = Body(...)):
        if stage == "B" and not _is_loopback(request):
            raise HTTPException(403, "LOCAL_APPROVAL_ONLY")
        if agent.get_task(task_id) is None:
            raise HTTPException(404, "TASK_NOT_FOUND")
        if set(decision) != {"approved"} or type(decision["approved"]) is not bool:
            raise HTTPException(422, "INVALID_APPROVAL_REQUEST")
        if stage == "A":
            raise HTTPException(409, "APPROVAL_NOT_AVAILABLE_IN_STAGE_A")
        try:
            return agent.approve(task_id, decision["approved"])
        except KeyError:
            raise HTTPException(404, "TASK_NOT_FOUND") from None
        except ApprovalConflict as exc:
            raise HTTPException(409, str(exc)) from None

    return app


app = create_app()

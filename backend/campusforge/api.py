import os
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException

from .core import Agent


def create_app(agent=None):
    agent = agent or Agent(
        Path(os.environ.get("CAMPUSFORGE_DB", "data/campusforge.sqlite3")),
        mode=os.environ.get("CAMPUSFORGE_MODE", "mock"),
        seed_demo=os.environ.get("CAMPUSFORGE_DEMO_TOOL", "1") == "1",
    )
    app = FastAPI(title="CampusForge A", version="0.1.0")

    @app.get("/health")
    def health():
        return {"status": "ok", "mode": agent.mode, "stage": "A"}

    @app.post("/tasks", status_code=201)
    def submit(request: dict = Body(...)):
        return agent.submit(request)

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
    def approve(task_id: str, request: dict = Body(...)):
        if agent.get_task(task_id) is None:
            raise HTTPException(404, "TASK_NOT_FOUND")
        if set(request) != {"approved"} or type(request["approved"]) is not bool:
            raise HTTPException(422, "INVALID_APPROVAL_REQUEST")
        raise HTTPException(409, "APPROVAL_NOT_AVAILABLE_IN_STAGE_A")

    return app


app = create_app()

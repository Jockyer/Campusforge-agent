"""Start a temporary localhost service and verify the Stage A HTTP contract."""
import argparse
import getpass
import json
import os
import socket
import tempfile
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler

import uvicorn


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Use real DeepSeek classification for synthetic examples")
    live = parser.parse_args().live
    mode = "deepseek" if live else "mock"
    if live and not os.environ.get("DEEPSEEK_API_KEY"):
        os.environ["DEEPSEEK_API_KEY"] = getpass.getpass("DeepSeek API Key (not saved): ").strip()
        if not os.environ["DEEPSEEK_API_KEY"]:
            raise SystemExit("Missing DeepSeek API key")
    with tempfile.TemporaryDirectory() as directory:
        os.environ["CAMPUSFORGE_DB"] = str(Path(directory) / "http.sqlite3")
        os.environ["CAMPUSFORGE_MODE"] = mode
        os.environ["CAMPUSFORGE_DEMO_TOOL"] = "1"
        from campusforge.api import app

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            base = f"http://127.0.0.1:{sock.getsockname()[1]}"
            server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
            thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
            thread.start()
            try:
                deadline = time.monotonic() + 8
                while not server.started and thread.is_alive() and time.monotonic() < deadline:
                    time.sleep(0.05)
                assert server.started, "HTTP 服务未启动"
                opener = build_opener(ProxyHandler({}))

                def check(path, body=None, expected=200):
                    req = Request(base + path, data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json"})
                    try:
                        response = opener.open(req, timeout=35 if live else 5)
                    except HTTPError as error:
                        response = error
                    with response:
                        assert response.status == expected, (path, response.status, expected)
                        return json.load(response)

                assert check("/health")["mode"] == mode
                assert len(check("/tools")["tools"]) == 1
                assert "/tasks" in check("/openapi.json")["paths"]
                samples = Path(__file__).resolve().parent / "examples"
                hit = check("/tasks", json.loads((samples / "schedule.json").read_text(encoding="utf-8")), 201)
                print(f"Schedule: {hit['classification_source']} -> {hit['task_type']} -> {hit['status']} ({hit['duration_ms']} ms)", flush=True)
                assert hit["status"] == "succeeded", hit["error"]
                assert hit["classification_source"] == mode and hit["task_type"] == "schedule"
                assert check(f"/tasks/{hit['task_id']}") == hit
                miss = check("/tasks", json.loads((samples / "table_summary.json").read_text(encoding="utf-8")), 201)
                print(f"Table: {miss['classification_source']} -> {miss['task_type']} -> {miss['status']} ({miss['duration_ms']} ms)", flush=True)
                assert miss["status"] == "awaiting_tool" and miss["tool_spec"], miss["error"]
                assert miss["classification_source"] == mode and miss["task_type"] == "table_summary"
                unknown = check("/tasks", {"goal": "为校园摄影活动写一句祝福语", "data": {}, "constraints": {}}, 201)
                print(f"Unknown: {unknown['classification_source']} -> {unknown['status']} ({unknown['duration_ms']} ms)", flush=True)
                assert unknown["classification_source"] == mode and unknown["status"] == "needs_clarification"
                assert check(f"/tasks/{miss['task_id']}/approval", {"approved": True}, 409)["detail"] == "APPROVAL_NOT_AVAILABLE_IN_STAGE_A"
                check(f"/tasks/{miss['task_id']}/approval", {"approved": "yes"}, 422)
                check("/tasks/not-found", expected=404)
                check("/tasks", [], 422)
                assert check("/tasks", {"goal": "排班"}, 201)["status"] == "invalid_input"
                print("HTTP smoke passed: health, registry, OpenAPI, submit, read, miss, approval rejection, 404 and input validation.")
            finally:
                server.should_exit = True
                thread.join(timeout=8)


if __name__ == "__main__":
    main()

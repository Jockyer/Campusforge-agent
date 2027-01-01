"""A-08 boundary. The fixed solver never participates in tool approval."""
from copy import deepcopy
from hashlib import sha256
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError


SNAPSHOT = "interview.snapshot.v1"
BUDGET = {"max_steps": 200_000, "max_seconds": 2.0}
Identifier = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^\S(?:[\s\S]*\S)?$")]
Clock = Annotated[str, Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")]
Availability = Annotated[list[Identifier], Field(min_length=1, max_length=24)]


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Candidate(Record):
    id: Identifier
    department: Identifier
    available_slots: Availability


class Interviewer(Record):
    id: Identifier
    departments: list[Identifier] = Field(min_length=1, max_length=12)
    available_slots: Availability


class Slot(Record):
    id: Identifier
    room_id: Identifier
    start: Clock
    end: Clock


class Data(Record):
    candidates: list[Candidate] = Field(min_length=1, max_length=24)
    interviewers: list[Interviewer] = Field(min_length=1, max_length=12)
    slots: list[Slot] = Field(min_length=1, max_length=24)


class Limits(Record):
    panel_size: int = Field(ge=1, le=3)
    max_interviews_per_interviewer: int = Field(ge=1, le=24)


class Interview(Record):
    goal: str
    task_type: Literal["interview_schedule"]
    data: Data
    constraints: Limits


class Assignment(Record):
    candidate_id: Identifier
    slot_id: Identifier
    room_id: Identifier
    interviewer_ids: list[Identifier] = Field(min_length=1, max_length=3)


class Output(Record):
    assignments: list[Assignment] = Field(min_length=1, max_length=24)


def digest(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return sha256(raw.encode()).hexdigest()


def invalid_field(request):
    try:
        item = Interview.model_validate(request)
    except ValidationError as exc:
        first = exc.errors(include_input=False)[0]
        path = "".join(f"[{k}]" if isinstance(k, int) else "." + k for k in first["loc"])
        return path.lstrip("."), first["msg"]
    if not 1 <= len(item.goal.strip()) <= 500:
        return "goal", "目标去掉首尾空白后须为 1–500 字符"
    people, slots = set(), {}
    for i, slot in enumerate(item.data.slots):
        path = f"data.slots[{i}]"
        if slot.id in slots:
            return path + ".id", "时段 ID 重复"
        if slot.start >= slot.end:
            return path + ".end", "结束时间必须晚于开始时间"
        if any(s.room_id == slot.room_id and s.start < slot.end and slot.start < s.end
               for s in slots.values()):
            return path + ".start", "同房间时段重叠"
        slots[slot.id] = slot
    for kind in ("candidates", "interviewers"):
        for i, person in enumerate(getattr(item.data, kind)):
            path = f"data.{kind}[{i}]"
            if person.id in people:
                return path + ".id", "人员 ID 重复"
            people.add(person.id)
            if kind == "interviewers" and len(set(person.departments)) != len(person.departments):
                return path + ".departments", "部门重复"
            for j, sid in enumerate(person.available_slots):
                if sid not in slots or sid in person.available_slots[:j]:
                    return f"{path}.available_slots[{j}]", f"时段不存在或重复 ({sid})"


def execute(request, result, event):
    result.update(task_type="interview_schedule", classification_source="explicit")
    issue = invalid_field(request)
    if issue:
        path, message = issue
        result["error"] = {"code": "INVALID_INPUT", "path": path, "message": message}
        event("invalid_input", f"{path} {message}")
        return
    snapshot = deepcopy(request)
    fingerprint = digest(snapshot)
    result.update(task_input=snapshot, input_version=SNAPSHOT, input_sha256=fingerprint,
                  tool_id="campus.interview_schedule")
    try:
        from .b_interview_solver import SOLVER_VERSION, solve_interview
        from .b_interview_validation import assert_bound_interview_output
    except ImportError:
        result["error"] = {"code": "INTERVIEW_SOLVER_UNAVAILABLE", "message": "固定面试求解器未接入"}
        event("failed", result["error"]["message"])
        return
    result["version"] = SOLVER_VERSION
    event("executing", "执行固定面试排班")
    try:
        answer = solve_interview(deepcopy(snapshot), **BUDGET)
        result["diagnostics"] = answer["diagnostics"]
        status = answer["status"]
        if status == "succeeded":
            assert_bound_interview_output(snapshot, answer["output"], executed_input_sha256=fingerprint)
            result["output"] = answer["output"]
            event(status, "完整结果通过独立校验")
        elif status in ("invalid_input", "infeasible", "failed"):
            result["error"] = answer["error"]
            event(status, answer["error"]["message"])
        else:
            raise ValueError("unknown solver status")
    except Exception:
        result["error"] = {"code": "INTERVIEW_EXECUTION_ERROR", "message": "求解或结果校验失败"}
        event("failed", result["error"]["message"])

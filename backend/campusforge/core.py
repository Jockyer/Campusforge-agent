import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from .deepseek import SUPPORTED, DeepSeekError, classify


class InputError(ValueError):
    pass


def _require(condition, message):
    if not condition:
        raise InputError(message)


def _identifier(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 80


def _strings(values):
    return isinstance(values, list) and 0 < len(values) <= 32 and all(_identifier(v) for v in values)


def _unique(values):
    return len(set(values)) == len(values)


def validate_schedule(data, constraints):
    _require(set(data) == {"members", "slots"}, "data 需要 members 与 slots")
    _require(set(constraints) == {"max_shifts_per_member"}, "constraints 需要 max_shifts_per_member")
    limit = constraints["max_shifts_per_member"]
    _require(type(limit) is int and 1 <= limit <= 12, "每人最大班次必须在 1–12 之间")
    members, slots = data["members"], data["slots"]
    _require(isinstance(members, list) and 1 <= len(members) <= 16, "成员数量需在 1–16 之间")
    _require(isinstance(slots, list) and 1 <= len(slots) <= 12, "岗位时段数量需在 1–12 之间")
    for member in members:
        _require(isinstance(member, dict) and set(member) == {"id", "available_times", "roles"}, "成员需要 id、available_times、roles")
        _require(_identifier(member["id"]) and _strings(member["available_times"]) and _strings(member["roles"]), "成员字段无效")
    for slot in slots:
        _require(isinstance(slot, dict) and set(slot) == {"id", "time", "role", "required"}, "岗位需要 id、time、role、required")
        _require(all(_identifier(slot[key]) for key in ("id", "time", "role")), "岗位字段无效")
        _require(type(slot["required"]) is int and 1 <= slot["required"] <= 16, "所需人数必须在 1–16 之间")
    _require(_unique([m["id"] for m in members]) and _unique([s["id"] for s in slots]), "成员或岗位 ID 重复")
    _require(sum(s["required"] for s in slots) <= 24, "A 阶段最多支持 24 个排班位置")


def validate_table(data, constraints):
    _require(set(data) == {"rows"}, "data 需要 rows")
    _require(isinstance(data["rows"], list) and 1 <= len(data["rows"]) <= 100, "rows 需包含 1–100 行")
    operation = constraints.get("operation")
    _require(operation in ("count", "sum"), "operation 只支持 count 或 sum")
    expected = {"operation", "group_by"} | ({"field"} if operation == "sum" else set())
    _require(set(constraints) == expected, "汇总约束字段不完整或包含额外字段")
    group = constraints["group_by"]
    _require(_identifier(group), "group_by 必须是列名")
    if operation == "sum":
        _require(_identifier(constraints["field"]), "field 必须是数值列名")
    for row in data["rows"]:
        _require(isinstance(row, dict) and group in row and _identifier(row[group]), "每行需包含有效分组列")
        if operation == "sum":
            val = row.get(constraints["field"])
            _require(type(val) in (int, float) and abs(val) <= 10**12, "求和列必须是有限数值")


def _schema(required, properties):
    return {"type": "object", "required": required, "properties": properties, "additionalProperties": False}


def specification(task_type):
    """The contract is deterministic; a model cannot introduce new permissions or code."""
    string = {"type": "string", "minLength": 1, "maxLength": 80}
    integer = {"type": "integer", "minimum": 1}
    strings = {"type": "array", "items": string, "minItems": 1, "maxItems": 32}
    if task_type == "schedule":
        member = _schema(["id", "available_times", "roles"], {"id": string, "available_times": strings, "roles": strings})
        slot = _schema(["id", "time", "role", "required"], {"id": string, "time": string, "role": string, "required": {**integer, "maximum": 16}})
        data = _schema(["members", "slots"], {"members": {"type": "array", "items": member, "minItems": 1, "maxItems": 16}, "slots": {"type": "array", "items": slot, "minItems": 1, "maxItems": 12}})
        constraints = _schema(["max_shifts_per_member"], {"max_shifts_per_member": {**integer, "maximum": 12}})
        assignment = _schema(["slot_id", "member_id"], {"slot_id": string, "member_id": string})
        output = _schema(["assignments"], {"assignments": {"type": "array", "items": assignment}})
        description = "在可用时间、岗位资格、同一时段不重复及每人班次上限约束下安排所有岗位。"
        conditions = ["最多 16 人、12 个岗位时段、24 个排班位置", "所有岗位必须满足所需人数；无解时返回 infeasible"]
        tests = ["正常排班", "成员时间冲突", "人员资格不满足", "超出班次上限"]
    elif task_type == "table_summary":
        data = _schema(["rows"], {"rows": {"type": "array", "items": {"type": "object"}, "minItems": 1, "maxItems": 100}})
        constraints = {"oneOf": [_schema(["operation", "group_by"], {"operation": {"const": "count"}, "group_by": string}), _schema(["operation", "group_by", "field"], {"operation": {"const": "sum"}, "group_by": string, "field": string})]}
        output = _schema(["groups"], {"groups": {"type": "array", "items": _schema(["group", "value"], {"group": string, "value": {"type": "number"}})}})
        description = "按指定列对校园表格进行分组计数或数值求和。"
        conditions = ["最多 100 行", "分组列为非空字符串；求和列必须为有限数值"]
        tests = ["分组计数", "分组求和", "缺少列", "非数字求和"]
    elif task_type == "interview_schedule":
        from .interview import Interview, Output
        return {"tool_id": "campus.interview_schedule", "task_type": task_type,
                "version": "interview.fixed.v1", "description": "固定面试排班",
                "input_schema": Interview.model_json_schema(), "output_schema": Output.model_json_schema(),
                "applicability": ["同日、不重叠、部门合格、人数与场次约束"],
                "test_cases": ["I01", "I02", "I03", "I04", "I05"],
                "permissions": {"network": False, "filesystem": False, "system_operations": False}}
    else:
        raise InputError("不支持的任务类型")
    return {"tool_id": f"campus.{task_type}", "version": "1.0.0", "task_type": task_type,
            "description": description, "input_schema": {**_schema(["data", "constraints"], {"data": data, "constraints": constraints}), "$schema": "https://json-schema.org/draft/2020-12/schema"},
            "output_schema": output, "applicability": conditions, "test_cases": tests,
            "permissions": {"network": False, "filesystem": False, "system_operations": False}}


def schedule_mock(data, constraints):
    """Known local demo implementation; no generated code is executed."""
    members, slots = data["members"], data["slots"]
    counts = {m["id"]: 0 for m in members}
    busy = set()
    assignments = []
    positions = [(s, index) for s in slots for index in range(s["required"])]
    candidates = {s["id"]: [m["id"] for m in members if s["time"] in m["available_times"] and s["role"] in m["roles"]] for s in slots}
    positions.sort(key=lambda entry: len(candidates[entry[0]["id"]]))
    limit = constraints["max_shifts_per_member"]
    steps = 0

    def assign(index):
        nonlocal steps
        if index == len(positions):
            return True
        steps += 1
        # shortcut: bounded demo search; B can replace this with an independently verified solver.
        if steps > 50_000:
            raise RuntimeError("排班搜索达到上限，不能断言无解")
        slot, _ = positions[index]
        for member in candidates[slot["id"]]:
            key = (member, slot["time"])
            if key in busy or counts[member] >= limit:
                continue
            busy.add(key)
            counts[member] += 1
            assignments.append({"slot_id": slot["id"], "member_id": member})
            if assign(index + 1):
                return True
            assignments.pop()
            counts[member] -= 1
            busy.remove(key)
        return False

    if not assign(0):
        return None
    return {"assignments": assignments}


class Agent:
    def __init__(self, db_path: Path | str, *, mode="mock", seed_demo=True, classifier=classify):
        if mode not in ("mock", "deepseek"):
            raise ValueError("CAMPUSFORGE_MODE 必须是 mock 或 deepseek")
        self.db_path = str(db_path)
        self.mode = mode
        self.seed_demo = seed_demo
        self.classifier = classifier
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, result TEXT NOT NULL)")

    def tools(self):
        return [{**specification("schedule"), "status": "approved", "implementation": "mock"}] if self.seed_demo else []

    def get_task(self, task_id):
        with closing(sqlite3.connect(self.db_path)) as db:
            row = db.execute("SELECT result FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def submit(self, request, *, interview_scope=None):
        task_id = str(uuid4())
        start = time.monotonic()
        result = {"task_id": task_id, "trace_id": task_id, "status": "received", "task_type": None, "output": None,
                  "tool_id": None, "version": None, "tool_spec": None, "task_input": None, "error": None, "duration_ms": 0, "trace": [], "mode": self.mode, "classification_source": None}

        def event(state, message):
            result["status"] = state
            result["trace"].append({"state": state, "message": message, "elapsed_ms": round((time.monotonic() - start) * 1000)})

        def fail(status, code, message):
            result["error"] = {"code": code, "message": message}
            event(status, message)

        event("received", "收到任务")
        try:
            _require(isinstance(request, dict), "请求必须为对象")
            event("interpreting", "解析目标与任务类型")
            explicit = request.get("task_type")
            _require(explicit is None or isinstance(explicit, str), "task_type 必须是字符串")
            if explicit != "interview_schedule":
                _require(set(request) <= {"goal", "task_type", "data", "constraints"}, "请求字段无效")
                goal = request.get("goal")
                _require(isinstance(goal, str) and 0 < len(goal.strip()) <= 500, "goal 必须是 1–500 字符的非空目标")
                data, constraints = request.get("data"), request.get("constraints")
                _require(isinstance(data, dict) and isinstance(constraints, dict), "data 与 constraints 必须为对象")
            result["classification_source"] = "explicit" if explicit is not None else self.mode
            task_type = explicit if explicit is not None else self.classifier(goal, self.mode)
            if explicit == "interview_schedule":
                from .interview import execute
                execute(request, result, event)
            elif task_type not in SUPPORTED or task_type == "interview_schedule":
                event("needs_clarification", "请明确任务类型，面试须指定 interview_schedule")
            else:
                result["task_type"] = task_type
                (validate_schedule if task_type == "schedule" else validate_table)(data, constraints)
                if task_type == "table_summary":
                    columns = {constraints["group_by"]} | ({constraints["field"]} if constraints["operation"] == "sum" else set())
                    data = {"rows": [{key: row[key] for key in columns} for row in data["rows"]]}
                result["task_input"] = {"data": data, "constraints": constraints}
                event("searching", "按类型和输入契约检索已批准工具")
                spec = specification(task_type)
                result["tool_id"], result["version"] = spec["tool_id"], spec["version"]
                if any(t["tool_id"] == spec["tool_id"] and t["version"] == spec["version"] for t in self.tools()):
                    event("executing", "命中已批准的本地模拟排班工具")
                    output = schedule_mock(data, constraints)
                    if output is None:
                        fail("infeasible", "NO_FEASIBLE_SCHEDULE", "给定约束下无可行排班")
                    else:
                        result["output"] = output
                        event("succeeded", "模拟工具执行成功")
                else:
                    result["tool_spec"] = spec
                    event("awaiting_tool", "没有匹配工具，已生成结构化规格，等待 B 阶段接手")
        except InputError as exc:
            fail("invalid_input", "INVALID_INPUT", str(exc))
        except DeepSeekError as exc:
            fail("failed", exc.code, str(exc))
        except Exception:
            fail("failed", "EXECUTION_ERROR", "分类或执行未完成，请检查配置或缩小任务规模")
        result["duration_ms"] = round((time.monotonic() - start) * 1000)
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute("INSERT INTO tasks VALUES (?, ?)", (task_id, json.dumps(result, ensure_ascii=False, allow_nan=False)))
            if interview_scope is not None:
                db.execute("INSERT INTO interview_scope VALUES (?,?,?)", (task_id, *interview_scope))
        return result

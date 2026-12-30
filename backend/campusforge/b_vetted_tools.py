"""Vetted pure-data CampusForge tools. No code from a model is loaded or run."""
from collections import Counter, defaultdict, deque

IMPLEMENTATION = "vetted_fixed"
KINDS = ("schedule", "table_summary")


def schedule(data, constraints):
    # Max flow: shift budget, one task per member/time, eligibility and demand.
    members, slots = data["members"], data["slots"]
    start, end = ("start",), ("end",)
    adj, residual = defaultdict(list), {}
    links = []
    needed = sum(s["required"] for s in slots)

    def add(a, b, cap):
        if (a, b) not in residual:
            adj[a].append(b)
            adj[b].append(a)
            residual[a, b], residual[b, a] = cap, 0
        return a, b

    for m in members:
        mn = ("member", m["id"])
        add(start, mn, constraints["max_shifts_per_member"])
        for s in slots:
            if s["time"] in m["available_times"] and s["role"] in m["roles"]:
                at = ("member_time", m["id"], s["time"])
                add(mn, at, 1)
                edge = add(at, ("slot", s["id"]), 1)
                links.append((edge, s["id"], m["id"]))
    for s in slots:
        add(("slot", s["id"]), end, s["required"])

    flow = 0
    while flow < needed:
        prev, pending = {start: None}, deque([start])
        while pending and end not in prev:
            u = pending.popleft()
            for v in adj[u]:
                if v not in prev and residual[u, v]:
                    prev[v] = u
                    pending.append(v)
        if end not in prev:
            return None
        v = end
        while v != start:
            u = prev[v]
            residual[u, v] -= 1
            residual[v, u] += 1
            v = u
        flow += 1
    assignments = [{"slot_id": sid, "member_id": mid} for edge, sid, mid in links
                   if residual[edge] == 0]
    assert_schedule(data, constraints, assignments)
    return {"assignments": assignments}


def assert_schedule(data, constraints, assignments):
    members = {m["id"]: m for m in data["members"]}
    slots = {s["id"]: s for s in data["slots"]}
    filled, shifts, busy = Counter(), Counter(), set()
    for a in assignments:
        m, s = members[a["member_id"]], slots[a["slot_id"]]
        time_key = m["id"], s["time"]
        if (time_key in busy or s["time"] not in m["available_times"]
                or s["role"] not in m["roles"]):
            raise ValueError("INVALID_ASSIGNMENT")
        filled[s["id"]] += 1
        shifts[m["id"]] += 1
        busy.add(time_key)
    if (filled != {s["id"]: s["required"] for s in slots.values()}
            or any(n > constraints["max_shifts_per_member"] for n in shifts.values())):
        raise ValueError("INVALID_ASSIGNMENT")


def table_summary(data, constraints):
    op, key = constraints["operation"], constraints["group_by"]
    totals = Counter()
    for row in data["rows"]:
        group = row[key]
        value = row[constraints["field"]] if op == "sum" else 1
        if (not isinstance(group, str) or not group.strip()
                or type(value) not in (float, int) or not abs(value) <= 10**12):
            raise ValueError("INVALID_TABLE_VALUE")
        totals[group] += value
    return {"groups": [{"group": k, "value": totals[k]} for k in sorted(totals)]}


HANDLERS = {"schedule": schedule, "table_summary": table_summary}


def verify(kind):
    if kind == "table_summary":
        data = {"rows": [{"c": "s", "n": 2}, {"c": "a", "n": 0}, {"c": "s", "n": 3}]}
        if table_summary(data, {"operation": "sum", "group_by": "c", "field": "n"}) != {
                "groups": [{"group": "a", "value": 0}, {"group": "s", "value": 5}]}:
            raise ValueError("TABLE_SUM_CHECK_FAILED")
        if table_summary(data, {"operation": "count", "group_by": "c"}) != {
                "groups": [{"group": "a", "value": 1}, {"group": "s", "value": 2}]}:
            raise ValueError("TABLE_COUNT_CHECK_FAILED")
    elif kind == "schedule":
        data = {"members": [{"id":"flex","available_times":["9"],"roles":["f","s"]},
                            {"id":"only","available_times":["9"],"roles":["f"]}],
                "slots": [{"id":"f","time":"9","role":"f","required":1},
                          {"id":"s","time":"9","role":"s","required":1}]}
        limit = {"max_shifts_per_member": 1}
        out = schedule(data, limit)
        if out is None or {a["slot_id"]: a["member_id"] for a in out["assignments"]} != {
                "f":"only","s":"flex"}:
            raise ValueError("SCHEDULING_CHECK_FAILED")
        if schedule({**data, "members": data["members"][:1]}, limit) is not None:
            raise ValueError("SCHEDULING_CONFLICT_CHECK_FAILED")
    else:
        raise ValueError("TOOL_NOT_SUPPORTED")

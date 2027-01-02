"""Public, synthetic candidate validation for I2 v0.5.

Call only before admission, with an unapproved tree. Never consumes real tasks,
C's withheld tests, model credentials, or runtime customer/user data.
"""
from collections import defaultdict
from copy import deepcopy

from .b_rule_engine import RuleError, compile_rule, run_rule

PUBLIC_SUITE_VERSION = "interview-public-v2"
OUTPUT_SCHEMA = {
    "interviewer_id": "id", "previous_slot": "id", "next_slot": "id",
    "actual_gap": "int", "required_gap": "int", "shortfall": "int",
}


class PublicValidationError(RuleError):
    pass


def _clock(minutes):
    return f"{minutes // 60:02}:{minutes % 60:02}"


def _fixture(sessions):
    """Each tuple: slot ID, room ID, start/end minutes since midnight, panel."""
    slots, candidates, assignments = [], [], []
    people = defaultdict(list)
    for index, (sid, room, start, end, panel) in enumerate(sessions):
        cid = f"c{index}"
        slots.append(dict(id=sid, room_id=room, start=_clock(start), end=_clock(end)))
        candidates.append(dict(id=cid, department="public", available_slots=[sid]))
        assignments.append(dict(candidate_id=cid, slot_id=sid,
                                room_id=room, interviewer_ids=list(panel)))
        for iid in panel:
            people[iid].append(sid)
    req = dict(goal="public rule candidate validation", task_type="interview_schedule",
               data=dict(candidates=candidates, slots=slots, interviewers=[
                   dict(id=iid, departments=["public"], available_slots=ids)
                   for iid, ids in sorted(people.items())]),
               constraints=dict(panel_size=len(sessions[0][4]),
                                max_interviews_per_interviewer=len(sessions)))
    # Deliberately separate chronological order from input ordering.
    return req, dict(assignments=list(reversed(assignments)))


def _minutes(hhmm):
    hour, minute = map(int, hhmm.split(":"))
    return hour * 60 + minute


def _expected(request, output, threshold, scope):
    """Independent oracle for public synthetic cases, not a runtime rule."""
    slots = {s["id"]: s for s in request["data"]["slots"]}
    visits = defaultdict(list)
    for row in output["assignments"]:
        for iid in row["interviewer_ids"]:
            s = slots[row["slot_id"]]
            visits[iid].append((_minutes(s["start"]), _minutes(s["end"]),
                                s["id"], s["room_id"]))
    warnings = []
    for iid, sessions in visits.items():
        sessions.sort()
        for i in range(1, len(sessions)):
            prev, cur = sessions[i - 1], sessions[i]
            gap = cur[0] - prev[1]
            if gap < threshold and (scope == "all_adjacent" or prev[3] != cur[3]):
                warnings.append(dict(interviewer_id=iid, previous_slot=prev[2],
                                     next_slot=cur[2], actual_gap=gap,
                                     required_gap=threshold, shortfall=threshold-gap))
    return warnings


def _normalized(rows):
    if type(rows) is not list or any(type(row) is not dict or set(row) != set(OUTPUT_SCHEMA)
                                    for row in rows):
        raise PublicValidationError("invalid warning output shape")
    return sorted(rows, key=lambda row: (row["interviewer_id"], row["previous_slot"],
                                         row["next_slot"], row["actual_gap"],
                                         row["required_gap"], row["shortfall"]))


def validate_public_candidate(tree, scope):
    """Validate declared G01/G02 semantics; return compact reproducible report.

    Assumes A owns proposal/approval and identity persistence. Failure raises
    PublicValidationError with a public case ID, never reports a pass. Passing
    these fixtures is necessary, not a proof over all inputs or C's blind test.
    """
    if scope not in ("all_adjacent", "room_change"):
        raise PublicValidationError("unsupported public trial scope")
    try:
        meta = compile_rule(tree)
    except RuleError as exc:
        raise PublicValidationError("static rule validation failed") from exc
    if meta["output_schema"] != OUTPUT_SCHEMA:
        raise PublicValidationError("unexpected warning output schema")
    params = tree["parameters"]
    if set(params) != {"minimum_gap"}:
        raise PublicValidationError("unexpected candidate parameter domain")
    domain = params["minimum_gap"]
    base = 10 if scope == "all_adjacent" else 15
    if not domain["min"] <= base <= domain["max"]:
        raise PublicValidationError("required public threshold outside parameter domain")

    cases = []
    def add(case_id, sessions, thresholds):
        for threshold in sorted(set(thresholds)):
            if domain["min"] <= threshold <= domain["max"]:
                cases.append((case_id, sessions, threshold))

    for gap in (0, base-1, base, base+1, 12):
        for room in ("A", "B"):
            add(f"reverse-id-gap-{gap}-{room}", [
                ("z", "A", 540, 560, ("i1",)),
                ("a", room, 560+gap, 580+gap, ("i1",)),
            ], [base])
    all_thresholds = [domain["min"], base, domain["max"]]
    add("single-session", [("one", "A", 540, 560, ("i1",))], all_thresholds)
    add("three-adjacent-mixed-room", [
        ("z", "A", 540, 560, ("i1",)),
        ("m", "A", 565, 585, ("i1",)),
        ("a", "B", 590, 610, ("i1",)),
    ], all_thresholds)
    add("multi-panel-overlap-across-rooms", [
        ("z1", "A", 540, 560, ("i1", "i2")),
        ("c1", "B", 545, 565, ("i3", "i4")),
        ("a1", "A", 569, 585, ("i1", "i3")),
        ("m1", "B", 590, 610, ("i2", "i4")),
    ], all_thresholds)

    report = []
    for case_id, sessions, threshold in cases:
        request, output = _fixture(sessions)
        before = deepcopy((request, output))
        expected = _expected(request, output, threshold, scope)
        try:
            result = run_rule(tree, request, output, {"minimum_gap": threshold},
                              expected_rule_sha256=meta["rule_sha256"])
        except RuleError as exc:
            raise PublicValidationError(f"{case_id}/{threshold}: interpreter rejected") from exc
        if _normalized(result["rows"]) != _normalized(expected):
            raise PublicValidationError(f"{case_id}/{threshold}: warning mismatch")
        if (request, output) != before:
            raise PublicValidationError(f"{case_id}/{threshold}: snapshot mutated")
        report.append(dict(case=case_id, minutes=threshold, warnings=len(expected)))
    return {"suite_version": PUBLIC_SUITE_VERSION, "policy": meta["policy"],
            "rule_sha256": meta["rule_sha256"],
            "scope": scope, "cases": report, "failed": 0}

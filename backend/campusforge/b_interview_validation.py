"""Independent I2 interview contract preflight (A-08 draft, not API integration).

Only consumes trusted request snapshots and JSON-like candidate outputs. No model,
solver, filesystem, code execution, or StageB registration is performed here.
"""
from collections import Counter, defaultdict
from hashlib import sha256
import json
import re


class InterviewInputError(ValueError):
    """Invalid draft request; A owns the authoritative HTTP input contract."""


class InterviewOutputError(ValueError):
    """Candidate output violates an independently checked hard constraint."""


def _check(test, message, error):
    if not test:
        raise error(message)


def _object(value, keys, where, error):
    _check(type(value) is dict and set(value) == set(keys), f'{where}: fields', error)


def _identifier(value):
    # A normalizes IDs at its boundary; we require normalized snapshot values.
    return type(value) is str and 1 <= len(value) <= 80 and value == value.strip()


def _ids(value, limit, where):
    e = InterviewInputError
    _check(type(value) is list and 1 <= len(value) <= limit, f'{where}: size', e)
    _check(all(_identifier(x) for x in value), f'{where}: identifier', e)
    _check(len(set(value)) == len(value), f'{where}: duplicate identifier', e)


def _time(value):
    _check(type(value) is str and re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', value),
           'slot: HH:mm required', InterviewInputError)
    h, m = map(int, value.split(':'))
    return h * 60 + m


def _overlap(a, b):
    return a[0] < b[1] and b[0] < a[1]  # half-open intervals


def _integer(value, low, high):
    return type(value) is int and low <= value <= high


def validate_interview_request(request):
    """Check the A-08 draft contract, returning lookups, not a normalized mutation.

    A is responsible for final request schema, normalization, HTTP status and
    classification. This duplicate check intentionally makes the oracle safe when
    asked to inspect malformed snapshots; change it when A2-01 is frozen.
    """
    e = InterviewInputError
    _object(request, ('goal', 'task_type', 'data', 'constraints'), 'request', e)
    _check(type(request['goal']) is str and 0 < len(request['goal'].strip()) <= 500,
           'goal: nonempty, <=500', e)
    _check(request['task_type'] == 'interview_schedule', 'task_type', e)
    data, constraints = request['data'], request['constraints']
    _object(data, ('candidates', 'interviewers', 'slots'), 'data', e)
    _object(constraints, ('panel_size', 'max_interviews_per_interviewer'), 'constraints', e)
    _check(_integer(constraints['panel_size'], 1, 3), 'panel_size: 1..3 integer', e)
    _check(_integer(constraints['max_interviews_per_interviewer'], 1, 24), 'max_interviews_per_interviewer: 1..24 integer', e)
    lookups = {}
    for name, limit, fields in (
            ('candidates', 24, ('id', 'department', 'available_slots')),
            ('interviewers', 12, ('id', 'departments', 'available_slots')),
            ('slots', 24, ('id', 'start', 'end', 'room_id'))):
        rows = data[name]
        _check(type(rows) is list and 1 <= len(rows) <= limit, f'{name}: size', e)
        index = {}
        for row in rows:
            _object(row, fields, name, e)
            rid = row['id']
            _check(_identifier(rid), f'{name}: identifier', e)
            _check(rid not in index, f'{name}: duplicate ID', e)
            index[rid] = row
        lookups[name] = index
    candidates, interviewers, slots = (lookups[k] for k in ('candidates', 'interviewers', 'slots'))
    _check(not (set(candidates) & set(interviewers)), 'candidate/interviewer IDs overlap', e)
    intervals, rooms = {}, defaultdict(list)
    for sid, s in slots.items():
        _check(_identifier(s['room_id']), 'room_id: identifier', e)
        interval = (_time(s['start']), _time(s['end']))
        _check(interval[0] < interval[1], 'slot: same-day start < end', e)
        _check(not any(_overlap(interval, other) for other in rooms[s['room_id']]),
               'slot: overlapping resources in the same room', e)
        intervals[sid] = interval
        rooms[s['room_id']].append(interval)
    for name, people in (('candidate', candidates), ('interviewer', interviewers)):
        for person in people.values():
            _ids(person['available_slots'], 24, f'{name}.available_slots')
            unknown = sorted(set(person['available_slots']) - set(slots))
            _check(not unknown, f'{name} {person["id"]}.available_slots: unknown slot {unknown}', e)
            if name == 'candidate':
                _check(_identifier(person['department']), 'candidate.department', e)
            else:
                _ids(person['departments'], 12, 'interviewer.departments')
    return candidates, interviewers, slots, intervals


def request_digest(request):
    """Digest exact validated snapshot; computed by trusted caller, never model."""
    validate_interview_request(request)
    canonical = json.dumps(request, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    return sha256(canonical.encode('utf-8')).hexdigest()


def assert_interview_output(request, output):
    """Accept any complete valid feasible output; reject partial/forged assignments.

    This checks successful output only. A solver's infeasible claim requires
    separate proof/exhaustive reference in bounded small tests, not a null output.
    """
    candidates, interviewers, slots, intervals = validate_interview_request(request)
    e = InterviewOutputError
    _object(output, ('assignments',), 'output', e)
    rows = output['assignments']
    _check(type(rows) is list and len(rows) == len(candidates), 'output: all candidates exactly once', e)
    seen_candidates, seen_slots = set(), set()
    visits, counts = defaultdict(list), Counter()
    panel_size = request['constraints']['panel_size']
    limit = request['constraints']['max_interviews_per_interviewer']
    for row in rows:
        _object(row, ('candidate_id', 'slot_id', 'room_id', 'interviewer_ids'), 'assignment', e)
        cid, sid, room, panel = (row[k] for k in ('candidate_id', 'slot_id', 'room_id', 'interviewer_ids'))
        _check(_identifier(cid) and cid in candidates and cid not in seen_candidates, 'candidate: unknown or duplicate', e)
        _check(_identifier(sid) and sid in slots and sid not in seen_slots, 'slot: unknown or already occupied', e)
        _check(_identifier(room) and room == slots[sid]['room_id'], 'room/slot mismatch', e)
        _check(sid in candidates[cid]['available_slots'], 'candidate unavailable', e)
        _check(type(panel) is list and len(panel) == panel_size and all(_identifier(x) for x in panel), 'panel size or identifier', e)
        _check(len(set(panel)) == len(panel), 'duplicate interviewer', e)
        for iid in panel:
            _check(iid in interviewers, 'unknown interviewer', e)
            person = interviewers[iid]
            _check(sid in person['available_slots'], 'interviewer unavailable', e)
            _check(candidates[cid]['department'] in person['departments'], 'interviewer lacks department qualification', e)
            _check(counts[iid] < limit, 'interviewer exceeds maximum interviews', e)
            _check(not any(_overlap(intervals[sid], prior) for prior in visits[iid]), 'interviewer time overlap', e)
            counts[iid] += 1
            visits[iid].append(intervals[sid])
        seen_candidates.add(cid)
        seen_slots.add(sid)
    _check(seen_candidates == set(candidates), 'output: omitted candidate', e)


def assert_bound_interview_output(request, output, *, executed_input_sha256):
    """Bind result to caller-owned execution metadata before checking business output.

    Executor must create this digest from the actual immutable submitted input;
    accepting a digest supplied by generated code would not prove freshness.
    """
    _check(type(executed_input_sha256) is str and executed_input_sha256 == request_digest(request),
           'execution input digest mismatch (stale/wrong result)', InterviewOutputError)
    assert_interview_output(request, output)

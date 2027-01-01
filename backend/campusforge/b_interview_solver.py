"""Deterministic, bounded fixed interview solver. No model or rule execution."""
from collections import Counter, defaultdict
from itertools import combinations
import time
from .b_interview_validation import (
    InterviewInputError, assert_interview_output, validate_interview_request,
)

SOLVER_VERSION = 'interview.fixed.v1'


def solve_interview(request, *, max_steps=200_000, max_seconds=2.0):
    """Return status/output/error/diagnostics; A owns HTTP and persisted snapshot.

    Draft budgets are configurable by trusted caller. No partial assignments escape.
    Exhaustive termination is infeasible; resource exhaustion is failed.
    """
    if type(max_steps) is not int or not 0 <= max_steps <= 2_000_000:
        raise ValueError('invalid trusted step budget')
    if type(max_seconds) not in (float, int) or not 0 < max_seconds <= 30:
        raise ValueError('invalid trusted time budget')
    steps = 0
    start = time.monotonic()
    blocked = Counter()

    def result(status, *, output=None, code=None, message=None, details=None):
        return {'status': status, 'output': output, 'error': None if code is None else {'code': code, 'message': message},
                'diagnostics': {'solver_version': SOLVER_VERSION, 'steps': steps, 'max_steps': max_steps,
                                'max_seconds': max_seconds, 'elapsed_ms': round((time.monotonic()-start)*1000),
                                'observed_conflicts': dict(sorted(blocked.items())), **(details or {})}}

    def tick():
        nonlocal steps
        if steps >= max_steps or time.monotonic() - start >= max_seconds:
            raise TimeoutError('search resource budget exhausted')
        steps += 1

    try:
        candidates, interviewers, slots, intervals = validate_interview_request(request)
    except InterviewInputError as exc:
        return result('invalid_input', code='INVALID_INPUT', message=str(exc))
    panel_size = request['constraints']['panel_size']
    limit = request['constraints']['max_interviews_per_interviewer']
    try:
        # Necessary upper bounds; a failing bound proves infeasibility but passing does not prove feasibility.
        tick()
        if len(candidates) > len(slots) or len(candidates)*panel_size > len(interviewers)*limit:
            return result('infeasible', code='NO_FEASIBLE_INTERVIEW', message='insufficient total slot or interviewer capacity',
                          details={'required_candidates':len(candidates), 'slot_capacity':len(slots),
                                   'required_interviewer_visits':len(candidates)*panel_size,
                                   'interviewer_visit_upper_bound':len(interviewers)*limit})
        options = {}
        for cid, c in sorted(candidates.items()):
            picks = []
            for sid in sorted(c['available_slots'], key=lambda s: (intervals[s], s)):
                tick()
                eligible = sorted(iid for iid, i in interviewers.items() if c['department'] in i['departments'] and sid in i['available_slots'])
                if len(eligible) < panel_size:
                    blocked['insufficient_eligible_panel'] += 1
                for panel in combinations(eligible, panel_size):
                    tick(); picks.append((sid, panel))
            options[cid] = picks
            if not picks:
                return result('infeasible', code='NO_FEASIBLE_INTERVIEW', message='candidate has no eligible complete panel/slot', details={'candidate_id':cid, 'panel_size':panel_size})
        order = sorted(options, key=lambda cid: (len(options[cid]), cid))
        used_slots, counts, busy, chosen = set(), Counter(), defaultdict(list), []

        def search(index):
            tick()
            if index == len(order):
                return True
            cid = order[index]
            for sid, panel in options[cid]:
                tick()
                if sid in used_slots:
                    blocked['slot_capacity'] += 1; continue
                if any(counts[i] >= limit for i in panel):
                    blocked['interviewer_visit_limit'] += 1; continue
                a,b = intervals[sid]
                if any(a < e and s < b for i in panel for s,e in busy[i]):
                    blocked['interviewer_overlap'] += 1; continue
                used_slots.add(sid)
                for i in panel:
                    counts[i] += 1; busy[i].append((a,b))
                chosen.append({'candidate_id':cid,'slot_id':sid,'room_id':slots[sid]['room_id'],'interviewer_ids':list(panel)})
                if search(index+1):
                    return True
                chosen.pop(); used_slots.remove(sid)
                for i in panel:
                    counts[i] -= 1; busy[i].pop()
            return False
        if not search(0):
            return result('infeasible', code='NO_FEASIBLE_INTERVIEW', message='exhausted legal choices; observed conflicts are not a unique root cause', details={'candidate_option_counts':{c:len(options[c]) for c in sorted(options)}})
        out = {'assignments':sorted(chosen, key=lambda x:x['candidate_id'])}
        assert_interview_output(request, out)
        return result('succeeded',output=out)
    except TimeoutError:
        return result('failed', code='INTERVIEW_BUDGET_EXHAUSTED', message='search interrupted; no infeasibility conclusion')
    except Exception:
        # Unexpected implementation/validation failure never masquerades as infeasibility.
        return result('failed', code='INTERVIEW_EXECUTION_ERROR', message='fixed solver or independent validation failed')

"""A-08 draft preflight: fixtures, negative cases and independent tiny oracle."""
from copy import deepcopy
from itertools import combinations, product
import json
from pathlib import Path
import random
import unittest

from campusforge.b_interview_validation import (
    InterviewInputError, InterviewOutputError, assert_bound_interview_output,
    assert_interview_output, request_digest, validate_interview_request,
)

FIXTURES = Path(__file__).resolve().parents[2] / 'docs' / 'a-round1' / 'interview'


def fixture(name):
    return json.loads((FIXTURES / (name + '.json')).read_text(encoding='utf-8'))


def possible_outputs(req):
    """Tiny tests only; exhaustive slot/panel combinations even if locally illegal."""
    data, k = req['data'], req['constraints']['panel_size']
    panels = list(combinations([i['id'] for i in data['interviewers']], k))
    choices = [[{'candidate_id': c['id'], 'slot_id': s['id'], 'room_id': s['room_id'],
                 'interviewer_ids': list(panel)} for s in data['slots'] for panel in panels]
               for c in data['candidates']]
    for rows in product(*choices):
        yield {'assignments': list(rows)}


def tiny_reference(req, out):
    """Separate direct predicate for exhaustive test outputs, not production solver.

    Pairwise overlap uses ISO HH:mm ordering; counts use list comprehensions.
    It never calls production validation, and generated rows already have known IDs.
    """
    d = req['data']; rows = out['assignments']; cst = req['constraints']
    cs = {x['id']: x for x in d['candidates']}; ivs = {x['id']: x for x in d['interviewers']}
    slots = {x['id']: x for x in d['slots']}
    if len({r['slot_id'] for r in rows}) != len(rows):
        return False
    for r in rows:
        candidate, sid = cs[r['candidate_id']], r['slot_id']
        if sid not in candidate['available_slots']:
            return False
        if any(sid not in ivs[i]['available_slots'] or candidate['department'] not in ivs[i]['departments'] for i in r['interviewer_ids']):
            return False
    for interviewer in ivs:
        times = [slots[r['slot_id']] for r in rows if interviewer in r['interviewer_ids']]
        if len(times) > cst['max_interviews_per_interviewer']:
            return False
        for a, b in combinations(times, 2):
            if not (a['end'] <= b['start'] or b['end'] <= a['start']):
                return False
    return True


class TestA08Fixtures(unittest.TestCase):
    def test_I01_adjacent(self):
        r, o = fixture('I01'), fixture('I01.output')
        assert_bound_interview_output(r, o, executed_input_sha256=request_digest(r))
        o['assignments'].reverse()
        assert_interview_output(r, o)  # no fixed output order

    def test_I02_invalid_reference(self):
        with self.assertRaisesRegex(InterviewInputError, 'unknown slot'):
            validate_interview_request(fixture('I02'))

    def test_I03_full_search_infeasible(self):
        r = fixture('I03'); validate_interview_request(r)
        self.assertFalse(any(tiny_reference(r, o) for o in possible_outputs(r)))
        with self.assertRaisesRegex(InterviewOutputError, 'maximum interviews'):
            assert_interview_output(r, fixture('I01.output'))

    def test_I04_cross_room_overlap(self):
        r = fixture('I04'); validate_interview_request(r)
        self.assertFalse(any(tiny_reference(r, o) for o in possible_outputs(r)))
        o = fixture('I01.output'); o['assignments'][1]['room_id'] = 'R2'
        with self.assertRaisesRegex(InterviewOutputError, 'time overlap'):
            assert_interview_output(r, o)
        r['data']['slots'][1]['room_id'] = 'R1'
        with self.assertRaisesRegex(InterviewInputError, 'same room'):
            validate_interview_request(r)

    def test_I05_new_input_stale_result(self):
        r, o = fixture('I05'), fixture('I05.output')
        assert_interview_output(r, o)
        with self.assertRaisesRegex(InterviewOutputError, 'digest mismatch'):
            assert_bound_interview_output(r, o, executed_input_sha256=request_digest(fixture('I01')))
        with self.assertRaisesRegex(InterviewOutputError, 'candidate unavailable'):
            assert_interview_output(r, fixture('I01.output'))
        assert_bound_interview_output(r, o, executed_input_sha256=request_digest(r))


class TestNegativeOutputs(unittest.TestCase):
    def setUp(self):
        self.r = fixture('I01'); self.o = fixture('I01.output')

    def test_partial_extra_and_wrong_shape(self):
        for output in [None, {}, {'assignments': []}, {'assignments': self.o['assignments'][:1]},
                       {'assignments': self.o['assignments'] * 2}, {**self.o, 'extra': 1}]:
            with self.subTest(output=output), self.assertRaises(InterviewOutputError):
                assert_interview_output(self.r, output)

    def test_forged_ids_and_room(self):
        for key, value in [('candidate_id','unknown'), ('candidate_id','c2'), ('slot_id','s9'), ('slot_id','s2'), ('room_id','R2'), ('interviewer_ids',['bad']), ('interviewer_ids',[[]]), ('interviewer_ids',[])]:
            o = deepcopy(self.o); o['assignments'][0][key] = value
            with self.subTest(key=key,value=value), self.assertRaises(InterviewOutputError):
                assert_interview_output(self.r, o)

    def test_duplicate_slot(self):
        self.r['data']['candidates'][1]['available_slots'] = ['s1','s2']
        self.o['assignments'][1]['slot_id'] = 's1'
        with self.assertRaisesRegex(InterviewOutputError, 'already occupied'):
            assert_interview_output(self.r, self.o)

    def test_unqualified_unavailable_interviewer(self):
        for field, value in [('departments',['other']), ('available_slots',['s2'])]:
            r = deepcopy(self.r); r['data']['interviewers'][0][field] = value
            with self.subTest(field=field), self.assertRaises(InterviewOutputError):
                assert_interview_output(r, self.o)

    def test_multi_member_panel(self):
        r, o = self.r, self.o
        r['constraints']['panel_size'] = 2
        r['data']['interviewers'].append({'id':'i2','departments':['publicity'],'available_slots':['s1','s2']})
        for row in o['assignments']:
            row['interviewer_ids'] = ['i2','i1']
        assert_interview_output(r, o)
        o['assignments'][0]['interviewer_ids'] = ['i1','i1']
        with self.assertRaisesRegex(InterviewOutputError, 'duplicate interviewer'):
            assert_interview_output(r, o)

    def test_bad_inputs(self):
        modifiers = [lambda r: r['constraints'].update(panel_size=True),
                     lambda r: r['constraints'].update(max_interviews_per_interviewer=0),
                     lambda r: r['data']['slots'][0].update(start='9:00'),
                     lambda r: r['data']['slots'][0].update(end='09:00'),
                     lambda r: r['data']['slots'][0].update(end='24:00'),
                     lambda r: r['data']['candidates'][1].update(id='c1'),
                     lambda r: r['data']['interviewers'][0].update(id='c1'),
                     lambda r: r['data']['candidates'][0].update(available_slots=['s1','s1']),
                     lambda r: r['data']['interviewers'][0].update(departments=['publicity','publicity']),
                     lambda r: r['data']['candidates'][0].update(id=' c1 '),
                     lambda r: r['data']['slots'].append(deepcopy(r['data']['slots'][0]))]
        for modify in modifiers:
            r = deepcopy(self.r); modify(r)
            with self.subTest(modifier=modify), self.assertRaises(InterviewInputError):
                validate_interview_request(r)


class TestTinyExhaustive(unittest.TestCase):
    def test_120_seeded_tiny_inputs(self):
        rng = random.Random(20270101); total = feasible = 0; combinations_checked = 0
        for idx in range(120):
            nc, ni, ns = rng.randint(1,3), rng.randint(1,3), rng.randint(1,3)
            slots = [{'id': f's{k}', 'room_id': f'R{k}', 'start': f'09:{k*10:02}', 'end': f'09:{k*10+20:02}'} for k in range(ns)]
            ids = [s['id'] for s in slots]
            avail = lambda: rng.sample(ids, rng.randint(1,ns))
            request = {'goal':'synthetic', 'task_type':'interview_schedule', 'data': {
                'candidates':[{'id':f'c{k}', 'department':rng.choice(['X','Y']), 'available_slots':avail()} for k in range(nc)],
                'interviewers':[{'id':f'i{k}', 'departments':rng.sample(['X','Y'],rng.randint(1,2)), 'available_slots':avail()} for k in range(ni)],
                'slots':slots}, 'constraints':{'panel_size':rng.randint(1,min(2,ni)), 'max_interviews_per_interviewer':rng.randint(1,3)}}
            validate_interview_request(request); any_valid = False
            for output in possible_outputs(request):
                expected = tiny_reference(request, output)
                try:
                    assert_interview_output(request, output); actual=True
                except InterviewOutputError:
                    actual=False
                self.assertEqual(expected, actual, (idx, request, output))
                any_valid |= actual; combinations_checked += 1
            total += 1; feasible += int(any_valid)
        self.assertEqual(total, 120)
        self.assertGreater(feasible, 0); self.assertLess(feasible, total)
        print(f'I2 tiny reference: {total} requests, {feasible} feasible, {total-feasible} infeasible, {combinations_checked} enumerated outputs')


if __name__ == '__main__':
    unittest.main()

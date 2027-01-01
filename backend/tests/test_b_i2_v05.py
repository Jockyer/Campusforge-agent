"""Fixed solver and synthetic rule interpreter evidence; no model or real registry."""
from copy import deepcopy
import random
import unittest
from campusforge.b_interview_solver import solve_interview
from campusforge.b_interview_validation import assert_interview_output
from campusforge.b_rule_engine import compile_rule, run_rule, RuleError, RuleBudgetError, POLICY
from campusforge.b_rule_matching import route_rule
from test_b_interview_validation import fixture, possible_outputs, tiny_reference

F=lambda s:{'field':s}
P=lambda s:{'param':s}


def synthetic_tree(room_change=False):
    # Public test fixture only, not runtime fallback or a template supplied to model.
    steps=[{'op':'join_slot'}, {'op':'expand','field':'interviewer_ids','as':'interviewer_id'},
           {'op':'group','by':'interviewer_id'}, {'op':'sort','by':['start','slot_id']}, {'op':'adjacent'}]
    if room_change:
        steps.append({'op':'filter','cmp':'ne','left':F('previous.room_id'),'right':F('next.room_id')})
    steps += [{'op':'derive','fn':'time_diff','left':F('next.start'),'right':F('previous.end'),'as':'actual_gap'},
              {'op':'filter','cmp':'lt','left':F('actual_gap'),'right':P('minimum_gap')},
              {'op':'derive','fn':'subtract','left':P('minimum_gap'),'right':F('actual_gap'),'as':'shortfall'},
              {'op':'project','fields':{'interviewer_id':F('interviewer_id'),'previous_slot':F('previous.slot_id'),'next_slot':F('next.slot_id'),'actual_gap':F('actual_gap'),'required_gap':P('minimum_gap'),'shortfall':F('shortfall')}}]
    return {'input_version':'interview.snapshot.v1','parameters':{'minimum_gap':{'min':0,'max':60}},'steps':steps}


def snapshot(gap, room='R1'):
    r,o=fixture('I01'),fixture('I01.output')
    r['data']['slots'][1].update(start=f'09:{20+gap:02}',end=f'09:{40+gap:02}',room_id=room)
    o['assignments'][1]['room_id']=room
    return r,o


class FixedSolver(unittest.TestCase):
    def test_fixtures_and_budget(self):
        for i,status in [(1,'succeeded'),(2,'invalid_input'),(3,'infeasible'),(4,'infeasible'),(5,'succeeded')]:
            r=fixture(f'I0{i}'); out=solve_interview(r)
            self.assertEqual(out['status'],status, out)
            if status=='succeeded':
                self.assertEqual(out['output'], fixture(f'I0{i}.output')); assert_interview_output(r,out['output'])
                self.assertEqual(solve_interview(r)['output'],out['output'])
            else: self.assertIsNone(out['output'])
            if i==2: self.assertIn('s9',out['error']['message'])
        b=solve_interview(fixture('I01'),max_steps=0)
        self.assertEqual(b['status'],'failed'); self.assertEqual(b['error']['code'],'INTERVIEW_BUDGET_EXHAUSTED'); self.assertIsNone(b['output'])

    def test_multi_panels_and_capacity(self):
        r=fixture('I01');r['constraints']['panel_size']=2
        r['data']['interviewers'].append({'id':'i2','departments':['publicity'],'available_slots':['s1','s2']})
        self.assertEqual(solve_interview(r)['status'],'succeeded')
        r['data']['interviewers'][1]['available_slots']=['s1']
        self.assertEqual(solve_interview(r)['status'],'infeasible')

    def test_120_tiny_requests_against_independent_reference(self):
        rng=random.Random(20270101); counts={'succeeded':0,'infeasible':0}
        for _ in range(120):
            nc,ni,ns=(rng.randint(1,3) for _ in range(3)); ids=[f's{k}' for k in range(ns)]
            avail=lambda:rng.sample(ids,rng.randint(1,ns))
            r={'goal':'synthetic','task_type':'interview_schedule','data':{'candidates':[{'id':f'c{k}','department':rng.choice(['X','Y']),'available_slots':avail()} for k in range(nc)],'interviewers':[{'id':f'i{k}','departments':rng.sample(['X','Y'],rng.randint(1,2)),'available_slots':avail()} for k in range(ni)],'slots':[{'id':s,'room_id':f'R{k}','start':f'09:{k*10:02}','end':f'09:{k*10+20:02}'} for k,s in enumerate(ids)]},'constraints':{'panel_size':rng.randint(1,min(2,ni)),'max_interviews_per_interviewer':rng.randint(1,3)}}
            expected=any(tiny_reference(r,o) for o in possible_outputs(r)); actual=solve_interview(r)
            self.assertEqual(actual['status'],'succeeded' if expected else 'infeasible',actual)
            counts[actual['status']]+=1
        print('v0.5 fixed solver tiny reference:',counts)


class SyntheticRule(unittest.TestCase):
    def check(self,r,o,tree,minutes=10): return run_rule(tree,r,o,{'minimum_gap':minutes})['rows']

    def test_I01_warning_and_unchanged_input(self):
        r,o=fixture('I01'),fixture('I01.output'); before=deepcopy((r,o)); out=self.check(r,o,synthetic_tree())
        self.assertEqual(out,[{'interviewer_id':'i1','previous_slot':'s1','next_slot':'s2','actual_gap':0,'required_gap':10,'shortfall':10}]); self.assertEqual((r,o),before)
        self.assertEqual(solve_interview(r)['status'],'succeeded')

    def test_boundary_and_reuse(self):
        tree=synthetic_tree(); identity=compile_rule(tree)['rule_sha256']
        for gap,warn in [(9,True),(10,False),(11,False)]:
            r,o=snapshot(gap); result=run_rule(tree,r,o,{'minimum_gap':10},expected_rule_sha256=identity)
            self.assertEqual(bool(result['rows']),warn); self.assertEqual(result['rule_sha256'],identity)
        r,o=snapshot(11); self.assertEqual(self.check(r,o,tree,15)[0]['shortfall'],4)

    def test_room_change_filter_after_pairs(self):
        for room in ('R1','R2'):
            r,o=snapshot(12,room); self.assertEqual(bool(self.check(r,o,synthetic_tree(True),15)),room=='R2')
            self.assertTrue(self.check(r,o,synthetic_tree(False),15))

    def test_three_sessions_group_then_pair_before_filter(self):
        r,o=snapshot(5,'R1')
        r['data']['slots'].append({'id':'s3','start':'09:50','end':'10:10','room_id':'R2'})
        r['data']['candidates'].append({'id':'c3','department':'publicity','available_slots':['s3']})
        r['data']['interviewers'][0]['available_slots'].append('s3')
        r['constraints']['max_interviews_per_interviewer']=3
        o['assignments'].append({'candidate_id':'c3','slot_id':'s3','room_id':'R2','interviewer_ids':['i1']})
        o['assignments'].reverse()
        general=self.check(r,o,synthetic_tree()); changed=self.check(r,o,synthetic_tree(True))
        self.assertEqual([(x['previous_slot'],x['next_slot']) for x in general],[('s1','s2'),('s2','s3')])
        self.assertEqual([(x['previous_slot'],x['next_slot']) for x in changed],[('s2','s3')])

    def test_unknown_operation_field_and_invalid_type(self):
        for i,field,value in [(3,'op','python'),(3,'by',['password']),(5,'fn','exec'),(5,'left',F('previous.room_id')),(6,'right',{'param':'secret'})]:
            tree=synthetic_tree(); tree['steps'][i][field]=value
            with self.subTest(i=i,field=field), self.assertRaises(RuleError): compile_rule(tree)
        tree=synthetic_tree(); tree['steps']*=3
        with self.assertRaises(RuleError): compile_rule(tree)

    def test_bad_params_budget_and_identity(self):
        r,o=fixture('I01'),fixture('I01.output');t=synthetic_tree()
        for args in ({'minimum_gap':True},{'minimum_gap':61},{}):
            with self.assertRaises(RuleError): run_rule(t,r,o,args)
        with self.assertRaises(RuleBudgetError): run_rule(t,r,o,{'minimum_gap':10},max_work=0)
        with self.assertRaises(RuleError): run_rule(t,r,o,{'minimum_gap':10},expected_rule_sha256=compile_rule(synthetic_tree(True))['rule_sha256'])

    def test_match_semantics(self):
        intent={'operation':'read_only_check','input_version':'interview.snapshot.v1','target':'interviewer','group_by':'interviewer_id','filter':'all_adjacent','parameter':'minimum_gap','minutes':10}
        desc={k:v for k,v in intent.items() if k not in ('operation','minutes')}; tree=synthetic_tree()
        entry={'approved':True,'tool_id':'synthetic.gap','version':'1','policy':POLICY,'tree':tree,'rule_sha256':compile_rule(tree)['rule_sha256'],'descriptor':desc,'validation_report_sha256':'0'*64}
        self.assertEqual(route_rule(intent, [entry])['action'],'reuse')
        self.assertEqual(route_rule({**intent,'minutes':15,'activity_id':'fake'},[entry])['action'],'reuse')
        self.assertEqual(route_rule({**intent,'filter':'room_change','minutes':15},[entry])['action'],'generate')
        self.assertEqual(route_rule({**intent,'minutes':None},[entry])['action'],'clarify')
        self.assertEqual(route_rule({**intent,'operation':'modify_schedule'},[entry])['action'],'reject')
        self.assertEqual(route_rule(intent,[{**entry,'approved':False}])['action'],'generate')
        self.assertEqual(route_rule(intent,[{**entry,'tree':synthetic_tree(True)}])['action'],'generate')
        self.assertEqual(route_rule(intent,[entry,{**entry,'version':'2'}])['action'],'clarify')
        self.assertEqual(route_rule({**intent,'version':'2'},[entry,{**entry,'version':'2'}])['version'],'2')

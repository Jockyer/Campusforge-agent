"""I2 v0.5: typed read-only operation trees over verified interview snapshots.

No eval/exec, imports, arbitrary expressions, I/O or generated Python. A owns
candidate approval and lookup. This module only compiles and runs declarative
public test trees or a caller-authorized exact tree on immutable input data.
"""
from collections import defaultdict
from hashlib import sha256
import json
import re
import time
from .b_interview_validation import assert_interview_output

POLICY = 'interview-readonly-v1'
MAX_STEPS = 12
MAX_ROWS = 300
MAX_WORK = 10_000
MAX_TREE_BYTES = 12_000
MAX_SECONDS = 1.0
INPUT_SCHEMA = {'candidate_id':'id','slot_id':'id','room_id':'id','interviewer_ids':'ids'}


class RuleError(ValueError):
    pass


class RuleBudgetError(RuleError):
    pass


def require(ok, msg):
    if not ok: raise RuleError(msg)


def obj(x, keys, label):
    require(type(x) is dict and set(x) == set(keys), f'{label}: invalid fields')


def name(x):
    return type(x) is str and re.fullmatch(r'[a-z][a-z0-9_]{0,47}', x) is not None


def field(x, schema):
    require(type(x) is str and x in schema, f'unknown field: {x!r}')
    return schema[x]


def operand_type(x, schema, params):
    require(type(x) is dict and len(x)==1, 'operand must be one field or parameter')
    if 'field' in x: return field(x['field'], schema)
    if 'param' in x:
        require(type(x['param']) is str and x['param'] in params, 'unknown parameter')
        return 'int'
    raise RuleError('unsupported operand')


def bounded_tree(tree):
    # Iterative structural check before canonical JSON encoding; no unbounded recursion.
    stack=[(tree,0)]; count=0
    while stack:
        x,d=stack.pop(); count+=1
        require(d<=8 and count<=500, 'tree nesting/node budget exceeded')
        if type(x) is dict:
            require(len(x)<=24 and all(type(k) is str and len(k)<=96 for k in x), 'object limit')
            stack.extend((v,d+1) for v in x.values())
        elif type(x) is list:
            require(len(x)<=24, 'array limit'); stack.extend((v,d+1) for v in x)
        else:
            require((type(x) is str and len(x)<=120) or (type(x) is int and 0<=x<=1440), 'illegal scalar')
    canonical=json.dumps(tree, sort_keys=True, ensure_ascii=False, separators=(',',':'))
    require(len(canonical.encode())<=MAX_TREE_BYTES, 'tree size exceeded')
    return canonical


def compile_rule(tree):
    """Return canonical identity and inferred output schema; no business execution."""
    canonical=bounded_tree(tree)
    obj(tree, ('input_version','parameters','steps'), 'rule')
    require(tree['input_version']=='interview.snapshot.v1','unsupported input version')
    params=tree['parameters']; require(type(params) is dict and len(params)<=4,'parameter limit')
    for key, domain in params.items():
        require(name(key),'parameter name'); obj(domain, ('min','max'), 'parameter domain')
        require(type(domain['min']) is int and type(domain['max']) is int and 0<=domain['min']<=domain['max']<=1440,'parameter range')
    steps=tree['steps']; require(type(steps) is list and 1<=len(steps)<=MAX_STEPS,'step limit')
    schema=dict(INPUT_SCHEMA); grouped=None; sorted_group=False; final=False; joined=False
    for s in steps:
        require(type(s) is dict and type(s.get('op')) is str and not final,'invalid step')
        op=s['op']
        if op=='join_slot':
            obj(s,('op',),'join_slot'); require(not grouped and not joined and schema.get('slot_id')=='id','join_slot requires slot_id')
            require(not {'start','end'} & schema.keys(),'join collision'); schema.update(start='time',end='time'); joined=True
        elif op=='expand':
            obj(s,('op','field','as'),'expand'); require(not grouped and field(s['field'],schema)=='ids','expand requires id list')
            require(name(s['as']) and s['as'] not in schema,'expand output collision'); schema[s['as']]='id'; del schema[s['field']]
        elif op=='group':
            obj(s,('op','by'),'group'); require(not grouped and field(s['by'],schema)=='id','group key must be id'); grouped=s['by']; sorted_group=False
        elif op=='sort':
            obj(s,('op','by'),'sort'); require(grouped is not None and type(s['by']) is list and 1<=len(s['by'])<=4,'group sort required')
            require(all(field(k,schema) in ('id','time','int') for k in s['by']),'sort scalar required'); sorted_group=True
        elif op=='adjacent':
            obj(s,('op',),'adjacent'); require(grouped is not None and sorted_group,'adjacent requires ordered group')
            schema={grouped:schema[grouped], **{f'{p}.{k}':v for p in ('previous','next') for k,v in schema.items()}}
            grouped=None; sorted_group=False
        elif op=='derive':
            obj(s,('op','fn','left','right','as'),'derive'); require(not grouped and name(s['as']) and s['as'] not in schema,'derive alias')
            l,r=operand_type(s['left'],schema,params),operand_type(s['right'],schema,params)
            require((s['fn']=='time_diff' and l==r=='time') or (s['fn']=='subtract' and l==r=='int'),'derive type/operation'); schema[s['as']]='int'
        elif op=='filter':
            obj(s,('op','cmp','left','right'),'filter'); require(not grouped,'filter requires rows')
            l,r=operand_type(s['left'],schema,params),operand_type(s['right'],schema,params)
            require(l==r and ((s['cmp'] in ('eq','ne') and l in ('id','int','time')) or (s['cmp'] in ('lt','le','gt','ge') and l in ('int','time'))),'filter type/operation')
        elif op=='project':
            obj(s,('op','fields'),'project'); require(not grouped and type(s['fields']) is dict and 1<=len(s['fields'])<=12,'project fields')
            require(all(name(k) for k in s['fields']),'project alias'); schema={k:operand_type(v,schema,params) for k,v in s['fields'].items()}; require('ids' not in schema.values(),'project must be scalar'); final=True
        else: raise RuleError(f'unknown operation: {op}')
    require(final and not grouped,'rule must finish with project')
    digest=sha256((POLICY+'\n'+canonical).encode()).hexdigest()
    return {'policy':POLICY,'rule_sha256':digest,'output_schema':schema}


def run_rule(tree, request, output, parameters, *, expected_rule_sha256=None, max_work=MAX_WORK, max_seconds=MAX_SECONDS):
    """Run only known operations. A must check approval before actual business use.

    expected_rule_sha256 binds trusted registry identity if supplied; synthetic
    candidate tests intentionally do not exercise persistent approval.
    """
    meta=compile_rule(tree)
    require(expected_rule_sha256 is None or expected_rule_sha256==meta['rule_sha256'],'rule identity changed')
    assert_interview_output(request,output)
    require(type(parameters) is dict and set(parameters)==set(tree['parameters']),'parameters missing or unexpected')
    for k,v in parameters.items():
        d=tree['parameters'][k]; require(type(v) is int and d['min']<=v<=d['max'],'parameter outside declared domain')
    require(type(max_work) is int and 0<=max_work<=MAX_WORK and type(max_seconds) in (float,int) and 0<max_seconds<=MAX_SECONDS,'invalid execution budget')
    start=time.monotonic(); work=0
    def tick(n=1):
        nonlocal work
        work+=n
        if work>max_work or time.monotonic()-start>=max_seconds: raise RuleBudgetError('rule execution budget exhausted')
    def value(arg,row):
        return row[arg['field']] if 'field' in arg else parameters[arg['param']]
    def minutes(t):
        h,m=map(int,t.split(':')); return h*60+m
    def cmp(a,b,c):
        return {'eq':lambda:a==b,'ne':lambda:a!=b,'lt':lambda:a<b,'le':lambda:a<=b,'gt':lambda:a>b,'ge':lambda:a>=b}[c]()
    rows=[{**r,'interviewer_ids':list(r['interviewer_ids'])} for r in output['assignments']]
    slots={s['id']:s for s in request['data']['slots']}; groups=None; group_key=None
    for s in tree['steps']:
        tick(); op=s['op']
        if op=='join_slot':
            for r in rows: tick(); r.update(start=slots[r['slot_id']]['start'],end=slots[r['slot_id']]['end'])
        elif op=='expand':
            nxt=[]
            for r in rows:
                for x in r[s['field']]:
                    tick(); nxt.append({**{k:v for k,v in r.items() if k!=s['field']},s['as']:x})
            rows=nxt
        elif op=='group':
            group_key=s['by']; groups=defaultdict(list)
            for r in rows: tick(); groups[r[group_key]].append(r)
            rows=[]
        elif op=='sort':
            for group in groups.values():
                tick(len(group)); group.sort(key=lambda r:tuple(r[k] for k in s['by']))
        elif op=='adjacent':
            rows=[]
            for key,group in sorted(groups.items()):
                for a,b in zip(group,group[1:]):
                    tick(); rows.append({group_key:key,**{f'previous.{k}':v for k,v in a.items()},**{f'next.{k}':v for k,v in b.items()}})
            groups=None
        elif op=='derive':
            for r in rows:
                tick(); a,b=value(s['left'],r),value(s['right'],r)
                r[s['as']]=minutes(a)-minutes(b) if s['fn']=='time_diff' else a-b
        elif op=='filter':
            kept=[]
            for r in rows:
                tick()
                if cmp(value(s['left'],r),value(s['right'],r),s['cmp']): kept.append(r)
            rows=kept
        elif op=='project':
            projected=[]
            for r in rows: tick(); projected.append({k:value(v,r) for k,v in s['fields'].items()})
            rows=projected
        require((sum(len(g) for g in groups.values()) if groups is not None else len(rows))<=MAX_ROWS,'rule output row limit')
    return {'rows':rows,'rule_sha256':meta['rule_sha256'],'policy':POLICY,'steps':len(tree['steps']),'work':work,'elapsed_ms':round((time.monotonic()-start)*1000)}

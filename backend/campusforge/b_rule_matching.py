"""Structured semantic routing proposal for A2-04, not NLP or persistent approval."""
import re
from .b_rule_engine import compile_rule, RuleError, POLICY


def route_rule(intent, approved_entries):
    """Trusted caller supplies confirmed intent and registry entries. No I/O.

    Returns reuse/clarify/generate/reject. Only exact semantic descriptor, version,
    approval state, policy, rule hash and parameter domain may match. A must
    authenticate caller and load authoritative approval, never trust client entry.
    """
    def res(action, reason, **kw): return {'action':action,'reason':reason,**kw}
    if type(intent) is not dict: return res('clarify','structured_intent_required')
    if intent.get('operation') not in (None,'read_only_check'): return res('reject','read_only_rules_cannot_modify_schedule')
    keys=('input_version','target','group_by','filter','parameter')
    if any(intent.get(k) is None for k in keys) or intent.get('operation') is None or intent.get('minutes') is None:
        return res('clarify','confirm_object_scope_and_minutes')
    if (intent['input_version']!='interview.snapshot.v1' or intent['target']!='interviewer' or intent['group_by']!='interviewer_id'
            or intent['filter'] not in ('all_adjacent','room_change') or intent['parameter']!='minimum_gap'):
        return res('reject','unsupported_semantics')
    minutes=intent['minutes']
    if type(minutes) is not int or not 0<=minutes<=1440: return res('clarify','invalid_minimum_gap')
    descriptor={k:intent[k] for k in keys}
    matches = []
    for e in approved_entries:
        if type(e) is not dict or e.get('approved') is not True or e.get('policy')!=POLICY or e.get('descriptor')!=descriptor:
            continue
        if not all(type(e.get(k)) is str and e[k] for k in ('tool_id','version','rule_sha256','validation_report_sha256')): continue
        if not re.fullmatch(r'[0-9a-f]{64}',e['validation_report_sha256']): continue
        if intent.get('version') is not None and intent['version'] != e['version']: continue
        try:
            tree=e['tree']; info=compile_rule(tree); domain=tree['parameters']['minimum_gap']
        except (RuleError, KeyError, TypeError, ValueError): continue
        if info['rule_sha256']!=e['rule_sha256'] or not domain['min']<=minutes<=domain['max']: continue
        matches.append(e)
    if len(matches)>1: return res('clarify','multiple_approved_versions_require_registry_selection')
    if matches:
        e=matches[0]
        return res('reuse','exact_approved_semantics_and_identity',tool_id=e['tool_id'],version=e['version'],rule_sha256=e['rule_sha256'],parameters={'minimum_gap':minutes})
    return res('generate','no_matching_approved_semantics_or_parameter_domain',descriptor=descriptor,parameters={'minimum_gap':minutes})

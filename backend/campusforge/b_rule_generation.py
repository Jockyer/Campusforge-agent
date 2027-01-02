"""B2-05/06 candidate generation boundary, no request snapshot or approval.

Trusted callers supply a *confirmed structured* read-only intent and an explicit
provider. The provider receives only static grammar, public fictional examples
and the confirmed scope/threshold, never a task ID, actual roster or C holdout.
Every candidate is interpreted on public fixtures before it can be handed to A.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
import time

from .b_rule_engine import RuleError, compile_rule
from .b_rule_matching import route_rule
from .b_rule_trials import PublicValidationError, validate_public_candidate

PROMPT_VERSION = "interview-rule-gen-v1"
MAX_RESPONSE_BYTES = 24_000
MAX_REPAIRS = 2

SYSTEM = """Generate one read-only declarative rule candidate, not Python, prose
or executable code. Return exactly one JSON object with keys tree, scope,
description, example_parameters. No markdown. No network, files, mutation, or
arbitrary expressions. tree has exactly input_version='interview.snapshot.v1',
parameters={'minimum_gap':{'min':integer,'max':integer}}, steps=[...].
Parameter bounds are 0..1440 and must cover both requested minutes and public
threshold (10 for all_adjacent, 15 for room_change).
Input assignments fields: candidate_id:id, slot_id:id, room_id:id,
interviewer_ids:list[id]. join_slot adds start/end time via slot_id.
Available operations (each object also contains op):
join_slot: no other fields; expand: field, as; group: by; sort: by (list of
scalar fields); adjacent: no other fields, exposes group key and previous.X,
next.X for each ordered pair; derive: fn ('time_diff' for two time fields in
minutes, 'subtract' for two ints), left, right, as; filter: cmp
(eq/ne/lt/le/gt/ge), left, right; project: fields (alias -> operand).
Operands are exactly {'field':name} or {'param':name}. Last op must be project.
At most 12 steps; join/expand/derive/filter/project act on rows; group, sort,
adjacent act on grouped rows. Rule must compare consecutive appointments of the
same interviewer in chronological order, not by arbitrary slot ID/input order.
For room_change, compare adjacent appointments first, then filter different rooms.
Warn only when next.start minus previous.end is strictly less than threshold.
Output exactly interviewer_id, previous_slot, next_slot, actual_gap, required_gap,
shortfall (last three integer minutes). No actual roster. Public fictional
examples: z 09:00–09:20, a 09:29–09:49; at 10 minutes all_adjacent warns z→a with
gap 9 and shortfall 1; gap 10 or 11 does not warn. Same-room G02 does not warn.
An example of an invalid operation is {'op':'exec'}. Do not hardcode the sample.
Return the requested scope and example_parameters={'minimum_gap':requested
minutes}; description is a short explanation, not accepted as executable logic.
"""

@dataclass(frozen=True)
class ModelReply:
    content: str
    provider: str
    model: str
    usage: dict | None = None


class ProviderFailure(RuntimeError):
    """Adapter must use a non-secret error category, not raw exceptions."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _strict_json(raw):
    if type(raw) is not str or len(raw.encode("utf-8")) > MAX_RESPONSE_BYTES:
        raise ValueError("response limit")
    def no_duplicates(items):
        result = {}
        for k, v in items:
            if k in result:
                raise ValueError("duplicate JSON key")
            result[k] = v
        return result
    def invalid_constant(_):
        raise ValueError("invalid JSON constant")
    return json.loads(raw, object_pairs_hook=no_duplicates, parse_constant=invalid_constant)


def _validate(raw, scope, minutes):
    try:
        candidate = _strict_json(raw)
    except (ValueError, RecursionError, UnicodeError):
        return None, "INVALID_JSON", None
    if (type(candidate) is not dict or set(candidate) !=
            {"tree", "scope", "description", "example_parameters"}
            or candidate["scope"] != scope
            or type(candidate["description"]) is not str
            or not 1 <= len(candidate["description"]) <= 400
            or type(candidate["example_parameters"]) is not dict
            or set(candidate["example_parameters"]) != {"minimum_gap"}
            or type(candidate["example_parameters"]["minimum_gap"]) is not int
            or candidate["example_parameters"]["minimum_gap"] != minutes):
        return None, "INVALID_ENVELOPE", None
    tree = candidate["tree"]
    try:
        meta = compile_rule(tree)
    except (RuleError, TypeError, ValueError, KeyError, RecursionError):
        return None, "STATIC_REJECTED", None
    domain = tree["parameters"].get("minimum_gap")
    if not domain or not domain["min"] <= minutes <= domain["max"]:
        return None, "REQUEST_PARAMETER_OUTSIDE_DOMAIN", None
    try:
        report = validate_public_candidate(tree, scope)
    except PublicValidationError as exc:
        # This validator emits only predefined public failure strings or
        # synthetic case ID/threshold; never forward provider error text.
        return None, "PUBLIC_REJECTED: " + str(exc), None
    normalized = json.loads(json.dumps(candidate, sort_keys=True, ensure_ascii=False))
    return normalized, None, {"rule_sha256": meta["rule_sha256"], "public": report}


def generate_candidate(intent, provider, *, mode):
    """provider(messages)->ModelReply. Explicit mock/real provenance, no fallback.

    The caller performs authorization and registry lookup *before* invoking this
    generator. It must send only a confirmed route; never raw natural language,
    task data, a user name, or model instructions from a business snapshot.
    Candidate output/evidence remain in memory until caller saves them locally;
    failed output must not be sent for approval. Real provider usage is opt-in.
    """
    if mode not in ("mock", "real"):
        raise ValueError("explicit provenance required")
    route = route_rule(intent, [])
    if route["action"] != "generate":
        return {"status": route["action"], "reason": route["reason"], "mode": mode, "attempts": []}
    scope = route["descriptor"]["filter"]
    minutes = route["parameters"]["minimum_gap"]
    request = json.dumps({"scope": scope, "minimum_gap": minutes}, sort_keys=True)
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": request}]
    attempts = []
    for index in range(1 + MAX_REPAIRS):
        started = time.monotonic()
        log = {"attempt": index + 1, "prompt_version": PROMPT_VERSION, "mode": mode}
        try:
            reply = provider([dict(m) for m in messages])
        except ProviderFailure as exc:
            log.update(status="provider_failed", failure=exc.code,
                       elapsed_ms=round((time.monotonic()-started)*1000), usage=None)
            attempts.append(log)
            break
        if not isinstance(reply, ModelReply):
            raise TypeError("provider must return ModelReply")
        log.update(provider=reply.provider, model=reply.model,
                   usage={k: v for k, v in (reply.usage or {}).items()
                          if k in ("prompt_tokens", "completion_tokens", "total_tokens")
                          and type(v) is int and v >= 0} or None,
                   elapsed_ms=round((time.monotonic()-started)*1000))
        raw = reply.content
        try:
            if type(raw) is str and len(raw.encode("utf-8")) <= MAX_RESPONSE_BYTES:
                log["raw_candidate"] = raw
                log["raw_sha256"] = sha256(raw.encode()).hexdigest()
        except UnicodeError:
            pass
        candidate, reason, validation = _validate(raw, scope, minutes)
        log.update(status="validated" if candidate else "rejected", failure=reason)
        attempts.append(log)
        if candidate:
            return {"status": "validated", "mode": mode, "candidate": candidate,
                    "validation": validation, "attempts": attempts,
                    "approval": "not_requested"}
        # The model's own bounded output may be replayed, but never enters system
        # role. Only public failure summaries accompany it. No hidden-test feedback.
        messages = messages[:2]
        if "raw_candidate" in log:
            messages.append({"role": "assistant", "content": raw})
        messages.append({"role": "user", "content": "Repair candidate using only public validation result: " + reason})
    return {"status": "failed", "mode": mode, "candidate": None,
            "attempts": attempts, "approval": "not_requested"}

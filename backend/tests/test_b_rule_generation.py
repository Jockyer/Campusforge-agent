"""Only synthetic provider fixtures; this is not a live R01/R06 trial."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import time
import unittest
from urllib.error import HTTPError

from campusforge.b_rule_generation import generate_candidate, ModelReply, ProviderFailure
from campusforge.b_rule_provider import DeepSeekRuleProvider
from campusforge.core import Agent
from campusforge.trial_rules import Registry
from test_b_i2_v05 import synthetic_tree
from test_b_interview_validation import fixture


def intent(scope="all_adjacent", minutes=10):
    return dict(operation="read_only_check", input_version="interview.snapshot.v1",
                target="interviewer", group_by="interviewer_id", filter=scope,
                parameter="minimum_gap", minutes=minutes)


def response(tree=None, scope="all_adjacent", minutes=10):
    return json.dumps(dict(tree=tree if tree is not None else synthetic_tree(scope=="room_change"),
                           scope=scope, description="public mock fixture",
                           example_parameters={"minimum_gap":minutes}))


class Fake:
    def __init__(self, *results):
        self.results = iter(results)
        self.calls = []

    def __call__(self, messages):
        self.calls.append(deepcopy(messages))
        result = next(self.results)
        if isinstance(result, Exception):
            raise result
        return ModelReply(result, "fixture", "mock", {"total_tokens":123, "extra":"ignore"})


class GenerationTests(unittest.TestCase):
    def test_valid_for_both_scopes_no_private_payload(self):
        for scope, mins in (("all_adjacent",10), ("room_change",15)):
            p = Fake(response(scope=scope, minutes=mins))
            i = dict(intent(scope, mins), roster="PRIVATE_NOT_FOR_PROVIDER")
            out = generate_candidate(i,p,mode="mock")
            self.assertEqual(out["status"],"validated",out)
            self.assertEqual(out["approval"],"not_requested")
            self.assertEqual(out["mode"],"mock")
            self.assertEqual(out["attempts"][0]["usage"],{"total_tokens":123})
            self.assertEqual(len(out["validation"]["public"]["cases"]),19)
            self.assertNotIn("PRIVATE_NOT_FOR_PROVIDER",str(p.calls))
            self.assertEqual(json.loads(p.calls[0][1]["content"]),{"scope":scope,"minimum_gap":mins})
            self.assertNotIn("synthetic_tree",str(p.calls))

    def test_repair_uses_public_failure_only(self):
        wrong = synthetic_tree()
        next(s for s in wrong["steps"] if s["op"]=="sort")["by"]=["slot_id"]
        p = Fake(response(wrong),response())
        out = generate_candidate(intent(),p,mode="mock")
        self.assertEqual(out["status"],"validated")
        self.assertEqual(len(out["attempts"]),2)
        self.assertIn("PUBLIC_REJECTED",out["attempts"][0]["failure"])
        self.assertIn("PUBLIC_REJECTED",p.calls[1][-1]["content"])
        self.assertEqual(p.calls[1][-2]["role"],"assistant")

    def test_exhaustion_never_returns_approval_candidate(self):
        p = Fake("{bad","{bad","{bad")
        out = generate_candidate(intent(),p,mode="mock")
        self.assertEqual(out["status"],"failed")
        self.assertIsNone(out["candidate"])
        self.assertEqual(len(p.calls),3)
        self.assertEqual(out["approval"],"not_requested")
        self.assertTrue(all(a["status"]=="rejected" for a in out["attempts"]))

    def test_static_invalid_and_oversize_and_duplicate(self):
        tree = synthetic_tree()
        tree["steps"][0]={"op":"exec"}
        p = Fake(response(tree),'{"scope":"x","scope":"y"}',"x"*25000)
        out = generate_candidate(intent(),p,mode="mock")
        self.assertEqual([a["failure"] for a in out["attempts"]],
                         ["STATIC_REJECTED","INVALID_JSON","INVALID_JSON"])
        self.assertNotIn("raw_candidate",out["attempts"][2])

    def test_requested_domain_and_invalid_intents(self):
        p = Fake(response(minutes=80), response(minutes=80), response(minutes=80))
        out = generate_candidate(intent(minutes=80),p,mode="mock")
        self.assertTrue(all(a["failure"]=="REQUEST_PARAMETER_OUTSIDE_DOMAIN" for a in out["attempts"]))
        p = Fake()
        self.assertEqual(generate_candidate(dict(intent(),operation="write"),p,mode="mock")["status"],"reject")
        self.assertEqual(generate_candidate(dict(intent(),minutes=None),p,mode="mock")["status"],"clarify")
        self.assertFalse(p.calls)

    def test_provider_error_no_retry_or_fallback(self):
        p = Fake(ProviderFailure("GEN_AUTH"))
        out = generate_candidate(intent(),p,mode="mock")
        self.assertEqual(out["status"],"failed")
        self.assertIsNone(out["candidate"])
        self.assertEqual(out["attempts"][0]["failure"],"GEN_AUTH")
        self.assertEqual(len(p.calls),1)

    def test_candidate_to_real_registry_synthetic_approval_and_reuse(self):
        p=Fake(response())
        out=generate_candidate(intent(),p,mode="mock")
        with TemporaryDirectory() as temp:
            agent=Agent(Path(temp)/"test.sqlite",seed_demo=False)
            registry=Registry(agent)
            first=agent.submit(fixture("I01"))
            self.assertEqual(registry.check(first,intent())["action"],"generate")
            rid=registry.propose(first["task_id"],out["candidate"]["tree"],
                                 out["candidate"]["scope"],"0.0.1",expires_at=time.time()+1000)
            pending=registry.review(rid)
            self.assertFalse(pending["approved"])
            self.assertEqual(registry.check(first,intent())["action"],"generate")
            registry.decide(rid,pending["fingerprint"],True,"synthetic-admin")
            for gap in (0,9,10):
                req=fixture("I01")
                req["data"]["slots"][1].update(start=f"09:{20+gap:02}",end=f"09:{40+gap:02}")
                task=agent.submit(req)
                actual=registry.check(task,intent())
                self.assertEqual(actual["action"],"reuse")
                self.assertEqual(actual["rule_id"],rid)
                self.assertEqual(len(actual["rows"]),int(gap<10))
            self.assertEqual(len(p.calls),1)


class TransportTests(unittest.TestCase):
    def test_request_shape_transport_mock(self):
        seen=[]
        def opener(request,timeout):
            seen.append((request,timeout))
            return BytesIO(json.dumps({"model":"test-version","usage":{"total_tokens":123},
                              "choices":[{"finish_reason":"stop","message":{"content":response()}}]}).encode())
        p=DeepSeekRuleProvider(key="fixture-key",base_url="https://example.invalid/v1",model="fixture",opener=opener)
        out=generate_candidate(intent(),p,mode="mock")
        self.assertEqual(out["status"],"validated")
        self.assertEqual(out["attempts"][0]["model"],"test-version")
        req,timeout=seen[0]
        self.assertEqual(req.full_url,"https://example.invalid/v1/chat/completions")
        self.assertEqual(timeout,25)
        self.assertEqual(json.loads(req.data)["response_format"],{"type":"json_object"})
        self.assertNotIn("fixture-key",str(out))

    def test_transport_rejects_http_and_sanitizes_http_error(self):
        with self.assertRaisesRegex(ProviderFailure,"GEN_CONFIG"):
            DeepSeekRuleProvider(key="fixture-key",base_url="http://example.invalid/v1",model="test")
        def opener(request,timeout):
            raise HTTPError(request.full_url,429,"fixture-secret",{},BytesIO(b"fixture-secret"))
        p=DeepSeekRuleProvider(key="fixture-key",base_url="https://example.invalid/v1",model="test",opener=opener)
        out=generate_candidate(intent(),p,mode="mock")
        self.assertEqual(out["attempts"][0]["failure"],"GEN_RATE_LIMIT")
        self.assertNotIn("fixture-secret",str(out))


class TrialRunnerTests(unittest.TestCase):
    def test_five_fresh_rounds_and_usage(self):
        from b_rule_generation_trial import run_trials
        p=Fake(*[response() for _ in range(5)])
        out=run_trials(p,"all_adjacent",10,5,mode="mock")
        self.assertEqual((out["validated"],out["completed_trials"],out["calls"],out["total_tokens"]),(5,5,5,615))
        self.assertTrue(all(len(m)==2 for m in p.calls))
        self.assertEqual(out["approval"],"not_requested")

    def test_authorization_failure_stops_remaining_trials(self):
        from b_rule_generation_trial import run_trials
        p=Fake(ProviderFailure("GEN_ACCESS"))
        out=run_trials(p,"all_adjacent",10,5,mode="mock")
        self.assertEqual((out["validated"],out["completed_trials"],out["calls"]),(0,1,1))
        self.assertIsNone(out["total_tokens"])

"""Explicit authorized synthetic generation experiment; never run by default."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path

from campusforge.b_rule_generation import generate_candidate, ProviderFailure
from campusforge.b_rule_provider import DeepSeekRuleProvider


def run_trials(provider, scope, minutes, count, *, mode):
    if count not in (1, 5):
        raise ValueError("trial count must be 1 (availability) or 5 (cold starts)")
    request = dict(operation="read_only_check", input_version="interview.snapshot.v1",
                   target="interviewer", group_by="interviewer_id", filter=scope,
                   parameter="minimum_gap", minutes=minutes)
    trials = []
    for number in range(1, count+1):
        result = generate_candidate(request, provider, mode=mode)
        result.update(cold_start=number, completed_at=datetime.now(timezone.utc).isoformat())
        trials.append(result)
        if any(a["status"]=="provider_failed" and a["failure"] in
               ("GEN_AUTH","GEN_ACCESS","GEN_RATE_LIMIT","GEN_CONFIG") for a in result["attempts"]):
            break  # Do not repeat calls against unavailable authorization/quota.
    calls = [a for t in trials for a in t["attempts"]]
    return dict(mode=mode, requested_trials=count, completed_trials=len(trials),
                validated=sum(t["status"]=="validated" for t in trials),
                calls=len(calls), total_tokens=sum(a["usage"]["total_tokens"] for a in calls)
                if calls and all("total_tokens" in (a.get("usage") or {}) for a in calls) else None,
                trials=trials, approval="not_requested")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live",action="store_true",required=True,
                        help="explicitly invoke only after provider usage is authorized")
    parser.add_argument("--count",type=int,choices=(1,5),default=1)
    parser.add_argument("--scope",choices=("all_adjacent","room_change"),default="all_adjacent")
    parser.add_argument("--minutes",type=int,default=10)
    parser.add_argument("--out",type=Path,required=True,
                        help="new private local evidence file; do not publish raw output")
    args=parser.parse_args()
    if not 0 <= args.minutes <= 1440:
        parser.error("minutes out of range")
    # Check the chosen destination before making any provider call.
    with os.fdopen(os.open(args.out, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", encoding="utf-8") as f:
        try:
            provider=DeepSeekRuleProvider.from_env()
        except ProviderFailure as exc:
            result=dict(mode="real",requested_trials=args.count,completed_trials=0,
                        validated=0,calls=0,total_tokens=None,error=exc.code,trials=[],approval="not_requested")
        else:
            result=run_trials(provider,args.scope,args.minutes,args.count,mode="real")
        json.dump(result,f,ensure_ascii=False,indent=2)
        f.write("\n")
    print(json.dumps({k:v for k,v in result.items() if k!="trials"},ensure_ascii=False))
    return 0 if result["validated"]==args.count else 1


if __name__=="__main__":
    raise SystemExit(main())

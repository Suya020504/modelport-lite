"""Independent localhost checks of gateway SLIs, model continuity and access changes.

Uses synthetic data and ephemeral servers only. A full run takes about five
minutes. This measures an observed interval, not 30-day availability.
"""
import argparse
import json
import logging
import math
import secrets
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import httpx
from prometheus_client.parser import text_string_to_metric_families

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.gateway.config import Settings
from app.gateway.demo_seed import demo_key
from app.gateway.main import create_app
from app.gateway.store import SQLiteStore
from app.mock_llm.main import MockState
from scripts.run_live_local import _demo_model, _loopback_server
from scripts.verify_request_path import model_calls


def require(test, name):
    if not test:
        raise RuntimeError(name)


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def tally(client, root):
    body = client.get(root+"/metrics").raise_for_status().text
    values = Counter()
    for metric in text_string_to_metric_families(body):
        for sample in metric.samples:
            if sample.name == "http_requests_total" and sample.labels.get("path", "").startswith("/v1/"):
                values[sample.labels["status"]] += int(sample.value)
    return values


def p95(values):
    return sorted(values)[math.ceil(len(values)*.95)-1]


def run(seconds=300):
    logging.disable(logging.WARNING)
    secret = secrets.token_urlsafe(32)
    primary = MockState(base_latency_ms=20, jitter_ms=0, fail_rate=0)
    secondary = MockState("mock-sllm", base_latency_ms=8, jitter_ms=0, fail_rate=0, unit_price_per_1m=0.4)
    with (
        tempfile.TemporaryDirectory(prefix="suya-observation-") as folder,
        _demo_model(primary, secret) as first,
        _demo_model(secondary, secret) as second,
        httpx.Client(timeout=5, trust_env=False) as client,
    ):
        db = SQLiteStore(str(Path(folder)/"lab.sqlite3"))
        db.seed_demo()
        cfg = Settings(store_backend="sqlite", cache_enabled=False, admin_key=secret,
                       upstream_mode="mock", agent_model="deterministic",
                       mock_frontier_url=first, mock_sllm_url=second, mock_fault_token=secret)
        gateway = create_app(settings=cfg, store=db, upstream_transport=httpx.AsyncHTTPTransport(trust_env=False))
        with _loopback_server(gateway, "sla") as base:
            endpoint = base + "/v1/chat/completions"
            payload = {"model":"frontier", "prompt":"부서 공지에서 회의 일정만 정리해 주세요."}

            def ask(key):
                t = time.perf_counter()
                response = client.post(endpoint, headers={"X-API-Key": key}, json=payload)
                elapsed = round((time.perf_counter()-t)*1000, 3)
                return response.status_code, elapsed, bool(response.json().get("modelport", {}).get("fallback"))

            def calls():
                return model_calls(client, first), model_calls(client, second)

            def compare(code, key):
                start = utc()
                before = calls()
                ledger = db.get_budget("mkt")
                results = [ask(key) for _ in range(20)]
                observed = [b-a for a,b in zip(before, calls())]
                after = db.get_budget("mkt")
                require(after.reserved_usd == 0, code+" retained funds")
                return dict(case=code, start=start, end=utc(), primary=observed[0], secondary=observed[1],
                            responses=dict(Counter(str(a) for a, _, _ in results)),
                            fallbacks=sum(int(f) for _,_,f in results),
                            ledger_delta_usd=str(after.spent_usd-ledger.spent_usd))

            interval = {"scope":"local HTTP; SQLite; no cache; mock primary 20ms, secondary 8ms; 1 request per second",
                        "seconds":seconds, "targets":{"availability":.995, "p95_ms_below":500},
                        "schedule":"primary unavailable from 20% through just before 40% of the interval",
                        "started":utc()}
            old = demo_key("mkt")
            before = tally(client, base)
            samples = []
            begin = time.perf_counter()
            for i in range(seconds):
                time.sleep(max(0, begin+i-time.perf_counter()))
                primary.force_503 = seconds//5 <= i < 2*(seconds//5)
                start = round(time.perf_counter()-begin, 3)
                status, elapsed, fallback = ask(old)
                samples.append([i, start, int(primary.force_503), status, elapsed, int(fallback)])
            time.sleep(max(0, begin+seconds-time.perf_counter()))
            delta = tally(client, base)-before
            require(delta == Counter(str(x[3]) for x in samples), "client and gateway counts diverged")
            total = sum(delta.values())
            errors = sum(n for k,n in delta.items() if k.startswith("5"))
            ratio = 1-errors/total
            latency = p95([x[4] for x in samples])
            interval.update(ended=utc(), elapsed_s=round(time.perf_counter()-begin, 3),
                            http_status=dict(delta), requests=total, http_5xx=errors,
                            availability=ratio, client_p95_ms=latency, p95_rule="nearest rank, all client round trips",
                            fallback_count=sum(s[5] for s in samples),
                            availability_pass=ratio>=.995, latency_pass=latency<500,
                            columns=["n","start_s","primary_fault","http","client_ms","fallback"], samples=samples)
            print("Completed observation", total, ratio, latency, flush=True)

            # Same endpoint, payload, team and primary outage. Change only
            # whether the second mock can respond, and observe actual calls.
            primary.force_503 = secondary.force_503 = True
            both = compare("both_unavailable",old)
            secondary.force_503 = False
            one = compare("secondary_restored",old)
            primary.force_503 = False
            restored = compare("both_restored",old)
            # Same request and same key on both sides of the administrative
            # action; no other keys or external systems are involved.
            start = utc()
            result = client.post(base+"/admin/keys/mkt/rotate",headers={"X-Admin-Key":secret}).raise_for_status()
            finished = utc()
            rejected = compare("old_after_rotation",old)
            renewed = compare("new_after_rotation",result.json()["api_key"])
            checks = [both,one,restored,rejected,renewed]
            for item, (code,n,m) in zip(checks,[(502,20,20),(200,20,20),(200,20,0),(401,0,0),(200,20,0)]):
                require(item["responses"]=={str(code):20} and (item["primary"],item["secondary"])==(n,m),
                        "unexpected comparison outcome")
            return {"window": interval, "controlled_cases":checks, "rotation":{"requested":start,"completed":finished},
                    "controlled_scope":"sequential controls after window; 20 requests per case; synthetic data only"}


if __name__ == "__main__":
    options = argparse.ArgumentParser()
    options.add_argument("--quick", action="store_true", help="Five-second smoke test only")
    options.add_argument("--output", type=Path, required=True)
    args = options.parse_args()
    if args.output.exists():
        options.error("Select a new path to keep the earlier measurement.")
    data = run(5 if args.quick else 300)
    with args.output.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(data,out,indent=2)
    print("Wrote",args.output.name)

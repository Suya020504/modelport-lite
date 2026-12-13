"""Run 18 isolated HTTP cases and a balanced cache comparison.

All endpoints use ephemeral loopback ports. No external networks, user accounts,
provider keys, browser state or previous database files are required.
"""
from __future__ import annotations

import argparse
import json
import logging
import random
import statistics
import sys
import tempfile
import time
from decimal import Decimal
from pathlib import Path
from secrets import token_urlsafe

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.gateway.cache import RedisCache
from app.gateway.config import Settings
from app.gateway.demo_seed import demo_key
from app.gateway.main import create_app
from app.gateway.store import SQLiteStore
from app.mock_llm.main import MockState
from scripts.run_live_local import _LocalTTLRedisClient, _demo_model, _loopback_server
from scripts.verify_request_path import model_calls


class LabCache(_LocalTTLRedisClient):
    online = True

    def get(self, key):
        if not self.online:
            raise ConnectionError("simulated cache outage")
        return super().get(key)


def require(ok: bool, case: str):
    if not ok:
        raise AssertionError(case)


def verify():
    logging.disable(logging.INFO)
    token, admin = token_urlsafe(24), token_urlsafe(24)
    big = MockState(base_latency_ms=20, jitter_ms=0, fail_rate=0)
    small = MockState("mock-sllm", base_latency_ms=8, jitter_ms=0, fail_rate=0, unit_price_per_1m=0.4)
    cache = LabCache()
    cases = []
    with (
        tempfile.TemporaryDirectory(prefix="desk-cases-") as tmp,
        _demo_model(big, token) as a,
        _demo_model(small, token) as b,
        httpx.Client(trust_env=False, timeout=8) as client,
    ):
        db = SQLiteStore(str(Path(tmp) / "lab.sqlite3"))
        db.seed_demo({"hr": Decimal("0.000001")})
        settings = Settings(store_backend="sqlite", upstream_mode="mock", agent_model="deterministic",
                            admin_key=admin, mock_frontier_url=a, mock_sllm_url=b, mock_fault_token=token,
                            soft_budget_downgrade=False)
        app = create_app(settings=settings, store=db, cache=RedisCache(cache, breaker_s=0),
                         upstream_transport=httpx.AsyncHTTPTransport(trust_env=False))
        with _loopback_server(app, "cases") as url:
            def calls():
                return model_calls(client, a), model_calls(client, b)

            def send(team, body, key=None, idem=None):
                headers = {"X-API-Key": key or demo_key(team)}
                if idem:
                    headers["Idempotency-Key"] = idem
                return client.post(url + "/v1/chat/completions", headers=headers,
                                   json={"model": "frontier", "prompt": body})

            def run(name, team, body, code, expected, reason, *, key=None, idem=None):
                before = calls()
                budget = db.get_budget(team) if not db.simulate_outage else None
                response = send(team, body, key, idem)
                delta = [v-u for u, v in zip(before, calls())]
                data = response.json()
                result = (data["error"]["type"] if response.status_code != 200 else
                          "REPLAY" if response.headers.get("X-ModelPort-Idempotent-Replay") == "true" else
                          "FALLBACK" if data["modelport"].get("fallback") else response.headers["x-modelport-cache"])
                require((response.status_code, delta, result) == (code, expected, reason),
                        f"{name} status={response.status_code}, calls={delta}, result={result}")
                # Compare the ledger itself. A replay returns the original price in its headers.
                change = None
                if budget is not None:
                    after = db.get_budget(team)
                    require(after.reserved_usd == 0, name + " held reservation")
                    change = after.spent_usd - budget.spent_usd
                    charged = code == 200 and sum(delta) > 0
                    require((change > 0) if charged else (change == 0), name + " ledger")
                cases.append(dict(case=name, team=team, http=code, primary=delta[0], secondary=delta[1],
                                  result=result, new_usd=format(change, ".9f") if change is not None else None))
                return response

            msg = "팀 주간 회의 안내문을 요약해 줘."
            run("first", "mkt", msg, 200, [1, 0], "MISS")
            run("repeat", "mkt", msg, 200, [0, 0], "HIT")
            run("privacy", "mkt", "수신자 example@example.org", 422, [0, 0], "pii_detected")
            run("other_team", "dev", msg, 200, [1, 0], "MISS")
            run("budget", "hr", msg, 429, [0, 0], "budget_exceeded")
            require(calls() == (2, 0), "five requests")

            big.force_503 = True
            run("fallback", "fin", "가상 정산표 항목 확인", 200, [1, 1], "FALLBACK")
            small.force_503 = True
            run("unavailable", "fin", "정산 절차 요약", 502, [1, 1], "upstream_unavailable")
            big.force_503 = small.force_503 = False
            run("restored", "fin", "정산 절차 요약", 200, [1, 0], "MISS")
            cache.online = False
            run("bypass", "fin", "정산 절차 요약", 200, [1, 0], "BYPASS")
            cache.online = True
            before_db = db.get_budget("fin")
            db.simulate_outage = True
            try:
                run("db_offline", "fin", "DB 점검 중 요청", 503, [0, 0], "store_unavailable")
            finally:
                db.simulate_outage = False
            require(db.get_budget("fin") == before_db, "DB ledger changed")
            cases[-1]["new_usd"] = "0.000000000"

            for title, path, headers, code, label in (
                ("team_only", "/v1/usage/month", {"X-API-Key": demo_key("dev")}, 200, "DEPARTMENT"),
                ("admin_denied", "/v1/usage/providers", {"X-API-Key": demo_key("dev")}, 401, "DENIED"),
                ("admin_all", "/v1/usage/month", {"X-Admin-Key": admin}, 200, "FLEET"),
            ):
                before = calls()
                res = client.get(url+path, headers=headers)
                rows = res.json().get("departments", [])
                visible = sorted(r["dept_id"] for r in rows)
                want = {"team_only": ["dev"], "admin_denied": [], "admin_all": ["dev","fin","hr","mkt"]}[title]
                require(res.status_code == code and visible == want and before == calls(), title)
                cases.append(dict(case=title, http=code, result=label, primary=0, secondary=0, visible=visible))
            rotated = client.post(url+"/admin/keys/mkt/rotate", headers={"X-Admin-Key": admin})
            require(rotated.status_code == 200, "rotation")
            new_key = rotated.json()["api_key"]
            run("revoked", "mkt", msg, 401, [0, 0], "unauthorized")
            run("renewed", "mkt", msg, 200, [0, 0], "HIT", key=new_key)
            unique = "초안의 핵심을 요약해 주세요."
            tag = "test-only-client-request-001"
            first = run("submit", "dev", unique, 200, [1, 0], "MISS", idem=tag)
            retry = run("retry", "dev", unique, 200, [0, 0], "REPLAY", idem=tag)
            require(first.json() == retry.json(), "different retry response")
            run("conflict", "dev", "다른 초안의 핵심을 요약해 주세요.", 422, [0, 0],
                "idempotency_payload_mismatch", idem=tag)
            require(len(cases) == 18, "case count")

            # Both observations in a pair use identical inputs. Clear only this
            # private in-memory test double. Non-timed priming precedes each HIT.
            orders = [True, False] * 15
            random.Random(42).shuffle(orders)
            paired = []
            for index, hit_first in enumerate(orders, 1):
                body = f"주간 일정 문서 {index:02d}의 주요 변경 사항을 정리해 주세요."
                row = {"id": index, "first": "hit" if hit_first else "miss"}
                for hit in (hit_first, not hit_first):
                    cache.close()
                    if hit:
                        prime = send("dev", body)
                        require(prime.headers.get("X-ModelPort-Cache") == "MISS", "prime")
                    initial = calls()
                    t0 = time.perf_counter_ns()
                    response = send("dev", body)
                    elapsed = (time.perf_counter_ns() - t0) / 1_000_000
                    label = "hit" if hit else "miss"
                    require(response.status_code == 200 and response.headers.get("X-ModelPort-Cache") == label.upper(), label)
                    require(tuple(v-u for u,v in zip(initial,calls())) == ((0,0) if hit else (1,0)), "count")
                    row[label+"_ms"] = round(elapsed, 3)
                paired.append(row)
    diff = [p["miss_ms"]-p["hit_ms"] for p in paired]
    return {"scope":"loopback HTTP, mock, SQLite, in-memory cache, no provider traffic",
            "hr_limit_usd":"0.000001", "cases":cases,
            "paired":{"model_base_ms":20,"jitter_ms":0,"seed":42,"pairs":paired,
                      "median_miss_ms":round(statistics.median(p["miss_ms"] for p in paired),3),
                      "median_hit_ms":round(statistics.median(p["hit_ms"] for p in paired),3),
                      "median_paired_difference_ms":round(statistics.median(diff),3),
                      "hit_faster":sum(d>0 for d in diff)}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, help="Write a new JSON file instead of printing.")
    args = parser.parse_args()
    report = json.dumps(verify(), ensure_ascii=False, indent=2)
    if args.output:
        with args.output.open("x",encoding="utf8",newline="\n") as out:
            out.write(report+"\n")
    else:
        print(report)

"""Compare two client choices during the same local double fault.

The first loopback port is reserved by this test and deliberately has no listener.
This is not a Keepalived, NAT, DNS or real load-balancer failover measurement.
"""
import argparse
import json
import logging
import secrets
import socket
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.gateway.config import Settings
from app.gateway.demo_seed import demo_key
from app.gateway.main import create_app
from app.mock_llm.main import MockState
from scripts.run_live_local import _demo_model, _loopback_server
from scripts.verify_request_path import model_calls


def post(client, endpoints, message):
    """One alternate address only for connection setup failure.

    Never repeat an HTTP response, an interrupted write, or a read timeout.
    The gateway may already have processed a request in those cases.
    """
    for address in endpoints[:2]:
        try:
            return client.post(address+"/v1/chat/completions", headers={"X-API-Key":demo_key("dev")},
                               json={"model":"frontier","prompt":message})
        except (httpx.ConnectError, httpx.ConnectTimeout):
            continue
    return None


def compare():
    logging.disable(logging.WARNING)
    token = secrets.token_urlsafe(24)
    with (
        tempfile.TemporaryDirectory(prefix="edge-check-") as tmp,
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as unavailable,
        _demo_model(MockState(force_503=True, jitter_ms=0), token) as primary,
        _demo_model(MockState("mock-sllm", base_latency_ms=8, jitter_ms=0, unit_price_per_1m=.40), token) as backup,
        httpx.Client(trust_env=False,timeout=httpx.Timeout(5, connect=.4)) as client,
    ):
        unavailable.bind(("127.0.0.1",0))
        address_a = "http://127.0.0.1:"+str(unavailable.getsockname()[1])
        app = create_app(settings=Settings(store_backend="sqlite",sqlite_path=str(Path(tmp)/"test.sqlite3"),
                                          node_name="local-b",cache_enabled=False,soft_budget_downgrade=False,
                                          upstream_mode="mock",agent_model="deterministic",
                                          mock_frontier_url=primary,mock_sllm_url=backup),
                         upstream_transport=httpx.AsyncHTTPTransport(trust_env=False))
        samples=[]
        with _loopback_server(app,"second edge") as address_b:
            for pair in range(20):
                message = f"{pair+1}번 안건의 핵심 내용을 정리해 주세요."
                row = {"pair":pair+1,"order":"A first" if pair%2==0 else "AB first"}
                for alternate in ((False,True) if pair%2==0 else (True,False)):
                    endpoints = [address_a,address_b] if alternate else [address_a]
                    started = time.perf_counter()
                    res = post(client,endpoints,message)
                    elapsed = round((time.perf_counter()-started)*1000,2)
                    status = res.status_code if res is not None else None
                    if alternate:
                        if (status != 200 or not res.json()["modelport"]["fallback"]
                                or res.headers["X-ModelPort-Node"] != "local-b"):
                            raise AssertionError("alternate path failed")
                    elif res is not None:
                        raise AssertionError("first address unexpectedly served a request")
                    row["two_paths" if alternate else "fixed"] = {"http":status,"ms":elapsed}
                samples.append(row)
            counts=[model_calls(client,addr) for addr in (primary,backup)]
            if counts != [20,20]:
                raise AssertionError("unexpected number of model requests")
        return {"measured_utc":datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "scope":"loopback, no listener at A, gateway B healthy, primary returns 503, secondary available",
                "connect_timeout_s":.4, "cache_enabled":False,"concurrency":1,
                "fixed_successes":sum(p["fixed"]["http"]==200 for p in samples),
                "two_paths_successes":sum(p["two_paths"]["http"]==200 for p in samples),
                "primary_attempts":counts[0],"secondary_attempts":counts[1],
                "samples":samples}


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,required=True)
    path=parser.parse_args().output
    if path.exists():
        parser.error("Use a new result file")
    results=compare()
    with path.open("x",encoding="utf8",newline="\n") as f:
        json.dump(results,f,indent=2)
    print("fixed",results["fixed_successes"],"alternate",results["two_paths_successes"])

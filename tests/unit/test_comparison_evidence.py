"""Recalculate the submitted conclusions from numeric evidence. No live requests."""
from collections import Counter
import json
import math
from pathlib import Path

import httpx
import pytest

from scripts.compare_edge_paths import post

BASE = Path(__file__).resolve().parents[2] / "evidence"


def load(name):
    return json.loads((BASE/name).read_text(encoding="utf8"))


def test_window_metrics_and_client_records_agree():
    w = load("service_window.json")["window"]
    rows = w["samples"]
    assert w["seconds"] == len(rows) == w["requests"] == 300
    assert 300 <= w["elapsed_s"] < 301
    assert w["targets"] == {"availability": .995, "p95_ms_below":500}
    for i, row in enumerate(rows):
        seq, started, fault, code, latency, fallback = row
        assert seq == i and abs(started-i) < .1 and latency >= 0
        assert fault == fallback == int(60 <= i < 120)
    assert Counter(str(r[3]) for r in rows) == w["http_status"] == {"200":300}
    assert sum(row[5] for row in rows) == w["fallback_count"] == 60
    assert sorted(row[4] for row in rows)[math.ceil(len(rows)*.95)-1] == w["client_p95_ms"] == 49.273
    assert w["http_5xx"] == 0 and w["availability"] == 1
    assert w["latency_pass"] and w["availability_pass"]


def test_only_one_condition_changes_between_controlled_cases():
    data = load("service_window.json")
    outage, limited, full, revoked, new = data["controlled_cases"]
    assert [r["responses"] for r in (outage,limited,full,revoked,new)] == [
        {"502":20},{"200":20},{"200":20},{"401":20},{"200":20}]
    assert limited["fallbacks"] == 20 and full["fallbacks"] == 0
    assert full["end"] <= data["rotation"]["requested"] <= data["rotation"]["completed"] <= revoked["start"]
    assert revoked["primary"] == revoked["secondary"] == 0
    assert float(outage["ledger_delta_usd"]) == float(revoked["ledger_delta_usd"]) == 0
    paths = load("edge_paths.json")
    assert len(paths["samples"]) == 20
    assert sum(row["order"]=="AB first" for row in paths["samples"]) == 10
    assert all(row["fixed"]["http"] is None and row["two_paths"]["http"]==200 for row in paths["samples"])
    assert paths["primary_attempts"] == paths["secondary_attempts"] == 20


def test_only_retry_connection_setup_failure():
    calls = []
    def reply(req):
        calls.append(req.url.host)
        if req.url.host == "offline":
            raise httpx.ConnectError("no listener")
        if req.url.host == "slow":
            raise httpx.ReadTimeout("already sent")
        return httpx.Response(503)
    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        assert post(client, ["http://offline","http://second"],"demo").status_code == 503
        assert calls == ["offline","second"]
        calls.clear()
        with pytest.raises(httpx.ReadTimeout):
            post(client, ["http://slow","http://second"],"demo")
        assert calls == ["slow"]
        calls.clear()
        assert post(client, ["http://failed","http://second"],"demo").status_code == 503
        assert calls == ["failed"]


def test_two_sandboxed_mock_runs_are_not_real_cloud_measurements():
    cycles = load("terraform_mock_cycles.json")["rounds"]
    assert len(cycles)==2 and cycles[0]==cycles[1]
    one = cycles[0]
    assert one["provider"]=="mock" and one["result"]=="pass"
    assert (one["managed"],one["vms"],one["mappings"])==(11,5,8)
    assert one["test_file_progress"]==["starting","teardown","complete"]


def test_costs_and_latency_from_raw_k6_not_display_rounding():
    def stats(run):
        m = load("k6_"+run+".json")["metrics"]
        return (m["modelport_mock_cost_usd"]["values"]["avg"], m["http_req_duration"]["values"]["avg"],
                m["http_req_duration"]["values"]["p(95)"])
    b, i = stats("baseline"), stats("improved")
    assert round(100*(1-i[0]/b[0]),1)==31.0
    assert round(100*(1-i[1]/b[1]),1)==34.6
    off, on, extra = stats("fac_1app_off"),stats("fac_1app_on"),stats("fac_2app_off")
    assert round(100*(1-on[1]/off[1]),1)==29.6
    assert round(100*(1-extra[0]/off[0]),3)==.216
    assert round(off[2]-on[2],2)==5.11

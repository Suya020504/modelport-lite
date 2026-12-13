"""Recalculate recorded cloud evidence offline, without Terraform or credentials."""
import hashlib
import json
import math
import statistics
import shutil
from datetime import datetime
from pathlib import Path

import pytest

from scripts.check_rebuild import measure

ROOT = Path(__file__).resolve().parents[2]
E = ROOT / "evidence/solid_ha"


def read(name):
    return json.loads((E / name).read_text(encoding="utf8"))


def events(name):
    return [json.loads(s) for s in (E / name).read_text(encoding="utf8").splitlines()]


def test_report_matches_individual_events_and_rejects_changed_claim():
    report = (ROOT / "docs/REPORT.md").read_text(encoding="utf-8")
    assert "316초" in measure(E, report)[1]
    with pytest.raises(ValueError, match="표 28 불일치"):
        measure(E, report.replace("533.08ms", "433.08ms"))
    with pytest.raises(ValueError, match="DB 전환 시각"):
        measure(E, report.replace("8.572초", "4.470초"))


def test_changed_sample_rejected_even_when_summary_stays_the_same(tmp_path):
    for name in ("lifecycle.jsonl", "round1-progress.jsonl", "round2-progress.jsonl",
                 "round2-paths.json", "round2-preferred.json", "round2-reverse.json",
                 "round2-data_failover.json"):
        shutil.copyfile(E / name, tmp_path / name)
    preferred = read("round2-preferred.json")
    preferred["requests"][7]["ms"] = 1500
    (tmp_path / "round2-preferred.json").write_text(json.dumps(preferred), encoding="utf-8")
    with pytest.raises(ValueError, match="표 28 불일치"):
        measure(tmp_path, (ROOT / "docs/REPORT.md").read_text(encoding="utf-8"))


def test_fresh_terraform_rebuild_and_both_ready():
    lifecycle = {r["stage"]: r for r in events("lifecycle.jsonl")}
    for i in (1, 2):
        build, retire = f"build{i}", f"retire{i}"
        assert (lifecycle[build]["add"],lifecycle[build]["change"],lifecycle[build]["destroy"]) == (11,0,0)
        assert lifecycle[build]["types"]["cloudstack_instance"] == 5
        assert lifecycle[build+"-end"]["created"] == lifecycle[build+"-end"]["managed_remaining"] == 11
        assert lifecycle[f"unchanged{i}"]["exit_code"] == 0
        assert lifecycle[retire+"-end"]["removed"] == 11
        assert lifecycle[retire+"-end"]["managed_remaining"] == 0
        lines = events(f"round{i}-progress.jsonl")
        ready = [r for r in lines if r["event"]=="readyz"]
        assert [r["entry"] for r in ready] == [1,2]
        assert all(r["status"]==200 and r["tls"] and r["store"]=="PostgreSQL" for r in ready)
        check = next(r for r in lines if r["event"]=="chat_verified")
        assert check["before_count"] == 0 and check["after_count"] == 2
        assert [r["cache"] for r in check["results"]] == ["MISS","HIT","MISS"]
        assert check["results"][1]["tokens"] == 0
    end = max(datetime.fromisoformat(r["utc"]) for r in ready)
    assert [(end-datetime.fromisoformat(lifecycle[k]["utc"])).total_seconds()
            for k in ("retire1-begin","retire1-end","build2-begin")] == [358,316,304]


def test_deployed_sources_match_normalized_manifest():
    data = read("manifest.json")
    assert len(data["members"]) == 40
    assert len(data["round2_remote_sha256sum_check"]) == 5
    assert all(data["round2_remote_sha256sum_check"].values())
    for name,digest in data["members"].items():
        file = (ROOT/name).resolve()
        assert file.is_relative_to(ROOT) and file.suffix not in (".tfstate",".pem",".key",".tfvars")
        assert ".env" not in file.name
        assert hashlib.sha256(file.read_bytes().replace(b"\r\n",b"\n")).hexdigest() == digest


def test_two_paths_fresh_then_preferred_and_reversed():
    def timings(rows, median, tail):
        ordered = sorted(x["ms"] for x in rows)
        assert round(statistics.median(ordered),2)==median
        assert ordered[math.ceil(len(ordered)*0.95)-1]==tail

    for i in (1,2):
        report = read(f"round{i}-paths.json")
        items = report["observations"]
        assert report["sample_pairs"]==len(items)==20 and report["successful_fixed"]==0
        assert report["new_answers"]==report["model_calls_charged"]==20
        assert sum(o["first"]=="fixed" for o in items)==10
        assert all(r["fixed"]["status"] is None and r["fixed"]["reason"]=="ConnectTimeout" for r in items)
        assert all(r["alternate"]["status"]==200 and r["alternate"]["entries"]==[1,2]
                   and r["alternate"]["gateway"]=="edge-app-2" and r["alternate"]["model"]=="sllm"
                   and r["alternate"]["cache"]=="MISS" for r in items)
        timings([x["alternate"] for x in items],report["median_alternate_ms"],report["p95_alternate_ms"])

    pref = read("round2-preferred.json")
    assert len(pref["requests"]) == 20 and pref["requests"][0]["entries"] == [1,2]
    assert all(x["entries"]==[2] and x["status"]==200 for x in pref["requests"][1:])
    timings(pref["requests"],295.31,533.08)
    reverse = read("round2-reverse.json")
    assert [reverse["start_entry"],reverse["second_entry"]] == [8443,443]
    for label, expected in (("fresh",335.64),("keep",298.82)):
        rows = [x[label] for x in reverse["pairs"]]
        assert len(rows)==60 and rows[0]["entries"]==[1,2]
        assert all(x["entries"]==[2] for x in rows[1:])
        assert all(x["gateway"]=="edge-app-1" and x["status"]==200 and x["model"]=="sllm" for x in rows)
        assert sum(x["ms"]<500 for x in rows)==59
        timings(rows,reverse["summary"][label]["median_ms"],expected)


def test_primary_and_cache_unavailable_recovery_boundaries():
    data = read("round2-data_failover.json")
    ok = [r for r in data["attempts"] if r["status"]==200]
    assert [r["status"] for r in data["attempts"]] == [503,200,503,200,200,200]
    assert len(ok)==data["new_committed"]==data["redis_bypassed"]==4
    assert data["replayed_records"]==data["rows_sampled_before"]==5
    assert data["promote_s"]==1.598 and ok[0]["end_s"]==4.47
    assert {r["node"] for r in ok}=={"edge-app-1","edge-app-2"}
    assert {r["entry"] for r in ok}=={1,2}
    assert max(min(r["end_s"] for r in ok if r["node"]==k) for k in ("edge-app-1","edge-app-2"))==7.799
    assert max(min(r["end_s"] for r in ok if r["entry"]==k) for k in (1,2))==8.572
    assert data["readiness_after"]==503 and data["liveness_after"]==200

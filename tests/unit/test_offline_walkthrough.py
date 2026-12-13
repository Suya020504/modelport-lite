"""Check the ZIP's offline guide, the measurements it displays, and a fresh local run."""
import base64
import hashlib
import json
import os
import re
import statistics
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

from scripts.check_rebuild import measure

ROOT = Path(__file__).resolve().parents[2]
GUIDE = (ROOT / "00_먼저_열기.html").read_text(encoding="utf-8")
RECORDED = json.loads((ROOT / "evidence/casebook.json").read_text(encoding="utf-8"))


def test_offline_guide_has_no_network_dependencies_and_its_files_exist():
    assert "default-src 'none'" in GUIDE
    assert not re.search(r'<(?:script|img|iframe|video|link)\b[^>]+(?:src|href)\s*=', GUIDE, re.I)
    for kind in ("script", "style"):
        code, = re.findall(fr"<{kind}>(.*?)</{kind}>", GUIDE, re.S)
        digest = base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
        assert f"'sha256-{digest}'" in GUIDE
    for link in re.findall(r'href="([^"]+)"', GUIDE):
        part = urlsplit(link)
        if part.scheme:
            assert link == "https://github.com/Suya020504/modelport-lite"
        else:
            target = (ROOT / unquote(part.path)).resolve()
            assert target.is_relative_to(ROOT) and target.is_file(), link


def test_numbers_in_walkthrough_match_ledger_and_department_snapshot():
    decoder = json.JSONDecoder()
    sample = (ROOT / "app/gateway/static/console.html").read_text(encoding="utf-8")
    source = decoder.raw_decode(sample.split("var recordedExample = ", 1)[1])[0]
    teams = decoder.raw_decode(GUIDE.split("const depts=", 1)[1])[0]
    assert len(teams) == len(source["departments"]) == 4
    for row, actual in zip(teams, source["departments"]):
        assert all(actual[key] == value for key, value in row.items())
    assert sum(d["model_calls"] + d["cache_hits"] + d["pii_blocked"] + d["budget_blocked"]
               for d in teams) == source["submitted"] == 161
    cases = decoder.raw_decode(GUIDE.split("const observations=", 1)[1])[0]
    assert cases == RECORDED["cases"] and len(cases) == 18
    assert sum(row["primary"] + row["secondary"] for row in cases[:5]) == 2
    assert len({row["case"] for row in cases}) == 18
    for row in cases:
        assert re.search(r"\b" + row["case"] + r":\[", GUIDE)


def test_cloud_panel_uses_separate_round_two_measurements():
    records = ROOT / "evidence/solid_ha"
    result = measure(records, (ROOT / "docs/REPORT.md").read_text(encoding="utf-8"))
    elapsed = int(re.search(r"삭제 완료부터 (\d+)초", result[1])[1])
    minutes, seconds = divmod(elapsed, 60)
    panel = GUIDE.split('class="cloud"', 1)[1].split("</a>", 1)[0]
    assert f"{minutes}분 {seconds}초" in panel and "REPORT.pdf#page=30" in panel
    comparisons = json.loads((records / "round2-paths.json").read_text(encoding="utf-8"))
    fixed = sum(r["fixed"]["status"] == 200 for r in comparisons["observations"])
    rows = json.loads((records / "round2-preferred.json").read_text(encoding="utf-8"))["requests"]
    answered = [r for r in rows if r["status"] == 200]
    fast = sum(r["ms"] < 500 for r in answered)
    assert f"{fixed}건 → {len(answered)}건 성공" in panel
    assert fast == 18 and f"0.5초 안에 답한 건 {fast}건" in panel


def check_pairs(data):
    samples = data["pairs"]
    assert len(samples) == 30 and sum(d["first"] == "hit" for d in samples) == 15
    assert [r["id"] for r in samples] == list(range(1, 31))
    diffs = [r["miss_ms"]-r["hit_ms"] for r in samples]
    assert data["hit_faster"] == sum(d > 0 for d in diffs)
    assert data["median_paired_difference_ms"] == round(statistics.median(diffs), 3)
    for kind in ("hit", "miss"):
        assert data[f"median_{kind}_ms"] == round(statistics.median(d[f"{kind}_ms"] for d in samples), 3)


def test_fresh_http_cases_with_no_user_settings(tmp_path):
    # No cloud credentials, proxy, project-specific secrets or user packages inherited.
    allowed = {"SYSTEMROOT", "SYSTEMDRIVE", "PATH", "PATHEXT", "WINDIR", "COMSPEC", "LANG", "LC_ALL"}
    env = {key: val for key, val in os.environ.items() if key.upper() in allowed}
    env.update({name: str(tmp_path) for name in ("USERPROFILE", "HOME", "TEMP", "TMP", "TMPDIR")})
    out = tmp_path / "measured.json"
    subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(ROOT / "scripts/verify_casebook.py"),
                    "--output", str(out)], cwd=tmp_path, env=env, check=True, timeout=150)
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["cases"] == RECORDED["cases"]
    check_pairs(RECORDED["paired"])
    check_pairs(result["paired"])
    # Runtime varies across PCs. Never require a fixed speedup or identical timing.

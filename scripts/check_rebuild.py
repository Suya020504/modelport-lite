"""Read-only cross-check of the Solid Cloud measurements in REPORT.md, p. 30.

Run from any folder with Python 3.12+. Only the submitted text files are read.
The percentiles below use nearest rank, as in the original sequential drill.
"""
import json
from datetime import datetime
from math import ceil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def measure(directory, report):
    """Recompute from individual events, ignoring precomputed latency summaries."""
    def rows(name):
        lines = (directory / name).read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()]

    def sample(name):
        return json.loads((directory / f"round2-{name}.json").read_text(encoding="utf-8"))

    events = rows("lifecycle.jsonl")
    stages = {row["stage"]: row for row in events}
    require(len(stages) == len(events), "중복된 Terraform 단계")
    previous = None
    for run in (1, 2):
        build, retire = f"build{run}", f"retire{run}"
        created, removed = stages[build + "-end"], stages[retire + "-end"]
        require(stages[build]["types"]["cloudstack_instance"] == 5, "VM 수 불일치")
        require(created["created"] == created["managed_remaining"] == 11, "생성 수 불일치")
        require(stages[f"unchanged{run}"]["exit_code"] == 0, "재계획 확인 실패")
        require(removed["removed"] == 11 and removed["managed_remaining"] == 0, "자원 반납 누락")
        ready = [row for row in rows(f"round{run}-progress.jsonl") if row["event"] == "readyz"]
        require(sorted(r["entry"] for r in ready) == [1, 2], "두 주소의 준비 기록 필요")
        require(all(r["status"] == 200 and r["tls"] for r in ready), "HTTPS 준비 실패")
        started, applied, deleting, deleted = [
            datetime.fromisoformat(stages[name]["utc"])
            for name in (build + "-begin", build + "-end", retire + "-begin", retire + "-end")
        ]
        times = [datetime.fromisoformat(row["utc"]) for row in ready]
        require(started <= applied <= min(times) <= max(times) <= deleting <= deleted, "시각 순서 오류")
        if previous is not None:
            require(previous[1] < started, "첫 반납 이전에 재생성 시작")
            intervals = [(max(times) - ts).total_seconds() for ts in (*previous, started)]
        previous = deleting, deleted

    require(all(f"{n:g}초" in report for n in intervals), "보고서의 재구축 시간 불일치")
    lines = [
        "Terraform 관리 자원 수   0 → 11 → 0 → 11 → 0   두 번 모두 재계획 변경 0건",
        "두 주소의 준비 확인까지   삭제 시작부터 %g초 / 삭제 완료부터 %g초 / 재적용부터 %g초" % tuple(intervals),
    ]
    pairs = sample("paths")["observations"]
    reverse = sample("reverse")["pairs"]
    trials = [
        ("443만 사용", [p["fixed"] for p in pairs], 20),
        ("443 → 8443", [p["alternate"] for p in pairs], 20),
        ("443 → 8443", sample("preferred")["requests"], 20),
        ("8443 → 443", [p["fresh"] for p in reverse], 60),
        ("8443 → 443", [p["keep"] for p in reverse], 60),
    ]
    section, recovery = report.split("표 28.", 1)[1].split("### 주 DB와 Redis", 1)
    table = [[cell.strip() for cell in row.strip("|").split("|")]
             for row in section.splitlines() if row.startswith("|")][2:]
    require(len(table) == len(trials), "표 28 조건 수 불일치")
    for (path, requests, count), cells in zip(trials, table):
        require(len(requests) == count, f"{path} 표본 수 불일치")
        elapsed = sorted(row["ms"] for row in requests if row["status"] == 200)
        if not elapsed:
            require(all(row.get("reason") == "ConnectTimeout" for row in requests), "실패 원인 불일치")
            tail = "응답 없음"
        else:
            require(len(elapsed) == count and min(elapsed) > 0, f"{path} 성공 건수 또는 시간 불일치")
            tail = f"{elapsed[ceil(0.95 * count) - 1]:,.2f}ms"
        fraction = f"{len(elapsed)}/{count}"
        require(cells[0] == path and cells[2:] == [fraction, tail], f"표 28 불일치 ({path}, {cells[1]})")
        lines.append(f"{path}  {cells[1]}  {fraction}건 성공  p95 {tail}")

    data = sample("data_failover")
    attempts = sorted(data["attempts"], key=lambda row: row["end_s"])
    ok = [r for r in attempts if r["status"] == 200]
    require({r["entry"] for r in ok} == {1, 2}, "DB 쓰기 성공 기록 누락")
    require(len(ok) == data["new_committed"] == data["redis_bypassed"] == 4, "DB 장부 확인 실패")
    require(data["rows_sampled_before"] == data["replayed_records"] == 5, "기존 5건 확인 실패")
    first = ok[0]["end_s"]
    both = max(min(r["end_s"] for r in ok if r["entry"] == port) for port in (1, 2))
    retry = [r["end_s"] for r in attempts if r["status"] == 503 and r["end_s"] > first]
    require(len(retry) == 1 and retry[0] < both, "첫 성공 이후 503 기록 불일치")
    require(all(f"{value:.3f}초" in recovery for value in (data["promote_s"], first, retry[0], both)),
            "보고서의 DB 전환 시각 불일치")
    require(data["liveness_after"] == 200 and data["readiness_after"] == 503, "상태 점검 결과 불일치")
    lines.append(f"DB 첫 쓰기 {first:.3f}초 / 503 재발 {retry[0]:.3f}초 / 두 포트 성공 확인 {both:.3f}초")
    lines.append("새 쓰기 4건과 사전 복제 5건 확인. Redis 중단 중 생존 점검 200, 준비 점검 503.")
    return lines


if __name__ == "__main__":
    try:
        results = measure(ROOT / "evidence/solid_ha", (ROOT / "docs/REPORT.md").read_text(encoding="utf-8"))
    except (ValueError, OSError, KeyError, TypeError, IndexError) as exc:
        raise SystemExit(f"검산 실패  {exc}") from None
    print("학교 클라우드 실측 기록 검산 완료 · 12월 14일")
    print(*results, sep="\n")

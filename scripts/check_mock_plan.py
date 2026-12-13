"""Check Terraform test JSON from the offline five-VM plan; keep only OPA inputs."""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path


def require(ok: bool, message: str) -> None:
    if not ok:
        raise SystemExit(message)


def inspect_plan(changes: list[dict]) -> list[dict]:
    managed = [r for r in changes if r.get("mode") == "managed"]
    expected = {
        "cloudstack_instance": 5,
        "cloudstack_network": 1,
        "cloudstack_firewall": 2,
        "cloudstack_port_forward": 2,
        "cloudstack_egress_firewall": 1,
    }
    require(Counter(r["type"] for r in managed) == expected, "Unexpected resource counts")
    rules = []
    mappings = []
    for r in managed:
        kind, change = r["type"], r["change"]
        require(change["actions"] == ["create"], "Expected a plan from an empty test state")
        source = change["after"]
        # Exclude cloud-init content, credentials, user input and unrelated provider data.
        after = {}
        if kind == "cloudstack_instance":
            after = {k: source[k] for k in ("expunge", "root_disk_size")}
        elif kind == "cloudstack_port_forward":
            pairs = [(f["public_port"], f["private_port"]) for f in source["forward"]]
            mappings.extend(pairs)
            after["forward"] = [{"private_port": private} for _, private in pairs]
        elif kind in ("cloudstack_firewall", "cloudstack_egress_firewall"):
            require(bool(source.get("rule")), "Missing firewall rules")
            after["rule"] = [
                {k: v[k] for k in ("cidr_list", "protocol", "ports") if k in v}
                for v in source["rule"]
            ]
        rules.append({"address": r["address"], "type": kind, "change": {"actions": ["create"], "after": after}})

    expected_ports = [(p, 22) for p in range(2201, 2206)] + [(443, 443), (8443, 443), (3000, 3000)]
    require(sorted(mappings) == sorted(expected_ports), "Unexpected port mappings")
    return rules


def main() -> None:
    plan = None
    summary = {}
    for line in sys.stdin:
        event = json.loads(line)
        if "test_plan" in event and event.get("@testrun") == "five_vm_topology":
            require(plan is None, "Repeated topology plan")
            plan = event["test_plan"]
        if "test_summary" in event:
            summary = event["test_summary"]
    require(summary.get("status") == "pass" and summary.get("passed", 0) > 0, "Terraform test failed or did not run")
    require(plan is not None, "Missing topology plan from terraform test -verbose -json")
    changes = inspect_plan(plan["resource_changes"])
    if len(sys.argv) == 2:
        with Path(sys.argv[1]).open("x", encoding="utf-8") as output:
            json.dump({"resource_changes": changes}, output)
    print("Mock plan verified: 11 resources, 5 VMs (2/2/1), 8 port mappings. No cloud apply.")


if __name__ == "__main__":
    main()

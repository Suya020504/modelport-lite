"""Compare two independent, disposable Terraform test cycles without cloud access.

Only local provider binaries from an earlier init are used. The copied test
configuration contains a mock provider. No real backend, variables or state.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/"terraform"
FILES = ("provider.tf","main.tf","data.tf","network.tf","variables.tf","outputs.tf",
         "modules/vm/main.tf","modules/vm/variables.tf","modules/vm/outputs.tf",
         "templates/cloud-init.tftpl",".terraform.lock.hcl")
FIXTURE = ROOT/"tests/terraform/rebuild.tftest.hcl"


def cycle():
    with tempfile.TemporaryDirectory(prefix="suya-plan-") as path:
        folder = Path(path)
        for name in FILES:
            dst = folder/name
            dst.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(BASE/name,dst)
        (folder/"tests").mkdir()
        if 'mock_provider "cloudstack" {}' not in FIXTURE.read_text(encoding="utf8"):
            raise ValueError("A mock provider is required")
        shutil.copyfile(FIXTURE,folder/"tests/rebuild.tftest.hcl")
        env = {k:v for k,v in os.environ.items() if k.upper() in
               ("SYSTEMROOT","SYSTEMDRIVE","WINDIR","PATH","PATHEXT","TEMP","TMP","COMSPEC","LANG")}
        env.update(HOME=path,USERPROFILE=path,APPDATA=path,TF_IN_AUTOMATION="1",CHECKPOINT_DISABLE="1")

        def tf(*args):
            proc = subprocess.run(["terraform",*args], cwd=folder, env=env, timeout=90,
                                  stdin=subprocess.DEVNULL, capture_output=True)
            if proc.returncode:
                raise RuntimeError("Mock test stopped at " + args[0] + ". Check the locally initialized provider.")
            return proc.stdout

        version = json.loads(tf("version","-json"))["terraform_version"]
        tf("fmt","-check","-recursive")
        tf("init","-backend=false","-lockfile=readonly","-input=false",
           "-plugin-dir="+str(BASE/".terraform/providers"))
        tf("validate")
        events = [json.loads(line) for line in tf("test","-json","-verbose").splitlines() if line.strip()]
        phases = [e["test_file"]["progress"] for e in events if "test_file" in e]
        if ("teardown" not in phases or phases[-1]!="complete" or
                not any(e.get("test_summary",{}).get("status")=="pass" for e in events)):
            raise RuntimeError("Mock teardown or assertion missing")
        module, = [e["test_state"]["root_module"] for e in events if "test_state" in e]
        all_resources = [r for m in [module]+module["child_modules"]
                         for r in m["resources"] if r["mode"]=="managed"]
        names = sorted(r["address"] for r in all_resources)
        vm = [r for r in all_resources if r["type"]=="cloudstack_instance"]
        rules = sum(len(r["values"]["forward"]) for r in all_resources if r["type"]=="cloudstack_port_forward")
        if (len(names),len(vm),rules)!=(11,5,8):
            raise RuntimeError("Unexpected resource counts")
        return {"terraform":version,"provider":"mock","managed":len(names),"vms":len(vm),"mappings":rules,
                "resource_names_sha256":hashlib.sha256("\n".join(names).encode()).hexdigest(),
                "test_file_progress":phases,"result":"pass"}


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--output",type=Path,required=True)
    out=p.parse_args().output
    if out.exists():
        p.error("Use a fresh path")
    rounds=[cycle(),cycle()]
    if rounds[0]!=rounds[1]:
        raise SystemExit("The two mock configurations differed")
    with out.open("x",encoding="utf8") as stream:
        json.dump({"scope":"two isolated mock apply and teardown cycles; not real cloud provisioning",
                   "rounds":rounds},stream,indent=2)
    print("Two isolated Terraform tests passed; mock only, no real infrastructure changed.")

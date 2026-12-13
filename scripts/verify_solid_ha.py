"""Reproduce the supplemental two-round lab on one's own disposable five VMs.

Read docs/REBUILD.md first. This never creates or destroys cloud infrastructure.
A second, explicit action is required for each service interruption. The final
database drill leaves the old primary stopped. Do not run on production systems.
"""

import argparse
import concurrent.futures
import datetime
import hashlib
import io
import ipaddress
import json
import math
import os
import re
import secrets
import shlex
import ssl
import statistics
import subprocess
import sys
import tarfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.gateway.demo_seed import demo_key
from app.dual_entry import send_chat, PreferredEntry


PEERS={2201:("edge-app-1","192.168.10.10"),2202:("edge-app-2","192.168.10.11"),2203:("data-core-1","192.168.10.20"),2205:("data-core-2","192.168.10.21"),2204:("model-ops-1","192.168.10.30")}
VIP="192.168.10.100"
flags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0

class Remote:
    def __init__(self,nat,folder,identity,prefix):
        self.prefix=prefix
        if not ipaddress.IPv4Address(nat).is_private or ipaddress.ip_address(nat).is_loopback:raise ValueError('Expected a private lab NAT address')
        self.nat=nat
        self.directory=Path(folder)
        self.directory.mkdir(parents=True,exist_ok=True)
        self.key=Path(identity)
        self.checked=set()
        self.lock=threading.Lock()
    def record(self,phase,**data):
        row={"utc":datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),"event":phase,**data}
        with self.lock:
            with (self.directory/'progress.jsonl').open('a',encoding='utf-8') as f:f.write(json.dumps(row,ensure_ascii=True)+'\n')
            print(phase, data,flush=True)
    def execute(self,port,command,body=None,timeout=20,check=True):
        assert port in PEERS
        hostfile=self.directory/('hosts-'+str(port))
        args=['ssh','-T','-i',str(self.key),'-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=accept-new','-o','ConnectTimeout=6','-o','ServerAliveInterval=12','-o','ServerAliveCountMax=3','-o','UserKnownHostsFile="'+str(hostfile).replace(chr(92),'/')+'"','-p',str(port),'ubuntu@'+self.nat,command]
        r=subprocess.run(args,input=body if isinstance(body,bytes) else (body or '').encode('utf8'),capture_output=True,timeout=timeout,creationflags=flags)
        if check and r.returncode:
            err=(r.stderr+r.stdout).decode('utf-8','replace').lower()
            kinds=[name for name in ['timeout','timed out','refused','permission denied','not found','not exist','denied','no such file','not running','error','invalid','unhealthy','failed','unauthorized','could not','unavailable','no space','toomanyrequests','base backup','authentication failed','cannot','conflict','docker.io','not permitted','already exists','couldn','warning','resolution','missing','volume'] if name in err]
            self.record('operation_failed',host=PEERS[port][0],code=r.returncode,category=kinds)
            raise RuntimeError("remote stage failed on "+str(port))
        return r
    def sh(self,port,script,timeout=60):
        return self.execute(port,'bash -se',script,timeout).stdout.decode('utf-8','replace').strip()
    def verify(self,p):
        expected=PEERS[p][1]
        r=self.execute(p,"hostname; hostname -I; cloud-init status; command -v docker; nproc; true",check=False)
        rows=r.stdout.decode('utf-8','replace').splitlines()
        if len(rows)<3 or expected not in rows[1].split() or rows[0].split('.')[0] != PEERS[p][0]+'-'+self.prefix:
            return (False,[],r.returncode)
        return True,[rows[2][:35],any("/docker"in s for s in rows[3:]),rows[-1] if rows[-1].isdecimal() else None],r.returncode
    def readiness(self,wait=600):
        pending=set(PEERS)
        end=time.monotonic()+wait
        while pending:
            with concurrent.futures.ThreadPoolExecutor()as ex:
                results=list(ex.map(self.verify,sorted(pending)))
            for p,(ok,values,code) in zip(sorted(pending),results):
                if ok and values[0]in ("status: done","status: degraded") and values[1]:
                    self.checked.add(p);pending.remove(p)
                    self.record("cloud_init_ready",machine=PEERS[p][0],cpus=int(values[-1]),status=values[0])
            if not pending:break
            if time.monotonic()>end:raise RuntimeError('cloud-init not ready')
            time.sleep(6)


def payload():
    stream=io.BytesIO()
    manifest=json.loads((ROOT/"evidence/solid_ha/manifest.json").read_text(encoding="utf-8"))["members"]
    paths=list(manifest)
    with tarfile.open(fileobj=stream,mode='w:gz')as tar:
        for f in paths:
            src=ROOT/f
            if (not src.resolve().is_relative_to(ROOT.resolve()) or not src.is_file() or src.is_symlink()
                or not (f.startswith(('app/gateway/','app/mock_llm/','config/')) or f=='scripts/backup.sh' or re.fullmatch(r'docker-compose\.[a-z-]+\.yml',f))
                or any(n.startswith('.env')for n in src.parts) or src.suffix.lower() in {'.pem','.key','.crt','.db','.sqlite3','.tfvars','.tfstate'}):raise ValueError("unexpected deployment file")
            if f.startswith('app/gateway/static/') and not f.endswith('console.html'):continue
            data=src.read_bytes().replace(b'\r\n',b'\n')
            if hashlib.sha256(data).hexdigest()!=manifest[f]:raise ValueError('Deployment file changed: '+f)
            info=tarfile.TarInfo(f)
            info.size=len(data);info.mode=0o755 if f.endswith('.sh')else 0o644
            tar.addfile(info,io.BytesIO(data))
    return stream.getvalue()

def deployment(node):
    started=time.monotonic()
    cargo=payload()
    node.record("bundle",size=len(cargo),sha256=hashlib.sha256(cargo).hexdigest())
    secrets_map={k:secrets.token_hex(24)for k in ('POSTGRES_PASSWORD','PG_APP_PASSWORD','PG_MONITOR_PASSWORD','PG_REPL_PASSWORD','REDIS_PASSWORD','ADMIN_KEY','GRAFANA_ADMIN_PASSWORD','MOCK_FAULT_TOKEN')}
    secrets_map['KA_AUTH_PASS']=secrets.token_hex(4)
    shared=dict(EDGE_APP_1_IP=PEERS[2201][1],EDGE_APP_2_IP=PEERS[2202][1],DATA_CORE_IP=PEERS[2203][1],DATA_CORE_2_IP=PEERS[2205][1],MODEL_OPS_IP=PEERS[2204][1],PG_HOST=PEERS[2203][1]+','+PEERS[2205][1],REDIS_HOST=PEERS[2203][1],VIP=VIP,GATEWAY_CPU_LIMIT="1.30",GATEWAY_MEM_LIMIT="1024M",DATA_PG_CPUS="0.50",DATA_PG_MEM="768M",METER_FX='offline',CACHE_ENABLED="true",SOFT_BUDGET_DOWNGRADE="true")
    def setup(p):
        def stage(name,command,limit=650):
            common={**shared,**secrets_map,'NODE_NAME':PEERS[p][0]}
            exports=''.join("export "+k+"="+shlex.quote(v)+"\n"for k,v in common.items())
            node.record(name+"_start",machine=PEERS[p][0])
            out=node.sh(p,'set -euo pipefail\ncd /opt/modelport\numask 077\n'+exports+command,limit)
            node.record(name+"_done",machine=PEERS[p][0])
            return out
        node.execute(p,'set -e; test -d /opt/modelport; test ! -e /opt/modelport/docker-compose.edge.yml; tar -xzf - -C /opt/modelport',cargo,90)
        node.record("uploaded",machine=PEERS[p][0])
        if p==2203:
            stage('primary',"""
docker compose --env-file /dev/null -f docker-compose.data.yml up -d
for i in $(seq 1 60); do
 if docker exec modelport-data-postgres-1 pg_isready -U modelport -d modelport -h 127.0.0.1 >/dev/null 2>&1; then break; fi
 sleep 2
done
docker exec modelport-data-postgres-1 psql -U modelport -d modelport -Atc 'select count(*) from departments;' |grep -qx 4
sudo mkdir -p /var/backups/modelport
sudo chown ubuntu:ubuntu /var/backups/modelport
""")
            ready.set()
        elif p==2205:
            stage("standby_pull","docker pull postgres:16-alpine")
            if not ready.wait(timeout=720):raise RuntimeError("no primary")
            stage("replica","""
docker volume create modelport_pg_standby_data >/dev/null
export PGPASSWORD="$PG_REPL_PASSWORD"
docker run --rm --network host -e PGPASSWORD -v modelport_pg_standby_data:/var/lib/postgresql/data postgres:16-alpine sh -ec '
 test ! -e /var/lib/postgresql/data/PG_VERSION
 chown postgres:postgres /var/lib/postgresql/data
 chmod 0700 /var/lib/postgresql/data
 su-exec postgres pg_basebackup -h 192.168.10.20 -p 5432 -U modelport_repl -D /var/lib/postgresql/data -Fp -Xs -R
 chmod 0700 /var/lib/postgresql/data'
unset PGPASSWORD
docker compose --env-file /dev/null -f docker-compose.data-standby.yml up -d
for k in $(seq 1 45); do
 if docker exec modelport-data-standby-postgres-standby-1 psql -U modelport -d modelport -Atc 'SELECT status FROM pg_stat_wal_receiver;' 2>/dev/null | grep -qx streaming; then exit 0; fi
 sleep 2
done
exit 3
""")
        elif p==2204:
            stage("model_ops","""
docker compose --env-file /dev/null -f docker-compose.ops.yml build mock-frontier
docker compose --env-file /dev/null -f docker-compose.ops.yml up -d --no-build
""")
        else:
            stage("edge", """
bash config/nginx/gen-selfsigned.sh '"""+node.nat+"""' "$VIP" "$EDGE_APP_1_IP" "$EDGE_APP_2_IP"
docker compose --env-file /dev/null -f docker-compose.edge.yml -f config/edge-local-model.yml up -d --build
iface=$(ip -o route show default | awk 'NR==1 {print $5}')
test -n "$iface"
export KA_ROUTER_ID="$NODE_NAME" KA_STATE="""+("MASTER" if p==2201 else "BACKUP")+""" KA_PRIORITY="""+("110"if p==2201 else "100")+"""
export KA_INTERFACE="$iface" KA_VRID=51 KA_VIP="$VIP/32" KA_SELF_IP="""+PEERS[p][1]+""" KA_PEER_IP="""+PEERS[4403-p][1]+"""
envsubst < config/keepalived/keepalived.conf.tmpl | sudo tee /etc/keepalived/keepalived.conf >/dev/null
sudo chmod 600 /etc/keepalived/keepalived.conf
sudo systemctl enable --now keepalived
sudo systemctl restart keepalived
curl --fail --silent http://127.0.0.1:8002/healthz >/dev/null
sudo systemctl is-active --quiet keepalived
""")
    ready=threading.Event()
    with concurrent.futures.ThreadPoolExecutor(max_workers=5)as pool:
        jobs={pool.submit(setup,p):p for p in PEERS}
        failures=[]
        for task in concurrent.futures.as_completed(jobs):
            try:task.result()
            except Exception as exc:
                p=jobs[task]
                if p==2203:ready.set()
                node.record("deploy_error",machine=PEERS[p][0],reason=type(exc).__name__)
                failures.append(p)
    if failures:raise RuntimeError("deployment incomplete")
    node.record("all_deployed",seconds=round(time.monotonic()-started,2))


def client(node,port,connect=2.0):
    ssh_port=2201 if port==443 else 2202
    pem=node.sh(ssh_port,'cat /opt/modelport/config/nginx/ssl/modelport.crt')
    assert pem.startswith("-----BEGIN CERTIFICATE-----") and "PRIVATE KEY" not in pem
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cadata=pem)
    return httpx.Client(base_url="https://"+node.nat+":"+str(port),verify=ctx,trust_env=False,timeout=httpx.Timeout(10,connect=connect),
        limits=httpx.Limits(max_keepalive_connections=0))
def replication(node):
    primary=node.sh(2203,"docker exec modelport-data-postgres-1 psql -U modelport -d modelport -Atc \"SELECT count(*) FROM pg_stat_replication WHERE state='streaming';\"")
    standby=node.sh(2205,"docker exec modelport-data-standby-postgres-standby-1 psql -U modelport -d modelport -Atc \"select pg_is_in_recovery();\"")
    if primary!='1' or standby!='t':raise RuntimeError('streaming unavailable')
    return True
def ready(node):
    with client(node,443) as a,client(node,8443)as b:
        stamp=time.monotonic()
        for i,cl in enumerate((a,b),1):
            resp=cl.get('/readyz')
            if resp.status_code!=200:
                node.record('unready',index=i,status=resp.status_code)
                raise RuntimeError("readiness failed")
            body=resp.json()
            assert body['backends']=={'store':'postgresql','cache':'redis'} and body['upstream_mode']=='mock'
            assert cl.get('/').status_code==200
            node.record('readyz',entry=i,status=resp.status_code,store='PostgreSQL',cache='Redis',mode='mock',tls=True)
        assert replication(node)
        node.record('db_replica',streaming=1,standby_in_recovery=True)
        initial=a.get('/v1/usage/month',headers={'X-API-Key':demo_key('dev')})
        assert initial.status_code==200
        row=initial.json()['departments'][0]
        before=row['requests_served']
        prompt="재구축 검증용 가상 주간보고를 요약해 주세요. "+secrets.token_hex(4)
        results=[]
        for cl,team,expected in [(a,"dev","MISS"),(b,"dev","HIT"),(b,"fin","MISS")]:
            resp=cl.post('/v1/chat/completions',headers={'X-API-Key':demo_key(team)},json={'model':'frontier','prompt':prompt})
            status=resp.status_code
            result=resp.headers.get('x-modelport-cache','none')
            if status!=200 or result!=expected:
                node.record('chat_unexpected',http=status,cache=result if result in ('HIT','MISS','BYPASS')else 'other')
                raise RuntimeError("request result")
            results.append(dict(team=team,http=status,cache=result,tokens=resp.json()['usage']['total_tokens']))
        checked=b.get('/v1/usage/month',headers={'X-API-Key':demo_key('dev')}).json()['departments'][0]
        assert checked['requests_served']==before+2 and results[1]['tokens']==0
        node.record("chat_verified",before_count=before,after_count=checked['requests_served'],results=results)
        for peer in (2201,2202):
            assert node.sh(peer,"curl --fail --silent http://127.0.0.1:8002/healthz").startswith('{')
            assert node.sh(peer,"sudo systemctl is-active keepalived")=="active"
        node.record('edge_checks',local_sllm=2,keepalived_active=2)
        health=node.sh(2204,"curl -ksS --max-time 8 -o /dev/null -w '%{http_code}' https://192.168.10.100/healthz")
        assert health=='200'
        node.record('internal_vip',health=200)


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")
def vip(node,p):
    return node.sh(p,"ip -o -4 addr show | grep -Fq '192.168.10.100/' && echo owner || echo peer")=='owner'
def containers(node,p,names,status):
    cmd='docker '+status+' '+names
    if status=='stop':cmd='docker stop --time 12 '+names
    node.sh(p,cmd,timeout=88)
    expected='false' if status=='stop' else 'true'
    flags=node.sh(p,"docker inspect -f '{{.State.Running}}' "+names).splitlines()
    if flags!=[expected]*len(names.split()):raise RuntimeError('unexpected service state')
def http_trial(first,second,team,msg,alternate,nonce):
    raw=demo_key(team)
    now=time.monotonic()
    try:
        if isinstance(alternate,PreferredEntry):
            delivery=alternate.chat(team_key=raw,prompt=msg,request_id=nonce)
            res=delivery.response;attempts=list(delivery.attempts)
        elif alternate:
            delivery=send_chat(first,second,team_key=raw,prompt=msg,request_id=nonce)
            res=delivery.response;attempts=list(delivery.attempts)
        else:
            res=first.post('/v1/chat/completions',headers={'X-API-Key':raw,'Idempotency-Key':nonce},json={'model':'frontier','prompt':msg});attempts=[1]
    except (httpx.ConnectError,httpx.ConnectTimeout)as exc:
        return {'status':None,'ms':round(1000*(time.monotonic()-now),2),'reason':type(exc).__name__}
    except httpx.HTTPError as exc:
        return {'status':None,'ms':round(1000*(time.monotonic()-now),2),'reason':type(exc).__name__}
    ms=round(1000*(time.monotonic()-now),2)
    try: data=res.json()
    except ValueError:data={}
    mp=data.get('modelport',{})
    return {'status':res.status_code,'ms':ms,'entries':attempts,'gateway':res.headers.get('X-ModelPort-Node') if res.headers.get('X-ModelPort-Node') in ('edge-app-1','edge-app-2') else None,
        'fallback':mp.get("fallback"),'model':mp.get('model_used')if mp.get('model_used')in ('sllm','frontier')else None,
        'cache':res.headers.get('X-ModelPort-Cache'),'tokens':data.get('usage',{}).get('total_tokens')}
def recover(node,p,names):
    containers(node,p,names,'start')
    if p==2201:node.sh(2201,"sudo systemctl start keepalived")
    node.record("restored",machine=PEERS[p][0])
def safe_drill(node,round_id,total=20):
    assert round_id in ('round1','round2')and node.directory.name==round_id
    assert node.checked.issuperset({2201,2202,2203,2204,2205})
    nonce=secrets.token_hex(5)
    op='modelport-ops-mock-frontier-1 modelport-ops-mock-sllm-1 modelport-ops-grafana-1 modelport-ops-prometheus-1 modelport-ops-node-exporter-1'
    ed='modelport-edge-nginx-1 modelport-edge-gateway-1 modelport-edge-local-fallback-1 modelport-edge-node-exporter-1'
    with client(node,443,1.5)as a,client(node,8443,1.5)as b:
        assert a.get('/readyz').status_code==200 and b.get('/readyz').status_code==200
        assert vip(node,2201) and not vip(node,2202)
        node.record("test_goal",pairs=total,required_success=total,limitations="new requests only; HTTPS verified")
        pre=http_trial(a,b,"dev",'사내 회의 안건 테스트 '+nonce,True,'demo-start-'+nonce)
        assert pre['status']==200 and pre['model']=='frontier'
        node.record("baseline",result=pre)
        rows=[];started=stamp()
        def suspend_ops():
            containers(node,2204,op,'stop')
        def suspend_edge():
            node.sh(2201,"sudo systemctl stop keepalived")
            containers(node,2201,ed,'stop')
        try:
            with ThreadPoolExecutor()as ex:
                futures=[ex.submit(f)for f in [suspend_ops,suspend_edge]]
                for f in futures:f.result()
            node.record('fault_active',edge1_containers=4,ops_containers=5,keepalived1='stopped')
            for k in range(7):
                if vip(node,2202):break
                time.sleep(1)
            assert vip(node,2202)
            node.record('vip_during_fault',owner='edge-app-2')
            before=b.get('/v1/usage/month',headers={'X-API-Key':demo_key("dev")}).json()['departments'][0]
            for i in range(total):
                msg='사내 일정 정리 연습 '+nonce+' '+str(i+1)
                r={'pair':i+1,'first':'alternate'if i%2 else 'fixed','start':stamp()}
                for alt in ([True,False] if i%2 else [False,True]):
                    r['alternate'if alt else 'fixed']=http_trial(a,b,'dev',msg,alt,'lab-'+nonce+'-'+str(i)+'-'+str(int(alt)))
                rows.append(r)
                if i==0 or (i+1)%5==0:node.record("paired_checks",n=i+1,control=r['fixed']['status'],alt=r['alternate']['status'],secondary=r['alternate'].get('model'))
            after=b.get('/v1/usage/month',headers={'X-API-Key':demo_key("dev")}).json()['departments'][0]
            success=sum(r['alternate']['status']==200 for r in rows)
            fixed=sum(r['fixed']['status']==200 for r in rows)
            diff=after['requests_served']-before['requests_served']
            charges=after['model_calls']-before['model_calls']
            latency=sorted(r['alternate']['ms']for r in rows)
            report=dict(start_utc=started,completed_utc=stamp(),sample_pairs=total,cache="unique per pair",alternating_order=True,
                before=pre,successful_fixed=fixed,successful_alternate=success,
                observed_secondary=sum(r['alternate'].get('model')=='sllm'for r in rows),
                new_answers=diff,model_calls_charged=charges,connect_timeout_s=1.5,
                median_alternate_ms=round(statistics.median(latency),2),p95_alternate_ms=latency[math.ceil(total*.95)-1],observations=rows)
            (node.directory/'paths.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
            node.record("comparison",fixed=fixed,alternate=success,secondary=report['observed_secondary'],ledger_delta=diff,model_calls=charges,median_ms=report['median_alternate_ms'],p95_ms=report['p95_alternate_ms'])
            if round_id=='round2':
                # Same fault, separate series of new messages with the same length. A new
                # client learns the working path from its first failed connection attempt.
                stick=PreferredEntry(a,b,seconds=60)
                fast=[]
                alt_nonce=secrets.token_hex(5)
                for i in range(total):
                    msg='사내 일정 정리 연습 '+alt_nonce+' '+str(i+1)
                    fast.append(http_trial(a,b,'dev',msg,stick,'route-'+alt_nonce+'-'+str(i)))
                final=b.get('/v1/usage/month',headers={'X-API-Key':demo_key('dev')}).json()['departments'][0]
                times=sorted(r['ms']for r in fast)
                result={'status_200':sum(r['status']==200 for r in fast),'first_ms':fast[0]['ms'],
                    'using_local':sum(r.get('model')=='sllm' for r in fast),
                    'cooldown_s':60,'median_ms':round(statistics.median(times),2),'p95_ms':times[math.ceil(total*.95)-1],
                    'new_answers':final['requests_served']-after['requests_served'],
                    'model_calls':final['model_calls']-after['model_calls'],'requests':fast}
                (node.directory/'preferred.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
                node.record("preferred",**{k:v for k,v in result.items() if k!='requests'})
                assert result["status_200"]==result["model_calls"]==result["new_answers"]==result["using_local"]==total
                assert fast[0]['entries']==[1,2] and all(r['entries']==[2] for r in fast[1:])
        finally:
            with ThreadPoolExecutor()as ex:
                jobs=[ex.submit(recover,node,2204,op),ex.submit(recover,node,2201,ed)]
                for j in jobs:j.result()
        for i in range(26):
            try:
                if a.get('/readyz').status_code==200 and b.get('/readyz').status_code==200 and vip(node,2201):break
            except httpx.HTTPError:pass
            time.sleep(2)
        post=http_trial(a,b,'dev','복구 뒤 확인 '+nonce,True,'demo-after-'+nonce)
        node.record("after_fault",result=post)
        assert fixed==0 and success==total==diff==charges==report['observed_secondary']
        assert post['status']==200 and post['entries']==[1] and not post['fallback']


def reverse_drill(node):
    assert node.directory.name=='round2' and node.checked.issuperset(PEERS)
    assert replication(node)
    # Use 8443 as the starting address to verify the other direction.
    op='modelport-ops-mock-frontier-1 modelport-ops-mock-sllm-1 modelport-ops-grafana-1 modelport-ops-prometheus-1 modelport-ops-node-exporter-1'
    ed='modelport-edge-nginx-1 modelport-edge-gateway-1 modelport-edge-local-fallback-1 modelport-edge-node-exporter-1'
    def down():
        node.sh(2202,'sudo systemctl stop keepalived')
        containers(node,2202,ed,'stop')
    keep_ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    keep_ctx.load_verify_locations(cadata=node.sh(2201,'cat /opt/modelport/config/nginx/ssl/modelport.crt'))
    with (client(node,8443,1.5)as first,client(node,443,1.5)as anew,
        httpx.Client(base_url='https://'+node.nat+':443',verify=keep_ctx,trust_env=False,
        timeout=httpx.Timeout(10,connect=1.5),limits=httpx.Limits(max_connections=1,max_keepalive_connections=1))as keep):
        assert first.get('/readyz').status_code==anew.get('/readyz').status_code==200 and vip(node,2201)
        try:
            with ThreadPoolExecutor()as ex:
                jobs=[ex.submit(down),ex.submit(containers,node,2204,op,'stop')]
                for j in jobs:j.result()
            node.record('reverse_begin',entry=8443,secondary_entry=443,each=60,cooldown_s=60,
                goals={'min_success_pct':99,'p95_ms_below':500},edge2_containers=4,ops_containers=5)
            subjects={'fresh':PreferredEntry(first,anew,seconds=60),'keep':PreferredEntry(first,keep,seconds=60)}
            nonce=secrets.token_hex(5)
            rows=[]
            for i in range(60):
                r={'pair':i+1,'time':stamp(),'order':['fresh','keep']if i%2==0 else ['keep','fresh']}
                for kind in r['order']:
                    task='청구서 예시 확인 '+nonce+(' 가 ' if kind=='fresh'else ' 나 ')+str(i)
                    r[kind]=http_trial(first,keep if kind=='keep'else anew,'fin',task,subjects[kind],'verify-'+nonce+'-'+str(i)+'-'+kind)
                rows.append(r)
            agg={}
            for name in subjects:
                times=sorted(r[name]['ms'] for r in rows)
                agg[name]={'success':sum(r[name]['status']==200 for r in rows),'fallback':sum(r[name].get('fallback') is True for r in rows),'first_ms':rows[0][name]['ms'],'p95_ms':times[56],'median_ms':round(statistics.median(times),2),'max_ms':times[-1],'under500':sum(ms<500 for ms in times)}
            (node.directory/'reverse.json').write_text(json.dumps({'start_entry':8443,'second_entry':443,'summary':agg,'pairs':rows},indent=2),encoding='utf-8')
            node.record('reverse_end',summary=agg)
            assert all(agg[t]['success']==agg[t]['fallback']==60 for t in agg)
        finally:
            with ThreadPoolExecutor()as ex:
                futures=[ex.submit(containers,node,2202,ed,'start'),ex.submit(containers,node,2204,op,'start')]
                for j in futures:j.result()
            node.sh(2202,'sudo systemctl start keepalived')
            node.record('reverse_end_restored',host='edge-app-2 and model-ops-1')


def data_drill(node):
    assert node.directory.name=='round2' and node.checked.issuperset(PEERS)
    assert replication(node)
    def query(sql):
        return node.sh(2205,"docker exec modelport-data-standby-postgres-standby-1 psql -X -v ON_ERROR_STOP=1 -U modelport -d modelport -At -c "+shlex.quote(sql))
    def running():return node.sh(2203,"docker inspect -f '{{.State.Running}}' modelport-data-postgres-1 modelport-data-redis-1").splitlines()
    assert running()==['true','true']
    calls=[]
    with client(node,443)as first,client(node,8443)as second:
        sequence=secrets.token_hex(5)
        for i in range(5):
            resp=first.post('/v1/chat/completions',headers={'X-API-Key':demo_key("dev")},
                json={'model':'frontier','prompt':'복제 확인용 가상 업무 '+sequence+' '+str(i)})
            assert resp.status_code==200
            rid=resp.headers['X-Request-ID']
            assert re.fullmatch('[a-f0-9]{32}',rid)
            calls.append(rid)
        count_sql='SELECT count(DISTINCT request_id) FROM audit_logs WHERE request_id IN ('+','.join("'"+v+"'"for v in calls)+');'
        for i in range(12):
            if query(count_sql)=='5':break
            time.sleep(.5)
        assert query(count_sql)=='5'
        node.record('data_before',replicated_before=5,request_type='new chat',mode='async',standby='streaming')
        t=time.monotonic()
        node.record('data_stop_requested',services=['postgres-primary','redis'])
        containers(node,2203,'modelport-data-postgres-1 modelport-data-redis-1','stop')
        assert running()==['false','false']
        fence=time.monotonic()
        node.record('data_stopped',confirmed=True,from_stop_request_s=round(fence-t,3))
        def since():return round(time.monotonic()-fence,3)
        # Manual drill: no promotion unless both old services are confirmed stopped.
        assert query('select pg_is_in_recovery()')=='t'
        assert running()==['false','false']
        promoted=query('SELECT pg_promote(true,30)')
        assert promoted=='t'
        promote_time=since()
        node.record('replica_promoted',seconds_after_fence=promote_time)
        observed=[];written=[];each={}
        for i in range(26):
            which=(i%2)+1
            requester=first if which==1 else second
            start=since()
            try:
                resp=requester.post('/v1/chat/completions',headers={'X-API-Key':demo_key('dev')},json={'model':'frontier','prompt':'승격 뒤 정산 확인 '+sequence+' '+str(i)})
                done=since()
                row={'entry':which,'start_s':start,'end_s':done,'status':resp.status_code}
                if resp.status_code==200:
                    rid=resp.headers['X-Request-ID']
                    assert re.fullmatch('[a-f0-9]{32}',rid)
                    written.append(rid)
                    row['cache']=resp.headers.get('X-ModelPort-Cache')
                    owner=resp.headers.get('X-ModelPort-Node')
                    if owner in ('edge-app-1','edge-app-2'):
                        each[owner]=done
                        row['node']=owner
            except httpx.HTTPError as exc:
                row={'entry':which,'start_s':start,'end_s':since(),'status':None,'reason':type(exc).__name__}
            observed.append(row)
            if len(written)>=4 and len(each)==2 and len(set(r["entry"]for r in observed if r["status"]==200))==2:break
            time.sleep(.35)
        assert running()==['false','false']
        confirmed=int(query(count_sql))
        assert written
        new_rows=int(query('SELECT count(*) FROM audit_logs WHERE request_id IN ('+','.join("'"+v+"'"for v in written)+');'))
        result={'test_start':'both old services confirmed stopped','promote_s':promote_time,'first_confirmed_response_s':next(q['end_s']for q in observed if q['status']==200),
            'rows_sampled_before':5,'replayed_records':confirmed,'new_success':len(written),'new_committed':new_rows,
            'nodes_with_success':len(each),'first_recovered_entry_count':len(set(q['entry']for q in observed if q['status']==200)),
            'redis_bypassed':sum(q.get("cache")=='BYPASS'for q in observed),'readiness_after':first.get('/readyz').status_code,
            'liveness_after':first.get('/healthz').status_code,'attempts':observed}
        (node.directory/'data_failover.json').write_text(json.dumps(result,indent=2),encoding='utf8')
        node.record('data_verified',**{k:v for k,v in result.items()if k!='attempts'})
        assert confirmed==5 and new_rows==len(written) and len(each)==2

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage",choices=["deploy","ready","outage","reverse","promote"])
    p.add_argument("--directory",type=Path,required=True,help="separate initialized Terraform deployment directory")
    p.add_argument("--identity",type=Path,required=True,help="SSH identity path used by OpenSSH only")
    p.add_argument("--results",type=Path,required=True,help="private directory outside the repository")
    p.add_argument("--round",type=int,choices=[1,2],required=True)
    p.add_argument("--prefix",required=True,help="name_prefix of the five authorized VMs")
    p.add_argument("--disposable-lab",action="store_true")
    args=p.parse_args()
    if not __debug__ or not args.disposable_lab or not re.fullmatch(r"[a-zA-Z0-9-]{3,32}",args.prefix):
        p.error("Only use a dedicated disposable lab, with Python checks enabled.")
    if args.results.resolve().is_relative_to(ROOT) or args.directory.resolve().is_relative_to(ROOT):
        p.error("Keep the deployment directory and private artifacts outside the repository.")
    if args.stage in ("reverse","promote") and args.round!=2:
        p.error("Run this stage only in round two.")
    if not sys.stdin.isatty() or input("Type the disposable lab prefix to confirm this stage: ").strip()!=args.prefix:
        p.error("Local confirmation required.")
    # No credential, deployment input or raw state is read by this script.
    result=subprocess.run(["terraform","output","-raw","source_nat_ip"],cwd=args.directory,
        capture_output=True,text=True,check=True,timeout=30)
    folder=args.results.resolve()/("round"+str(args.round))
    if args.stage=="deploy" and folder.exists():
        p.error("Choose a new, empty round. Deployment is for fresh hosts only.")
    if args.stage!="deploy" and not all((folder/("hosts-"+str(k))).is_file() for k in PEERS):
        p.error("Use the same verified SSH host files as deployment.")
    node=Remote(result.stdout.strip(),folder,args.identity.resolve(),args.prefix)
    node.readiness()
    if args.stage=="deploy":
        deployment(node)
    elif args.stage=="ready":
        ready(node)
    elif args.stage=="outage":
        safe_drill(node,folder.name)
    elif args.stage=="reverse":
        reverse_drill(node)
    else:
        data_drill(node)


if __name__=="__main__":
    main()

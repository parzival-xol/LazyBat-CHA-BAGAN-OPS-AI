"""Drive the real isolated GitHub/Argo workload demo; never invent a review or CI result."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import sys
import time
import uuid
from urllib.request import urlopen
from urllib.error import HTTPError,URLError

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'starter'))
from application import Application
from adapters import BoundedHTTP
from core.saga import new_saga,plan_git_remediation
from hosted_integrations import GitHub
from real_integration_lab import credentials,REPOSITORY,BRANCH

DATABASE=ROOT/'.local/real-gitops.sqlite3'
STATE=ROOT/'.local/real-gitops.json'


def configure():
    connection=json.loads((ROOT.parent/'.tools/argocd-connection.json').read_text(encoding='utf-8'))
    os.environ['GITHUB_TOKEN']=credentials()
    os.environ['ARGOCD_TOKEN']=connection['token']
    return dict(remediation=dict(adapter='github',repository=REPOSITORY,base=BRANCH,required_checks=['check','frontend']),
        gitops=dict(endpoint=connection['endpoint'],ca_file=connection['ca_file'],application=connection['application'],
            project=connection['project'],repository='https://github.com/'+REPOSITORY,branch=BRANCH,
            resource=dict(namespace='cha-bagan-demo',resourceName='ledger-capacity',version='v1',kind='ConfigMap',group='')),
        recovery=dict(endpoint='http://127.0.0.1:18080',source='cha-bagan-real-http-demo'))


def actor():return dict(actor='parzival-xol',role='service-owner',reason='Controlled real-provider integration; preserve exact PR/revision and live recovery gates')


def prepare():
    if STATE.exists():raise ValueError('A demo incident already exists; use status or step instead of creating another PR')
    config=configure();app=Application(DATABASE,config)
    lab=json.loads((ROOT/'docs/evidence/hosted-lab.json').read_text(encoding='utf-8'))
    github=GitHub(REPOSITORY,base=BRANCH,required_checks=['check','frontend'])
    commit=github.api('/git/commits/'+lab['fault_revision'])
    change=dict(source='git',sha=lab['fault_revision'],repo=REPOSITORY,path='stack/kubernetes/demo/capacity.yaml',
        field='data.maxConnections',previous='20',current='1',at=commit['committer']['date'],
        author=commit['author']['name'],message=commit['message'])
    now=datetime.now(timezone.utc).isoformat()
    data=dict(scenario='GITOPS-E2E',window=dict(start=now,end=now),change_events=[change],
        context=dict(controllers=[dict(name='argocd',app='cha-bagan-e2e',self_heal=True,path=REPOSITORY)]))
    plan=plan_git_remediation(data,change,now=now)
    plan['patch']['base_revision']=lab['fault_revision']
    report=dict(scenario='GITOPS-E2E',state='AWAITING_APPROVAL',executed=False,window=data['window'],
        impact=dict(objective=.999,error_rate=None,reason='Live recovery probe; customer totals are read from the real HTTP workload'),
        attribution=dict(commit=change['sha'],changes=[dict(field=change['field'],previous_value='20',current_value='1')]),
        proposal={change['field']:'20'},reason='Deliberate integration fault identified from its actual Git diff; not an attribution-accuracy benchmark',
        attribution_source='controlled_git_fault_provenance',audit_trail=[],git_saga=new_saga(plan,'real-gitops-capacity-v1'))
    with app.store.transaction() as db:
        rid=db.execute('INSERT INTO reports(body) VALUES(?)',('{}',)).lastrowid
        report['report_id']=rid
        db.execute('INSERT INTO observations VALUES(?,?,?)',(rid,json.dumps(data),json.dumps(app.config)))
        db.execute('INSERT INTO settings VALUES(?,?)',(f'controls:{rid}',json.dumps(dict(level='L2'))))
        app.store.save(db,report,'controlled_live_integration_created',dict(source='real-git-diff',fault_revision=change['sha']))
    STATE.write_text(json.dumps(dict(report_id=rid),indent=2),encoding='utf-8')
    app.command(rid,'open-pr',actor(),'real-gitops-open-v1');app.work_once()
    return status(app,rid)


def status(app=None,rid=None):
    if app is None:app=Application(DATABASE,configure())
    rid=rid or json.loads(STATE.read_text())['report_id'];report=app.get(rid);saga=report['git_saga']
    value=dict(report_id=rid,state=report['state'],saga_status=saga['status'],plan_digest=saga['plan_digest'],
        revision=saga.get('revision'),deployed_revision=saga.get('deployed_revision'),provider=saga.get('provider'),
        observation=report.get('provider_observation'),verification=report.get('git_verification'))
    (ROOT/'docs/evidence/real-provider-run.json').write_text(json.dumps(dict(at=datetime.now(timezone.utc).isoformat(),
        scope='Real isolated provider/controller/HTTP workload; attribution seeded from deliberate Git fault, no production customer recovery claim',**value),indent=2)+'\n',encoding='utf-8')
    return value


def step():
    app=Application(DATABASE,configure());rid=json.loads(STATE.read_text())['report_id'];report=app.get(rid)
    app.command(rid,'observe-git',dict(actor(),expected_git_plan_digest=report['git_saga']['plan_digest']),'observe-'+uuid.uuid4().hex)
    app.work_once()
    return status(app,rid)


def approve():
    config=configure();app=Application(DATABASE,config);rid=json.loads(STATE.read_text())['report_id'];report=app.get(rid);saga=report['git_saga']
    if saga['status']!='AWAITING_APPROVAL':raise ValueError('Only a pending exact plan may receive operator approval')
    client=GitHub(REPOSITORY,base=BRANCH,required_checks=['check','frontend'],approval_mode='application_status')
    receipt=client.record_application_approval(saga['provider']['pr_number'],saga['revision'],saga['plan_digest'])
    verified=client.approval(saga['provider']['pr_number'],saga['revision'],saga['plan_digest'])
    with app.store.transaction() as db:
        stored=json.loads(db.execute('SELECT config FROM observations WHERE report_id=?',(rid,)).fetchone()[0])
        stored['remediation']['approval_mode']='application_status'
        db.execute('UPDATE observations SET config=? WHERE report_id=?',(json.dumps(stored),rid))
        app.store.save(db,report,'explicit_operator_approval_recorded',dict(receipt=receipt,principal=verified,
            reason='User explicitly approved the reviewed restoration in chat; authenticated GitHub status records that application decision'))
        # Backfill the already-observed PR publication into the subsequently added reservation ledger.
        db.execute('INSERT OR IGNORE INTO provider_actions VALUES(?,?,?,?,?,?)',
            ('hosted:'+saga['key']+':open_pr',rid,'open_pr',saga['plan_digest'],'accepted',app.store.now()))
    return status(app,rid)


def traffic(seconds):
    end=time.monotonic()+seconds
    def client(_):
        counts={}
        while time.monotonic()<end:
            try:
                with urlopen('http://127.0.0.1:18080/work',timeout=5) as response:code=response.status;response.read()
            except HTTPError as error:code=error.code;error.close()
            except (OSError,URLError):code='transport-error'
            counts[str(code)]=counts.get(str(code),0)+1
            time.sleep(.1)
        return counts
    with ThreadPoolExecutor(8) as pool:results=list(pool.map(client,range(8)))
    value={}
    for result in results:
        for code,count in result.items():value[code]=value.get(code,0)+count
    return dict(duration_seconds=seconds,actual_http_results=value)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase',choices=['prepare','status','step','approve','traffic','close'])
    parser.add_argument('--seconds',type=int,default=900)
    args=parser.parse_args();DATABASE.parent.mkdir(exist_ok=True)
    if args.phase=='prepare':result=prepare()
    elif args.phase=='step':result=step()
    elif args.phase=='approve':result=approve()
    elif args.phase=='traffic':result=traffic(args.seconds)
    elif args.phase=='close':
        app=Application(DATABASE,configure());rid=json.loads(STATE.read_text())['report_id']
        app.command(rid,'close',actor(),'real-gitops-close-v1');result=status(app,rid)
    else:result=status()
    print(json.dumps(result,indent=2),flush=True)

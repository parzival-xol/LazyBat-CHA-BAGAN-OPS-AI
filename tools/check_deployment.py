"""Assert the live two-instance deployment contract; --chaos briefly kills API A and worker."""
import argparse
from datetime import datetime,timezone
import json
from pathlib import Path
import subprocess
import time
from urllib.error import URLError,HTTPError
from urllib.request import Request,urlopen
import uuid


def request(endpoint,path,body=None,key=None):
    headers={'Content-Type':'application/json'}
    if key:headers['Idempotency-Key']=key
    req=Request(endpoint+path,data=json.dumps(body).encode() if body is not None else None,headers=headers)
    with urlopen(req,timeout=8) as response:return json.load(response)


def check(endpoint,chaos=False):
    started=time.monotonic()
    result=dict(at=datetime.now(timezone.utc).isoformat(),endpoint=endpoint,chaos=chaos)
    identities={request(endpoint,'/healthz')['instance'] for _ in range(8)}
    assert len(identities)>=2, f'Expected two serving API instances, got {identities}'
    assert request(endpoint,'/readyz')['status']=='ready'
    result['instances']=sorted(identities)
    incident=request(endpoint,'/incidents',dict(scenario='F'))
    rid=incident['report_id']
    payload=dict(actor='deployment-reviewer',role='team-lead',reason='Controlled deployment proof')
    token=uuid.uuid4().hex
    request(endpoint,f'/incidents/{rid}/approve',dict(payload,expected_plan_digest=incident['plan_digest']),token+'-approve')
    stopped=[]
    try:
        if chaos:
            subprocess.run(['docker','kill','stack-worker-1'],check=True,capture_output=True)
            stopped.append('stack-worker-1')
        queued=request(endpoint,f'/incidents/{rid}/execute',payload,token+'-execute')
        if chaos:
            assert not request(endpoint,f'/incidents/{rid}')['executed']
            subprocess.run(['docker','kill','stack-api-a-1'],check=True,capture_output=True)
            stopped.append('stack-api-a-1')
            failover=time.monotonic()
            assert request(endpoint,f'/incidents/{rid}')['report_id']==rid
            result['failover_seconds']=time.monotonic()-failover
            assert result['failover_seconds']<5
        replay=request(endpoint,f'/incidents/{rid}/execute',payload,token+'-execute')
        assert replay==queued,'Replay changed its original command result'
        if chaos:
            subprocess.run(['docker','start','stack-worker-1'],check=True,capture_output=True)
            stopped.remove('stack-worker-1')
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            report=request(endpoint,f'/incidents/{rid}')
            if report['executed']:break
            time.sleep(.25)
        assert report['executed'],report.get('dispatch')
        assert request(endpoint,f'/incidents/{rid}/effects')['count']==1
        history=request(endpoint,f'/incidents/{rid}/history')
        assert any(e['kind']=='command_replayed' for e in history)
        assert request(endpoint,f'/incidents/{rid}/replay')==report
        result.update(report_id=rid,executed=True,effect_count=1,replay_recorded=True,
                      event_rebuild_matches=True,duration_seconds=time.monotonic()-started)
        return result
    finally:
        for container in stopped:subprocess.run(['docker','start',container],check=True,capture_output=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--endpoint',default='http://127.0.0.1:8088')
    parser.add_argument('--chaos',action='store_true')
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    result=check(args.endpoint,args.chaos)
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))

"""Controlled local chaos: kill worker, Collector and LLM during open incidents, then restore."""
from datetime import datetime,timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
import time
from urllib.error import HTTPError
import uuid

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'starter'))
from application import Application
from check_deployment import request


def check(endpoint='http://127.0.0.1:8088'):
    token=uuid.uuid4().hex
    payload=dict(actor='resilience-reviewer',role='team-lead',reason='Controlled local failure injection')
    result=dict(at=datetime.now(timezone.utc).isoformat(),injected_conditions=['page_burn','controller_reverted'],
                killed_components=['worker','otel-collector','ollama'])
    created=request(endpoint,'/incidents',dict(scenario='F'));rid=created['report_id']
    request(endpoint,f'/incidents/{rid}/approve',dict(payload,expected_plan_digest=created['plan_digest']),token+'-approve')
    stopped=[]
    with tempfile.TemporaryDirectory() as folder:
        model=Application(str(Path(folder)/'model.db'),dict(reasoning=dict(adapter='llm',llm=dict(
            endpoint='http://localhost:11434',model='qwen2.5:0.5b',timeout_seconds=30,retries=0))))
        initial=model.create('F');mid=initial['report_id'];errors=[]
        model.command(mid,'run-agent',payload,'model-agent')
        def work():
            try:model.work_once()
            except Exception as error:errors.append(str(error))
        thread=Thread(target=work);thread.start()
        try:
            deadline=time.monotonic()+15
            while time.monotonic()<deadline:
                trajectory=model.get(mid).get('agent',{}).get('trajectory',[])
                if len(trajectory)>=5:break
                time.sleep(.05)
            assert len(trajectory)>=5,'Model agent did not reach its reasoning stage'
            for name in ('stack-worker-1','stack-otel-collector-1','stack-ollama-1'):
                subprocess.run(['docker','kill',name],check=True,capture_output=True);stopped.append(name)
            queued=request(endpoint,f'/incidents/{rid}/execute',payload,token+'-execute')
            assert not request(endpoint,f'/incidents/{rid}')['executed']
            observation=dict(observation_id=token+'-fire',observed_at=datetime.now(timezone.utc).isoformat(),
                source='controlled-resilience-injection',injected=True,evidence=['Injected paired burn and controller reversion; worker and Collector actually stopped'],
                page_burn=True,controller_reverted=True,backend_available=True,llm_available=False)
            request(endpoint,'/platform/observations',dict(payload,observation=observation))
            deadline=time.monotonic()+40
            while time.monotonic()<deadline:
                status=request(endpoint,'/platform')
                if all(a['firing'] for a in status['alerts'].values()) and 'collector' in status['unavailable']:break
                time.sleep(.25)
            assert all(a['firing'] for a in status['alerts'].values()),status
            assert status['deadman']['firing'],status
            assert 'collector' in status['unavailable'],status
            result['firing']=status
            assert request(endpoint,'/healthz')['status']=='healthy'
            thread.join(35);assert not thread.is_alive() and not errors,errors
            failed=model.get(mid)
            assert failed['reasoning']['status']=='NEEDS_REVIEW' and not failed['executed'],failed.get('reasoning')
            assert failed['attribution']==initial['attribution']
            result['model_failure']=dict(status=failed['reasoning']['status'],failure=failed['reasoning']['failure'],input_preserved=True,executed=False)
        finally:
            for name in stopped:subprocess.run(['docker','start',name],check=True,capture_output=True)
            thread.join(35)
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            current=request(endpoint,f'/incidents/{rid}')
            if current['executed']:break
            time.sleep(.25)
        assert current['executed'],current.get('dispatch')
        request(endpoint,f'/incidents/{rid}/execute',payload,token+'-execute')
        assert request(endpoint,f'/incidents/{rid}/effects')['count']==1
        clear=dict(observation,observation_id=token+'-clear',observed_at=datetime.now(timezone.utc).isoformat(),
                   page_burn=False,controller_reverted=False,llm_available=True,evidence=['Controlled incident signals cleared after all three components restarted'])
        request(endpoint,'/platform/observations',dict(payload,observation=clear))
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            status=request(endpoint,'/platform')
            if not any(a['firing'] for a in status['alerts'].values()) and 'collector' not in status['unavailable']:break
            time.sleep(.25)
        assert not any(a['firing'] for a in status['alerts'].values()),status
        result.update(cleared=status,report_id=rid,effect_count=1,replay_safe=True)
        return result


if __name__=='__main__':
    result=check()
    target=Path(__file__).resolve().parents[1]/'docs/evidence/resilience.json'
    target.parent.mkdir(parents=True,exist_ok=True);target.write_text(json.dumps(result,indent=2))
    print(json.dumps(dict(report_id=result['report_id'],effect_count=result['effect_count'],
                         all_alerts_fired=True,all_alerts_cleared=True,model_failure=result['model_failure']),indent=2))

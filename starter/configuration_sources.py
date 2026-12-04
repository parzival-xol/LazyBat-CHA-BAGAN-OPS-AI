"""Resolve changed keys against a flagd definition and Kubernetes ConfigMap resource."""
import json
import re
import subprocess
from pathlib import Path
from adapters import AdapterError, BoundedHTTP


def discover(data, report, config):
    settings = config.get('configuration_sources', {})
    fixture = (not settings and data.get('context', {}).get('configuration_snapshot')
               and not any(s.get('adapter')=='live' for s in config.get('telemetry', {}).values() if isinstance(s,dict)))
    if not settings and not fixture:
        return
    directory = Path(__file__).resolve().parents[1] / 'fixtures' / 'sources'
    results = []
    for candidate in report.get('candidates', []):
        event = candidate['change']
        if candidate['assessment']=='ruled_out':
            continue
        source = event.get('source')
        if source=='feature_flag' and event.get('provider')=='flagd':
            name = event['flag']
            path = directory/'flagd.json' if fixture else settings.get('flagd_file')
            locator = 'fixture:sources/flagd.json' if fixture else str(path)
            def retrieve():
                if not path: raise ValueError('flagd_file is required')
                return json.loads(Path(path).read_text(encoding='utf-8'))['flags'][name]
        elif source=='k8s_audit' and event.get('verb') in ('patch','update','create') and event.get('resource','').startswith('configmap/'):
            name = event['resource'].split('/',1)[1]
            namespace = event.get('namespace') or ('ledger' if fixture else settings.get('namespace'))
            if not all(isinstance(v,str) and re.fullmatch(r'[a-z0-9][a-z0-9.-]{0,252}',v) and '..' not in v for v in (name,namespace)):
                results.append(dict(source=source, name=name, status='unavailable', reason='Invalid or missing resource name or namespace'))
                continue
            api_path = f'/api/v1/namespaces/{namespace}/configmaps/{name}'
            endpoint = settings.get('kubernetes_endpoint')
            kubeconfig = settings.get('kubeconfig')
            locator = 'fixture:sources/'+name+'.json' if fixture else (endpoint or 'kubernetes:')+api_path
            def retrieve():
                if fixture: resource = json.loads((directory/(name+'.json')).read_text(encoding='utf-8'))
                elif endpoint: resource = BoundedHTTP(endpoint).request(api_path)
                elif kubeconfig:
                    response=subprocess.run(['kubectl','--kubeconfig',str(kubeconfig),'--request-timeout=5s',
                                             'get','--raw',api_path],capture_output=True,check=True,timeout=8)
                    resource=json.loads(response.stdout)
                else: raise ValueError('kubernetes_endpoint or kubeconfig is required')
                meta = resource['metadata']
                if resource.get('kind')!='ConfigMap' or (meta['name'],meta['namespace'])!=(name,namespace):
                    raise ValueError('ConfigMap identity mismatch')
                return dict(resourceVersion=meta['resourceVersion'], data=resource.get('data',{}))
        else:
            continue
        record = dict(source=source, name=name, locator=locator, mode='fixture snapshot' if fixture else 'direct',
                      change_id=candidate['id'])
        try:
            record.update(status='retrieved', value=retrieve())
        except (AdapterError, OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as error:
            record.update(status='unavailable', reason=str(error))
        results.append(record)
        candidate['source_read']=record
    report['source_reads']=results

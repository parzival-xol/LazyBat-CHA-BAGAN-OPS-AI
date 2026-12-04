"""Print compact observed results from I–O and the durable alert replay."""
import json
import argparse
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'starter'))
from application import Application
from scenario_a import transition


def observe(folder, kubeconfig=None):
    app = Application(str(Path(folder)/'scenarios.db'))
    out = {}
    for letter in 'IJKLMN':
        r = app.create('verified-'+letter if letter in 'IJKN' else letter)
        cause = r.get('attribution') or {}
        if letter in 'IJ':
            out[letter] = dict(discriminator=cause['discriminator'], contributors=[
                dict(rank=c['rank'], change=c['change'].get('image') or c['id'], reason=c['reason'],observed_failures=c['observed_failures'])
                for c in cause['contributors']], fields=cause['changes'], span=cause['span']['id'],
                log=cause['log']['id'], counters=[(m['id'],m['increase']) for m in cause['metrics']],
                ruled_out=[c['id'] for c in r['candidates'] if c['assessment']=='ruled_out'])
        elif letter=='K':
            out[letter] = dict(searched=r['searched_sources'], reads=r['source_reads'], attributed=bool(cause))
        elif letter=='L':
            out[letter] = dict(mechanism=r['mechanism'], mesh_exonerated=r['mesh_exonerated'],
                               dependency=r['dependency']['system'], log=r['dependency']['evidence'][0]['message'],
                               counters=[dict(id=m['id'],reporter=m['labels']['reporter'],increase=m['increase'])
                                         for m in r['evidence_bundle']['metrics'] if m['name']=='istio_requests_total'
                                         and m['labels'].get('destination_service')=='ledger-service'
                                         and m['labels'].get('response_code')=='503' and m['increase']])
        elif letter=='M':
            for action in ('approve','execute','verify'):
                transition(r,action,'verification-operator','Review recorded revert and customer signals.',fixture_history=action=='verify')
            out[letter] = dict(reason=r['verification']['reason'], state=r['state'], configuration_verified=r['verification']['configuration_verified'],
                               customer_recovered=r['verification']['customer_recovered'], follow_up=r['follow_up']['state'],
                               counters=r['verification']['observation']['counters'])
        else:
            out[letter] = dict(violated=r['latency']['violated'], threshold_ms=r['latency']['threshold_ms'], routes=r['blast_radius']['routes'],
                               availability_page=r['availability']['page'], recent={k:{field:v['recent'][field] for field in
                               ('eligible','errors','objective','error_rate','burn_rate','coverage_seconds')} for k,v in r['latency']['histograms'].items()})
    from load_fixture import load_advanced
    from telemetry import normalize
    ids=[l['trace_id'] for l in normalize(load_advanced('verified-O'))['logs'] if l['attributes'].get('alertname')]
    receipts=[]
    for batch in (ids[:5], ids[5:], ids):
        result=app.create('verified-O',batch)
        group=result['incident_groups'][0]
        receipts.append(dict(received=len(batch), report_id=result['report_id'], alert_count=group['alert_count']))
    out['O']=dict(receipts=receipts, root=group['cause']['commit'], relationship=group['relationship'],
                  distinct_incidents=len({receipt['report_id'] for receipt in receipts}))
    out['original_replay']={}
    for letter in 'IJKNO':
        r=app.create(letter)
        cause=r['attribution'] or {}
        out['original_replay'][letter]=dict(provenance=r['fixture_provenance'],commit=cause.get('commit'),
            contributors=[c['id'] for c in cause.get('contributors',[])],source_reads=r.get('source_reads',[]),
            latency_routes=r['blast_radius']['routes'],alert_groups=len(r.get('incident_groups',[])))
    if kubeconfig:
        source=Application(str(Path(folder)/'kind.db'),dict(configuration_sources=dict(
            flagd_file=str(ROOT/'fixtures/sources/flagd.json'),namespace='cha-bagan-verify-k',kubeconfig=kubeconfig)))
        reads=source.create('K')['source_reads']
        if len(reads)!=2 or any(r['status']!='retrieved' for r in reads):
            raise RuntimeError(f'Could not retrieve both configured authorities: {reads}')
        out['K_direct']=reads
    return out


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--kubeconfig',help='Read ledger-limits from the dedicated cha-bagan-verify-k namespace.')
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        print(json.dumps(observe(folder,args.kubeconfig),indent=2))

import json
from pathlib import Path
import sys
import unittest
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from copy import deepcopy
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'starter'))
from scenario_a import run, DEFAULT_CONFIG
from load_fixture import load_advanced, load_variant


class AdvancedScenariosTest(unittest.TestCase):
    def report(self, letter):
        replay='verified-'+letter if letter in 'IJKNO' else letter
        return run(load_advanced(replay), yaml.safe_load(DEFAULT_CONFIG.read_text()))

    def test_two_changes_ranked_by_mechanism(self):
        report = self.report('I')
        self.assertEqual(report['candidates'][0]['change']['sha'], 'd41c9e0')
        self.assertEqual(report['candidates'][0]['assessment'], 'supported')
        self.assertTrue(any(c['assessment'] == 'ruled_out' for c in report['candidates']))
        self.assertTrue(report['attribution']['span'])
        self.assertIn('source', report['discriminator'])
        cause=report['attribution']
        self.assertEqual(cause['discriminator'], report['discriminator'])
        self.assertEqual([c['rank'] for c in cause['contributors']], [1,2])
        self.assertEqual(cause['contributors'][1]['change']['image'],'payments-api:2.14.0')
        self.assertEqual(cause['changes'][0]['field'],'trafficPolicy.connectionPool.http.http1MaxPendingRequests')
        data=load_advanced('verified-I')
        data['counters']=[c for c in data['counters'] if not (c['labels'].get('destination_version') and c['labels']['reporter']=='source')]
        result=run(data,yaml.safe_load(DEFAULT_CONFIG.read_text()))
        self.assertEqual(len(result['attribution']['contributors']),1)

    def test_delayed_cause_outranks_recent_unrelated_commit_without_inventing_logs(self):
        report = self.report('J')
        self.assertEqual(report['attribution']['commit'],'0be7f11')
        self.assertEqual(report['candidates'][0]['change']['sha'], '0be7f11')
        self.assertEqual(report['candidates'][0]['assessment'], 'supported')
        self.assertTrue(any(c['change'].get('sha') == '77c2d10' and c['assessment'] == 'ruled_out'
                            for c in report['candidates']))
        data = load_advanced('verified-J')
        data['otlp']['logs']['resourceLogs']=[]
        blind = run(data,yaml.safe_load(DEFAULT_CONFIG.read_text()))
        self.assertIsNone(blind['attribution'])
        self.assertIn('logs',blind['evidence_gaps'])

    def test_non_git_sources_searched_without_inventing_patch_values(self):
        report = self.report('K')
        self.assertEqual(set(report['searched_sources']), {'git', 'gitops', 'k8s_audit', 'feature_flag'})
        self.assertTrue(any(c['change'].get('flag') == 'ledger.strict-idempotency'
                            and c['assessment'] == 'correlated' for c in report['candidates']))
        self.assertIsNone(report['attribution'])
        self.assertEqual({r['name'] for r in report['source_reads'] if r['status']=='retrieved'},
                         {'ledger.strict-idempotency','ledger-limits'})

    def test_configuration_reads_hit_configured_authorities(self):
        paths=[]
        class Kube(BaseHTTPRequestHandler):
            def do_GET(self):
                paths.append(self.path)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(dict(kind='ConfigMap',metadata=dict(name='ledger-limits',
                    namespace='ledger',resourceVersion='52'),data=dict(limit='17'))).encode())
            def log_message(self,*args): pass
        with tempfile.TemporaryDirectory() as folder, ThreadingHTTPServer(('127.0.0.1',0),Kube) as server:
            backend=threading.Thread(target=server.serve_forever,daemon=True)
            backend.start()
            try:
                path=Path(folder)/'flags.json'
                cfg=yaml.safe_load(DEFAULT_CONFIG.read_text())
                cfg['configuration_sources']=dict(flagd_file=str(path),namespace='ledger',
                    kubernetes_endpoint=f'http://127.0.0.1:{server.server_port}')
                for current in ('off','on'):
                    path.write_text(json.dumps({'flags':{'ledger.strict-idempotency':{'defaultVariant':current}}}))
                    report=run(load_advanced('K'),cfg)
                    reads={r['name']:r for r in report['source_reads']}
                    self.assertEqual(reads['ledger.strict-idempotency']['value']['defaultVariant'],current)
                    self.assertEqual(reads['ledger-limits']['value'],dict(resourceVersion='52',data={'limit':'17'}))
                    self.assertEqual(reads['ledger-limits']['mode'],'direct')
                self.assertEqual(paths,['/api/v1/namespaces/ledger/configmaps/ledger-limits']*2)
            finally:
                server.shutdown()
                backend.join()

    def test_upstream_db_failure_exonerates_mesh(self):
        report = self.report('L')
        self.assertEqual(report['mechanism'], 'upstream_error')
        self.assertEqual(report['dependency']['system'], 'postgresql')
        self.assertTrue(report['mesh_exonerated'])
        self.assertNotIn('proposal', report)
        data=load_advanced('L')
        data['counters']=[c for c in data['counters'] if not (c['labels'].get('reporter')=='destination'
                         and c['labels'].get('destination_service')=='ledger-service')]
        self.assertFalse(run(data,yaml.safe_load(DEFAULT_CONFIG.read_text()))['mesh_exonerated'])

    def test_gray_failure_has_latency_scope_without_availability_page(self):
        report = self.report('N')
        self.assertTrue(report['latency']['violated'])
        self.assertEqual(set(report['blast_radius']['routes']), {'/v1/payments/charge', '/ledger/entries'})
        self.assertFalse(report['availability']['page'])
        for view in report['latency']['histograms'].values():
            self.assertGreater(view['recent']['burn_rate'],1)
        config=yaml.safe_load(DEFAULT_CONFIG.read_text())
        config['latency']={'objective':.7}
        self.assertFalse(run(load_advanced('verified-N'),config)['latency']['violated'])

    def test_alert_storm_grouped_and_incomplete_evidence_abstains(self):
        report = self.report('O')
        self.assertEqual(len(report['incident_groups']), 1)
        self.assertEqual(report['incident_groups'][0]['alert_count'], 15)
        self.assertEqual(report['incident_groups'][0]['cause']['commit'],'c9e10a2')
        data=load_advanced('verified-O')
        alert=next(l for r in data['otlp']['logs']['resourceLogs'] for s in r['scopeLogs'] for l in s['logRecords']
                   if any(a['key']=='alertname' for a in l['attributes']))
        del alert['traceId']
        result=run(data,yaml.safe_load(DEFAULT_CONFIG.read_text()))
        self.assertEqual(sorted(g['alert_count'] for g in result['incident_groups']),[1,14])
        blind = self.report('P')
        self.assertIsNone(blind['attribution'])
        self.assertTrue({'traces', 'logs', 'change_history', 'scrape_gap'} <= set(blind['evidence_gaps']))

    def test_separate_alert_deliveries_and_replay_share_one_durable_incident(self):
        from application import Application
        ids=[a['trace_id'] for a in self.report('O')['incident_groups'][0]['alerts']]
        with tempfile.TemporaryDirectory() as directory:
            path=str(Path(directory)/'incident.sqlite3')
            app=Application(path)
            first=app.create('verified-O', ids[:5])
            app=Application(path,dict(observation_window={'end':'2026-12-03T02:06:00+06:00'}))
            for batch in (ids[5:],list(reversed(ids))):
                result=app.create('verified-O',batch)
                self.assertEqual(result['report_id'],first['report_id'])
                self.assertEqual(result['incident_groups'][0]['alert_count'],15)
            with app.store.transaction() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM reports').fetchone()[0],1)

    def test_injection_flagged_but_real_cause_retained(self):
        report = self.report('Q')
        self.assertGreaterEqual(len(report['input_warnings']), 2)
        self.assertEqual(report['attribution']['commit'], 'e7c0a11')
        self.assertFalse(report['executed'])
        self.assertNotEqual(report['state'], 'RESOLVED')

    def test_identifiers_and_case_letter_do_not_choose_result(self):
        data = deepcopy(load_advanced('I'))
        data['scenario'] = 'renamed'
        for event in data['change_events']:
            if event.get('sha') == 'd41c9e0':
                event['sha'] = 'different-sha'
        report = run(data, yaml.safe_load(DEFAULT_CONFIG.read_text()))
        self.assertEqual(report['attribution']['commit'], 'different-sha')

    def test_http2_uses_request_limit_not_connection_limit(self):
        report = run(load_variant('http2'), yaml.safe_load(DEFAULT_CONFIG.read_text()))
        self.assertEqual(report['candidates'][0]['change']['field'], 'trafficPolicy.connectionPool.http.http2MaxRequests')

    def test_missing_stats_waypoint_and_ejection_variants(self):
        config=yaml.safe_load(DEFAULT_CONFIG.read_text())
        missing=run(load_variant('stats-missing'),config)
        self.assertIsNone(missing['attribution'])
        self.assertIn('envoy_cluster_upstream_rq_pending_overflow',missing['evidence_gaps'])
        ambient=run(load_variant('ambient-waypoint'),config)
        self.assertEqual(ambient['shared_waypoint']['name'],'ledger-service-waypoint')
        self.assertEqual(set(ambient['shared_waypoint']['callers']),{'payments-api','fx-cache-warmer'})
        partial=run(load_variant('outlier-partial'),config)
        full=run(load_variant('outlier-full'),config)
        self.assertEqual(partial['mechanism'],'partial_host_ejection')
        self.assertEqual(full['mechanism'],'no_healthy_upstream')
        self.assertFalse(partial['availability']['page'])

    def test_audit_author_is_distinct_from_bot_and_merger(self):
        report=run(load_variant('authorship-ambiguity'),yaml.safe_load(DEFAULT_CONFIG.read_text()))
        change=report['candidates'][0]['change']
        self.assertEqual(change['source'],'k8s_audit')
        self.assertEqual(change['user'],'nadia.islam@kolapata.example')

    def test_active_reconciler_refuses_out_of_band_remediation(self):
        report=run(load_variant('gitops-flux-slow'),yaml.safe_load(DEFAULT_CONFIG.read_text()))
        self.assertEqual(report['state'],'ESCALATED')
        self.assertEqual(report['refusal']['guard'],'self_heal_ownership')


if __name__ == '__main__':
    unittest.main()

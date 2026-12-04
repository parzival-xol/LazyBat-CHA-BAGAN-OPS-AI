from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
from threading import Thread
from urllib.parse import urlparse,parse_qs
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'starter'))
from application import Application


class LiveInvestigationTest(unittest.TestCase):
    def test_configured_metrics_port_changes_real_investigation(self):
        queries=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                queries.append(parse_qs(urlparse(self.path).query)['query'][0])
                series=[dict(metric=dict(__name__=name,service='payments-api',source='gateway-edge',
                                         is_canary='false',mesh_rejected='false',attempt_number='1'),
                             values=[[1796238000,'0'],[1796238300,str(value)]])
                        for name,value in [('http_requests_total',30000),('http_requests_errors_total',0)]]
                body=json.dumps(dict(status='success',data=dict(result=series))).encode()
                self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        with tempfile.TemporaryDirectory() as folder:
            app=Application(str(Path(folder)/'live.db'),dict(telemetry=dict(metrics=dict(adapter='live',endpoint=f'http://127.0.0.1:{server.server_port}',retries=0))))
            report=app.create('A')
            self.assertEqual(report['impact']['error_rate'],0)
            self.assertIsNone(report['attribution'])
            self.assertTrue(queries)
            self.assertNotEqual(queries[0],'{}')
            self.assertIn('http://127.0.0.1',report['input_sources']['metrics']['query_link'])

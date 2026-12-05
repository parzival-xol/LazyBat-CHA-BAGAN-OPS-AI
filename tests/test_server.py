import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from threading import Thread
from urllib.request import Request,urlopen
from urllib.error import HTTPError
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'starter'))


class ServerTest(unittest.TestCase):
    def test_empty_config_uses_server_defaults(self):
        from server import main
        with patch.dict(os.environ, OPS_CONFIG=''), patch.object(sys, 'argv', ['server.py']), \
                patch('server.make_server', side_effect=KeyboardInterrupt) as start:
            with self.assertRaises(KeyboardInterrupt):
                main()
        self.assertIsNone(start.call_args.args[3])

    def test_http_workflow_health_and_validation(self):
        self.assertIsNotNone(importlib.util.find_spec('server'),'Operator HTTP interface is missing')
        from server import make_server
        with tempfile.TemporaryDirectory() as folder:
            server=make_server('127.0.0.1',0,str(Path(folder)/'audit.db'))
            thread=Thread(target=server.serve_forever,daemon=True);thread.start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            endpoint=f'http://127.0.0.1:{server.server_port}'
            def send(path,body=None,key='key'):
                req=Request(endpoint+path,data=json.dumps(body).encode() if body is not None else None,
                            headers={'Content-Type':'application/json','Idempotency-Key':key})
                with urlopen(req,timeout=5) as response:return json.load(response)
            self.assertEqual(send('/healthz')['status'],'healthy')
            with self.assertRaises(HTTPError) as caught:send('/readyz')
            self.assertEqual(caught.exception.code,503)
            caught.exception.close()
            incident=send('/incidents',dict(scenario='F'))
            rid=incident['report_id']
            decision=dict(actor='lead',role='team-lead',reason='reviewed',expected_plan_digest=incident['plan_digest'])
            self.assertEqual(send(f'/incidents/{rid}/approve',decision)['state'],'EXECUTING')
            with self.assertRaises(HTTPError) as caught:send(f'/incidents/{rid}/approve',decision,'different')
            self.assertEqual(caught.exception.code,409)
            caught.exception.close()
            self.assertEqual(len(send(f'/incidents/{rid}/history')),2)
            with urlopen(endpoint+'/',timeout=5) as response:
                self.assertIn('Incident commander',response.read().decode())


if __name__=='__main__':unittest.main()

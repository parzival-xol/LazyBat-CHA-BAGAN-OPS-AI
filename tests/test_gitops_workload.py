import importlib.util
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier,Thread
import unittest
from unittest.mock import patch
from urllib.request import urlopen
from urllib.error import HTTPError


class RealWorkloadTest(unittest.TestCase):
    def test_capacity_fault_returns_actual_503_and_restoration_serves_same_load(self):
        spec=importlib.util.spec_from_file_location('gitops_demo',Path(__file__).resolve().parents[1]/'stack/kubernetes/demo/app.py')
        app=importlib.util.module_from_spec(spec);spec.loader.exec_module(app)
        server=app.ThreadingHTTPServer(('127.0.0.1',0),app.Handler)
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        def load(count):
            barrier=Barrier(count)
            def request(_):
                barrier.wait()
                try:
                    with urlopen(f'http://127.0.0.1:{server.server_port}/work',timeout=5) as response:return response.status
                except HTTPError as error:
                    status=error.code;error.close();return status
            with ThreadPoolExecutor(count) as pool:return list(pool.map(request,range(count)))
        with patch.object(app,'limit',return_value=1):
            self.assertEqual(sorted(load(2)),[200,503])
        with patch.object(app,'limit',return_value=20):
            self.assertEqual(load(8),[200]*8)
        self.assertEqual((app.total,app.errors),(10,1))

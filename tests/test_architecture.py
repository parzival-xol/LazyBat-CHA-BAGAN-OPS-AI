import ast
import importlib.util
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'starter'))


class ArchitectureTest(unittest.TestCase):
    def test_domain_has_no_adapter_or_transport_imports(self):
        folder=ROOT/'starter/core'
        self.assertTrue(folder.is_dir(),'Domain boundary is missing')
        forbidden={'sqlite3','urllib','http','yaml','requests','opentelemetry','adapters',
                   'live_verification','load_fixture','telemetry','reasoning','scenario_m'}
        for path in folder.glob('*.py'):
            for node in ast.walk(ast.parse(path.read_text())):
                names=([n.name.split('.')[0] for n in node.names] if isinstance(node,ast.Import)
                       else [(node.module or '').split('.')[0]] if isinstance(node,ast.ImportFrom) else [])
                self.assertFalse(forbidden.intersection(names),f'{path.name}: {names}')

    def test_required_ports_exist_in_domain(self):
        self.assertIsNotNone(importlib.util.find_spec('core'),'Domain ports are missing')
        from core import ports
        for name in ('MetricsQuery','LogQuery','TraceQuery','ChangeEvent','Remediation',
                     'Reasoning','Notification','AuditStore','Clock','IncidentCommand'):
            self.assertTrue(hasattr(ports,name),name)


if __name__=='__main__':unittest.main()

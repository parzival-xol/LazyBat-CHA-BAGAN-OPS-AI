import importlib.util
import sys
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'starter'))


class DomainPipelineTest(unittest.TestCase):
    def test_stage_can_stop_chain_and_preserve_reason(self):
        self.assertIsNotNone(importlib.util.find_spec('core.pipeline'),'Typed stage pipeline missing')
        from core.pipeline import Pipeline,StageResult
        later=[]
        result=Pipeline([('observe',lambda value:StageResult(value,stop=True,reason='No matching observations')),
                         ('attribute',lambda value:later.append(1))]).run({'requests':[]})
        self.assertEqual(later,[])
        self.assertEqual(result.trajectory[0]['reason'],'No matching observations')

    def test_untyped_stage_result_is_refused(self):
        self.assertIsNotNone(importlib.util.find_spec('core.pipeline'),'Typed stage pipeline missing')
        from core.pipeline import Pipeline
        with self.assertRaises(ValueError):Pipeline([('observe',lambda value:None)]).run({})

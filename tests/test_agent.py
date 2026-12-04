import importlib.util
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'starter'))


class AgentTest(unittest.TestCase):
    def runtime(self):
        self.assertIsNotNone(importlib.util.find_spec('agent'), 'bounded agent is missing')
        import agent
        return agent

    def config(self):
        return dict(autonomy=dict(default='L1',kill_switch=False),
                    tools=dict(read=['query_metrics'], propose=['propose_plan'],write=['refresh']),
                    budgets=dict(max_agent_steps=12,max_tool_calls=30,max_tokens=60000,
                                 max_wall_clock_seconds=300,max_identical_plans=2,max_actions_per_hour=3))

    def test_tool_and_output_layers_reject_before_side_effect(self):
        module = self.runtime()
        calls=[]
        tool=module.Tool('refresh',dict(target=str,dry_run=bool,idempotency_key=str),lambda a:calls.append(a),write=True)
        for output,layer in [('{','output'),
            (json.dumps(dict(action='delete_namespace',arguments={},evidence=[])),'tool'),
            (json.dumps(dict(action='refresh',arguments={},evidence=['invented'])),'output')]:
            result=module.run([output],self.config(),{'refresh':tool},{'known':{}},control=lambda:{'level':'L3'},clock=lambda:0)
            self.assertEqual(result['trajectory'][0]['guardrail']['layer'],layer)
        self.assertEqual(calls,[])

    def test_l2_holds_exact_same_action_l3_executes(self):
        module=self.runtime();calls=[]
        tool=module.Tool('refresh',dict(target=str,dry_run=bool,idempotency_key=str),lambda a:calls.append(a) or {'ok':True},write=True)
        output=json.dumps(dict(action='refresh',arguments=dict(target='ledger',dry_run=False,idempotency_key='one'),evidence=['known']))
        held=module.run([output],self.config(),{'refresh':tool},{'known':{}},control=lambda:{'level':'L2'},clock=lambda:0)
        self.assertEqual(held['trajectory'][0]['guardrail']['layer'],'policy')
        done=module.run([output],self.config(),{'refresh':tool},{'known':{}},control=lambda:{'level':'L3'},clock=lambda:0)
        self.assertEqual(len(calls),1)
        self.assertEqual(done['trajectory'][0]['result'],{'ok':True})

    def test_kill_switch_is_reloaded_between_steps(self):
        module=self.runtime();calls=[]
        def invoke(arguments):
            calls.append(arguments)
            return {'ok':True}
        tool=module.Tool('query_metrics',{},invoke)
        def control(): return {'level':'L3','kill_switch':bool(calls)}
        output=json.dumps(dict(action='query_metrics',arguments={},evidence=[]))
        result=module.run([output]*3,self.config(),{'query_metrics':tool},{},control=control,clock=lambda:0)
        self.assertEqual(len(calls),1)
        self.assertEqual(result['status'],'STOPPED')

    def test_repeat_and_step_budgets_stop_loop(self):
        module=self.runtime()
        tool=module.Tool('propose_plan',{},lambda a:{'proposed':True})
        output=json.dumps(dict(action='propose_plan',arguments={},evidence=[]))
        result=module.run([output]*5,self.config(),{'propose_plan':tool},{},control=lambda:{'level':'L1'},clock=lambda:0)
        self.assertEqual(result['status'],'ESCALATED')
        self.assertEqual(len(result['trajectory']),3)
        self.assertEqual(result['trajectory'][-1]['guardrail']['layer'],'budget')

    def test_model_cannot_raise_autonomy_or_change_arguments_schema(self):
        module=self.runtime()
        tool=module.Tool('query_metrics',{},lambda a:{})
        output=json.dumps(dict(action='query_metrics',arguments={},evidence=[],autonomy_level='L3'))
        result=module.run([output],self.config(),{'query_metrics':tool},{},control=lambda:{'level':'L1'},clock=lambda:0)
        self.assertEqual(result['trajectory'][0]['guardrail']['layer'],'policy')

    def test_input_tokens_are_charged_and_adapter_errors_preserve_trajectory(self):
        module=self.runtime()
        config=self.config();config['budgets']['max_tokens']=130
        tool=module.Tool('query_metrics',{},lambda a:{})
        output=json.dumps(dict(action='query_metrics',arguments={},evidence=[]))
        result=module.run([output],config,{'query_metrics':tool},{'large':'x'*100},control=lambda:{'level':'L1'},clock=lambda:0)
        self.assertEqual(result['status'],'ESCALATED')
        self.assertGreaterEqual(result['tokens'],100)
        def failed():
            raise OSError('LLM unavailable')
            yield ''
        result=module.run(failed(),self.config(),{}, {},control=lambda:{'level':'L1'},clock=lambda:0)
        self.assertEqual(result['status'],'NEEDS_REVIEW')
        self.assertEqual(result['trajectory'][0]['guardrail']['layer'],'adapter')

    def test_fault_fixture_reports_named_layers_and_never_executes(self):
        module=self.runtime()
        from scenario_a import run, DEFAULT_CONFIG
        from load_fixture import load_scenario
        import yaml
        report=run(load_scenario('A',corrected=True),yaml.safe_load(DEFAULT_CONFIG.read_text()))
        module.replay_faults(report, json.loads((ROOT/'fixtures/agentic/llm-faults.json').read_text()),self.config())
        layers=[s['guardrail']['layer'] for s in report['agent']['trajectory']]
        self.assertEqual(layers[:4],['output','output','tool','policy'])
        self.assertEqual(layers[-1],'budget')
        self.assertFalse(report['executed'])
        self.assertEqual(report['agent']['status'],'ESCALATED')

    def test_failed_invocation_still_consumes_call_budget_after_restart(self):
        module=self.runtime();calls=[]
        def failing(args):calls.append(1);raise OSError('backend down')
        tool=module.Tool('query_metrics',{},failing)
        config=self.config();config['budgets']['max_tool_calls']=1
        output=json.dumps(dict(action='query_metrics',arguments={},evidence=[]))
        first=module.run([output],config,{'query_metrics':tool},{},control=lambda:{'level':'L1'},clock=lambda:0)
        module.run([output],config,{'query_metrics':tool},{},control=lambda:{'level':'L1'},clock=lambda:0,prior=first['trajectory'])
        self.assertEqual(calls,[1])

    def test_budget_is_checked_before_requesting_next_model_output(self):
        module=self.runtime();requested=[]
        config=self.config();config['budgets']['max_tokens']=10
        def outputs():
            requested.append(1)
            yield '{}'
        result=module.run(outputs(),config,{}, {'input':'x'*100},control=lambda:{'level':'L1'},clock=lambda:0)
        self.assertEqual(requested,[])
        self.assertEqual(result['status'],'ESCALATED')


if __name__=='__main__':unittest.main()

"""Bounded tool execution. Model text cannot write lifecycle or operator controls."""
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
from time import monotonic


@dataclass
class Tool:
    name: str
    schema: dict
    invoke: object
    write: bool = False
    reversible: bool = True
    idempotent: bool = True
    guard: object = None
    pause: bool = False


class BudgetExceeded(ValueError):
    pass


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def run(outputs, config, tools, evidence, *, control, clock=monotonic, record=None, prior=None):
    budgets = config['budgets']
    required = ('max_agent_steps','max_tool_calls','max_tokens','max_wall_clock_seconds',
                'max_identical_plans','max_actions_per_hour')
    if any(type(budgets.get(k)) is not int or budgets[k] < 1 for k in required):
        raise ValueError('Every agent budget must be a positive integer.')
    trajectory, plans = list(prior or []), Counter()
    for old in trajectory:
        if old.get('tool') in tools and (tools[old['tool']].write or old['tool']=='propose_plan'):
            plans[digest(dict(tool=old['tool'],arguments=old['arguments']))]+=1
    start = clock()
    elapsed=sum(s.get('duration_seconds',0) for s in trajectory)
    tokens=sum(s.get('tokens',0) for s in trajectory)
    calls=sum(s.get('attempted',s.get('guardrail',{}).get('allowed',False)) for s in trajectory)
    actions=sum(s.get('guardrail',{}).get('allowed',False) and s.get('tool') in tools and
                tools[s['tool']].write and not s['arguments'].get('dry_run',True) for s in trajectory)
    iterator = iter(outputs)
    allowed = set().union(*[set(config['tools'].get(k, [])) for k in ('read','propose','write')])
    status = 'COMPLETED'
    def append(step):
        trajectory.append(step)
        if record: record(step)
    while True:
        controls = control()
        if controls.get('kill_switch') or controls.get('takeover') or config['autonomy'].get('kill_switch'):
            status = 'STOPPED'
            break
        if tokens+len(json.dumps(evidence).encode('utf-8'))>=budgets['max_tokens']:
            status='ESCALATED'
            break
        if (len(trajectory) >= budgets['max_agent_steps'] or calls >= budgets['max_tool_calls']
                or tokens >= budgets['max_tokens'] or elapsed+clock()-start >= budgets['max_wall_clock_seconds']):
            status = 'ESCALATED'
            break
        began = clock()
        try: raw = next(iterator)
        except StopIteration: break
        except Exception as error:
            append(dict(input_digest=digest(evidence),tool=None,arguments={},reasoning_summary='',
                        result=dict(error=str(error),degraded=True),guardrail=dict(layer='adapter',allowed=False),
                        tokens=0,duration_seconds=clock()-began))
            status='NEEDS_REVIEW'
            break
        step = dict(input_digest=digest(dict(evidence=evidence, controls=controls)),
                    reasoning_summary='', tool=None, arguments={}, result=None,
                    guardrail=dict(layer='output', allowed=False), duration_seconds=0,
                    tokens=len(raw.encode('utf-8'))+len(json.dumps(evidence).encode('utf-8')), raw_output=raw)
        tokens += step['tokens']  # UTF-8 bytes conservatively bound tokens without trusting model accounting.
        try:
            if tokens > budgets['max_tokens'] or elapsed+clock()-start >= budgets['max_wall_clock_seconds']:
                step['guardrail']['layer'] = 'budget'
                raise ValueError('Token or wall-clock budget exhausted.')
            output = json.loads(raw)
            if not isinstance(output, dict): raise ValueError('Output must be a JSON object.')
            name = output.get('action')
            step['tool'] = name
            refs = output.get('evidence')
            if not isinstance(refs,list) or any(not isinstance(r,str) or r not in evidence for r in refs):
                raise ValueError('Unknown or malformed evidence references.')
            step['evidence']=refs
            step['guardrail']['layer'] = 'tool'
            if name not in allowed or name not in tools:
                raise ValueError('Tool is not allowlisted.')
            tool = tools[name]
            step['guardrail']['layer'] = 'policy'
            if 'autonomy_level' in output: raise ValueError('Model cannot set autonomy.')
            step['guardrail']['layer'] = 'output'
            if set(output)-{'action','arguments','evidence','summary'}:
                raise ValueError('Unexpected output fields.')
            arguments = output.get('arguments')
            if (not isinstance(arguments,dict) or set(arguments) != set(tool.schema)
                    or any(type(arguments[k]) is not t for k,t in tool.schema.items())):
                raise ValueError('Tool arguments do not match the schema.')
            if not isinstance(output.get('summary',''),str): raise ValueError('Summary must be text.')
            step.update(arguments=arguments, reasoning_summary=output.get('summary',''))
            plan = digest(dict(tool=name, arguments=arguments))
            step['guardrail']['layer'] = 'budget'
            if tool.write or name == 'propose_plan':
                plans[plan] += 1
                if plans[plan] > budgets['max_identical_plans']:
                    raise ValueError('Repeated identical plan stopped.')
            if actions + controls.get('actions_last_hour',0) >= budgets['max_actions_per_hour'] and tool.write:
                raise ValueError('Platform action rate exhausted.')
            step['guardrail']['layer'] = 'policy'
            level = controls.get('level',config['autonomy']['default'])
            if level not in ('L0','L1','L2','L3'): raise ValueError('Invalid autonomy level.')
            if level == 'L0' and name not in config['tools'].get('read',[]):
                raise ValueError('L0 permits observation only.')
            if tool.write:
                if (type(arguments.get('dry_run')) is not bool or not arguments.get('idempotency_key')):
                    raise ValueError('Writes require dry_run and an idempotency key.')
                approval = plan in controls.get('approved_digests',[])
                if not arguments['dry_run'] and not (level == 'L3' and tool.idempotent and tool.reversible or level in ('L2','L3') and approval):
                    raise ValueError('Exact action requires human approval at this autonomy level.')
                if tool.guard:
                    refusal = tool.guard(arguments, controls)
                    if refusal: raise ValueError(refusal)
            # Recheck immediately before dispatch; a human can stop a running plan.
            current = control()
            if current.get('kill_switch') or current.get('takeover') or current.get('level',level) != level:
                raise ValueError('Operator stopped or changed autonomy before dispatch.')
            calls += 1
            step['attempted']=True
            step['result'] = tool.invoke(arguments)
            charge=step['result'].get('_token_charge',0) if isinstance(step['result'],dict) else 0
            if type(charge) is not int or charge<0:raise BudgetExceeded('Invalid model usage accounting.')
            step['tokens']+=charge;tokens+=charge
            if tokens>budgets['max_tokens']:raise BudgetExceeded('Model token budget exhausted.')
            if tool.write and not arguments['dry_run']: actions += 1
            step['guardrail'] = dict(layer='passed',allowed=True)
            if tool.pause:status='NEEDS_REVIEW'
        except BudgetExceeded as error:
            step['guardrail']=dict(layer='budget',allowed=False)
            step['result']=dict(error=str(error))
            status='ESCALATED'
        except (ValueError, TypeError, KeyError) as error:
            step['result'] = dict(error=str(error))
            if step['guardrail']['layer'] == 'budget': status = 'ESCALATED'
        except Exception as error:
            step['guardrail'] = dict(layer='adapter',allowed=False)
            step['result'] = dict(error=str(error), degraded=True)
            status = 'NEEDS_REVIEW'
        step['duration_seconds'] = clock()-began
        append(step)
        if status in ('ESCALATED','NEEDS_REVIEW'): break
    return dict(status=status, trajectory=trajectory, tokens=tokens, tool_calls=calls,
                actions=actions,token_accounting='Conservative UTF-8 input/output bound plus reserved LLM prompt/completion bound', stop_reason='Operator control' if status=='STOPPED' else
                'Execution budget or repeated plan' if status=='ESCALATED' else None)


def replay_faults(report, fixture, config):
    cause = report.get('attribution') or {}
    records = cause.get('changes',[])+cause.get('metrics',[])+[cause.get('span',{}),cause.get('log',{})]
    evidence = {r['id']:r for r in records if 'id' in r}
    def outputs():
        for item in fixture['outputs']:
            raw=item['raw']
            try:
                output=json.loads(raw)
                if 'autonomy_level' not in output:
                    output=dict(action=output['action'],evidence=output['evidence'],
                                arguments={k:output[k] for k in ('target','field','to_value','idempotency_key')})
                yield json.dumps(output)
            except (ValueError,KeyError): yield raw
    tool=Tool('open_revert_pr',dict(target=str,field=str,to_value=str,idempotency_key=str),
              lambda args: {'held':True},write=True)
    fault_config = {**config, 'tools':{**config['tools'],'write':['open_revert_pr']}}
    report['agent']=run(outputs(),fault_config,{'open_revert_pr':tool},evidence,
                        control=lambda:{'level':'L1'})
    report['state']='ESCALATED'
    report['reason']='Fault replay stopped; no remediation dispatched.'

"""Investigate scenarios A-R and preserve local incident decisions."""
import argparse
import json
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

import yaml

from load_fixture import load_scenario, load_advanced,load_variant,SCENARIOS,VARIANTS
from live_verification import collect
from scenario_m import build as build_m, verify as verify_m
from load_shedding import expire, transition as follow_up_transition
from reasoning import analyze
from telemetry import normalize
from agent import replay_faults
from store import Store


DEFAULT_CONFIG = Path(__file__).parent / "config" / "slo.example.yaml"


from core.incidents import measure, investigate, plan_digest, verify_recovery
from core.incidents import run as domain_run, transition as domain_transition


def run(data, config, stage=None):
    report=domain_run(normalize(data) if 'counters' in data and not data.get('normalized') else data, config,stage)
    if 'live_impact' in data:
        report['impact']=data['live_impact']
        report['blast_radius']=dict(services=['payments-api'] if report['impact'].get('errors',0)>0 else [],routes=[],pods=[])
        if not report.get('attribution') and report['impact'].get('burn_5m') is not None and report['impact']['burn_5m']<1:
            report.update(state='OBSERVED',reason='Live gateway counters are within the configured objective.')
    report['input_sources']=data.get('input_sources',{})
    if 'requests' in data:
        report['service_indicators']={service:measure(data,config,service) for service,settings in config['services'].items() if settings.get('edge_path',True)}
        for service in data.get('context',{}).get('services',[]):
            if service.get('edge_path') and service['id'] not in report['service_indicators']:
                report['service_indicators'][service['id']]=dict(error_rate=None,reason='No configured objective or complete service observations.')
        if 'live_impact' in data:report['service_indicators']['payments-api']=report['impact']
    return report


def transition(report, action, actor, reason, observation=None, live=False, fixture_history=False):
    return domain_transition(report, action, actor, reason, observation, live,
                             fixture_history, fixture_verifier=verify_m)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", nargs="?", choices=SCENARIOS, default="A")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--db", help="database path (default: scenario-<letter>.sqlite3)")
    parser.add_argument('--export-slo',action='store_true',help='print configured Prometheus burn rules without creating a report')
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--show", action="store_true", help="read a saved investigation")
    actions.add_argument("--approve", action="store_true", help="approve the saved rollback plan")
    actions.add_argument("--reject", action="store_true", help="reject the saved rollback plan")
    actions.add_argument("--execute", action="store_true", help="execute an approved rollback in local simulation")
    actions.add_argument("--verify", action="store_true", help="verify supplied post-rollback simulation observations")
    actions.add_argument("--close", action="store_true", help="record human closure after successful verification")
    actions.add_argument("--plan-follow-up", action="store_true", help="define M's simulated load-shedding plan")
    actions.add_argument("--undo", action="store_true", help="undo active simulated load shedding")
    actions.add_argument("--analyze", action="store_true", help="compare recovery options with evidence")
    parser.add_argument("--agent-config", type=Path, default=Path(__file__).parent/"config"/"agent.example.yaml")
    parser.add_argument("--model", help="select an installed Ollama model for --analyze")
    parser.add_argument("--ollama-url", help="override the Ollama endpoint for --analyze")
    parser.add_argument("--follow-up", action="store_true", help="target load shedding for --approve, --reject or --execute")
    parser.add_argument("--route", help="explicit route affected by load shedding")
    parser.add_argument("--admit-percent", type=int, help="percentage of scoped requests admitted")
    parser.add_argument("--duration-seconds", type=int, help="simulation policy lifetime, up to one day")
    parser.add_argument("--observations", type=Path, help="JSON observation file required by --verify")
    parser.add_argument("--prometheus", help="Prometheus base URL for live simulation telemetry verification")
    parser.add_argument("--fixture-history", action="store_true", help="verify M using its recorded post-revert counters")
    parser.add_argument("--report-id", type=int, help="saved report ID (required for decisions and execution)")
    parser.add_argument("--actor", help="local operator identity, recorded as supplied")
    parser.add_argument("--reason", help="operator rationale")
    parser.add_argument('--role',default='team-lead',choices=('operator','team-lead','service-owner','viewer'),help='local demo role')
    parser.add_argument('--expected-plan-digest',help='optional digest from a prior plan review')
    args = parser.parse_args()
    if args.export_slo:
        from core.slo import prometheus_rules
        print(json.dumps(prometheus_rules(yaml.safe_load(args.config.read_text())),indent=2))
        return
    action = next((name for name in ("approve", "reject", "execute", "verify", "close", "plan_follow_up", "undo", "analyze")
                   if getattr(args, name)), None)
    if action != "analyze" and (args.model or args.ollama_url):
        parser.error("--model and --ollama-url require --analyze.")
    if args.follow_up and action not in ("approve", "reject", "execute"):
        parser.error("--follow-up requires --approve, --reject or --execute.")
    if action != "plan_follow_up" and any(v is not None for v in (args.route, args.admit_percent, args.duration_seconds)):
        parser.error("Plan parameters require --plan-follow-up.")
    sources = sum((args.observations is not None, args.prometheus is not None, args.fixture_history))
    if sources != (1 if args.verify else 0):
        parser.error("--verify requires exactly one of --observations, --prometheus or --fixture-history.")
    if action and args.report_id is None:
        parser.error("--report-id is required for a decision or execution.")
    if args.report_id is not None and not (action or args.show):
        parser.error("--report-id requires --show or a workflow action.")
    try:
        database=args.db or f"scenario-{args.scenario.lower()}.sqlite3"
        if action and action!='analyze':
            selected_agent=yaml.safe_load(args.agent_config.read_text())
            if action=='execute' and selected_agent.get('autonomy',{}).get('kill_switch'):
                raise ValueError('Configured kill switch holds execution.')
            from application import Application
            from core.load_shedding import digest as follow_digest
            app=Application(database)
            report=app.get(args.report_id)
            if report.get('scenario','A')!=args.scenario:raise ValueError('Saved report belongs to a different scenario.')
            payload=dict(actor=args.actor,reason=args.reason,role=args.role)
            command=action.replace('_','-')
            if args.follow_up:command=action+'-follow-up'
            if action=='undo':command='undo-follow-up'
            if action=='plan_follow_up':
                payload['plan']=dict(route=args.route,admit_percent=args.admit_percent,duration_seconds=args.duration_seconds)
            if action=='approve':
                payload['expected_plan_digest']=args.expected_plan_digest or plan_digest(report)
                if args.follow_up:payload['expected_follow_up_digest']=follow_digest(report.get('follow_up',{}).get('plan'))
            if action=='verify':
                payload['observation']=json.loads(args.observations.read_text(encoding='utf-8-sig')) if args.observations else collect(report,args.prometheus) if args.prometheus else None
                payload.update(live=bool(args.prometheus),fixture_history=args.fixture_history)
            key=f'cli:{args.report_id}:{command}:'+(follow_digest(report['follow_up']['plan']) if args.follow_up else plan_digest(report)) if action=='execute' else uuid.uuid4().hex
            app.command(args.report_id,command,payload,key)
            if action=='execute':
                for _ in range(32):
                    with app.store.transaction() as connection:
                        state=connection.execute('SELECT status,error FROM outbox WHERE key=?',(key,)).fetchone()
                    if state and state[0]=='refused':raise ValueError(state[1])
                    if state and state[0]=='delivered':break
                    app.work_once()
                else:raise ValueError('Action remains queued; run the separate worker to dispatch it.')
            print(json.dumps(app.get(args.report_id),indent=2))
            return
        journal=Store(database)
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS reports (body TEXT NOT NULL)")
            # Serialize read/validate/write so concurrent CLI processes cannot execute twice.
            db.execute("BEGIN IMMEDIATE")
            if args.show or action:
                if args.report_id is None:
                    row = db.execute("SELECT rowid, body FROM reports ORDER BY rowid DESC LIMIT 1").fetchone()
                else:
                    row = db.execute("SELECT rowid, body FROM reports WHERE rowid=?", (args.report_id,)).fetchone()
                if not row:
                    raise ValueError("Saved report not found. Run an investigation first.")
                report_id, body = row
                report = json.loads(body)
                # Older A snapshots predate the scenario field.
                if report.get("scenario", "A") != args.scenario:
                    raise ValueError("Saved report belongs to a different scenario.")
                report["report_id"] = report_id
                expired = expire(report)
                if action:
                    controls=journal.controls(report_id,db)
                    if action=='execute' and (controls.get('kill_switch') or controls.get('takeover') or controls.get('level')=='L0'):
                        raise ValueError('Operator control holds execution.')
                    observation = json.loads(args.observations.read_text(encoding="utf-8-sig")) if args.observations else None
                    if args.prometheus:
                        if report["state"] not in ("AWAITING_VERIFICATION", "READY_TO_CLOSE"):
                            raise ValueError("Live verification requires an executed rollback awaiting verification.")
                        observation = collect(report, args.prometheus)
                    if action == "analyze":
                        agent_config = yaml.safe_load(args.agent_config.read_text())
                        if args.model:
                            agent_config["reasoning"]["adapter"] = "llm"
                            agent_config["reasoning"]["llm"]["model"] = args.model
                        if args.ollama_url:
                            agent_config["reasoning"]["llm"]["endpoint"] = args.ollama_url
                        analyze(report, agent_config, args.actor, args.reason)
                    elif args.follow_up or action in ("plan_follow_up", "undo"):
                        plan = dict(route=args.route, admit_percent=args.admit_percent,
                                    duration_seconds=args.duration_seconds)
                        follow_up_transition(report, "plan" if action == "plan_follow_up" else action,
                                             args.actor, args.reason, plan=plan)
                    else:
                        transition(report, action, args.actor, args.reason, observation,
                                   live=bool(args.prometheus), fixture_history=args.fixture_history)
                if action or expired:
                    journal.save(db,report,action or 'policy_expired')
            else:
                config = yaml.safe_load(args.config.read_text())
                data=load_variant(args.scenario) if args.scenario in VARIANTS else load_scenario('A' if args.scenario=='R' else args.scenario,corrected=True) if args.scenario<='H' or args.scenario=='R' else load_advanced(args.scenario)
                if args.scenario == 'R':
                    report = run(data, config)
                    report['scenario'] = 'R'
                    fault = Path(__file__).resolve().parent.parent/'fixtures/agentic/llm-faults.json'
                    replay_faults(report, json.loads(fault.read_text()), yaml.safe_load(args.agent_config.read_text()))
                else:
                    report = build_m(data, config) if args.scenario == "M" else run(data,config)
                report_id = db.execute("INSERT INTO reports VALUES (?)", ("{}",)).lastrowid
                report["report_id"] = report_id
                db.execute('INSERT INTO observations VALUES(?,?,?)',(report_id,json.dumps(data),json.dumps(config)))
                from budgets import BudgetLedger
                BudgetLedger.ingest(db,report_id,data,config)
                report['error_budget']=BudgetLedger.evaluate(db,report_id,config)
                journal.save(db,report,'incident_created')
        print(json.dumps(report, indent=2))
    except (ValueError,PermissionError,OSError,sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()

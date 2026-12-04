"""SQLite rolling-budget ledger; caller owns the transaction and incident journal."""
from collections import defaultdict
from datetime import timedelta
import json
import math

from core.budget import calculate, epoch, iso
from core.slo import increments


class BudgetLedger:
    @staticmethod
    def schema(db):
        # execute, not executescript: schema setup must not commit the caller's transaction.
        db.execute('''CREATE TABLE IF NOT EXISTS budget_reports(
            report_id INTEGER PRIMARY KEY,stream_id TEXT NOT NULL,asof TEXT NOT NULL,metadata TEXT NOT NULL)''')
        db.execute('''CREATE TABLE IF NOT EXISTS budget_minutes(
            stream_id TEXT NOT NULL,service TEXT NOT NULL,minute INTEGER NOT NULL,
            kind TEXT NOT NULL,payload TEXT NOT NULL,coverage_start REAL NOT NULL,coverage_seconds REAL NOT NULL,
            PRIMARY KEY(stream_id,service,minute))''')

    @staticmethod
    def ingest(db, rid, data, config):
        BudgetLedger.schema(db)
        stream = data.get('stream_id', 'fixture:' + str(data.get('scenario', 'unidentified')))
        if not isinstance(stream, str) or not stream.strip() or len(stream) > 200: raise ValueError('Invalid stream_id')
        if stream == 'fixture:unidentified': raise ValueError('Supply stream_id for unlabelled observations')
        first, last = epoch(data['window']['start']), epoch(data['window']['end'])
        if last <= first: raise ValueError('Invalid source window')
        services = config.get('services', {})
        gaps, observed = [], set()
        raw = data.get('requests')
        if raw is None and data.get('request_observations'):
            compact = data['request_observations']
            raw = [dict(zip(compact['columns'], values), timestamp=iso(first + values[0])) for values in compact['rows']]
        if raw is not None:
            grouped = defaultdict(list)
            for row in raw:
                stamp = epoch(row['timestamp'])
                if not first <= stamp < last: raise ValueError('Request outside declared source window')
                service = row['service']
                if not isinstance(service, str) or not service.strip(): raise ValueError('Invalid observation service')
                if row['outcome'] not in ('success', 'error'): raise ValueError('Unknown request outcome')
                observed.add(service)
                grouped[service, int(stamp // 60) * 60].append(row)
            # A snapshot covers quiet minutes only for services actually represented.
            for service in observed:
                for minute in range(int(first // 60) * 60, int(math.ceil(last / 60)) * 60, 60):
                    left, right = max(first, minute), min(last, minute + 60)
                    BudgetLedger.put(db, stream, service, minute, 'requests', grouped[service, minute], left, right-left)
        elif data.get('counters') is not None:
            step = data['window'].get('step_seconds', 60)
            if step != 60:
                gaps.append({'reason': 'counter_step_not_one_minute', 'step_seconds': step})
            else:
                for service, settings in services.items():
                    selector = settings.get('budget_counter_selector')
                    if not selector:
                        gaps.append({'service': service, 'reason': 'explicit_counter_selector_required_no_gateway_scope'})
                        continue
                    selected = [c for c in data['counters'] if c['name'] == selector['name']
                        and all(c['labels'].get(k) == v for k, v in selector.get('labels', {}).items())
                        and not any(k in c['labels'] for k in selector.get('exclude_labels', []))]
                    if not selected:
                        gaps.append({'service': service, 'reason': 'counter_selector_no_data'}); continue
                    observed.add(service)
                    deltas = [increments(c['values']) for c in selected]
                    if len({len(v) for v in deltas}) != 1: raise ValueError('Counter sample counts differ')
                    for index in range(len(deltas[0])):
                        stamp = first + index * 60
                        if stamp + 60 > last: break
                        if stamp % 60: raise ValueError('Counters require minute-aligned window')
                        records = [dict(labels=c['labels'], count=d[index]) for c, d in zip(selected, deltas)]
                        BudgetLedger.put(db, stream, service, int(stamp), 'counters', records, stamp, 0 if any(r['count'] is None for r in records) else 60)
        else:
            gaps.append({'reason': 'request_or_counter_data_missing'})
        edge = [s['id'] for s in data.get('context', {}).get('services', []) if s.get('edge_path')]
        metadata = {'observed_services': sorted(observed), 'edge_services': edge, 'gaps': gaps}
        db.execute('INSERT OR REPLACE INTO budget_reports VALUES(?,?,?,?)', (rid, stream, iso(last), json.dumps(metadata)))
        return metadata

    @staticmethod
    def put(db, stream, service, minute, kind, payload, coverage_start, coverage_seconds):
        db.execute('INSERT OR REPLACE INTO budget_minutes VALUES(?,?,?,?,?,?,?)',
                   (stream, service, minute, kind, json.dumps(payload), coverage_start, coverage_seconds))

    @staticmethod
    def evaluate(db, rid, config, asof=None):
        BudgetLedger.schema(db)
        binding = db.execute('SELECT stream_id,asof,metadata FROM budget_reports WHERE report_id=?', (rid,)).fetchone()
        if not binding: raise ValueError('Budget report has not been ingested')
        stream, default_end, metadata = binding[0], binding[1], json.loads(binding[2])
        end = epoch(asof if asof is not None else default_end)
        result = {'stream_id': stream, 'asof': iso(end), 'services': {}, 'gaps': list(metadata['gaps']), 'unknown_services': []}
        configured = config.get('services', {})
        for service in sorted(set(metadata['edge_services'] + metadata['observed_services']) - set(configured)):
            result['unknown_services'].append({'service': service, 'reason': 'missing_service_configuration'})
        rules = [rule for rule in config.get('exclusions', []) if rule.get('enabled')]
        for service, settings in configured.items():
            days = settings.get('window_days', 30)
            if not isinstance(days, (int, float)) or not math.isfinite(days) or days <= 0: raise ValueError('Invalid budget window_days')
            rows = db.execute('SELECT minute,kind,payload,coverage_start,coverage_seconds FROM budget_minutes WHERE stream_id=? AND service=? AND minute>=? AND minute<? ORDER BY minute',
                              (stream, service, int((end-days*86400)//60)*60, end)).fetchall()
            minutes, exclusions, counter_proxy = [], {r['id']: 0 for r in rules}, False
            for minute, kind, payload, left, coverage in rows:
                records = json.loads(payload)
                eligible = errors = 0
                if kind == 'requests':
                    for record in records:
                        # Exact timestamps make boundary filtering possible without prorating counts.
                        if not end-days*86400 <= epoch(record['timestamp']) < end: continue
                        hits = []
                        for rule in rules:
                            def matches(key, value):
                                field = key[:-3] if key.endswith('_gt') else key
                                if field not in record: raise ValueError('Exclusion field unavailable: ' + field)
                                return record[field] > value if key.endswith('_gt') else record[field] == value
                            if all(matches(k, v) for k, v in rule['match'].items()):
                                exclusions[rule['id']] += 1; hits.append(rule['id'])
                        if not hits:
                            eligible += 1
                            errors += record['outcome'] == 'error'
                    right = min(left + coverage, end)
                    left = max(left, end-days*86400)
                    coverage = max(0, right-left)
                else:
                    counter_proxy = True
                    if coverage:
                        eligible = sum(r['count'] for r in records)
                        errors = sum(r['count'] for r in records if r['labels'].get('outcome') == 'error' or str(r['labels'].get('response_code', '')).startswith('5'))
                minutes.append(dict(timestamp=minute, coverage_start=left, coverage_seconds=coverage, eligible=eligible, errors=errors))
            budget = calculate(minutes, objective=settings['objective'], window_days=days, asof=end, method=settings.get('budgeting_method', 'occurrences'))
            budget.update(service=service, excluded=exclusions, complete_edge=not counter_proxy and bool(rows), source='counter_proxy' if counter_proxy else 'request_observations')
            if counter_proxy:
                budget['scope'] = 'explicitly configured counter proxy; not verified gateway-edge coverage'
                if rules: result['gaps'].append({'service': service, 'reason': 'counter_proxy_cannot_reapply_request_exclusions'})
            if not rows: result['gaps'].append({'service': service, 'reason': 'no_budget_observations'})
            result['services'][service] = budget
        return result

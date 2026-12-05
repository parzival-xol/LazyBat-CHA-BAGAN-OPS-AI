"""Shared SQLite event journal, projections, command deduplication and transactional outbox."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import sqlite3

from core import lifecycle
from core.events import EVENT_TYPES, EventBus, drain


class LeaseLost(RuntimeError):
    pass


class Store:
    def __init__(self, path, bus=None):
        self.path=str(path)
        # Observer: persistence raises events; projections and the notifier subscribe.
        self.bus=bus or EventBus()
        for event_type in sorted(EVENT_TYPES):
            self.bus.subscribe(event_type,self.project_domain_event)
        self.bus.subscribe('snapshot_saved',self.enqueue_notification)
        with self.transaction() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS reports(body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,report_id INTEGER NOT NULL,
                    kind TEXT NOT NULL,at TEXT NOT NULL,payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS observations(report_id INTEGER PRIMARY KEY,body TEXT NOT NULL,config TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS commands(key TEXT PRIMARY KEY,digest TEXT NOT NULL,result TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY,report_id INTEGER NOT NULL,
                    kind TEXT NOT NULL,payload TEXT NOT NULL,key TEXT NOT NULL UNIQUE,status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL,error TEXT);
                CREATE TABLE IF NOT EXISTS effects(key TEXT PRIMARY KEY,report_id INTEGER NOT NULL,body TEXT NOT NULL,at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS provider_actions(key TEXT PRIMARY KEY,report_id INTEGER NOT NULL,phase TEXT NOT NULL,
                    plan_digest TEXT NOT NULL,status TEXT NOT NULL,at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS corrections(id INTEGER PRIMARY KEY,mechanism TEXT NOT NULL,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS domain_events(id INTEGER PRIMARY KEY,report_id INTEGER NOT NULL,
                    snapshot_event_id INTEGER,type TEXT NOT NULL,actor TEXT NOT NULL,at TEXT NOT NULL,
                    note TEXT NOT NULL,before TEXT,after TEXT,data TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS domain_events_report ON domain_events(report_id,id);
            ''')
            if 'lease_until' not in {r[1] for r in db.execute('PRAGMA table_info(outbox)')}:
                db.execute('ALTER TABLE outbox ADD COLUMN lease_until REAL')
            if 'lease_owner' not in {r[1] for r in db.execute('PRAGMA table_info(outbox)')}:
                db.execute('ALTER TABLE outbox ADD COLUMN lease_owner TEXT')

    @contextmanager
    def transaction(self):
        db=sqlite3.connect(self.path,timeout=20)
        try:
            db.execute('PRAGMA busy_timeout=20000')
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:db.close()

    @staticmethod
    def now():return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def action_count(db):
        return db.execute("SELECT (SELECT count(*) FROM effects WHERE julianday(at)>=julianday('now','-1 hour')) + (SELECT count(*) FROM provider_actions WHERE julianday(at)>=julianday('now','-1 hour'))").fetchone()[0]

    def save(self,db,report,kind,details=None):
        if report.get('follow_up',{}).get('plan'):
            from core.load_shedding import digest
            report['follow_up_digest']=digest(report['follow_up']['plan'])
        if report.get('state')=='AWAITING_APPROVAL':report.setdefault('approval_requested_at',self.now())
        follow=report.get('follow_up',{})
        if follow.get('state')=='AWAITING_APPROVAL' and follow.get('plan'):
            if kind=='plan-follow-up':follow['approval_requested_at']=self.now()
            else:follow.setdefault('approval_requested_at',self.now())
        saga=report.get('git_saga',{})
        if saga.get('status')=='AWAITING_APPROVAL':saga.setdefault('approval_requested_at',self.now())
        from core.ladder import active as active_step
        if active_step(report):
            report['plan_digest']=active_step(report)['digest']
        elif report.get('proposal') and report.get('attribution'):
            from core.incidents import plan_digest
            report['plan_digest']=plan_digest(report)
        life=lifecycle.ensure(report)
        if report.get('state')!=life['status']:
            raise lifecycle.IllegalTransition(
                f"Incident status {report.get('state')} was set outside the lifecycle (recorded status {life['status']}).")
        pending=drain(report)
        body=json.dumps(report)
        db.execute('UPDATE reports SET body=? WHERE rowid=?',(body,report['report_id']))
        event_id=db.execute('INSERT INTO events(report_id,kind,at,payload) VALUES(?,?,?,?)',
                   (report['report_id'],kind,self.now(),json.dumps(dict(snapshot=report,details=details or {})))).lastrowid
        for event in pending:
            self.bus.publish(dict(event,incident_id=report['report_id'],snapshot_event_id=event_id,at=self.now()),db)
        self.bus.publish(dict(type='snapshot_saved',incident_id=report['report_id'],snapshot_event_id=event_id,
                              kind=kind,state=report.get('state')),db)

    def record_event(self,db,incident_id,event):
        """Publish a domain event that changes no incident state (for example a refused command)."""
        self.bus.publish(dict(event,incident_id=incident_id,snapshot_event_id=None,at=self.now()),db)

    # Subscribers -----------------------------------------------------------------------------------------
    def project_domain_event(self,event,db):
        """Audit projection: append the domain event to the queryable history."""
        db.execute('INSERT INTO domain_events(report_id,snapshot_event_id,type,actor,at,note,before,after,data) VALUES(?,?,?,?,?,?,?,?,?)',
                   (event['incident_id'],event.get('snapshot_event_id'),event['type'],event.get('actor') or 'platform',
                    event.get('at') or self.now(),event.get('note') or '',json.dumps(event.get('before')),
                    json.dumps(event.get('after')),json.dumps(event.get('data') or {})))

    def enqueue_notification(self,event,db):
        """Notifier: one durable outbox notification per saved incident change."""
        event_id=event['snapshot_event_id']
        body=dict(id=event_id,incident_id=event['incident_id'],kind=event['kind'],state=event['state'],idempotency_key=f'event:{event_id}')
        db.execute('INSERT INTO outbox(report_id,kind,payload,key,created_at) VALUES(?,?,?,?,?)',
                   (event['incident_id'],'notification',json.dumps(body),f'notify:{event_id}',self.now()))

    # Read side (CQRS) ------------------------------------------------------------------------------------
    def domain_history(self,incident_id,db=None):
        if db is None:
            with self.transaction() as conn:return self.domain_history(incident_id,conn)
        return [dict(id=r[0],entity_id=r[1],snapshot_event_id=r[2],type=r[3],actor=r[4],at=r[5],note=r[6],
                     before=json.loads(r[7]) if r[7] else None,after=json.loads(r[8]) if r[8] else None,data=json.loads(r[9]))
                for r in db.execute('SELECT id,report_id,snapshot_event_id,type,actor,at,note,before,after,data '
                                    'FROM domain_events WHERE report_id=? ORDER BY id',(incident_id,))]

    def lifecycle_view(self,incident_id):
        with self.transaction() as db:
            report=self.get(incident_id,db)
            events=self.domain_history(incident_id,db)
        rebuilt=lifecycle.rebuild(events)
        return dict(incident_id=incident_id,status=lifecycle.current(report),rebuilt_status=rebuilt,
                    consistent=rebuilt in (None,lifecycle.current(report)),allowed_next=lifecycle.allowed(report),
                    transitions=report.get('lifecycle',{}).get('transitions',[]),definition=lifecycle.describe())

    def get(self,incident_id,db=None):
        if db is None:
            with self.transaction() as conn:return self.get(incident_id,conn)
        row=db.execute('SELECT body FROM reports WHERE rowid=?',(incident_id,)).fetchone()
        if row is None:raise ValueError('Unknown incident.')
        return self.current(json.loads(row[0]))

    def list(self):
        with self.transaction() as db:
            return [self.current(json.loads(r[0])) for r in db.execute('SELECT body FROM reports ORDER BY rowid DESC')]

    @staticmethod
    def current(report):
        """Read a stored report with Section 9 status names (records saved before the lifecycle used older ones)."""
        lifecycle.ensure(report)
        return report

    def history(self,incident_id):
        with self.transaction() as db:
            return [dict(id=r[0],kind=r[1],at=r[2],**json.loads(r[3])) for r in db.execute(
                'SELECT id,kind,at,payload FROM events WHERE report_id=? ORDER BY id',(incident_id,))]

    def rebuild(self,incident_id):
        events=self.history(incident_id)
        if not events:raise ValueError('No event stream for incident.')
        state=None
        for event in events:state=event['snapshot']
        return state

    def controls(self,incident_id,db=None):
        if db is None:
            with self.transaction() as conn:return self.controls(incident_id,conn)
        global_row=db.execute("SELECT body FROM settings WHERE key='global'").fetchone()
        local=db.execute('SELECT body FROM settings WHERE key=?',(f'controls:{incident_id}',)).fetchone()
        controls=json.loads(local[0]) if local else dict(level='L1')
        controls['kill_switch']=bool(global_row and json.loads(global_row[0]).get('kill_switch'))
        if controls['kill_switch']:
            controls['configured_level']=controls['level']
            controls['level']='L0'
        return controls

    def replay(self,incident_id):
        events=self.history(incident_id)
        if not events:raise ValueError('No event stream for incident.')
        timeline=[]
        for event in events:
            item={key:event[key] for key in ('id','kind','at','details')}
            item['state']=event['snapshot'].get('state')
            if event['kind']=='agent_step':
                item['step']=event['snapshot']['agent']['trajectory'][-1]
            timeline.append(item)
        return dict(events[-1]['snapshot'],timeline=timeline)

    def effect_count(self,incident_id):
        with self.transaction() as db:
            return db.execute('SELECT count(*) FROM effects WHERE report_id=?',(incident_id,)).fetchone()[0]

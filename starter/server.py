"""Local operator API and interface. Run a separate worker against the same database."""
import argparse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import urlsplit,parse_qs
from threading import Event, Thread
import yaml

from application import Application


def readiness(app):
    with app.store.transaction() as db:
        row=db.execute("SELECT body FROM settings WHERE key='worker'").fetchone()
        worker=json.loads(row[0]) if row else {}
        at=worker.get('heartbeat')
        fresh=bool(at and (datetime.now(timezone.utc)-datetime.fromisoformat(at)).total_seconds()<30)
        result=dict(status='ready' if fresh else 'degraded',store=True,worker=fresh,
                    reason=None if fresh else 'Worker heartbeat missing or stale')
    platform=app.platform_status()
    result.update(mode=platform['mode'],unavailable=platform['unavailable'],unknown_dependencies=platform.get('unknown_dependencies',[]))
    return result


def make_server(host,port,database,config=None):
    app=Application(database,config)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,fmt,*args):pass

        def respond(self,status,body,kind='application/json'):
            data=json.dumps(body).encode() if kind=='application/json' else body.encode()
            self.send_response(status)
            self.send_header('Content-Type',kind+'; charset=utf-8')
            self.send_header('Content-Length',str(len(data)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'")
            self.end_headers();self.wfile.write(data)
            app.health.record_request(time.monotonic()-getattr(self,'began',time.monotonic()),success=status<500)

        def do_GET(self):
            self.began=time.monotonic()
            try:
                if self.path=='/healthz':
                    with app.store.transaction() as db:db.execute('SELECT 1')
                    return self.respond(200,dict(status='healthy',instance=os.getenv('HOSTNAME',str(os.getpid()))))
                if self.path=='/readyz':
                    health=readiness(app)
                    return self.respond(200 if health['status']=='ready' else 503,health)
                if self.path=='/incidents':return self.respond(200,app.store.list())
                if self.path=='/scenarios':
                    from load_fixture import SCENARIOS
                    return self.respond(200,list(SCENARIOS))
                if urlsplit(self.path).path=='/changes':
                    from adapters import window,epoch
                    query=parse_qs(urlsplit(self.path).query)
                    first,last=window(query.get('start',[''])[0],query.get('end',[''])[0])
                    records={}
                    with app.store.transaction() as db:
                        for body, in db.execute('SELECT body FROM observations ORDER BY report_id DESC LIMIT 32'):
                            data=json.loads(body)
                            for change in data.get('change_events',data.get('config_revisions',[])):
                                stamp=change.get('at',change.get('committed_at'))
                                if stamp and first<=epoch(stamp)<=last:
                                    records[json.dumps(change,sort_keys=True)]=change
                    return self.respond(200,dict(changes=list(records.values())[:1000],source='stored observation/change-event aggregation'))
                if self.path=='/platform':return self.respond(200,app.platform_status())
                if self.path=='/metrics':return self.respond(200,app.health.prometheus(app.platform_status()),'text/plain')
                if self.path=='/slo/export':
                    from core.slo import prometheus_rules
                    return self.respond(200,prometheus_rules(app.config))
                if self.path in ('/','/operator.js','/operator.css'):
                    name={'/':'operator.html','/operator.js':'operator.js','/operator.css':'operator.css'}[self.path]
                    kind={'/':'text/html','/operator.js':'application/javascript','/operator.css':'text/css'}[self.path]
                    return self.respond(200,(Path(__file__).parent/'web'/name).read_text(encoding='utf-8'),kind)
                if self.path=='/lifecycle':
                    from core.lifecycle import describe
                    return self.respond(200,describe())
                entity=re.fullmatch(r'/history/(\d+)',self.path)
                if entity:
                    rid=int(entity[1]);app.get(rid)
                    return self.respond(200,app.store.domain_history(rid))
                match=re.fullmatch(r'/incidents/(\d+)/(events|lifecycle)',self.path)
                if match:
                    rid=int(match[1]);app.get(rid)
                    return self.respond(200,app.store.domain_history(rid) if match[2]=='events' else app.store.lifecycle_view(rid))
                match=re.fullmatch(r'/incidents/(\d+)(?:/(history|controls|replay|review|effects))?',self.path)
                if match:
                    rid=int(match[1]);mode=match[2]
                    app.get(rid)
                    from core.learning import post_incident_review
                    result=(dict(count=app.store.effect_count(rid)) if mode=='effects' else post_incident_review(app.get(rid),app.store.history(rid)) if mode=='review' else app.store.history(rid) if mode=='history' else app.store.replay(rid) if mode=='replay'
                            else app.store.controls(rid) if mode=='controls' else app.get(rid))
                    return self.respond(200,result)
                self.respond(404,dict(error='Route not found'))
            except (ValueError,OSError) as error:self.respond(404,dict(error=str(error)))
            except Exception as error:self.respond(503,dict(error=str(error),status='degraded'))

        def do_POST(self):
            self.began=time.monotonic()
            try:
                if self.headers.get('Content-Type','').split(';')[0]!='application/json':
                    return self.respond(415,dict(error='Use application/json'))
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=1024*1024:return self.respond(413,dict(error='Body must be between 1 byte and 1 MiB'))
                payload=json.loads(self.rfile.read(size))
                if not isinstance(payload,dict):raise ValueError('JSON object required')
                if self.path=='/platform/observations':
                    if payload.get('role') not in ('team-lead','service-owner') or not payload.get('actor') or not payload.get('reason'):
                        raise PermissionError('A named lead and rationale are required for health observations.')
                    from platform_health import record_health_signals
                    return self.respond(200,record_health_signals(app.store,payload.get('observation')))
                if self.path=='/incidents':
                    if 'scenario' not in payload or set(payload)-{'scenario','alert_trace_ids'}:raise ValueError('Supply a scenario and optional alert trace IDs')
                    return self.respond(201,app.create(payload['scenario'],payload.get('alert_trace_ids')))
                match=re.fullmatch(r'/incidents/(\d+)/([a-z-]+)',self.path)
                if not match:return self.respond(404,dict(error='Route not found'))
                return self.respond(200,app.command(int(match[1]),match[2],payload,self.headers.get('Idempotency-Key','')))
            except PermissionError as error:self.respond(403,dict(error=str(error)))
            except (ValueError,TypeError,KeyError) as error:self.respond(409,dict(error=str(error)))
            except Exception as error:self.respond(503,dict(error=str(error),status='degraded'))
    server=ThreadingHTTPServer((host,port),Handler)
    server.application=app
    return server


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host',default='127.0.0.1')
    parser.add_argument('--port',type=int,default=8001)
    parser.add_argument('--db',default=os.getenv('OPS_DATABASE','platform.sqlite3'))
    parser.add_argument('--config',type=Path,default=os.getenv('OPS_CONFIG') or None)
    args=parser.parse_args()
    server=make_server(args.host,args.port,args.db,yaml.safe_load(Path(args.config).read_text()) if args.config else None)
    stop=Event()
    from dependency_health import DependencyWatcher
    watcher=DependencyWatcher(server.application.config,server.application.store)
    def export():
        while not stop.wait(5):
            try:
                with server.application.health.span('meta'):
                    watcher.observe()
                    server.application.platform_status()
                    server.application.health.flush()
            except (ValueError,OSError):
                # An observation can lose a timestamp race with the other API; retry next cycle.
                continue
    exporter=Thread(target=export,daemon=True);exporter.start()
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:stop.set();exporter.join(timeout=3);server.server_close()


if __name__=='__main__':main()

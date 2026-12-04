"""Small real HTTP workload for the isolated GitOps capacity/recovery demonstration."""
from collections import deque
from datetime import datetime,timezone
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
from threading import Lock,Thread
import time
from urllib.parse import urlsplit,parse_qs

lock=Lock()
active=total=errors=0
samples=deque(maxlen=3601)


def limit():return int(Path('/etc/capacity/maxConnections').read_text().strip())


def sample():
    global total,errors
    while True:
        with lock:samples.append(dict(at=time.time(),total=total,errors=errors,limit=limit()))
        time.sleep(1)


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass

    def respond(self,status,body):
        payload=json.dumps(body).encode()
        self.send_response(status);self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)

    def do_GET(self):
        global active,total,errors
        path=urlsplit(self.path)
        if path.path=='/healthz':return self.respond(200,dict(status='healthy'))
        if path.path=='/config':return self.respond(200,dict(maxConnections=limit()))
        if path.path=='/observations':
            try:after=float(parse_qs(path.query).get('after',['0'])[0])
            except ValueError:return self.respond(400,dict(error='Numeric after required'))
            with lock:body=dict(source='cha-bagan-real-http-demo',samples=[s for s in samples if s['at']>=after])
            return self.respond(200,body)
        if path.path!='/work':return self.respond(404,dict(error='Unknown route'))
        with lock:
            total+=1
            overflow=active>=limit()
            if overflow:errors+=1
            else:active+=1
        if overflow:return self.respond(503,dict(error='Concurrency capacity exhausted'))
        try:
            time.sleep(.2)
            self.respond(200,dict(result='served'))
        finally:
            with lock:active-=1


if __name__=='__main__':
    Thread(target=sample,daemon=True).start()
    ThreadingHTTPServer(('0.0.0.0',8080),Handler).serve_forever()

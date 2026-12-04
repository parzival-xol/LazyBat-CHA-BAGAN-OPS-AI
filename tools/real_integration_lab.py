"""Publish an isolated GitOps demonstration branch without touching the user's index.

Run with --publish only when authorized to publish the reviewed repository snapshot.
No merge to the project's main branch is performed.
"""
import argparse
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile


ROOT=Path(__file__).resolve().parents[1]
BRANCH='hackathon/integration-lab'
REPOSITORY='parzival-xol/LazyBat-CHA-BAGAN-OPS-AI'


def git(*args,env=None,data=None):
    result=subprocess.run(['git','-C',str(ROOT),*args],input=data,capture_output=True,text=True,env=env,timeout=120)
    if result.returncode:raise RuntimeError('Git operation failed: '+result.stderr.strip())
    return result.stdout.strip()


def credentials():
    token=os.getenv('GITHUB_TOKEN') or os.getenv('GH_TOKEN')
    if token:return token
    result=subprocess.run(['git','-C',str(ROOT),'credential','fill'],
        input='protocol=https\nhost=github.com\nusername=parzival-xol\n\n',capture_output=True,text=True,
        env=dict(os.environ,GIT_TERMINAL_PROMPT='0',GCM_INTERACTIVE='never'),timeout=20)
    values=dict(row.split('=',1) for row in result.stdout.splitlines() if '=' in row)
    if not values.get('password'):raise ValueError('Authenticate the GitHub account or provide GITHUB_TOKEN in the process environment')
    return values['password']


def bootstrap(publish=False):
    index=Path(git('rev-parse','--absolute-git-dir'))/'index'
    before=hashlib.sha256(index.read_bytes()).hexdigest() if index.exists() else None
    head=git('rev-parse','HEAD')
    remote=git('remote','get-url','origin')
    if remote.rstrip('/').removesuffix('.git')!='https://github.com/'+REPOSITORY:
        raise ValueError('Origin differs from the explicitly configured hackathon repository')
    if git('ls-remote','origin','refs/heads/'+BRANCH):raise ValueError('Integration branch already exists; reconcile its recorded evidence instead of overwriting it')
    with tempfile.TemporaryDirectory() as directory:
        env=dict(os.environ,GIT_INDEX_FILE=str(Path(directory)/'index'))
        git('read-tree',head,env=env)
        git('add','--all','--','.github','.dockerignore','.gitignore','FrontEnd','README.md','docs','starter','stack','tests','tools',env=env)
        path='stack/kubernetes/demo/capacity.yaml'
        text=(ROOT/path).read_text(encoding='utf-8')
        if 'maxConnections: "1"' not in text:raise ValueError('Expected controlled demonstration capacity field')
        healthy=text.replace('maxConnections: "1"','maxConnections: "20"')
        blob=git('hash-object','-w','--stdin',data=healthy)
        git('update-index','--add','--cacheinfo','100644',blob,path,env=env)
        tree=git('write-tree',env=env)
        base=git('commit-tree',tree,'-p',head,data='Integration lab: real provider adapters and healthy capacity baseline\n')
        blob=git('hash-object','-w','--stdin',data=text)
        git('update-index','--cacheinfo','100644',blob,path,env=env)
        bad=git('commit-tree',git('write-tree',env=env),'-p',base,data='Controlled fault: reduce demonstration HTTP capacity from 20 to 1\n')
    after=hashlib.sha256(index.read_bytes()).hexdigest() if index.exists() else None
    if before!=after:raise RuntimeError('The user index changed during snapshot preparation; stop and inspect before publication')
    result=dict(at=datetime.now(timezone.utc).isoformat(),repository=REPOSITORY,branch=BRANCH,
        baseline_revision=base,fault_revision=bad,index_preserved=True,scope='Isolated deliberate HTTP capacity fault; no production workload or main-branch merge')
    if publish:
        # The credential manager handles HTTPS authentication; no token is passed in arguments.
        git('push','origin',bad+':refs/heads/'+BRANCH)
        result['published']=True
        output=ROOT/'docs/evidence/hosted-lab.json';output.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    else:result['published']=False
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--publish',action='store_true')
    args=parser.parse_args()
    print(json.dumps(bootstrap(args.publish),indent=2))

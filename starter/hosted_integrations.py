"""Provider observations for GitHub and Argo CD; credentials never enter reports."""
import base64
from copy import deepcopy
import hashlib
import json
import os
import re
import ssl
from urllib.parse import quote
from urllib.request import build_opener,HTTPSHandler

import yaml

from adapters import AdapterError,BoundedHTTP,NoRedirect
from git_remediation import _restore,_validate,_digest


def revision(value):
    if not isinstance(value,str) or not re.fullmatch('[0-9a-f]{40}',value):
        raise ValueError('An immutable full Git SHA is required')
    return value


class GitHub:
    def __init__(self,repository,*,token=None,token_env='GITHUB_TOKEN',base='main',required_checks=(),transport=None,approval_mode='github_review'):
        if not isinstance(repository,str) or not re.fullmatch(r'[\w.-]+/[\w.-]+',repository) or '..' in repository:
            raise ValueError('GitHub repository must be owner/name')
        if not isinstance(base,str) or not base or base.startswith('-') or '..' in base or any(c.isspace() for c in base):
            raise ValueError('Configure a valid base branch')
        self.token=token or os.getenv(token_env)
        if not self.token:raise ValueError('GitHub credential is unavailable in the configured environment variable')
        self.repository,self.base=repository,base
        if approval_mode not in ('github_review','application_status'):raise ValueError('Unknown provider approval mode')
        self.approval_mode=approval_mode
        self.required_checks=tuple(required_checks)
        if not self.required_checks or not all(isinstance(x,str) and x.strip() for x in self.required_checks):
            raise ValueError('Explicit required GitHub Actions check names are required')
        self.transport=transport or BoundedHTTP('https://api.github.com',retries=0,max_calls=50,timeout_seconds=10)

    def api(self,path,body=None,method=None,params=None):
        if body is not None and hasattr(self,'guard'):self.guard()
        return self.transport.request('/repos/'+self.repository+path,body=body,method=method,params=params,
            headers={'Authorization':'Bearer '+self.token,'User-Agent':'Cha-Bagan-Ops-AI','Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'})

    def optional(self,path,params=None):
        try:return self.api(path,params=params)
        except AdapterError as error:
            if error.status==404:return None
            raise

    def manifest(self,path,head):
        entry=self.api('/contents/'+quote(path,safe='/'),params={'ref':head})
        if entry.get('type')!='file' or entry.get('encoding')!='base64':raise ValueError('Tracked JSON/YAML file required')
        content=base64.b64decode(entry['content'],validate=False).decode('utf-8')
        return json.loads(content) if path.endswith('.json') else yaml.safe_load(content)

    def mode(self,path,tree):
        result=self.api('/git/trees/'+tree,params={'recursive':1})
        entries=[entry for entry in result.get('tree',[]) if entry.get('path')==path]
        if result.get('truncated') or len(entries)!=1 or entries[0].get('type')!='blob' or entries[0].get('mode') not in ('100644','100755'):
            raise ValueError('An unambiguous tracked regular manifest file is required')
        return entries[0]['mode']

    def pull(self,number,head):
        revision(head)
        if type(number) is not int or number<1:raise ValueError('Positive PR number required')
        value=self.api(f'/pulls/{number}')
        if (value.get('head',{}).get('sha')!=head or value['head'].get('repo',{}).get('full_name')!=self.repository
                or value.get('base',{}).get('repo',{}).get('full_name')!=self.repository or value['base'].get('ref')!=self.base):
            raise ValueError('PR head, repository or base differs from the reviewed plan')
        return value

    def approval(self,number,head,plan_digest=None):
        pull=self.pull(number,head)
        if self.approval_mode=='application_status':
            if not isinstance(plan_digest,str) or not re.fullmatch('[0-9a-f]{64}',plan_digest):raise ValueError('Exact plan digest required for application approval')
            statuses=self.api('/commits/'+head+'/statuses',params={'per_page':100})
            if not isinstance(statuses,list):raise ValueError('Approval status history is unavailable')
            if len(statuses)>=100:raise ValueError('Approval status pagination requires review')
            latest=next((s for s in statuses if s.get('context')=='cha-bagan/human-approval'),None)
            if not latest or latest.get('state')!='success' or latest.get('description')!='Approved plan '+plan_digest or latest.get('creator',{}).get('type')!='User':
                raise ValueError('A current authenticated application approval of this exact plan is required')
            actor=latest['creator']['login'];permission=self.api('/collaborators/'+quote(actor,safe='')+'/permission').get('permission')
            if permission not in ('write','maintain','admin'):raise ValueError('Approval account lacks repository write authority')
            return dict(actor=actor,revision=head,plan_digest=plan_digest,status_id=latest['id'],repository_permission=permission,
                source='github-application-approval',url=latest.get('target_url'))
        reviews=self.api(f'/pulls/{number}/reviews',params={'per_page':100})
        if len(reviews)>=100:raise ValueError('Review pagination requires manual review')
        latest={}
        for review in sorted(reviews,key=lambda r:r['id']):latest[review['user']['login']]=review
        if any(r['state']=='CHANGES_REQUESTED' for r in latest.values()):raise ValueError('A reviewer requests changes')
        # Ignore reviews of earlier commits and bot approvals.
        approved=[r for r in latest.values() if r['state']=='APPROVED' and r.get('commit_id')==head and r['user'].get('type')=='User'
                  and r['user']['login']!=pull.get('user',{}).get('login')]
        for review in approved:
            permission=self.api('/collaborators/'+quote(review['user']['login'],safe='')+'/permission').get('permission')
            if permission in ('write','maintain','admin'):
                return dict(actor=review['user']['login'],revision=head,review_id=review['id'],repository_permission=permission,source='github-review')
        raise ValueError('A repository writer must approve this exact commit through a current human GitHub review')

    def record_application_approval(self,number,head,plan_digest):
        if self.approval_mode!='application_status' or not isinstance(plan_digest,str) or not re.fullmatch('[0-9a-f]{64}',plan_digest):
            raise ValueError('Configure exact-plan authenticated application approval')
        pull=self.pull(number,head)
        try:return self.approval(number,head,plan_digest)
        except ValueError:pass
        # The credential holder records an explicit operator decision; observers cannot create one.
        receipt=self.api('/statuses/'+head,dict(state='success',context='cha-bagan/human-approval',
            description='Approved plan '+plan_digest,target_url=pull['html_url']))
        return dict(status_id=receipt['id'],revision=head,plan_digest=plan_digest,source='github-application-approval')

    def ci(self,number,head):
        self.pull(number,head)
        value=self.api('/commits/'+revision(head)+'/check-runs',params={'filter':'latest','per_page':100})
        checks=value.get('check_runs',[])
        if value.get('total_count',0)>100:raise ValueError('CI pagination requires manual review')
        latest={}
        for check in sorted(checks,key=lambda c:c['id']):
            if check.get('app',{}).get('slug')=='github-actions':latest[check['name']]=check
        required=[latest.get(name) for name in self.required_checks]
        if not all(c and c.get('head_sha')==head and c.get('status')=='completed' and c.get('conclusion')=='success' for c in required):
            raise ValueError('Required Actions checks are missing, incomplete, failed or belong to another revision')
        return dict(revision=head,checks=[dict(name=c['name'],id=c['id'],url=c.get('html_url')) for c in required],source='github-actions')

    def execute(self,command):
        _validate(command)
        path=command.get('path')
        if not isinstance(path,str) or not path.endswith(('.yaml','.yml','.json')) or any(p in ('','.','..') for p in path.split('/')) or '\\' in path or ':' in path or path.startswith('-'):
            raise ValueError('A repository-relative manifest path is required')
        digest=_digest(command);branch='remediation/'+hashlib.sha256(command['key'].encode()).hexdigest()
        ref=self.optional('/git/ref/heads/'+branch)
        if ref:
            head=revision(ref['object']['sha']);commit=self.api('/git/commits/'+head)
            if commit.get('message','').strip()!='Restore '+command['field']+'\n\nRemediation-Command: '+digest:
                raise ValueError('Remote remediation branch belongs to another command')
            detail=self.api('/commits/'+head,params={'per_page':100})
            parents=detail.get('parents',[]);files=detail.get('files',[])
            if (len(parents)!=1 or len(files)!=1 or files[0].get('filename')!=path or files[0].get('status')!='modified'
                    or command.get('base_revision',parents[0]['sha'])!=parents[0]['sha']):
                raise ValueError('Remote remediation branch differs from the reviewed patch')
            base=revision(parents[0]['sha']);parent=self.api('/git/commits/'+base)
            expected=_restore(self.manifest(path,base),command['field'],command['expected'],command['value'])
            if (yaml.safe_dump(self.manifest(path,head),sort_keys=True)!=yaml.safe_dump(expected,sort_keys=True)
                    or self.mode(path,parent['tree']['sha'])!=self.mode(path,commit['tree']['sha'])):
                raise ValueError('Remote remediation manifest differs from the reviewed patch')
        else:
            base=revision(self.api('/branches/'+quote(self.base,safe=''))['commit']['sha'])
            if command.get('base_revision',base)!=base:raise ValueError('Remote base revision changed')
            document=self.manifest(path,base)
            changed=_restore(deepcopy(document),command['field'],command['expected'],command['value'])
            content=json.dumps(changed,indent=2)+'\n' if path.endswith('.json') else yaml.safe_dump(changed,sort_keys=False)
            if command.get('dry_run'):return dict(status='dry_run',base_revision=base,manifest=content)
            parent=self.api('/git/commits/'+base)
            mode=self.mode(path,parent['tree']['sha'])
            blob=self.api('/git/blobs',dict(content=base64.b64encode(content.encode()).decode(),encoding='base64'))
            tree=self.api('/git/trees',dict(base_tree=parent['tree']['sha'],tree=[dict(path=path,mode=mode,type='blob',sha=blob['sha'])]))
            commit=self.api('/git/commits',dict(message='Restore '+command['field']+'\n\nRemediation-Command: '+digest,tree=tree['sha'],parents=[base]))
            head=revision(commit['sha'])
            # A retry reconciles this deterministic remote ref before making another PR.
            self.api('/git/refs',dict(ref='refs/heads/'+branch,sha=head))
        pulls=self.api('/pulls',params={'head':self.repository.split('/')[0]+':'+branch,'base':self.base,'state':'all','per_page':100})
        if len(pulls)>=100:raise ValueError('PR pagination requires manual review')
        matches=[p for p in pulls if p.get('head',{}).get('sha')==head and p.get('base',{}).get('ref')==self.base]
        if len(matches)>1:raise ValueError('Multiple PRs match the command; manual review required')
        if matches:
            pull=matches[0]
            if (pull.get('head',{}).get('repo',{}).get('full_name')!=self.repository
                    or pull.get('base',{}).get('repo',{}).get('full_name')!=self.repository):
                raise ValueError('PR repository differs from the reviewed plan')
            if pull.get('state')!='open':raise ValueError('This remediation PR is already closed; review its outcome')
        elif command.get('dry_run'):return dict(status='dry_run',revision=head,branch=branch)
        else:pull=self.api('/pulls',dict(title='Restore '+command['field'],head=branch,base=self.base,body='Field-level restoration.\n\nRemediation-Command: '+digest))
        return dict(status='pr_open',revision=head,pr=pull['html_url'],pr_number=pull['number'],branch=branch,publication='github',digest=digest)

    def merge(self,number,head,plan_digest=None):
        pull=self.pull(number,head)
        self.approval(number,head,plan_digest);self.ci(number,head)
        if pull.get('merged'):return dict(revision=head,deployed_revision=revision(pull['merge_commit_sha']),pr=pull['html_url'])
        result=self.api(f'/pulls/{number}/merge',dict(sha=head,merge_method='merge'),method='PUT')
        if result.get('merged') is not True:raise ValueError('GitHub refused the approved-head merge')
        return dict(revision=head,deployed_revision=revision(result['sha']),pr=pull['html_url'])

    def close(self,number,head):
        pull=self.pull(number,head)
        if pull.get('merged'):return dict(status='HELD',reason='Merged desired state requires a separately approved compensating PR')
        self.api(f'/pulls/{number}',dict(state='closed'),method='PATCH')
        return dict(status='closed',pr=pull['html_url'])


class ArgoCD:
    def __init__(self,endpoint,application,project,repository,*,branch='main',token=None,token_env='ARGOCD_TOKEN',transport=None,ca_file=None,resource=None):
        if not re.fullmatch('[a-z0-9][a-z0-9.-]*',application) or not project or not repository.startswith('https://'):
            raise ValueError('Configure an explicit Argo application, project and HTTPS Git repository')
        self.application,self.project,self.repository,self.branch=application,project,repository,branch
        self.resource=resource
        self.token=token or os.getenv(token_env)
        if not self.token:raise ValueError('Argo CD credential unavailable')
        self.transport=transport or BoundedHTTP(endpoint,retries=0,max_calls=20,timeout_seconds=10)
        if ca_file:
            self.transport.opener=build_opener(NoRedirect(),HTTPSHandler(context=ssl.create_default_context(cafile=ca_file)))

    def api(self,suffix='',body=None):
        if body is not None and hasattr(self,'guard'):self.guard()
        return self.transport.request('/api/v1/applications/'+self.application+suffix,params={'project':self.project},body=body,headers={'Authorization':'Bearer '+self.token})

    def application_state(self):
        app=self.api();source=app.get('spec',{}).get('source',{})
        if app.get('spec',{}).get('project')!=self.project or source.get('repoURL')!=self.repository or source.get('targetRevision')!=self.branch:
            raise ValueError('Argo application source/project differs from the configured target')
        return app

    def configuration(self,field):
        self.application_state()
        if (not isinstance(self.resource,dict) or set(self.resource)!={'namespace','resourceName','version','kind','group'}
                or not all(isinstance(value,str) and (value or key=='group') for key,value in self.resource.items())):
            raise ValueError('Configure an explicit Argo resource identity')
        if not isinstance(field,str) or not re.fullmatch(r'[A-Za-z_][\w-]*(?:\[\d+\])?(?:\.[A-Za-z_][\w-]*(?:\[\d+\])?)*',field):
            raise ValueError('A dotted resource field is required')
        result=self.transport.request('/api/v1/applications/'+self.application+'/resource',params=dict(project=self.project,**self.resource),
            headers={'Authorization':'Bearer '+self.token})
        try:
            value=json.loads(result['manifest'])
            for token in re.findall(r'[\w-]+',field):value=value[int(token) if token.isdigit() else token]
        except (KeyError,TypeError,IndexError,ValueError) as error:
            raise ValueError('Argo live resource field is unavailable') from error
        return value

    def sync(self,commit):
        revision(commit);app=self.application_state()
        automated=app.get('spec',{}).get('syncPolicy',{}).get('automated')
        if automated is not None and automated.get('enabled',True) is not False:
            return dict(requested_revision=commit,mode='auto-sync-observe',source='argocd-auto-sync')
        result=self.api('/sync',dict(revision=commit,prune=False,dryRun=False))
        return dict(requested_revision=commit,operation=result.get('operation'),source='argocd-api')

    def observe(self,commit):
        revision(commit);app=self.application_state();status=app.get('status',{});operation=status.get('operationState',{})
        if not (status.get('sync',{}).get('status')=='Synced' and status['sync'].get('revision')==commit
                and status.get('health',{}).get('status')=='Healthy' and operation.get('phase')=='Succeeded'
                and operation.get('syncResult',{}).get('revision')==commit and operation.get('finishedAt')):
            raise ValueError('Argo has not confirmed successful, healthy sync of the exact merged revision')
        return dict(revision=commit,source='argocd-api',application=self.application,finished_at=operation['finishedAt'],status=status)

param([switch]$ApplyApplication)
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$local = Join-Path (Split-Path $repo -Parent) '.tools'
$kubeconfig = Join-Path $local 'cha-bagan-e2e.kubeconfig'
$kubectl = 'C:\Program Files\Docker\Docker\resources\bin\kubectl.exe'
function Kube {
    & $kubectl --kubeconfig $kubeconfig --context kind-cha-bagan-e2e @args
    if ($LASTEXITCODE -ne 0) { throw "kubectl failed: $args" }
}
if (-not (Test-Path $kubeconfig)) {
    throw "Create the isolated cluster first: kind create cluster --name cha-bagan-e2e --config $repo/stack/kubernetes/kind.yaml --kubeconfig $kubeconfig"
}
Kube cluster-info
if (-not (Kube get namespace argocd --ignore-not-found)) { Kube create namespace argocd }
$manifest = Join-Path $local 'argocd-v3.6.4-install.yaml'
if (-not (Test-Path $manifest)) {
    & curl.exe -fsSL --retry 3 --connect-timeout 10 --max-time 120 -o $manifest https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.4/manifests/install.yaml
    if ($LASTEXITCODE -ne 0) { throw 'Official Argo CD manifest download failed' }
}
Kube apply -n argocd --server-side --force-conflicts -f $manifest
Kube patch deployment argocd-repo-server -n argocd --patch-file (Join-Path $repo 'stack/kubernetes/argocd-repo-patch.yaml')
# shortcut: one disposable local cluster uses admin; use a scoped account before sharing the endpoint.
Kube patch service argocd-server -n argocd --type merge --patch-file (Join-Path $repo 'stack/kubernetes/argocd-service-patch.yaml')
Kube rollout status deployment/argocd-server -n argocd --timeout=300s
$certificate = Kube get secret argocd-secret -n argocd -o 'jsonpath={.data.tls\.crt}'
[IO.File]::WriteAllBytes((Join-Path $local 'argocd-ca.pem'), [Convert]::FromBase64String($certificate))
$password = Kube get secret argocd-initial-admin-secret -n argocd -o 'jsonpath={.data.password}'
$sessionScript = Join-Path $local 'argocd-session.py'
@'
import sys, json, base64, ssl, urllib.request
from pathlib import Path
p = Path(sys.argv[1])
context = ssl.create_default_context(cafile=str(p / 'argocd-ca.pem'))
endpoint = 'https://localhost:18443'
body = json.dumps({'username': 'admin', 'password': base64.b64decode(sys.stdin.read().strip()).decode()}).encode()
request = urllib.request.Request(endpoint + '/api/v1/session', body, {'Content-Type': 'application/json'})
with urllib.request.urlopen(request, context=context, timeout=20) as response:
    session = json.load(response)
assert session.get('token'), 'Argo CD returned no token'
(p / 'argocd-connection.json').write_text(json.dumps({'endpoint': endpoint, 'ca_file': str(p / 'argocd-ca.pem'), 'token': session['token'], 'application': 'cha-bagan-e2e', 'project': 'cha-bagan'}), encoding='utf-8')
print('TLS-verified Argo CD session saved outside repository')
'@ | Set-Content -Encoding UTF8 $sessionScript
$password | python $sessionScript $local
if ($LASTEXITCODE -ne 0) { throw 'TLS-verified Argo CD login failed' }
Kube rollout status deployment/argocd-repo-server -n argocd --timeout=300s
Kube rollout status statefulset/argocd-application-controller -n argocd --timeout=300s
if ($ApplyApplication) { Kube apply -f (Join-Path $repo 'stack/kubernetes/argocd-application.yaml') }

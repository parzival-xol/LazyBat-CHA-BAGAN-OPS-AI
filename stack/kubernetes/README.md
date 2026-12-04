# Isolated real GitOps integration

Kind v0.33.0 runs a dedicated `cha-bagan-e2e` cluster. Its kubeconfig lives in
`../.tools/cha-bagan-e2e.kubeconfig`, outside this repository. Always pass that
kubeconfig and context `kind-cha-bagan-e2e` to kubectl.

After downloading and checksum-verifying the official Kind binary, run from
the workspace parent:

```powershell
.tools/kind.exe create cluster --name cha-bagan-e2e --config pset_final/stack/kubernetes/kind.yaml --kubeconfig .tools/cha-bagan-e2e.kubeconfig --wait 120s
powershell.exe -NoProfile -ExecutionPolicy Bypass -File pset_final/tools/setup_gitops.ps1
```

The script installs the official pinned Argo CD v3.6.4 non-HA manifest, waits
for the server, repository server and application controller, extracts the
cluster-generated server certificate, and verifies TLS while logging in.
It writes `../.tools/argocd-ca.pem` and `../.tools/argocd-connection.json`.
The connection file contains a local admin token: keep it outside Git and
do not publish it. The endpoint is `https://localhost:18443`.

Once `hackathon/integration-lab` exists on the public source repository, rerun
the script with `-ApplyApplication`. The `cha-bagan` project restricts sources
to that repository and deployments to the `cha-bagan-demo` namespace. Application
`cha-bagan-e2e` reconciles `stack/kubernetes/demo` automatically. The demo
service is mapped to `http://127.0.0.1:18080`.

This setup leaves the existing Compose stack running. The Kubernetes API,
Argo CD and demo ports bind only to loopback. This is a disposable local
integration environment; it uses one node and a local Argo CD admin session.

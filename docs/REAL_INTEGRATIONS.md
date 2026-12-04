# Real GitHub, CI and GitOps evidence

The real isolated lifecycle reached **CLOSED / VERIFIED** on 2026-12-04. This is
an integration demonstration with a deliberately faulty HTTP workload, not a
production incident or an attribution-accuracy benchmark.

| Gate | Observed result |
| --- | --- |
| Hosted PR | [PR #3](https://github.com/parzival-xol/LazyBat-CHA-BAGAN-OPS-AI/pull/3), one manifest field restored from capacity 1 to 20 |
| Reviewed head | `75d438fd222b7e5801373ff5314e4589c27b4721` |
| Real CI | [Backend/fixture job](https://github.com/parzival-xol/LazyBat-CHA-BAGAN-OPS-AI/actions/runs/47370798387/job/145172846670) and [frontend job](https://github.com/parzival-xol/LazyBat-CHA-BAGAN-OPS-AI/actions/runs/47370798387/job/145172846128), both successful on that head |
| Human decision | User explicitly approved the restoration; the authenticated repository owner recorded `cha-bagan/human-approval`, status ID `60681407273`, with the exact plan digest |
| Approval source | **GitHub application-approval status**, not a GitHub native review. No native approving review was observed |
| Merged revision | `d0faf33ee8a27e07a4ab2fe8a1f78da1340f060b`, independently read from the real merged PR |
| Real controller | Kind `cha-bagan-e2e`, Argo CD v3.6.4, application `cha-bagan-e2e`: Synced/Healthy and successful operation at that merge revision |
| Cause removed | Argo's live resource API and the running HTTP workload both reported capacity 20 |
| Recovery hold | 301 measured samples, 300 seconds, 13,258 requests, zero errors; window 16:24:24–16:29:24 UTC (22:24:24–22:29:24 Asia/Dhaka) |
| Closure | Separate human command after the live recovery checks; no fixture recovery counters supplied |

Machine-readable evidence: [final end-to-end proof](evidence/real-provider-e2e.json), [provider run](evidence/real-provider-run.json),
[CI jobs](evidence/real-github-ci.json), [controller bootstrap](evidence/argocd-bootstrap.json).

## Execution path

`hosted_integrations.py` implements GitHub publication, exact-head CI, approval,
merge receipts and Argo API queries with bounded HTTP and verified TLS. Publication
uses deterministic refs and reconciles ambiguous outcomes. Recovery verifies one
changed manifest, its parent, field values/types and file mode before trusting a
recovered branch. No local PR-request file is accepted as hosted publication.

`hosted_worker.py` claims a fenced lease, releases the SQLite transaction before
network operations and rechecks controls/plan before writes and persistence.
Transient failures have bounded retries with the same command identity. Proposal,
merge and sync reservations share the platform hourly budget with other actions;
uncertain reservations remain counted rather than being declared successful.

`observe-git` advances one provider checkpoint. The GitHub mode refuses manually
asserted `git-event` approvals/CI/sync and simulated execution or verification
commands. The normal incident state advances with the saga. Native GitHub review
is the default approval mode and requires a writer other than the PR author.
The single-owner demo uses the separate `application_status` mode: a trusted
operator explicitly records approval, then the observer verifies the status
creator's write/admin authority and exact head/plan. A viewer cannot create an
approval through the observation command. This is not production API login.

The merged PR was observed after an external operator merge. The application
reconciled its actual merge SHA; it does not claim the application performed that
merge. The isolated integration reference was subsequently missing and restored
at the already approved SHA without overwriting a later branch.

Argo's automatic sync owns this application. The adapter observes it instead of
forcing a conflicting manual commit sync. Applications without automatic sync
use the real sync API. A sync acknowledgement or Healthy badge alone cannot pass
recovery: the actual resource must match and the live one-second counter sampler
must supply a contiguous, current five-minute hold with sufficient traffic. Old,
gapped, unhealthy, mismatched-configuration and frozen sampler data are refused.

## Reproduction and inspection

Follow [the cluster setup](../stack/kubernetes/README.md). Tokens and kubeconfig
live in the workspace parent's `.tools` directory, outside Git. The example
[provider configuration](../starter/config/github-argocd.example.yaml) contains
environment variable names, not credentials. Existing Compose services are
independent and remained running.

The current isolated demo has already completed. Inspect it without changing it:

```powershell
python tools/run_real_provider_demo.py status
```

For a fresh, separately named lab, the provided scripts cover private-index
snapshot publication, the controlled fault, real hosted PR, bounded traffic and
one-checkpoint progression. `prepare` deliberately refuses to replace an existing
lab incident; choose new branch/namespace/command identities for a new run rather
than overwriting this evidence. The user's staged index and main branch are not
used as the publication target.

## Remaining boundaries

The controller and workload are real but run on one disposable local Kubernetes
node. No production cluster was contacted. No native review, repository branch
protection, hosted cluster HA or production identity provider is claimed by this
run. The optional protection request was refused by GitHub and is not counted as
passed evidence. After a merged/synced action, compensation remains a separately
approved Git change; it must not silently put the faulty capacity back. The live
run demonstrates success-path recovery, not an approved post-sync compensation
deployment or every provider crash outcome.

The integration branch advanced to a later revision after this run completed.
The final evidence records that current Healthy controller state separately;
the closed run retains the original verified merge SHA and recovery window.

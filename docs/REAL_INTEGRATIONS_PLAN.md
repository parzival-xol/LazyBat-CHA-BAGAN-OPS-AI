# Real integration implementation plan

Goal: run the existing remediation saga against GitHub and a real GitOps
controller, retaining approval, exact revision and fresh recovery requirements.
Design: [REAL_INTEGRATIONS_DESIGN.md](REAL_INTEGRATIONS_DESIGN.md).

- [x] Add failing provider contract tests: authenticated requests, exact-head CI,
  ambiguous PR creation replay, approved-head merge and controller revision checks.
- [x] Implement GitHub/Argo adapters, reusing bounded transport and isolated Git
  field restoration; keep credentials out of events and errors.
- [x] Wire hosted PR publication and real checkpoint observation into the shared
  application/outbox; test that manual assertions cannot bypass live checks.
- [x] Configure the selected test target and authenticated GitHub access.
- [x] Execute a real PR/CI/merge/controller/recovery lifecycle and retain URLs,
  head/merge/deployed SHAs and fresh SLO windows.
- [x] Run regressions and update the checklist with separate implemented,
  contract-tested and end-to-end-verified statuses.

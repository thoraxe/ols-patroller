# 0047. A broken push path warns at startup; it never blocks

Date: 2026-12-23 · Status: proposed

## Context

The v0.4.2 release apply on ols-demo-2 ran from a clean checkout. The
operator's `patches: - path: deploy-key-patch.yaml` entry lives in an
uncommitted `kustomization.yaml` edit (ADR 0012's procedure), so a clean
checkout has no patches entry. The apply silently reset the Deployment to the
base spec. It dropped the `deploy-key` volume and `GIT_SSH_COMMAND` while the
Secret still carried `PATROL_WIKI_REMOTE`, so every wiki push failed with only
the push's own per-attempt warning. No push ran for six days (an unrelated
credential outage masked it). The first symptom was
`wiki push attempt 1/3 failed (Host key verification failed.)` (#148).

Issue #148 offered three option families: document the hazard, make the wiring
survive or verify itself, or a startup self-check. Making the wiring survive
applies is rejected here: ADR 0012 keeps the base manifests self-contained, and
a committed patch referencing a server-side-only Secret would block every fresh
install's pod creation.

## Decision

Three coordinated pieces, none of which makes the push mandatory:

- **Warn, never block.** `main()` runs the push-path self-check at startup
  (`wiki-memory.md` rule 4e1). The pure
  `push_path_warning(remote, ssh_command, in_cluster)` returns a warning when
  `PATROL_WIKI_REMOTE` names an SSH remote and the path is unusable: an
  in-cluster run with no `GIT_SSH_COMMAND` (the incident's condition — the
  container has no ambient key or known hosts), or a `GIT_SSH_COMMAND` whose
  named identity files are all missing or unreadable. The warning is one stderr
  line. The patrol still runs, and the push still runs per rule 4e. "Fail
  loudly" at the application layer means a named startup warning, not a failed
  patrol — rule 4e's local-first stands.
- **Startup, once per process.** The wiring (env, mounts) is fixed at pod start
  and cannot change under a running pod, so a per-patrol check would re-report
  an unchanged state; the push's own per-attempt warnings already repeat on
  every patrol that pushes.
- **In-cluster scoped by `KUBERNETES_SERVICE_HOST`.** Off-cluster, an unset
  `GIT_SSH_COMMAND` is legitimate (ambient ssh keys), so the unset-command leg
  warns only in-cluster. The identity-file leg warns anywhere: a named missing
  file is broken everywhere.
- **Verify after apply, and say so in the procedures.** The deploy-key and
  Releasing procedures (`in-cluster-deployment.md` rules 16c/16e/17, README)
  tell the operator to restore their local `patches:` entries before any apply
  and to verify `GIT_SSH_COMMAND` on the live Deployment after it. Checking the
  real env beats a sentinel annotation: one command, no template change, and it
  verifies the wiring itself, not a marker for it.

## Consequences

A stripped or broken push path is visible at the next pod start or the next log
read, not at the next push. Local dev and dry runs are untouched: no remote, no
check; off-cluster, no unset-command warning. The deploy-key wiring stays
opt-in (ADR 0012). Replication stays housekeeping: no notification fires for a
push-path warning — notifications carry findings and failures, and the digest
covers long-standing entries (#35).

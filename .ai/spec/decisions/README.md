# Decisions

Architecture decision records (ADRs). One file per decision, named `NNNN-slug.md`
(zero-padded sequence + short slug). Seeded from decisions discovered during spec
exploration; new significant decisions get a new record.

## Format

```markdown
# NNNN. <Title>

Date: YYYY-MM-DD · Status: proposed | accepted | superseded by NNNN

## Context
<The forces at play; what problem demanded a decision>

## Decision
<What was chosen, in one or two sentences>

## Consequences
<What becomes easier/harder; follow-ups and their tickets>
```

## Index

| ADR | Title |
|---|---|
| [0001](0001-deepagents-engine.md) | deepagents as the patrol engine |
| [0002](0002-shape-pass-not-tool-strategy.md) | Shape pass instead of in-agent ToolStrategy |
| [0003](0003-git-backed-wiki.md) | Git-backed wiki instead of an MCP memory service |
| [0004](0004-readonly-with-delegated-remediation.md) | Read-only patrol with delegated remediation |
| [0005](0005-pinned-requirements-for-image.md) | Pinned requirements.txt for the image; uv header stays for dev |
| [0006](0006-cluster-reader-binding.md) | Bind to the built-in cluster-reader, not a bespoke read-only role |
| [0007](0007-scc-fsgroup-writable-wiki.md) | /wiki writability via the SCC-assigned fsGroup |
| [0008](0008-ci-published-image.md) | Post-merge CI publishes the image; the manifests deploy it |
| [0009](0009-wire-level-fake-endpoint-e2e.md) | Wire-level fake endpoint for the e2e, not a class-level fake model |
| [0010](0010-release-retag-not-rebuild.md) | Release tags are registry-side retags of the sha image, not rebuilds |
| [0011](0011-wiki-skeleton-stamped-counters.md) | Wiki skeleton: validated structure, stamped counters, one repair pass |
| [0012](0012-opt-in-deploy-key-wiring.md) | Opt-in deploy-key wiring via a committed example patch |
| [0013](0013-recheck-guard-bounded-citations.md) | Recheck commands are guard-bounded citations |
| [0014](0014-process-enforced-stale-entry-expiry.md) | Stale-entry expiry is process-enforced, counted in accepted writes |
| [0015](0015-wiki-stats-offline-prose-churn.md) | Wiki stats: an offline command; churn is prose-keyed over a bounded git window |
| [0016](0016-sweep-taught-not-guard-enforced.md) | Sweep efficiency is taught, not guard-enforced |
| [0017](0017-working-set-wiki-not-log.md) | The wiki is a working set; git history is the archive |
| [0018](0018-reporting-pass-own-request-bound.md) | Per-call-shape request bounds: 300 s exploration, 900 s structured reporting |
| [0019](0019-empty-wiki-is-a-failed-report.md) | An empty `updated_wiki` is a failed report, not a no-op signal |
| [0020](0020-one-event-loop-per-process.md) | One event loop per process in loop mode |
| [0021](0021-reporting-pass-own-token-bound.md) | Per-call-shape completion-token bounds: 16k exploration, 64k structured reporting |
| [0022](0022-minimal-write-advances-the-clock.md) | The minimal-write fallback advances the patrol clock |
| [0023](0023-apprise-multi-sink-notifications.md) | apprise for multi-sink notifications |
| [0024](0024-total-failure-joins-the-minimal-write-net.md) | Total reporting failure joins the minimal-write net |
| [0025](0025-wiki-size-feedback-not-prose-compaction.md) | Wiki budget feedback goes to the model, not through prose compaction |
| [0026](0026-notification-dedup-state-change.md) | Notification dedup is state-change keyed against the wiki |
| [0027](0027-cost-control-without-scoping.md) | Cost control without scoping: token soft-stop, decoupled soft target, head+tail |
| [0028](0028-secret-access-banned-in-full.md) | Secret access is banned in full: any command containing `secret` is refused, names/metadata included; local-file/credential flags are refused too |
| [0029](0029-host-portable-text-io.md) | Host-portable text I/O: UTF-8 and LF are pinned, not inherited from the locale |
| [0030](0030-derived-network-egress-allowlist.md) | Derived network egress allowlist: default-deny rendered from the process's own egress config, not a hand-kept CIDR list |
| [0031](0031-bound-the-shape-pass-with-a-ceiling-aware-retry.md) | Bound the shape pass with a ceiling-aware retry: reporting `max_tokens` 32k, gateway-failure retry compacts smaller and asks for brevity (values amended by [0034](0034-first-attempt-cheap-and-a-24k-report-bound.md) and [0036](0036-retune-the-report-bound-to-28k.md)) |
| [0032](0032-no-patrol-history-prose.md) | No patrol-history prose in the wiki: taught by contract and prompt, never stripped or validated |
| [0033](0033-process-owned-carry-of-the-notify-clock.md) | Process-owned carry of the notify clock: `carry_last_notified` restores the old on-disk `last_notified` on every shared entry, so a rewrite that drops the pair cannot reset the digest cadence |
| [0034](0034-first-attempt-cheap-and-a-24k-report-bound.md) | Make the first reporting attempt the cheap one: one 500-char compaction cap (retry constant retired), a contract concision ask, and `REPORT_MAX_TOKENS` 24000 (value retuned to 28000 by [0036](0036-retune-the-report-bound-to-28k.md)) |
| [0035](0035-release-pinned-manifests.md) | Release-pinned manifests: the default image tag is the current `vX.Y.Z` release, the pin commits before the tag, published tags never move, and `:main` is a local override |
| [0036](0036-retune-the-report-bound-to-28k.md) | Retune the reporting completion bound to 28000: +4000 over the bound the v0.3.2 soak exhausted, inside the gateway window at the slowest measured throughput, #97's cheap shape unchanged (value amended by [0046](0046-retune-the-report-bounds-on-the-137-soak.md)) |
| [0037](0037-plain-english-ste-for-specs.md) | Spec prose uses plain English and ASD-STE100: short sentences, one idea per sentence, one word for one thing; new and changed text only |
| [0038](0038-bound-closed-anomaly-entries-by-size.md) | Bound closed anomaly entries by size: whole-line head+tail truncation at `WIKI_ANOMALY_ENTRY_CHARS` (400 characters), metadata line and fences intact (amends [0017](0017-working-set-wiki-not-log.md)'s rejection of truncation) |
| [0039](0039-one-repo-one-branch-per-cluster.md) | One wiki repo, one branch per cluster: the ref layout `cluster/<CLUSTER_ID>` is the fleet index; the spoke init branch, same-named best-effort push (never force), and hub read procedure; adopted repos keep their branch |
| [0040](0040-pre-report-failure-notifies-without-a-write.md) | A pre-report patrol failure notifies without a write: one FAILURE notification naming the error, the exception re-raised unchanged, and no minimal write (the patrol attempted no report and verified nothing) |
| [0041](0041-process-owned-cluster-target.md) | The cluster target is process configuration: `PATROL_API_SERVER` and `PATROL_API_TOKEN` build a private kubeconfig for every kubectl call; the guard still refuses model-supplied endpoints and credentials (0040 reserved by #119) |
| [0042](0042-readable-spec-documents.md) | Readable spec documents: a 500-character cap on non-fenced lines in `.ai/spec/` and the top-level docs, short table rows with detail below the table, and one cell count per table block (#124; amends [0037](0037-plain-english-ste-for-specs.md)'s new-and-changed-text scope for the shape rules) |
| [0043](0043-curated-offline-runbook-index.md) | Runbook access starts as a curated offline index: an operator-supplied, read-only manifest of runbook references with symptom tags; the model gets candidate links, never the doc body; live search is deferred to its own safety ADR (#41) |
| [0044](0044-bound-conversation-growth.md) | Bound conversation growth with excerpt compaction: a pure tiered compactor over the model-facing exploration request, taught windowed log pulls alongside it, and the token budget left at 500,000 (#138) |
| [0045](0045-chunked-reporting-pass.md) | Chunk the reporting pass across the gateway window: a head call plus section-keyed wiki-chunk calls, each inside the existing per-call bounds, with a hard-coded per-patrol completion budget of 60000 tokens — the ~900 s gateway request cap, not the token bound, is the real constraint on reasoning models (#137; both values amended by [0046](0046-retune-the-report-bounds-on-the-137-soak.md)) |
| [0046](0046-retune-the-report-bounds-on-the-137-soak.md) | Retune the report bounds on the #137 soak: per-call `REPORT_MAX_TOKENS` 28000 → 40000 (the token bound, not the ~900 s clock, binds the chunked calls; the window guard restated on the payload's ~100 tok/s) and per-patrol `REPORT_PATROL_TOKENS` 60000 → 100000 (the four patrols spent 66–83k and the stop fired on 2 of 4) (#142) |
| [0047](0047-warn-dont-block-on-a-broken-push-path.md) | A broken push path warns at startup, it never blocks: the pure push-path self-check (in-cluster needs `GIT_SSH_COMMAND`; its identity files must be readable) plus restore-and-verify apply procedures; the base manifests stay self-contained (#148) |

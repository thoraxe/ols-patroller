# 0043. Runbook access starts as a curated offline index

Date: 2026-11-30 · Status: proposed

## Context

Teams keep runbooks for anomalies they see again. The patroller rediscovers each
anomaly and re-derives a hypothesis every patrol. #41 asks it to reference the
team's own documentation.

A link field alone does not solve discovery. The hard problem is relevance: pick
the right runbook from many. The wiki entry can carry a link, but only after
someone made the match.

The patroller is read-only. Its tool surface is small: `read_file` and
`kubectl_readonly` (`safety-model.md` layer 2). Network egress is an explicit
allowlist (`egress-control.md`). Live search of a docs platform would add egress,
credentials, output caps, and time bounds. It also needs a prompt-injection
posture, because fetched runbook text is untrusted input.

The wiki stays a document. It links out to the runbook. It does not inline the
runbook body (#41).

## Decision

Start with a curated, operator-supplied, read-only index. The operator or CI
exports it from the docs platform. Each record names the runbook:

- `id`, `title`, and `url`;
- symptom tags: alert name, reason, resource kind, phase, component;
- a one-line summary.

The index is a bounded file mounted or passed to the patroller. The model reads
it with the existing read tool. It receives candidate references only, matched
against the facts it observed. It never receives the runbook body.

A wiki entry caches the matched reference in a `runbook:` metadata key. Later
patrols reuse the match, so the knowledge compounds.

Live search (a read-only `search_docs` tool) is deferred. It needs its own ADR
and safety review. So do full-text ingest and embeddings.

## Consequences

- Easier: no egress, credential, or tool-surface change. Retrieval is offline,
  bounded, deterministic, and testable. The wiki links out and stays a document.
- Harder: someone must curate and refresh the index. Weak tags give weak
  retrieval. The index can drift from the docs platform.
- The `runbook:` key needs schema work. It joins the optional extra keys, like
  `recheck:` (rule 12a). It interacts with entry expiry and the report contract.
- Deferred: live search, full-text ingest, embeddings, and reading a runbook
  during a patrol. Those are remediation-adjacent and need an ADR.
- Follow-ups: #41 stage 1a (index format and lookup), then stage 1b (the
  `runbook:` key and the report contract). A live-search ADR follows only if the
  index proves too coarse.

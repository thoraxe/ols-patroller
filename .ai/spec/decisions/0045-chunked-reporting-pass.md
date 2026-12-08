# 0045. Chunk the reporting pass across the gateway window

Date: 2026-11-28 · Status: proposed

## Context

The v0.4.1 soak on `ols-demo-2` (`rits/zai-org/glm-5-3`) measured the reporting
pass's real constraint. `REPORT_MAX_TOKENS` (28000, ADR 0036) must hold **both**
the model's reasoning tokens **and** the entire re-emitted wiki. The reasoning
baseline for this payload is 13,000–17,000 tokens. A wiki that needs ~6k leaves
~11k of headroom — and any wiki near the 20,000-character soft budget tips the
pass into guaranteed truncation:

- Reporting prompt + real wiki (20.2–20.5k chars): `out 28000` (the cap) at
  888–900 s, truncated or 504, on four consecutive attempts across two patrols.
- The 504 is an upstream proxy page at ~901–902 s, so the ~900 s cap is the
  **gateway's**, not the client's. Raising the bound alone trades truncation for
  a 504 that also burns the retry.
- Output throughput on this payload shape ranged 24–95 tok/s across the window
  (ADR 0036's guard assumed 35) — the rate is variance, not a constant.
- A lighter-reasoning model (`DeepSeek-V4.1-Flash`) parsed the same prompt with
  a *larger* wiki in 78 s, so the failure is the reasoning budget, not the
  prompt. 3 of 13 patrols on `glm-5-3` failed; 10 recovered on the same code.

Cost is not the obstacle — tens of thousands of completion tokens is cents at
per-million pricing. The obstacle is that one request cannot carry a 50–100k
completion budget: the gateway caps a request at ~900 s.

## Design space (the issue's options)

1. **Chunked reporting** — keep each request inside the window and spend a
   per-patrol budget of 50–100k across 2–4 calls.
2. **Emit a delta, not the full wiki** — shrinks the required output, but the
   wiki contract (`updated_wiki` is the full document, rule 5) would need a
   merge semantics the validator and the repair passes would both have to own;
   a larger contract change for the same relief.
3. **Raise the bound to the window maximum** (~31–45k depending on the rate) —
   cheap, but a slow day still 504s, and 50–100k stays unreachable.
4. **Ask the gateway owner to raise the ~900 s cap** — would make 1–3
   unnecessary; outside this repo's control.

## Decision

Option 1. The reporting pass emits one report across a sequence of structured
calls (`reporting-notifications.md` rule 6a):

- A **head call** (`ReportHead`: findings + notifications), then **wiki-chunk
  calls** (`WikiChunk`: one `content` field), each returning designated
  sections of the wiki over a plan computed by the pure `plan_wiki_chunks`
  from the wiki in play — greedy packing of the five canonical sections at
  `REPORT_CHUNK_CHARS` (10000) measured characters, at most
  `REPORT_WIKI_CHUNKS` (3) chunks, the first chunk carrying the frontmatter.
  Assembly is the pure `assemble_wiki`; each parsed chunk is gated by the pure
  `chunk_section_errors` before acceptance.
- A per-patrol completion budget, `REPORT_PATROL_TOKENS` = **60000**, hard
  coded, enforced across the report pass's calls and retries (rule 8c): at or
  above the budget the pass stops, the findings deliver, the wiki stays
  unchanged — the rule-7b outcome family. 60000 satisfies
  `2 × REPORT_MAX_TOKENS ≤ 60000 ≤ 4 × REPORT_MAX_TOKENS`: two full-bound
  calls fit, and the pass stays inside the 2–4-call window the issue names.
- The per-call bounds are unchanged (`REPORT_MAX_TOKENS` 28000,
  `REPORT_TIMEOUT` 900 s), so the ADR 0036 invariant —
  `REPORT_MAX_TOKENS ≤ window × slowest observed tok/s` — now holds **per
  request**, which is the only place it can hold.
- The repair modes (rules 7a/7d) are chunked on the same plan from their own
  wiki in play; their one-invocation bounds are unchanged and they sit outside
  the patrol budget. The repair call no longer re-emits findings or
  notifications — the process carries the first report's forward, which is
  strictly more reliable than a re-emission.

Why sections and not a free-running continuation: a section-keyed plan is
deterministic, pure, and testable; the model cannot drift the chunk boundaries;
and the assembled document is exactly the wiki the validator already judges.
Why the head is a separate call: findings are small and the wiki chunks need
them in context, so the head both spends little and feeds the chunks.

## Consequences

- A reasoning model with a 13–17k baseline gets ~11k of wiki budget per chunk
  instead of ~11k for the whole wiki — a budget-sized wiki fits in two chunks
  with headroom, and the per-patrol spend is stated and measured (the spend
  line) instead of inferred from 504s.
- The happy path costs one extra request's input prefill (the head call, and
  each chunk re-carries the compacted conversation). Input is cheap; the
  constraint being solved is output and wall clock per request.
- More moving parts in the pass: a plan, per-chunk gates, budget accounting,
  and per-call attempt semantics (rule 7j). All are pure or log-only; the
  write tail, the `PatrolReport` contract, and every failure net (rules 7b,
  7i, 33) are unchanged — a chunk sequence that cannot complete is exactly
  today's empty-`updated_wiki` arrival.
- The suite pins the constants and their inequality guards, the planner and
  gate matrices, the prompt wiring, the budget stop, and the log-line labels;
  the acceptance evidence is the issue's soak — a reasoning-model patrol
  completing on a wiki at or above the soft budget, with the spend line
  stating the budget — and it is not a test.
- If a soak shows the 60000 budget routinely binding, raising it is another
  spec change with a fresh soak (ADR 0034's rule for bound retunes, applied to
  the patrol budget).

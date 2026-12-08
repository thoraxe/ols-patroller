# 0044. Bound conversation growth with excerpt compaction

Date: 2026-12-07 · Status: proposed (issue #138)

## Context

#10 bounds exploration cost with a cumulative input-token soft-stop
(`patrol-engine.md` rule 8b, default 500,000). The v0.4.1 soak shows the stop
firing on a normal week. Three of six measured patrols crossed it, each during
the same standing etcd read-stall investigation (`logs -n openshift-etcd`).

The evidence rules out a single oversized result. No patrol carried a guard
truncation marker. No single turn looked unreasonable. The conversation
itself was the cost. The engine re-sends the whole message history every turn.
So the accumulated log results cost about 22,000 input tokens per turn for
about 25 turns. The cut is safe but lossy. The patrol reports from a partial
sweep, and the wiki records that partial view as current. On a 6-hour cadence
a recurring incident gets a permanently truncated investigation.

## Decision

Two halves, one contract.

**Teaching (rule 3g).** The system prompt gains one log-specific clause: window
a log pull hard, never repeat a window, stop widening once the pattern is
established. This follows ADR 0016 — cost steering lives in the
prompt, never in the guard's refusal grammar. It lowers the size of each result
but cannot bound the accumulated history.

**Process-owned compaction (rule 8c).** The process compacts the
conversation the model sees. The pass runs only when the approximate token
count exceeds `COMPACT_TRIGGER_TOKENS` (16,000). The newest
`COMPACT_KEEP_RESULTS` (1) tool result stays whole. The results after it, still
inside the newest `COMPACT_MAX_RESULTS` (10), keep a 1,000-character head+tail
excerpt plus a marker. A shorter result there passes unchanged.
Older results become a one-line note naming the command and its length,
whatever their size. Every message keeps its order, role, and `tool_call_id`.
The stored conversation is never changed. So the reporting pass still carries
every observation, under rule 7e's own compaction.

The excerpt keeps half of the cap from each end. This is ADR 0027's lesson
applied. A log result's diagnostic end is its tail. A head-only excerpt would
drop exactly the lines the model pulled. Keeping both ends preserves
the table header and the recent log lines.

The trigger and the keep window are tuned for margin. A 16,000 trigger starts
compaction one result after the floor, not two. One full result instead of two
removes 3,500 tokens from every later turn. The cost is a re-pull when the
model needs a second result in full. The rule 3g teaching bounds that cost.

Rejected alternatives:

- **Teaching alone** (issue option 1) — it shrinks results but leaves the
  quadratic in place. Kept as the cheap half, not the guarantee.
- **Model summarization of the history** — an extra model call per compaction
  (the spend the bound exists to remove), non-deterministic, and untestable as
  a pure function. The 1,000-character excerpt is the deterministic substitute.
- **Raising `PATROL_TOKEN_BUDGET`** (issue option 3) — linear and cost-only.
  At ~22,000 tokens per turn a 1,000,000 budget buys ~20 more turns of the same
  quadratic. The default stays 500,000. The fix must show in a soak, not in a
  raised budget.
- **Status quo plus visibility** (issue option 4) — the coverage gap stays.
  The console warning already exists.
- **Dropping old messages** — an orphaned `tool_call_id` makes the history
  invalid input, and a full drop loses the command the model needs to narrow.

## Consequences

- The conversation the trigger bounds becomes one whole result plus
  excerpts. That is about 3,750 tokens for a 15,000-character result. The nine
  1,000-character excerpts add 2,250 tokens. The wiki, the mission, and the
  notes add about 5,300. The system prompt adds about 1,200 tokens per
  turn. So one turn costs ~12,500 tokens. At that rate a 30-turn patrol costs
  ~375,000 input tokens. That is 25% under the 500,000 budget, and the rule 3g teaching
  lowers the per-result size further. A 25-turn patrol costs ~312,000.
- Compaction starts only above the trigger, so a short patrol is unchanged.
  The constants are hard-coded and read at call time. Retuning them is a spec
  change, the ADR 0027 convention.
- Evidence stays citable. An excerpt survives for the recent window. The
  drop note names the command. The reporting pass still carries the whole
  conversation, and its own rule 7e compaction is untouched.
- The dry-cluster fixture set gains a windowed log pull under two keys, so
  `--dry-cluster` exercises both taught forms (the #20 precedent). A flat log
  pull gets the no-fixture message, like the events firehose before it.
- Acceptance is a soak: a patrol through a log-heavy incident reaches its own
  stopping point. The `[patrol] tokens: in=… out=…` console line states the
  per-patrol exploration input cost, so the soak measures the fix.

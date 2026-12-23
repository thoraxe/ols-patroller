# Patrol Engine

The agentic patrol loop: how one patrol explores, what tools it may use, how it
terminates, and what context it is given. Implementation wiring (deepagents) is in
`how/agent-engine.md`; this file is the behavioral contract.

## Behavioral Rules

### Role & Prompt

1. The system prompt frames each patrol as a **routine resident-SRE round**, not an
   alert response: proactively "doing your rounds" instead of waiting for alarms.
2. The prompt's hard rules: observe only; the wiki is prior notes that may be WRONG,
   STALE, or INCOMPLETE (live cluster is the single source of truth; never trust the
   wiki over observation); do not re-investigate anything covered by in-flight
   AgenticRuns.
2a. **Secret access is forbidden** [DONE: #33]. The prompt's hard rules add
    exactly: Kubernetes Secrets are OFF-LIMITS in full — never read them, not
    even names or metadata. The guard refuses any command containing `secret`;
    inspect workload metadata (`get pods`, `describe deployment`, `get events`)
    instead. This is teaching aligned with the guard (`kubectl-guard.md` rules
    5–6), not a substitute for it.
3. Patrol order mandated by the prompt: (1) map topology (operators, key workloads,
   namespaces, wiring) with the layered sweep (rules 3a–3e and 3g) [DONE: #20 — was
   "a broad sweep first"], then drill into anything suspicious; (2) compare
   against the wiki for drift — Watch-list entries carry `recheck:`
   commands (`wiki-memory.md` rule 12a), the read-only invocations that re-verify
   them: run an entry's recheck first when re-checking it, and rewrite a recheck
   whose verification path has changed [DONE: #6]; (3) decide what a human
   should actually care about (don't cry wolf); (4) produce an updated wiki and
   refined watch-list.
3a. **Layered sweep** [DONE: #20]. The prompt teaches mapping the cluster
    (and any broad query) as a layered sweep, not flat enumeration — each layer
    is one bounded query, and the model drills into what looks off:
    1. `get clusteroperators` — cluster-level health
    2. `get nodes` — capacity/scheduling
    3. `get namespaces` — footprint
    4. `get deployments -A` / `get daemonsets -A` / `get statefulsets -A` —
       workload topology: one row per workload instead of N rows per replica,
       and the READY column flags rollout problems for free
    5. problem pods only (rules 3b–3c)
    6. `get events -A --field-selector=type=Warning` — warnings, not the event
       firehose

    Rationale: `get pods -A` on a thousands-of-pods cluster is thousands of
    rows — it truncates at `OUT_CAP` mid-table (the model sees an unknown
    fraction of the list, then burns turns re-querying), while the layered
    sweep answers the same questions in hundreds of rows. Targeted drilldowns
    (`describe`, single-object `get`) are always allowed on top of the sweep.
3b. **Problem-pod selection** [DONE: #20]. The prompt teaches selecting
    problem pods with per-phase equality selectors
    (`--field-selector=status.phase=Pending`, `--field-selector=status.phase=Failed`)
    and warns against inequality selectors (`status.phase!=Running`): `!=` is
    not reliable on `oc` — equality per problem phase is the portable form.
3c. **Crash-loop and restart sweep** [DONE: #20]. CrashLoopBackOff is
    invisible to phase selectors — pod `status.phase` stays `Running` while
    containers crash-loop (the table's STATUS column shows a container
    *waiting reason*). The prompt teaches sweeping waiting reasons and restart
    counts client-side with this jsonpath template:

        get pods -A -o jsonpath='{range .items[*]}{.metadata.namespace}/{.metadata.name}{" "}{.status.containerStatuses[*].state.waiting.reason}{" restarts="}{.status.containerStatuses[*].restartCount}{"\n"}{end}'

    jsonpath/custom-columns are client-side formatters: the model-facing
    output stays bounded on big clusters (`OUT_CAP` applies after formatting),
    and the sweep yields absolute values instead of the table's relative
    timestamps (`40d`) — what the Watch-list's persistence tracking (restart
    deltas, "unchanged 18:44") needs.
3d. **Field selection over full dumps** [DONE: #20]. The prompt teaches:
    full `-o json` / `-o yaml` is reserved for single-object drilldowns
    (`get node worker-1 -o yaml`) — never full dumps of lists, which cost
    ~5–10× the table tokens for the same objects (key names repeated per
    object). For list-shaped needs: `--field-selector`, `-o jsonpath` /
    custom-columns, and `--no-headers` for name-only lists. All of these are
    already guard-permitted for non-secret resources — the teaching closes
    the gap, not the guard (ADR 0016).
3e. **Subsequent patrols lean on the wiki** [DONE: #20]. The layered sweep
    is the dry-wiki (first-patrol) map. On a populated wiki the prompt teaches
    leaning on memory instead of re-deriving: run Watch-list rechecks first,
    verify Baselines rather than re-mapping topology, and reserve a full sweep
    for an area the wiki is stale, contradicted, or silent about — never
    re-derive a map the wiki already holds. Real-run evidence: patrol #7's
    "restart sweep matches the 18:02 baseline exactly" — the compounding-wiki
    economy #5–#8 built.
3f. **The wiki records current state, not patrol history** [DONE: #85].
    Rule 3's step (4) asks for an updated wiki; this rule states what may
    not go into it. The system prompt — the model's hard-rules / patrol-order
    block — carries exactly (executable pin: `test_wiki_budget.py`, on
    `SYSTEM_PROMPT`):
    `Record current state only. The wiki is not a patrol log: never write a per-patrol headline, a History: list, or "as of patrol #N" chronology — git history already records what changed when. Keep the opening prose to a few lines.`
    The structured contract repeats the ban for the rewrite itself
    (`reporting-notifications.md` rule 5's #85 clauses), so the model meets
    it both while exploring and while emitting the wiki; the ban's scope,
    rationale, and structural consequences (a `###` status block after the
    Anomaly log is legal, a sixth `##` section is not, per-entry state stays)
    are `wiki-memory.md` rule 29b. Teaching only: no new configuration
    surface, no guard change, and rule 3's step (4) wording stands as
    written — "produce an updated wiki" is the right ask; what the wiki may
    contain is rule 29b's business. ADR
    `decisions/0032-no-patrol-history-prose.md` records the
    teach-don't-strip decision.
3g. **Log pulls are windowed and never repeated** [DONE: #138]. The
    system prompt teaches one log-specific rule. The clause sits
    immediately after rule 3d's field-selection paragraph, inside rule 3's
    step (1). The clause is:
    "Logs are the most expensive read: a log pull stays in the conversation
    and costs every later turn. Window logs hard — start with a narrow
    `--since-time` (RFC3339) or `--tail=N`, and never pull a whole history.
    Never pull the same window twice: a second pull is a different window or
    a different pod. Stop widening once the pattern is established."
    For this teaching, only the prompt changes. The guard keeps permitting
    every legal `logs` form (ADR 0016), and no new configuration surface
    appears.
4. When done exploring, the model stops calling tools and writes a plain-text final
   summary (findings with severity and evidence, wiki corrections, what the next
   patrol should watch) — a separate reporting step formats the structured report.

### Tool Surface

5. The model's effective tool surface is exactly `[read_file, kubectl_readonly]`.
   Shell, filesystem writes, `execute`, and the default `task` subagent are removed;
   `execute`/`task` calls are rejected as invalid tools (asserted by the in-repo
   fake-model e2e [DONE: #4]).
6. The patrol is single-threaded: no subagents are spawned.

### Exploration & Termination

7. The model explores with **auto tool choice** — no forced tool calls on any turn.
8. Hard budget: `max_steps` LLM turns per patrol (default 30, `PATROL_MAX_STEPS` /
   `--max-steps`); a soft target ("~N turns") is communicated in the user prompt —
   the target value is its own constant, not the budget (rule 8a).
8a. **Soft turn target, decoupled from the hard budget** [DONE: #10]. The
    user prompt's turn target is the hard-coded constant `SOFT_TARGET_TURNS`
    (20), independent of the hard budget (`max_steps`, rule 8). The prompt
    states both, distinctly: a soft-target sentence — "aim to wrap up within
    ~20 turns (soft target) — once you have covered the main areas or hit
    diminishing returns, stop exploring and write your final summary" — and a
    separate hard-budget sentence, "The hard budget is {max_steps} turns —
    beyond it the patrol is cut off."
    Rationale (real-run evidence): GLM keys off the *stated target*, not the
    budget — patrol #7 self-terminated at 34/36 turns with "~30 turns"
    stated, i.e. it treated the target as the budget plus drift; a target
    equal to the hard budget leaves no margin, and a target mechanically
    derived from the budget (`max_steps` minus N%) cannot be tuned alone.
    Decoupling makes the target retunable without touching the budget — a
    spec change either way, like the other hard-coded engine constants (ADR
    0015's convention).
8b. **Token soft-stop** [DONE: #10]. Exploration is additionally bounded
    by cumulative input tokens: `PATROL_TOKEN_BUDGET` (default 500,000;
    `PATROL_TOKEN_BUDGET` env / `--token-budget`, mirroring `--max-steps`;
    `0` disables the stop). The count is process-owned — the sum of
    `usage_metadata.input_tokens` over the patrol's `AIMessage`s, maintained
    as the agent stream iterates; never model-trusted, never prompt-borne.
    When the running total first exceeds the budget, the process stops
    iterating the stream and ends the patrol exactly like a step-budget cut
    (rule 9): `budget_cut` semantics — the same reporting pass runs over what
    was observed, dangling tool calls are closed with the not-executed
    salvage (the step-budget cut's ToolMessage text, "ERROR: step budget
    exhausted; command not executed.", reused verbatim — the cut reason
    lives in the console warning, not the salvage), and a console warning
    names the consumed tokens and the budget.
    The stop ends *exploration*, never the patrol — the report always lands.
    Rationale (real-run evidence): patrols ranged 216K–1M input tokens; the
    variance is cumulative (patrol #6 burned turns fighting `OUT_CAP`
    truncation on node stats dumps), so the bound is cumulative too — per-turn
    caps bound the wrong thing, and a warn-only alarm does not stop in-flight
    spend (ADR 0027).
8c. **Bounded conversation growth** [DONE: #138]. The process compacts
    the conversation the model sees before an exploration model call. The process owns the
    gate. It calls the pure transform on the model-facing request only when
    the conversation's approximate token count exceeds
    `COMPACT_TRIGGER_TOKENS` (16,000). The count is the sum of the stored
    messages' character lengths, divided by 4 and rounded down. Tool-call
    arguments and the system prompt do not count. A message with no content
    contributes 0. The count is measured on the stored list, before the
    transform. The transform itself is ungated. It always applies these
    tiers, newest first:
    - The newest `COMPACT_KEEP_RESULTS` (1) tool result keeps its full body.
    - Only the newest `COMPACT_MAX_RESULTS` (10) results carry a body. Every
      older result becomes one line, whatever its length:
      ``[compacted away by the patroller: `{command}` returned {total} characters]``.
      `{command}` takes the first value that exists, in this order: the
      paired tool call's `command` argument, the call's tool name, the result
      message's `name`, then `tool`.
    - Inside that window, the results after the newest
      `COMPACT_KEEP_RESULTS` are excerpted when they are longer than
      `COMPACT_RESULT_CHARS`. An excerpt keeps half the cap from each end, so
      a log result's recent tail survives. The head is the cap divided by 2,
      rounded down. The tail is the cap minus the head. The layout is the
      first half, one newline, the marker line, one newline, then the last
      half. The marker is a single line: `[compacted by the patroller: first
      {head} and last {tail} of {total} characters kept]`.
    - A result at or under `COMPACT_RESULT_CHARS` inside the window passes
      through unchanged, with no marker.
    - Every message keeps its order, role, and `tool_call_id`.
    - Non-tool messages pass through verbatim, object identity included.

    The transform accepts langchain message objects and plain dicts, as the
    reporting pass's compaction does (`reporting-notifications.md` rule 7e).
    A dict assistant message pairs through its `tool_calls` entries, and the
    command is the JSON-decoded `function.arguments` value. The transform is
    pure: no model call, no guard change, and no change to the stored message
    list. The reporting pass reads that
    unchanged stored conversation, and `reporting-notifications.md` rule 7e
    then compacts it as before. The four constants are hard-coded and read at
    call time, never env-configurable (ADR 0027). The
    `[patrol] tokens: in=… out=…` console line states the measured per-patrol
    cost of exploration, so a soak can check the fix. The line is existing
    behavior (#10), and it counts exploration turns only.

    Rationale (real-run evidence, #138): three of six measured patrols
    exhausted the 500,000-token soft-stop (rule 8b) on one etcd log
    investigation. No single result hit `OUT_CAP`. The accumulated
    conversation cost about 22,000 input tokens per turn for about 25 turns.
    So a normal incident truncated the sweep, and the wiki recorded a partial
    view as current.

    The cap and the trigger are tuned for margin, not for the bare fit. One
    full result and a head+tail excerpt band cost about 12,500 tokens per
    turn, so a 30-turn patrol stays near 375,000 input tokens. An excerpt
    keeps both ends because a log's diagnostic end is its tail (ADR 0027).
    ADR 0044 records the arithmetic.
8d. **Visible exploration-call failure** [DONE: #147]. When the
    exploration stream raises, the patrol first prints one stderr line,
    shape verbatim: `[patrol] exploration model call N failed (<detail>)`.
    Then it re-raises the exception unchanged. The rule-7i notification
    follows (`reporting-notifications.md` rule 7i).
    - `N` is one plus the count of streamed `AIMessage`s at the failure.
      The first model call is 1. A failure after one completed turn is 2.
      The count reads the messages streamed before the failure.
    - `<detail>` is the failure detail (`reporting-notifications.md`
      rule 7i's pure `failure_detail`).
    - The line prints regardless of `-q/--quiet`. It goes to stderr.
    - The budget cut (`GraphRecursionError`) and the token cut (rule 8b)
      are not failures. Their warnings are unchanged and no line fires.
    - No configuration surface is added.
9. A patrol ends in one of three ways: the model's summary, the step budget,
   or the token soft-stop (rule 8b, [DONE: #10]). Every path flows through the
   same reporting pass. There is no salvage special-case (asserted by the
   in-repo fake-model e2e [DONE: #4]).
10. A budget-cut report covers only what was actually observed; tool calls that never
    executed are marked "not executed" in the conversation fed to the reporting pass.

### Context Inputs

11. Each patrol's user prompt contains these inputs:
    - the current timestamp;
    - the dry-cluster note, when enabled;
    - the output of an in-flight AgenticRuns check;
    - the full wiki;
    - the runbook note, when a runbook index is set, valid, and non-empty
      (`runbooks.md` rules 1, 5–6) [DONE: #41].
12. The in-flight check runs `get agenticruns -A` through the same read-only guard
    before exploration, as best-effort dedup context — if the CRD is absent the
    command errors and the patrol proceeds anyway.

### Dry-Cluster Mode

13. With `--dry-cluster`, commands are answered from canned fixtures keyed by
    substring of the command (first match wins). The fixture set models the
    taught sweep (rules 3a–3c and 3g) so `--dry-cluster` exercises the patterns the
    prompt teaches [DONE: #20 — before #20 the fixtures were only `version`,
    `get clusteroperators`, `get nodes`, `get namespaces`, `get pods -A`, and
    `get agenticruns`]:
    - `version`, `get clusteroperators`, `get nodes`, `get namespaces`,
      `get agenticruns` — unchanged.
    - The workload-object tables (rule 3a layer 4): `get deployments -A`,
      `get daemonsets -A`, `get statefulsets -A` — one row per workload; the
      demo deployment's `1/2` READY flags the crash-looping workload (its two
      replicas are the flat pods table's two demo-app pods, one of them
      down), the payoff the rule promises.
    - The phase sweeps (rule 3b): `status.phase=Pending`, `status.phase=Failed`
      — both answer *no resources found*: the demo's problem pods are
      crash-looping (phase `Running`), which is rule 3c's lesson live — the
      phase sweeps come up empty and only the reason/restart sweep finds the
      problem.
    - The crash-loop sweep (rule 3c): `containerStatuses` — one
      `namespace/name <waiting reason> restarts=N` line per pod, healthy pods
      included (empty reason, `restarts=0`), consistent with the flat pods
      table: same pods, same counts — two views of one demo cluster.
    - The flat `get pods -A` table — still answerable: the guard permits flat
      enumeration and the demo data stays honest (ordering per rule 13a).
    - Warning events (rule 3a layer 6): `type=Warning` — a warnings-only
      events table naming the demo's two problems (the crash-loop `BackOff`,
      the NotReady worker's `NodeNotReady`).
    - The windowed log pull (rule 3g) [DONE: #138]: keyed on
      `--since-time` and on `--tail=`, both returning the same recent lines
      of the crash-looping demo pod. The last line is the refused database
      connection that drives the restart loop:
      `ERROR: dial tcp 10.131.0.7:5432: connect: connection refused`.
13a. **Sweep-fixture keying and order** [DONE: #20].
    - Sweep keys precede the flat `get pods -A` key in the table: every
      problem-pod sweep command contains the substring `get pods -A`, so with
      first-match-wins a sweep key placed after it would never fire.
    - The sweep keys are the distinctive selector values
      (`status.phase=Pending`, not `--field-selector=status.phase=Pending`) so
      both flag forms (`--field-selector=x` and `--field-selector x`) match.
    - The events fixture is keyed on `type=Warning`, not `get events`: the
      unfiltered event firehose is rule 3a layer 6's anti-pattern, and dry
      mode deliberately does not serve it — a flat `get events` query gets
      rule 14's no-fixture message.
    - The log fixture is keyed on `--since-time` and `--tail=`, not on
      `logs` [DONE: #138]. The taught form is the windowed pull (rule 3g).
      So a flat log pull gets rule 14's no-fixture message, like the
      `type=Warning` precedent.
14. An unmatched dry-cluster command returns a "no fixture" message that lists the
    available fixtures and instructs the model to treat the resource as absent and
    not retry command variations.
15. Dry-cluster mode injects a DRY-CLUSTER note into the prompt restricting the
    patrol to fixture commands alone.

## Configuration Surface

- `PATROL_MAX_STEPS` / `--max-steps` — LLM-turn budget (default 30)
- `PATROL_TOKEN_BUDGET` / `--token-budget` — cumulative exploration input-token
  budget (default 500,000; `0` disables) [DONE: #10]
- `PATROL_RUNBOOK_INDEX` / `--runbook-index` — optional curated runbook index;
  the note and the readable `/runbooks.md` appear only when it is set, valid,
  and non-empty (`runbooks.md` rules 1–7) [DONE: #41]
- `--dry-cluster` — fixture mode, no cluster needed
- `SOFT_TARGET_TURNS` — the prompt's soft turn target, 20 (hard-coded, not
  env-configurable — retuning it is a spec change, not a config knob; ADR 0027)
  [DONE: #10]
- `COMPACT_TRIGGER_TOKENS` 16,000, `COMPACT_KEEP_RESULTS` 1,
  `COMPACT_RESULT_CHARS` 1,000, `COMPACT_MAX_RESULTS` 10 — the rule 8c
  conversation-growth bounds (hard-coded, read at call time, not
  env-configurable) [DONE: #138]
- Engine constants (not configurable): temperature 0.3, completion-token
  bounds — `REQUEST_MAX_TOKENS` 16000 per exploration turn,
  `REPORT_MAX_TOKENS` 40000 per structured reporting/repair call
  (`reporting-notifications.md` rule 8b) [DONE: #142 — was 28000;
  DONE: #63 — was a flat
  `max_tokens` 16000 on the whole client; DONE: #88 lowers the
  reporting bound 64000 → 32000; DONE: #97 lowers it 32000 → 24000;
  DONE: #101 retunes it 24000 → 28000], the report pass's per-patrol
  completion budget `REPORT_PATROL_TOKENS` 100000 [DONE: #142 — was
  60000] with chunk bounds
  `REPORT_CHUNK_CHARS` 10000 and `REPORT_WIKI_CHUNKS` 3
  (`reporting-notifications.md` rule 8c) [DONE: #137], request
  bounds — `REQUEST_TIMEOUT` 300 s per exploration turn, `REPORT_TIMEOUT` 900 s
  per structured reporting/repair call (`reporting-notifications.md` rule 8a)
  [DONE: #49 — was a flat 300 s on the whole client]

## Constraints

- The engine is upstream `deepagents` (`create_deep_agent`), the same library the OLS
  agentic sandbox uses, depended on directly — no OLS code is imported
  (see `constraints.md`).
- An in-agent response format must not be used: forcing `tool_choice="any"` on every
  turn removes the model's natural stopping signal (under it, GLM never
  self-terminated — every real patrol ran to the budget). Typed output comes from the
  separate reporting pass (see `decisions/0002-shape-pass-not-tool-strategy.md`).

## Planned Changes

| Ticket | Summary |
|---|---|
| ~~#147~~ | ~~Visible exploration-call failure (rule 8d): the exploration stream's raise prints one stderr line naming the failing model call's index and the failure detail, then re-raises; the detail itself is `reporting-notifications.md` rule 7i's amendment. Impl commit also syncs `AGENTS.md`'s test list and `how/agent-engine.md`~~ |
| ~~#142~~ | ~~The engine-constants line above retunes `REPORT_MAX_TOKENS` **40000** and `REPORT_PATROL_TOKENS` **100000** (`reporting-notifications.md` rules 8b/8c, ADR 0046) after the four-patrol #137 soak — every failed call exhausted 28000 at 179–281 s, the budget stop fired on 2 of 4 patrols, and the wiki grew over budget~~ |
| ~~#137~~ | ~~The engine-constants line above gains the report pass's per-patrol completion budget `REPORT_PATROL_TOKENS` **60000** and the chunk bounds `REPORT_CHUNK_CHARS` **10000** / `REPORT_WIKI_CHUNKS` **3** (`reporting-notifications.md` rule 8c, ADR 0045). The behavior is `reporting-notifications.md` rules 6a/7j~~ |
| ~~#138~~ | ~~Context growth: the rule 8c conversation compaction, the rule 3g log-window teaching, and the rule 13 windowed log fixture. The `PATROL_TOKEN_BUDGET` default stays 500,000~~ |
| ~~#41~~ | ~~The user prompt carries the runbook note when an index is configured (rule 11; `runbooks.md`), and the agent state holds the index as an in-memory file the model reads with `read_file`. No new tool, no tool-surface change~~ |
| ~~#101~~ | ~~The engine-constants line above carries `REPORT_MAX_TOKENS` **28000**~~ |
| ~~#97~~ | ~~The reporting/repair completion bound drops to `REPORT_MAX_TOKENS` 24000 in the engine-constants line above~~ |
| ~~#88~~ | ~~The reporting/repair completion bound drops to `REPORT_MAX_TOKENS` 32000 in the engine-constants line above~~ |
| ~~#85~~ | ~~Prompt teaching that the wiki records current state, not patrol history~~ |
| ~~#6~~ | ~~Prompt consumes recheck commands: run an entry's `recheck` first when re-verifying it, keep it current when the verification path changes (`wiki-memory.md` rule 12a)~~ |
| ~~#10~~ | ~~Cost control: token soft-stop (rule 8b), soft turn target decoupled from the hard budget (rule 8a), head+tail truncation replacing head-only `OUT_CAP` capping (`kubectl-guard.md` rule 11) — scoping settled whole-cluster by ADR 0027 (the wiki economy of rule 3e already is the scoping mechanism; per-namespace rounds rejected). Impl commit also syncs `AGENTS.md`'s test list~~ |
| ~~#49~~ | ~~Per-call-shape request bounds: `REQUEST_TIMEOUT` 300 s exploration / `REPORT_TIMEOUT` 900 s structured reporting — the engine-constants line above; the behavioral rule is `reporting-notifications.md` rule 8a~~ |
| ~~#20~~ | ~~Efficient cluster sweep: the layered sweep + field-selection teaching in the system prompt (rules 3a–3e), dry-cluster fixtures modeling the taught sweep (rules 13–13a), and the guard truncation marker's recovery hint (`kubectl-guard.md` rule 11) — prompt guidance and fixture data only: no new config surface, no guard refusal changes (ADR 0016). Impl commit also syncs `AGENTS.md`'s test list~~ |
| ~~#33~~ | ~~Prompt teaching for the guard's Secret-access ban (rule 2a): Secrets are off-limits in full, the guard refuses any command containing `secret`, recover via workload metadata~~ |
| #14 | CRD-based dispatcher (`PatrolSchedule`) replacing the `--loop` process |
| #15 | Pluggable investigation engine — evaluate HolmesGPT as the RCA phase; keep the current loop swappable |
| #12 | Remediation handoff: warn/crit findings with known remediation dispatch governed AgenticRuns |

- **~~#41~~** — ~~The runbook note (rule 11) rides the user prompt only when `PATROL_RUNBOOK_INDEX`/`--runbook-index` names a valid index (`runbooks.md` rules 1–6).
  The process seeds the rendered index at `/runbooks.md` in the agent's in-memory state, so the model reads it with the existing `read_file` tool.
  `safety-model.md` layer 2 is unchanged: no host filesystem, no shell, no network. With no index, no file and no note. Teaching and config data only: no guard change, no new tool, no change to rule 3's patrol order.~~
- **~~#101~~** — ~~The engine-constants line above carries `REPORT_MAX_TOKENS` **28000** (`reporting-notifications.md` rule 8b's `[DONE: #101]` block, ADR 0036): the v0.3.2 soak's first reporting attempt spent the whole 24000 completion budget (`out 24000` at 289 s) and returned an empty wiki, so the bound gains 4000 tokens of reasoning-variance headroom while staying inside the gateway's ~900 s window at the slowest observed throughput. No other constant changes — `REQUEST_MAX_TOKENS` 16000,
  `REPORT_TIMEOUT` 900 s, and #97's `SHAPE_TOOL_KEEP` 500 are untouched — and there is no new config surface. Tracked in milestone v0.3.3 (patch). Impl commit also syncs `AGENTS.md`'s test list~~
- **~~#97~~** — ~~The reporting/repair completion bound drops to `REPORT_MAX_TOKENS` 24000 in the engine-constants line above (behavior is `reporting-notifications.md` rule 8b, ADR 0034): the first reporting attempt takes the #88 retry's cheap shape (500-character tool results, a contract concision ask), so the bound is insurance for a slow attempt while staying above #63's observed ~20k completion. The request bound (`REPORT_TIMEOUT` 900 s) is unchanged. Impl commit also syncs `AGENTS.md`'s
  test list~~
- **~~#88~~** — ~~The reporting/repair completion bound drops to `REPORT_MAX_TOKENS` 32000 in the engine-constants line above (`reporting-notifications.md` rule 8b, ADR 0031): a 64k-bounded shape-pass generation hits the model gateway's ~900 s wall clock at ~902 s (≈71 output tok/s), while #63's successful run needed only ~20k completion tokens — 32000 is ~450 s of generation and still ~12k of reasoning headroom. Exploration's `REQUEST_MAX_TOKENS` 16000 and both timeouts are unchanged; no new
  config surface~~
- **~~#85~~** — ~~Prompt teaching that the wiki records current state, not patrol history (rule 3f; the behavior is `wiki-memory.md` rule 29b, the contract text `reporting-notifications.md` rule 5, ADR 0032): the system prompt carries one clause naming git history as the record of what changed when and asking for current state only — no per-patrol headline, no `History:` list, no "as of patrol #N" chronology — plus the short-intro instruction. Teaching only: no new config surface, no guard
  change, rule 3's patrol-order wording unchanged. Impl commit also syncs `AGENTS.md`'s test list and `how/project-structure.md`'s `SYSTEM_PROMPT` row (its teaching list gains rule 3f)~~
- **~~#138~~** — ~~Two halves, one contract (ADR 0044). The prompt teaches the
  windowed, never-repeated log pull (rule 3g). The process compacts the
  model-facing conversation (rule 8c). The newest tool result stays whole.
  The next nine keep a 1,000-character head+tail excerpt plus a marker. Older
  ones become a one-line note naming the command. The pass runs only above
  16,000 approximate conversation tokens. It never calls the model, and it never
  mutates the stored conversation. So the reporting pass still carries every
  observation. The dry-cluster fixture set gains a windowed log pull under two
  keys (rule 13). The token budget default stays 500,000. At the compaction
  floor a 30-turn patrol costs about 375,000 input tokens. So the fix must
  show up in a soak, not in a raised budget. Impl commit also syncs
  `AGENTS.md`'s test list, `how/agent-engine.md`, and
  `how/project-structure.md`. Those files gain the middleware wiring, the
  cost-accounting note, the compaction function and middleware entries, the
  four constants, and the `tests/test_conversation_growth.py` row.~~

# Reporting Pipeline (shape pass)

How the finished patrol conversation becomes the typed `PatrolReport`, and how the
report is delivered. The behavioral contract is in `what/reporting-notifications.md`.

## Module Map

| Symbol | Responsibility |
|---|---|
| `REPORT_CONTRACT` | Instructions appended for the reporting pass — detail below |
| `wiki_size_note` | Pure model-facing size line (#67, `wiki-memory.md` rule 29a) — detail below |
| `wiki_live_entry_targets` | Pure live-entry target reader (#117, `wiki-memory.md` rule 29c) — detail below |
| `plan_wiki_chunks` | Pure section plan (rule 6a, #137): the five canonical sections grouped into contiguous groups for the wiki-chunk calls — greedy packing while a group stays at or under `REPORT_CHUNK_CHARS` (measure: a section's lines from its heading to the next level-2 heading, fence-aware, heading included; missing → 0), a section over the target never split, overflow merged into the last of at most `REPORT_WIKI_CHUNKS` groups; a tiny or empty wiki plans one group [DONE: #137] |
| `assemble_wiki` | Pure assembly (rule 6a, #137): joins the accepted chunk contents in plan order, one blank line between — the assembled wiki is the report's `updated_wiki` [DONE: #137] |
| `chunk_section_errors` | Pure chunk gate (rule 6a, #137): every designated section heading present as its exact `## <Name>` line, no other level-2 heading, the frontmatter block present on the first chunk — fence-aware; a chunk with errors is a failed attempt (rule 7j) [DONE: #137] |
| `ReportHead` / `WikiChunk` | The chunked pass's model-facing pydantic schemas (rule 6a, #137): the head returns findings + notifications (the `PatrolReport` fields minus the wiki), a chunk returns one `content` field; the patrol-level `PatrolReport` is now the assembled product [DONE: #137] |
| `shape_report` | Tool-free structured-output pass emitting one report across a head call plus wiki-chunk calls (rule 6a, #137), each call with one internal retry — detail below |
| `report_fields` | Normalizes the result (pydantic model or dict) into plain data |
| `notify` | Console `🔔 NOTIFY` + apprise multi-sink delivery (`PATROL_NOTIFY_URLS`, rules 10a–10c) [DONE: #9] |
| `notification_entry_id` | Pure parser for a proposed notification's leading `[<entry id>]` tag (rule 4a); `None` for an untagged message [DONE: #35] |
| `wiki_entry_states` | Pure reader of a wiki's metadata-section entries: id → `{status, severity, first_seen, last_notified}` (first occurrence wins, fence-aware; missing optional pairs read as `None`) [DONE: #35] |
| `filter_state_change_notifications` | Pure old-vs-new wiki diff over proposed notifications (rule 4a): `(delivered, suppressed, notified_ids)` — new/severity-changed/status-changed/removed entries deliver; standing unchanged entries suppress; untagged/unattributable messages pass through fail-open [DONE: #35] |
| `digest_notifications` | Pure periodic-digest builder (rule 4c): `(digest, ids)` for standing watching entries older than `PATROL_NOTIFY_DIGEST_AFTER` days and not notified within the window; skips entries the expiry pass is about to retire and `exclude_ids` already notified this patrol [DONE: #35] |
| `stamp_last_notified` | Pure process-owned per-entry clock stamp (rule 4d): `stamp_last_notified(content, ids, day) -> str` — rewrites or appends `last_notified: <day>` for the notified ids, nothing else touched [DONE: #35] |
| `carry_last_notified` | Pure process-owned clock carry (rule 4d, #93): `carry_last_notified(new_wiki, old_wiki) -> str` — every metadata-section entry of the new wiki takes the old on-disk `last_notified` value when it parses as `YYYY-MM-DD` (replaced in place or appended as the line's final pair), and has any model-written pair removed when the old wiki carries no clock for that id; byte-for-byte otherwise, fence-aware, first occurrence per id |
| `classify_empty_result` | Pure classifier for a `None`/unparsed result's failure reason from the raw response (truncated-at-max_tokens vs no-tool-call) [DONE: #63] — since #106 through the shared `hit_completion_bound` predicate [DONE: #106] |
| `hit_completion_bound` | Pure truncation predicate, one definition of "reached the completion bound" for both reason paths (rule 7c's `finish_reason == "length"` OR the completion count at `max_tokens`): `hit_completion_bound(raw, *, max_tokens=REPORT_MAX_TOKENS)` [DONE: #106] |
| `empty_wiki_reason` | Pure builder for a failed empty-wiki attempt's reason (rule 7h): `empty wiki (truncated at max_tokens)` when `hit_completion_bound` fires, plain `empty wiki` otherwise — never raises, no raw response means no qualifier [DONE: #106] |
| `classify_exception` | Pure classifier for an exception failure's reason — 5xx (`Error code: 5NN`) or timeout markers become `gateway failure (…)`; anything else keeps the exception's string [DONE: #66] |
| `endpoint_error_body` | Pure extractor of the endpoint's response body from a failed call's exception (rule 7i's #147 amendment): duck-typed `body`/`response` candidates walked through the `__cause__` chain, first non-empty wins, whitespace-collapsed, capped at `FAILURE_BODY_CHARS` (300) with a ` [... N more characters]` marker — never raises, no I/O [DONE: #147] |
| `failure_detail` | Pure failure detail carried by the pre-report failure surfaces (rule 7i's #147 amendment): `str(exc)`, then ` — ` and the body when a body exists and the string does not already contain it — one line, whitespace-collapsed, never raises; the re-raise stays the original exception, never the detail [DONE: #147] |
| `compact_messages` | Pure conversation compaction for every shape-pass invocation: all messages kept in order, tool-result bodies over `SHAPE_TOOL_KEEP` (500) chars truncated with a marker; non-tool messages verbatim; `keep_chars` parametrizes the cap [DONE: #66] — one cap governs every attempt of every mode since #97 retired `SHAPE_TOOL_KEEP_RETRY` [DONE: #97] |
| `truncate_closed_entries` | Pure closed-entry character cap (rule 28a, #86) — detail below |
| `run_patrol` (tail) | Post-report tail: validate, deliver, expire, compact, truncate, stamp, write, commit, push — detail below |

- **`REPORT_CONTRACT`** — Instructions appended for the reporting pass (field semantics, wiki skeleton format: frontmatter keys, section set, entry metadata line [DONE: #5]; the Watch-list recheck requirement + its tool-argument form [DONE: #6]; the staleness clock's model-facing half — `verified_patrol` is process-stamped, `last_verified` advances only on actual re-verification, unverified watching entries auto-expire [DONE: #7]; the working-set expectations — the wiki is a working set (git
  history is the archive), summarize and prune within the soft character budget, the Anomaly log keeps the last `WIKI_ANOMALY_KEEP` closed entries [DONE: #40], and a closed entry keeps at most `WIKI_ANOMALY_ENTRY_CHARS` (400) characters of prose, the patroller truncating a longer one on whole lines with a marker line (the cap stated as the number, so the model writes closed entries tight) [DONE: #86], plus #67's consequence chain and over-budget-must-shrink instruction [DONE: #67]; the
  wiki-required instruction — `updated_wiki` is required on every report, full content even when nothing needs changing, an empty one is never a valid answer [DONE: #51] — its copy-verbatim ask narrowed by the no-patrol-history exception (unchanged sections copied, patrol-history prose never carried forward), plus the ban itself: current state only, no per-patrol headline log / `History:` list / "as of patrol #N" chronology, a few-line intro, and the `###` status block legal / sixth `##` section
  illegal rule [DONE: #85]; the #97 concision ask — one line per finding, short citation, no padding around the report, the wiki keeping its own section and entry prose, and the FULL `updated_wiki` still required [DONE: #97]; the #111 plain-prose clause — wiki free prose uses plain English (short sentences, one idea per sentence, the active voice, simple tenses, no idioms or slang, one word for one thing, the same word on the next patrol), free prose only, with frontmatter, entry metadata lines,
  `recheck` commands, `code`, and the skeleton excluded [DONE: #111]; the #117 live-entry prose target — a watching entry's prose target is `WIKI_LIVE_ENTRY_CHARS` (400) characters, the size line names the largest live entries and their counts when one exceeds it, and each named entry should shrink to the target, conditionally worded like the #67 size-line clause so the wiki-repair minimal merge is not contradicted [DONE: #117])
- **`wiki_size_note`** — Pure model-facing size line (#67, `wiki-memory.md` rule 29a): `wiki_size_note(content, *, budget=None) -> str` — empty for empty content, else one line naming the character count, budget, floored percentage, and the excess (`N characters OVER budget. Prune at least N characters…`) or headroom; `budget` defaults to `WIKI_CHAR_BUDGET` read at call time [DONE: #67]; when `wiki_live_entry_targets` names any entry (rule 29c), one more sentence follows the base line after a
  single space — `Largest live entries: W-1 (612 chars), W-2 (548 chars) — rewrite each to at most 400 characters of prose.` — within budget or over, so the note stays one line and last [DONE: #117]
- **`wiki_live_entry_targets`** — Pure live-entry target reader (#117, `wiki-memory.md` rule 29c): `wiki_live_entry_targets(content, *, target=None, limit=None) -> list[tuple[str, int]]` — the `(id, characters)` pairs of `watching` entries whose continuation prose strictly exceeds `target`, over both metadata sections, fence-aware, sorted by descending characters with ties in fixed section order (Watch-list document order, then Anomaly-log), capped at `limit`; the rule-28a `len(line)` measure
  with the `_truncated:` marker excluded; closed entries never returned, `[]` without a metadata section; `target`/`limit` default to `WIKI_LIVE_ENTRY_CHARS` (400) / `WIKI_LIVE_ENTRY_TARGETS` (3), read at call time [DONE: #117]
- **`REPORT_CONTRACT` runbook clause** (#41): item 3 also pins the optional `runbook: <url>` pair — add it when the condition matches
  a record in the index read this patrol, copy that record's `url` verbatim, keep an existing pair unless the condition no longer
  matches, and the two prohibitions: never copy a runbook body into the wiki, never fetch the url (`wiki-memory.md` rule 12d,
  `runbooks.md`). Teaching only: no gate, no pass, no write-path change, and the index text never enters the contract [DONE: #41]
- **`shape_report`** — Tool-free structured-output pass with one schema retry per call; `repair=(rejected_wiki, errors)` re-invokes it as the wiki-validation repair pass [DONE: #5]; a parsed result with an empty `updated_wiki` is a failed attempt — retried with a corrective message naming it, a still-empty retry returns the report [DONE: #51]; a `None`/unparsed result's failure reason is classified from the raw response (`classify_empty_result`: truncated-at-max_tokens vs no-tool-call)
  [DONE: #63];
  `wiki_repair=(old_wiki, findings, notifications)` re-invokes it as the wiki-repair pass — the old wiki verbatim plus the observed findings, minimal-merge ask that drops patrol-history prose rather than carrying it forward (rule 7d's #85 amendment) [DONE: #60]; every report-pass invocation appends the `wiki_size_note` of its wiki-in-play (on-disk wiki for the report pass, rejected wiki for the validation repair; none for the wiki-repair pass) [DONE: #67]; every attempt-failure line carries
  elapsed seconds and, since #88, the attempt's token counts (`in I out O tokens`, `?` when unknown) [DONE: #66] [DONE: #88];
  a gateway-failure retry rebuilds its base at the same cap and re-asks with the pinned ceiling corrective (rule 7g) [DONE: #88] [DONE: #97 — no smaller cap is left, so the retry rebuilds rather than shrinks]; an empty-wiki attempt's reason gains the bound-truncation qualifier (`empty_wiki_reason`, rule 7h) — the retry, corrective, and return are untouched [DONE: #106]; since #137 the pass emits chunked (rule 6a): a `ReportHead` head call then
  `WikiChunk` calls over the `plan_wiki_chunks` section plan of the wiki in play, gated per chunk by `chunk_section_errors`, assembled by `assemble_wiki`; every call keeps the one-retry machinery with its labeled attempt-failure lines (rule 7j), the repair calls re-emit no findings (the first report's deliver), and a per-patrol completion budget (rule 8c) bounds the report pass's sequence with a budget-stop line and an end-of-pass spend line [DONE: #137]
- **`truncate_closed_entries`** — Pure closed-entry character cap (rule 28a, #86): `truncate_closed_entries(content, cap) -> (rewritten content, [truncated entry ids] in document order)` — a resolved/expired Anomaly-log entry's continuation prose above `cap` (400 by default) keeps whole lines from the top (head share `cap * 3 // 5` = 240) and from the bottom (the rest = 160), the units between are dropped, and one `_truncated:` marker line names the dropped characters and git retention;
  whole-line and whole-fence keeping, so the truncated wiki still validates; the metadata line, `watching` entries, the Watch-list, the prose sections, and the frontmatter untouched; the pass ignores its own marker when it measures, so a second pass changes nothing; `cap = 0` is marker-only [DONE: #86]
- **`run_patrol (tail)`** — Validates the report's wiki against the skeleton (one repair pass on failure, `validate_wiki`), delivers findings/notifications, expires stale watch-list entries (`expire_stale_entries`) [DONE: #7], compacts the Anomaly log to its keep budget (`compact_anomaly_log`) [DONE: #40], truncates a closed entry's continuation prose to its character cap (`truncate_closed_entries`, model-authored accepted writes only) [DONE: #86], carries the per-entry `last_notified` clock
  forward from the on-disk wiki (`carry_last_notified`, #93) and stamps the entries notified this patrol (`stamp_last_notified`) [DONE: #35], stamps the frontmatter (`stamp_wiki`), then warns on soft-budget overshoot (`wiki_budget_warnings` on the final wiki, stderr — post-stamp, rule 29) [DONE: #40], writes the wiki atomically, commits + pushes it (wiki git persistence — `project-structure.md`) [#3: DONE; validation/repair/stamp: DONE: #5]; notification delivery is filtered first
  (`filter_state_change_notifications` over the on-disk and final wiki) and the rule-4c digest appended last [DONE: #35]; an empty `updated_wiki` on arrival (post-retry) logs one stderr warning naming it before delivery — the no-op is never silent [DONE: #51]; after that warning the tail runs the #60 safety net: one wiki-repair pass (rule 7d), then the minimal-write fallback — the accepted-write tail on the old wiki, no-op without a frontmatter block, one console line [DONE: #60]; a `None`
  report (total failure) warns, sends one FAILURE notification, and runs the rule-31 fallback directly — the wiki-repair pass skipped (rule 33) [DONE: #66]; a raise before the patrol delivers a report or a failure
  notification sends one FAILURE notification naming the failure detail —
  #147: `str(exc)` plus the endpoint's response body via the pure
  `failure_detail`, one line (`patrol failed before the report — <detail>
  (see pod logs)`) — and re-raises unchanged, writing nothing — no wiki
  write, no commit, no clock advance, and rule 33's minimal-write net stays
  out (rule 7i, ADR 0040) [DONE: #119] [DONE: #147]

## Data Flow

`run_patrol`'s accumulated `messages` → `shape_report(model, messages, budget_cut)`:

1. Report mode makes the head call first: `model.with_structured_output(
   ReportHead, method="function_calling", include_raw=True)` — findings +
   notifications only; the repair modes (rules 7a/7d) make no head call
   (their findings are already known). A head that fails both attempts ends
   the pass with `None` — the tail's `None` leg warns, notifies (FAILURE),
   and minimal-writes (rule 33) [DONE: #66]. Since #137 the pass emits
   chunked (rule 6a): the head call plus the wiki-chunk calls below are one
   sequence, each call inside the per-call bounds [DONE: #137].
2. The wiki-chunk calls (every mode): `WikiChunk` — one `content` field per
   call — over the pure `plan_wiki_chunks` section plan measured from the
   wiki in play (the on-disk wiki in report mode, the rejected wiki in
   rule-7a mode, the old wiki in rule-7d mode), at most `REPORT_WIKI_CHUNKS`
   calls at `REPORT_CHUNK_CHARS` measured characters. Every call's prompt =
   compacted conversation (`compact_messages`, rule 7e [DONE: #66]) + user
   message (the call's framing + `REPORT_CONTRACT`); the framing names the
   call's designated sections by canonical name and states the pinned clause
   about the rest, the first chunk also returns everything before the first
   designated section (frontmatter block, level-1 heading, opening prose),
   and report mode's chunk prompts carry the head's findings. Since #137 the
   rule-29a size note rides the wiki-chunk calls' final user message, last
   — after the contract on the first attempt, after the corrective on a
   retry, a blank line between — the head call carries no note [DONE: #137]
   (before #137 every invocation carried the note [DONE: #67]; the
   wiki-repair mode still appends none). The report-mode prefix differs by
   `budget_cut`: "completed and wrote its final summary" vs "CUT OFF …
   commands marked 'not executed' never ran. Report only on what was
   actually observed."
3. Each call keeps the per-call machinery of rules 7/7b/7c/7f/7g/7h (rule 7j
   [DONE: #137]): one internal retry, the reason classification, the
   labeled attempt-failure log line (`report head` / `wiki chunk k`, with
   ` (repair)` / ` (wiki repair)` suffixes in the repair modes), and the
   ceiling-aware gateway retry. On exception or an unparsed result: append
   "That was not a valid PatrolReport. Produce it now." and retry once. A
   parsed chunk with empty `content` is the rule-7b family: its corrective
   names the empty chunk and demands the designated sections, and the
   reason gains the bound-truncation qualifier through `empty_wiki_reason`
   (rule 7h) [DONE: #106]; a parsed chunk with `chunk_section_errors`
   failures is equally a failed attempt, its reason `invalid wiki chunk`
   plus the errors. A chunk sequence that never completes arrives at the
   caller as an empty `updated_wiki` — in report mode the head's findings
   and notifications still return with it, and the warning and wiki-repair
   net behind it are unchanged; a half-assembled wiki is never written
   [DONE: #51] [DONE: #137]. A **gateway-failure** retry (rule 7g,
   DONE: #88) is the exception to the append-only shape: attempt 2 throws
   away the attempt-1 message list, rebuilds the base from the raw
   conversation at the same `compact_messages` cap, and appends one user
   message = the call's framing, the pinned ceiling corrective,
   `REPORT_CONTRACT`, then the size note last where the call carries one —
   the ceiling corrective labels the failure and re-states the ask instead
   of inheriting attempt 1's appended user message. There is exactly one
   cap (`SHAPE_TOOL_KEEP`; #97 retired `SHAPE_TOOL_KEEP_RETRY`, because
   attempt 1 already carries the retry's 500-character payload), so the
   rebuild no longer shrinks anything. Non-gateway failures keep the
   append-only retry above. Every attempt-failure log line carries the
   attempt's elapsed seconds, since #88 its input/output token counts
   (`in I out O tokens`, `?` when there is no raw response), and since #97
   the completion bound it ran under (`bound B tokens`) — so a tail is
   comparable across image versions — and an exception's reason passes
   `classify_exception` (rule 7f) [DONE: #66] [DONE: #88] [DONE: #97]. The
   pass invokes the structured output with `include_raw=True`, so an
   unparsed result is observed alongside its raw response — and the failure
   reason is classified from it: `empty result (truncated at max_tokens)`
   vs `empty result (no tool call)`, by the pure `classify_empty_result`
   (rule 7c); exceptions and structured-output parsing errors keep their
   own message as the reason [DONE: #63]. The rule-8c budget [DONE: #137]
   governs the report pass's whole sequence: after each call its
   `usage_metadata` `output_tokens` (reasoning included) are added to the
   spend; before each call the spend is checked — at or above
   `REPORT_PATROL_TOKENS` the pass makes no further calls, returns the
   head's findings with an empty `updated_wiki`, and prints the budget-stop
   stderr line; at pass end one spend line prints in every outcome, failure
   included.
4. `report_fields` normalizes (pydantic → `model_dump`; dict → `.get()` with falsy
   notifications filtered).
5. Wiki gate (#5): a non-empty `updated_wiki` is checked by `validate_wiki`
   (pure; PyYAML parses the frontmatter; the recheck check judges Watch-list
   `recheck` pairs — required — and Anomaly-log ones — at most one — with the
   guard's refusal grammar [DONE: #6]). Invalid → one repair pass:
   `shape_report` re-invoked with `repair=(rejected_wiki, errors)`, whose user
   message states the wiki failed validation and carries the errors + rejected
   wiki (plus the rejected wiki's budget warning when it is over the soft
   budget [DONE: #40]). Since #137 the repaired WIKI replaces the first
   report's wiki when it validates — the repair call re-emits no findings or
   notifications, and the first report's still deliver (rule 7a's amendment,
   rule 19's guarantee unchanged in effect) [DONE: #137]; otherwise the old
   wiki stands, a warning logs, and the first
   report's findings/notifications deliver. An empty `updated_wiki` — by then a
   twice-failed attempt, already retried in step 3 — reaches no write and logs
   the empty-wiki warning [DONE: #51] [DONE: #60 — the tail then runs the
   #60 safety net: one wiki-repair pass (`wiki_repair=(old_wiki, findings, notifications)`, rule 7d; its findings are never delivered), then the
   minimal-write fallback — the accepted-write tail (steps 7–8) on the old
   on-disk wiki with the observed report's findings delivered, skipped
   entirely when the old wiki has no frontmatter block
   (`wiki-memory.md` rules 30–32)].
6. Delivery (#5): findings printed (severity column; evidence by default —
   `--quiet` suppresses [DONE: #27]) and `notify` called once with the
   report's notifications, `notify_type` from `report_notify_type` (rules
   10a–10c) [DONE: #9] —
   both after the validation/repair decision resolves and before the physical
   write, so the final report is the one delivered [DONE: #5]. Notification
   dedup (#35, rule 4a) runs first, but only when a model-authored accepted
   wiki exists (`new_wiki` from the report or the wiki-repair pass; `old_wiki`
   is the on-disk wiki, or the seed when the file is absent, rule 14):
   `filter_state_change_notifications(proposed, old_wiki, new_wiki)` drops
   standing unchanged tagged messages (count to stderr) and returns the
   notified ids; `digest_notifications(old_wiki, new_wiki, today=…, digest_after=NOTIFY_DIGEST_AFTER, exclude_ids=notified_ids, patrol_count=…, stale_after=STALE_AFTER)` appends at most one digest last.
   The minimal-write / keep-old-wiki legs deliver every proposed message
   unfiltered and append no digest (fail-open: no new state to diff).
   Both functions are pure, no model calls [DONE: #35].
7. Expiry (#7): before the stamp, `expire_stale_entries(new_wiki, on-disk wiki, patrol_count, STALE_AFTER)` maintains the per-entry `verified_patrol` clock
   (new id or advanced `last_verified` → the current write's count, else carried,
   missing/garbled → grace) and flips watching Watch-list entries whose clock is
   `STALE_AFTER` writes behind into the end of the Anomaly log, each with an
   `auto-expired` annotation line and a console log line — after delivery, so
   the findings block and notifications precede any expiry line on the console
   [DONE: #7].
7a. Compaction + truncation + budget warning (#40, #86): after expiry and
   before the stamp,
   `compact_anomaly_log(new_wiki, WIKI_ANOMALY_KEEP)` prunes resolved/expired
   Anomaly-log entries beyond the last `WIKI_ANOMALY_KEEP` (20) in document
   order — whole items, watching entries kept, one console line per prune
   naming the id and the budget [DONE: #40]. Immediately after the prune and
   before the notify clock's carry,
   `truncate_closed_entries(new_wiki, WIKI_ANOMALY_ENTRY_CHARS)` caps each
   surviving resolved/expired Anomaly-log entry's continuation prose at 400
   characters — whole lines from the head (240) and the tail (160), the middle
   replaced by one `_truncated:` marker line naming the dropped characters and
   git retention, the metadata line byte-for-byte, one console line per
   truncated entry; `watching` entries, the Watch-list, and the prose sections
   stay whole, and the minimal-write legs (rules 31 and 33) run no truncation
   [DONE: #86]. After the stamp,
   `wiki_budget_warnings` on
   the final wiki prints one stderr warning when it is over
   `WIKI_CHAR_BUDGET` — the write, commit, and push proceed regardless (the
   budget is soft) [DONE: #40].
7b. Notify stamp (#35): between compaction and the frontmatter stamp,
   `stamp_last_notified(new_wiki, notified_ids, today)` rewrites or appends
   the process-owned `last_notified` date on every entry a delivered
   notification named (state-change ids plus digest ids). It is the digest
   cadence's state and runs only on a model-authored accepted write — the
   minimal-write/keep-old-wiki legs have no new state and stamp nothing
   [DONE: #35]. [DONE: #93 — the clock is carried first: `carry_last_notified(new_wiki, on-disk wiki)` runs immediately before the stamp, restoring the
   old on-disk `last_notified` onto every entry the two wikis share and
   dropping model-written pairs the old wiki has no clock for, so a rewrite
   that omits the optional pair cannot reset the digest cadence].
8. Stamping (#5): before the write, `stamp_wiki` rewrites the process-owned
   frontmatter fields — `patrol_count` (on-disk value + 1, legacy wikis count 0),
   `last_patrol` (patrol-start timestamp), `cluster_id` (`PATROL_CLUSTER_ID`).
9. Persistence: the wiki written atomically and committed to the wiki repo if
   `updated_wiki` non-empty (push when `PATROL_WIKI_REMOTE` is set) [DONE: #3],
   token totals printed.

## Key Abstractions

- **Shape pass** (same pattern as the OLS agentic sandbox): the agent explores with
  natural tool choice and ends on its own; this pass converts the conversation —
  including the patrol's plain-text final summary — into the typed report. One code
  path serves natural termination and budget cut; no salvage special-case.
- **Two models, one seam:** the agent and the shape pass use separate
  `ChatOpenAI` instances from the same `make_model` seam, differing in
  request timeout — exploration 300 s, structured calls 900 s
  (`reporting-notifications.md` rule 8a; see `agent-engine.md`)
  [DONE: #49 — was one shared instance] — and in completion-token bound:
  exploration 16000, structured calls 40000
  (`reporting-notifications.md` rule 8b) [DONE: #63 — was one flat
  16000; DONE: #88 — lowered from 64000 because a 64k-bounded
  generation hits the gateway's ~900 s wall clock at ~902 s; DONE: #97 —
  lowered again to 24000 while the first attempt takes the retry's cheap
  shape; DONE: #101 — retuned to 28000 after the first attempt exhausted
  24000 with the gateway window far from binding; DONE: #142 — retuned
  to 40000 after every failed chunk call of the #137 soak exhausted
  28000 at 179–281 s, the token bound, not the clock]. Since #137 the
  reporting bound applies per call of the chunked pass (rule 8a's
  amendment), and `REPORT_PATROL_TOKENS` (100000 since #142; 60000 from
  #137) bounds the report pass's whole sequence (rule 8c)
  [DONE: #137] [DONE: #142].

## Integration Points

| Consumer | Provider | Mechanism |
|---|---|---|
| `shape_report` | langchain `with_structured_output` | function-calling schema binding to `ReportHead` / `WikiChunk` (the chunked pass, rule 6a) [DONE: #137] |
| `run_patrol` | `shape_report` | message history + `budget_cut` flag |
| `run_patrol` | `filter_state_change_notifications`, `digest_notifications`, `stamp_last_notified`, `carry_last_notified` | proposed notifications + old/new wikis → delivered messages + per-entry notify clock (rules 4a–4d) [DONE: #35]; the carry restores the old on-disk clock onto every shared entry before the stamp (#93) |
| `notify` | apprise | `Apprise` instance per invocation, one `notify` per message, `notify_type` from `report_notify_type` (rules 10a–10c) [DONE: #9] |
| `run_patrol` | wiki file | `write_wiki_atomic` → `commit_wiki` → `push_wiki`, only when `updated_wiki` is non-empty and skeleton-valid (the gate, step 5; delivery, expiry, stamp, steps 6–8) [#3: DONE; gate: DONE: #5; expiry: DONE: #7] |

## Implementation Notes

- `method="function_calling"` — the pass itself must be tool-free; it must never
  re-enter the agent loop.
- `report_fields` is defensive because `with_structured_output` can return a pydantic
  model or a plain dict depending on the path; anything else yields empty data
  rather than crashing.
- Real-run economics for context: patrol #7 (shape pass, auto tool choice)
  self-terminated at 34 turns with 215k input tokens vs patrol #6 (forced tool
  choice) at ~1.02M — 4.7× cheaper.
- No report → wiki untouched (rule: never let a failed reporting pass corrupt
  memory) — and no commit is created: history advances only on wiki writes
  [DONE: #3]. [DONE: #66 — superseded by rule 33 for the total-failure
  leg: a no-report patrol warns, sends the FAILURE notification, and
  minimal-writes the old wiki through the accepted-write tail (ADR 0024);
  "no commit" now describes only the legacy no-frontmatter legs of
  rules 31/33.] The same degradation applies to a wiki that fails skeleton
  validation and repair: keep the old wiki, warn, deliver the findings
  [DONE: #5].
- The validator is pure and the repair bounded: at most one repair pass per
  patrol (one extra model-call round); the common case (valid first write) adds
  no model calls [DONE: #5].
- The length budget is deliberately soft (#40): it never rejects a wiki — the
  anomaly-log keep budget is the mechanical bound, the character budget the
  drift alarm (rule 29) [DONE: #40].
- The empty-wiki classification (#51) is process-level by design: the
  pydantic field keeps its lenient default so a wiki-omitting response
  still parses and its findings survive — the parser never enforces the
  requirement, the named retry and the stderr warning do. Zero findings
  alone never triggers it (a clean cluster is legal); the classification
  keys on the wiki field [DONE: #51].
- The empty-result reason classification (#63) is read-only diagnostics:
  `include_raw=True` changes how the pass observes a failure, never what
  it does about one — the retry, the corrective message, and the
  keep-old-wiki outcomes are untouched; only the reason string in the
  attempt-failure log line gains its cause [DONE: #63]. Envelope
  handling is defensive, like `report_fields`: a result that is a dict
  carrying a `parsed` key is the include_raw envelope (its `parsed` is
  the report, its `raw` feeds the classifier); anything else is the
  parsed value itself — older stubs and direct pydantic results keep
  working.
- The compaction (#66, rule 7e) is input-side only and uniform: it applies
  identically to every shape-pass mode (report, repair, wiki-repair), never
  touches the pass's own retry correctives, and never mutates the caller's
  `messages` list (the exploration conversation stays intact for pod-log
  visibility). Truncation is the only lossy dimension — order, roles, and
  all non-tool text (the patrol's final summary included) are preserved —
  so the pass's behavior contract is unchanged; only what it carries
  shrinks [DONE: #66].
- The failure-timing/classification half (#66, rule 7f) is, like #63,
  read-only diagnostics plus one new tail behavior (the `None` leg's
  notification and minimal write, rule 33); `classify_exception` is
  string-based because the SDK's exception types are not importable
  guarantees across langchain-openai versions [DONE: #66].
- The size note (#67, rule 29a) is instruction-only feedback: it changes
  what the model is told, never what the patrol accepts. Since #117 it also
  names the largest live entries and the taught 400-character target
  (rule 29c); that clause teaches, never enforces — no pass cuts a
  `watching` entry and `validate_wiki` judges no prose. It is computed
  from the content in play — never from the model's own response — and
  appended after the contract so the number is the last thing the model
  reads before emitting the report. The on-disk count comes from the
  `wiki` `run_patrol` loaded at start (the seed when the file is absent),
  passed to `shape_report` as `current_wiki`; the validation-repair mode
  uses its `rejected_wiki` argument; the wiki-repair mode appends none
  (its ask is a minimal merge — which drops patrol-history prose rather
  than preserving it, rule 7d's #85 amendment). Since #137 the note rides
  the wiki-chunk calls only (rule 6a): the head call carries none, and
  every chunk call's final user message ends with it — a chunk call's
  corrective retries included, exactly once per prompt [DONE: #137].
  Rejected process-side prose
  compaction is ADR 0025 [DONE: #67].

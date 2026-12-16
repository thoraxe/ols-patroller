# System Overview

OLS Patroller is a proactive, non-deterministic SRE agent ("resident SRE") for
OpenShift/Kubernetes clusters: on a schedule, an LLM agentically explores a cluster
**read-only**, validates reality against a persistent markdown **wiki** (its memory),
rewrites the wiki, and notifies a human (console / apprise sinks) about anything it thinks is
wrong. It is a hacky single-file PoC (`patrol.py`, deepagents engine) tracked in
[OLS-4439](https://redhat.atlassian.net/browse/OLS-4439).

## Behavioral Rules

### System Role

1. On each patrol, the system runs an agentic loop in which the model autonomously
   decides which read-only cluster commands to execute; it is not a scripted
   checklist.
2. Each patrol validates observed cluster state against the wiki (its own prior
   notes), corrects or expires stale wiki claims, and produces findings and
   human-facing notifications.
3. The system never mutates the observed cluster (see `safety-model.md`); remediation
   is delegated to a governed AgenticRun [PLANNED: #12].
4. Every completed patrol produces a typed `PatrolReport` — findings, notifications,
   updated wiki (see `reporting-notifications.md`).
5. The system runs either once (`--once`, the default) or on a fixed interval
   (`--loop --interval N`); in loop mode a failed patrol is logged and the loop
   continues rather than exiting. When both `--once` and `--loop` are passed,
   loop mode engages — `--loop` wins. [DONE: #50 — in loop mode all patrols
   of the process run on **one process-lifetime event loop**: a fresh
   `asyncio.run` per patrol strands loop-bound engine state (cached async
   clients, keep-alive pools) on a closed loop, which real-cluster
   validation caught as a one-time "Event loop is closed" failure on the
   second patrol of a process. One loop for the whole process; a failed
   patrol is still logged and the loop continues; ctrl-c during a patrol
   or the inter-patrol wait still stops the process cleanly; `--once` is
   unchanged — one patrol per process run (ADR
   `decisions/0020-one-event-loop-per-process.md`).]
   [DONE: #119 — a patrol that fails before its report sends one FAILURE
   notification naming the error. It then raises. The loop's line and the
   continue stay as they are (`reporting-notifications.md` rule 7i).]
6. Startup requires `PATROL_API_KEY`, `PATROL_BASE_URL`, and `PATROL_MODEL`; the
   process exits with an error if any is unset — except in the offline
   `--wiki-stats` mode, which reads only the wiki and needs no model env
   [DONE: #8], and the offline `--egress-policy` mode, whose only input is
   `PATROL_BASE_URL` (it never reads `PATROL_API_KEY`/`PATROL_MODEL`)
   [DONE: #34]. A partial remote-target configuration fails startup
   (`kubectl-guard.md` rule 12d); the offline modes stay exempt
   [DONE: #122].

### Component Inventory

7. **Patrol engine** — deepagents agent loop, tool surface, step budget, termination,
   dry-cluster mode, conversation compaction [DONE: #138] (`patrol-engine.md`).
8. **Read-only guard** — the single cluster tool `kubectl_readonly`: verb whitelist,
   Secret-access ban (all Secret access — names and metadata included, not just
   values) [DONE: #33], raw-path (`--raw`) refusal, local-file/credential-flag
   refusal [DONE: #33], endpoint-override (`--server`/`-s`) refusal
   [DONE: #34], timeouts, output cap (`kubectl-guard.md`).
9. **Wiki memory** — persistent markdown memory, seeded on first run, wholly
   rewritten each patrol, git-backed: one wiki-changing patrol, one commit
   [DONE: #3]; skeleton-validated on write — frontmatter, fixed section set,
   entry metadata, a guard-acceptable `recheck` command on every Watch-list
   entry [DONE: #6] — with one repair pass and process-stamped counters
   [DONE: #5]; entries carry a process-stamped `verified_patrol` clock and
   unverified watch-list entries auto-expire into the Anomaly log
   [DONE: #7] (`wiki-memory.md`). `--wiki-stats` prints the wiki's four
   health numbers — verification rate, resolution ratio, confidence spread,
   churn — offline, from the document and its git history [DONE: #8]. The
   wiki is a bounded working set: the Anomaly log keeps the last
   `WIKI_ANOMALY_KEEP` (20) resolved/expired entries — older ones pruned by
   the patroller, recoverable from git history — and a soft
   20,000-character budget warns on overshoot without ever failing
   validation [DONE: #40]. The count is not the only bound. Each
   closed entry also keeps at most `WIKI_ANOMALY_ENTRY_CHARS` (400)
   characters of prose. Closed-history prose can then no longer hold the wiki
   over budget by itself [DONE: #86]. The model is shown its own size: every shape-pass
   report invocation carries a deterministic size line (count, budget,
   over-budget excess or headroom) and the report contract names the
   consequence chain, so an over-budget wiki is pruned by the model instead
   of only warned about by the process [DONE: #67].
10. **Reporting & notifications** — typed report schema, severity vocabulary,
    console/apprise-sink delivery (`reporting-notifications.md`) [DONE: #9 —
    was console/Slack]. Notifications are state-change keyed: a `[<entry id>]`
    tag plus an old-vs-new wiki diff suppresses standing unchanged entries, and
    a weekly process digest names long-unfixed watching entries [DONE: #35].
11. **Safety model** — layered read-only enforcement spanning guard, engine, and
    (planned) in-cluster RBAC (`safety-model.md`).
12. **CLI & scheduling** — argument parsing, once/loop modes, wiki path
    selection, and the offline `--wiki-stats` mode [DONE: #8] (Configuration
    Surface below).
12a. **Container image** — ubi9-minimal image that runs `patrol.py` in-cluster:
     version-pinned OpenShift client, build-time pip install from
     `requirements.txt`, non-root random-UID, default command `--loop --interval
     21600 --wiki /wiki/cluster-wiki.md` [DONE: #1] [DONE: #25]
     (`container-image.md`).
12b. **In-cluster deployment** — kustomize manifests (`manifests/`):
     ServiceAccount bound to the built-in `cluster-reader`, RWO PVC at `/wiki`,
     single-replica non-root Deployment running `--loop --interval 21600`,
     Secret-sourced env, optional deploy-key remote-push wiring (committed
     example patch, opt-in copy) [DONE: #39]; merges to `main` build and
     publish the image to GHCR,
     and published `v*` releases retag the matching `sha-<SHA>` image with the
     release tag
     (`container-image.md` rules 13–19) [DONE: #2] [DONE: #25]
     [release retag: DONE: #36]
     (`in-cluster-deployment.md`).
12c. **Egress control** — the opt-in default-deny egress allowlist for the
     deployed patrol: an offline renderer (`--egress-policy`) deriving the
     destination set from the same egress configuration the process uses
     (`PATROL_BASE_URL`, `PATROL_NOTIFY_URLS`, `PATROL_WIKI_REMOTE`), a
     committed template plus a gitignored operator artifact applied with
     `oc apply -f` (`egress-control.md`) [DONE: #34].

### Lifecycle

13. First run with no wiki file seeds it from `WIKI_SEED` (sections: Topology,
    Baselines, Watch-list, Open questions, Anomaly log; the seed demonstrates the
    full skeleton — frontmatter + sections [DONE: #5]).
14. Each patrol: load wiki → gather in-flight AgenticRuns context (best-effort) →
    agentic exploration → reporting pass → validate the wiki skeleton (one repair
    pass on failure) [DONE: #5] → print findings, filter/emit notifications
    (state-change dedup + weekly digest) [DONE: #35], expire
    stale watch-list entries [DONE: #7], compact the Anomaly log to its keep
    budget [DONE: #40], truncate a closed Anomaly-log entry's prose to its
    character cap [DONE: #86], stamp the per-entry notify clock [DONE: #35] and
    the frontmatter counters
    [DONE: #5], rewrite the wiki atomically, commit it to the wiki repo, push
    if `PATROL_WIKI_REMOTE` is set [DONE: #3].
15. If the reporting pass fails entirely, the patrol warns and delivers one FAILURE
    notification. It then runs rule 33's minimal write: the old wiki is written
    with the clock advanced (`wiki-memory.md` rule 33, `reporting-notifications.md`
    rule 7). Rule 33 carries the exceptions, such as a legacy no-frontmatter wiki
    that writes nothing. A different outcome covers a wiki that fails skeleton
    validation and its failing repair pass: the old wiki stands unwritten, and
    the findings and notifications still deliver [DONE: #5]. [DONE: #51 — an
    empty-`updated_wiki` report is the third degradation: retried once
    inside the reporting pass (`reporting-notifications.md` rule 7b),
    then delivered findings-only with a stderr warning, the wiki
    unchanged.]
    [DONE: #119 — a patrol that raises before it delivers a report or a
    failure message sends one FAILURE message and then raises. The wiki stays
    byte-for-byte unchanged: no write, no commit, no clock advance
    (`reporting-notifications.md` rule 7i).]
16. **Doc-surface consistency for the defaults.** Every committed surface that
    names the default cadence or the output flag states the post-#25/#27 truth:
    the `--interval` help text and `patrol.py`'s module docstring, the
    `Containerfile`'s loop comment, `ARCHITECTURE.md`'s diagram, `README.md`
    (quickstart commands and config table), and `AGENTS.md`'s run commands. No
    committed surface may carry a stale form: `--interval 900`, "every 15 min"
    or "every 900 s" prose, a `(default 900)` help text, a `PATROL_INTERVAL`
    default of `900` — or a `-v` flag on a `patrol.py` command line (verbose is
    the default now; `-q` suppresses) [DONE: #25, #27].

## Configuration Surface

Environment variables:

- `PATROL_API_KEY` — API key for the OpenAI-compatible endpoint (required)
- `PATROL_BASE_URL` — endpoint URL, e.g. `https://api.example.com/v1` (required)
- `PATROL_MODEL` — model id on that endpoint (required)
- `KUBECTL` — cluster CLI override; otherwise resolved `oc` → `kubectl` → `oc`
- `PATROL_API_SERVER` — optional target API base URL; empty means the ambient
  target [DONE: #122]
- `PATROL_API_TOKEN` — service-account token for the target; environment only
  [DONE: #122]
- `PATROL_NOTIFY_URLS` — if set, apprise sink URLs (comma/newline separated);
  notifications are also delivered to every configured sink [DONE: #9]
- `PATROL_NOTIFY_DIGEST_AFTER` — periodic-digest threshold in days: a standing
  watching entry older than this, and not notified within this window, is named
  by one process-authored digest; non-negative integer, default `7`, `0`
  disables the digest. Read once at import; invalid/negative fails startup
  [DONE: #35]
- `PATROL_MAX_STEPS` — LLM-turn exploration budget per patrol (default `30`)
- `PATROL_TOKEN_BUDGET` — cumulative exploration input-token budget per patrol
  (default `500,000`; `0` disables the stop) [DONE: #10]
- `PATROL_INTERVAL` — seconds between patrols in `--loop` mode (default
  `21600`, six hours) [DONE: #25 — was `900`]
- `PATROL_TOOL_TIMEOUT` — per-command timeout in seconds (default `60`)
- `PATROL_CLUSTER_ID` — cluster identity for wiki commit emails and the cluster
  branch `cluster/<id>` (default `local`) [DONE: #3] [DONE: #89 — the slug
  rule and the branch use, `wiki-memory.md` rules 4a1/4f1]
- `PATROL_WIKI_REMOTE` — if set, wiki commits are pushed to this git remote,
  on the same-named branch (best-effort, bounded; the local commit is the
  source of truth) [DONE: #3] [DONE: #89 — one repo can hold one branch per
  cluster]. In-cluster, the SSH form rides the optional deploy-key wiring
  (`in-cluster-deployment.md` rules 16a–16d [DONE: #39])
- `PATROL_WIKI_STALE_AFTER` — accepted-write threshold for stale-entry expiry:
  a Watch-list entry whose `last_verified` has not advanced for this many
  accepted writes is flipped to `expired` and moved to the Anomaly log
  (default `5`; `0` disables the flip) [DONE: #7]
- `PATROL_RUNBOOK_INDEX` — path to the curated runbook index; empty means off.
  `--runbook-index` wins over the variable. An invalid or over-cap file fails
  startup. The index shape and behavior are `runbooks.md` [DONE: #41]

CLI flags: `--once` (default), `--loop`, `--interval`, `--dry-cluster`, `--wiki`
(default `wiki/cluster-wiki.md` next to `patrol.py` [DONE: #3; was
`cluster-wiki.md`]), `--max-steps`, `--token-budget` [DONE: #10],
`--runbook-index` (path to the runbook index; `PATROL_RUNBOOK_INDEX` fallback
[DONE: #41]), `-q/--quiet` (suppress the per-turn output
stream, on by default [DONE: #27 — was the opt-in `-v/--verbose`]), and
`--wiki-stats` (print the wiki's four health numbers and exit — offline, no
`PATROL_*` env needed, never runs a patrol [DONE: #8]; plus the #40 size
line: the character count and over-budget warning [DONE: #40]), and
`--egress-policy` (print the default-deny egress `NetworkPolicy` for the
process's own egress configuration and exit — offline, `PATROL_BASE_URL` its
only required input, no model call, no cluster, no writes [DONE: #34]
(`egress-control.md` rules 7–7e).
In-cluster, the image's default command is `--loop --interval 21600 --wiki
/wiki/cluster-wiki.md` [DONE: #1] [DONE: #25] (`container-image.md`).

Hard-coded constants (not env-configurable): `OUT_CAP` = 15,000 chars of tool output
fed back to the model (the cap envelope; the truncated view itself is head+tail —
`OUT_HEAD` 9,000 / `OUT_TAIL` 5,000, `kubectl-guard.md` rule 11 [DONE: #10]);
the conversation-growth bounds `COMPACT_TRIGGER_TOKENS` = 16,000,
`COMPACT_KEEP_RESULTS` = 1, `COMPACT_RESULT_CHARS` = 1,000, and
`COMPACT_MAX_RESULTS` = 10 (`patrol-engine.md` rule 8c) [DONE: #138];
the prompt's soft turn target `SOFT_TARGET_TURNS` = 20, decoupled from the hard
`max_steps` budget (`patrol-engine.md` rule 8a) [DONE: #10]; model temperature 0.3, completion-token bounds —
`REQUEST_MAX_TOKENS` 16000 per exploration turn, `REPORT_MAX_TOKENS` 40000
per structured reporting/repair call [DONE: #142 — was 28000]
(`reporting-notifications.md` rule 8b) [DONE: #63 — was a flat
`max_tokens` 16000; DONE: #88 lowers the reporting bound
64000 → 32000; DONE: #97 lowers it 32000 → 24000; DONE: #101 retunes it
24000 → 28000], the report pass's per-patrol completion budget
`REPORT_PATROL_TOKENS` 100000 [DONE: #142 — was 60000] with chunk
bounds `REPORT_CHUNK_CHARS` 10000
and `REPORT_WIKI_CHUNKS` 3 (`reporting-notifications.md` rule 8c)
[DONE: #137], request
timeout — `REQUEST_TIMEOUT` 300 s per exploration turn, `REPORT_TIMEOUT`
900 s per structured reporting/repair call
(`reporting-notifications.md` rule 8a) [DONE: #49 — was a flat 300 s on
the whole client]; wiki push bounds — 3 attempts, 30 s per attempt, 5 s
backoff between attempts [DONE: #3]; wiki skeleton schema version `WIKI_VERSION` = 1 [DONE: #5];
cluster-branch prefix `WIKI_BRANCH_PREFIX` = `cluster/` [DONE: #89];
wiki stats — churn window `WIKI_CHURN_WINDOW` = 5 revisions, lopsided
thresholds 5 graded entries / 2/3 share [DONE: #8]; wiki working-set budgets —
anomaly-log keep `WIKI_ANOMALY_KEEP` = 20 entries, closed-entry cap
`WIKI_ANOMALY_ENTRY_CHARS` = 400 chars [DONE: #86], soft length
`WIKI_CHAR_BUDGET` = 20,000 chars [DONE: #40]; the egress allowlist's fixed
names — `EGRESS_POLICY_NAME` (`ols-patroller-egress`) and
`EGRESS_DNS_NAMESPACES` (`openshift-dns`, `kube-system`) [DONE: #34]; the
runbook index's fixed surface — `RUNBOOK_INDEX_FILE` (`/runbooks.md`),
`RUNBOOK_INDEX_MAX_CHARS` (20,000), and `RUNBOOK_SYMPTOM_KEYS` (the five
facets) [DONE: #41] (`runbooks.md` rules 2–5).

In-cluster wiring (Secret keys, the `PATROL_CLUSTER_ID` literal, kustomize image
override, the CI workflow) is deployment surface, not patrol surface —
`in-cluster-deployment.md` + `container-image.md` rules 13–19.

## Constraints

- Any OpenAI-compatible chat-completions endpoint works. Real-run tuning evidence is
  from GLM 5.3 via EnMaaS, which needed >15 turns even on a single-node cluster —
  hence the 30-turn default budget.
- The wiki is a plain local file: single writer, no concurrency control.
- Project-wide constraints spanning all components live in `constraints.md`.

## Planned Changes

Full roadmap lives in GitHub issues + milestones (plans are tracked there, not in
documents). Milestone shape:

| Ticket | Summary |
|---|---|
| ~~#142~~ | ~~Retune the reporting bounds after the #137 soak (rules 8b/8c in `reporting-notifications.md`, ADR 0046): `REPORT_MAX_TOKENS` 28000 → **40000** (every failed chunk call exhausted 28000 at 179–281 s — the token bound, not the ~900 s clock; the window guard restated on the chunked payload's ~100 tok/s) and `REPORT_PATROL_TOKENS` 60000 → **100000** (the four patrols spent 66–83k; the stop fired on 2 of 4). Tracked in milestone v0.4.2 (patch)~~ |
| ~~#137~~ | ~~Chunked reporting pass (rules 6a/7j/8c in `reporting-notifications.md`, ADR 0045): the pass emits a `ReportHead` call then up to three `WikiChunk` calls over a section plan, with the per-patrol completion budget `REPORT_PATROL_TOKENS` 60000 joining the constant line. Tracked in milestone v0.4.2 (patch)~~ |
| ~~#122~~ | ~~Optional remote cluster target (`kubectl-guard.md` rules 12a–12e, ADR 0041): `PATROL_API_SERVER` and `PATROL_API_TOKEN` build a private kubeconfig for every kubectl call. One process targets one cluster; no fleet read. Tracked in milestone v0.4.0~~ |
| ~~#119~~ | ~~Pre-report failure notification (rules 5 and 15; `reporting-notifications.md` rule 7i, `wiki-memory.md` rule 33, ADR 0040). The patrol sends one FAILURE notification naming the error, then raises. Loop mode's catch-and-continue and `--once`'s nonzero exit do not change. The wiki does not change either: no write, no commit, no clock advance. Tracked in milestone v0.4.0~~ |
| ~~#89~~ | ~~Fleet wiki layout: one remote repo holds one branch per cluster (rules 4a/4a1/4e/4f1/4f2 in `wiki-memory.md`, ADR 0039). The configuration surface changes: `PATROL_CLUSTER_ID` must be a slug, and it names the cluster branch; `PATROL_WIKI_REMOTE` receives the same-named branch. The `WIKI_BRANCH_PREFIX` constant joins the hard-coded constant line. Tracked in milestone v0.4.0~~ |
| ~~#101~~ | ~~The hard-coded constant line's `REPORT_MAX_TOKENS` retunes 24000 → 28000 (`reporting-notifications.md` rule 8b, ADR 0036), after the v0.3.2 soak's first attempt exhausted the 24000 completion budget and returned an empty wiki. No other constant changes; `REPORT_TIMEOUT` stays 900 s and #97's cheap first-attempt shape is untouched. Tracked in milestone v0.3.3 (patch)~~ |
| ~~#97~~ | ~~The hard-coded constant line's `REPORT_MAX_TOKENS` drops 32000 → 24000 (`reporting-notifications.md` rule 8b, ADR 0034), alongside the first attempt taking the #88 retry's cheap shape. No other constant changes; `REPORT_TIMEOUT` stays 900 s. Tracked in milestone v0.3.2 (patch), not v0.3.1's reliability gate~~ |
| v0.1 (#1–#4, #9, #11, #24, #25, #27, #28) | In-cluster: Containerfile, manifests (SA + cluster-reader + PVC + Deployment), git-backed wiki, e2e tests in-repo, deployment defaults & observability (6 h cadence, unbuffered + verbose logs, git-safe `/wiki`), guard `--raw` refusal [#9 was later re-scoped to apprise multi-sink (v0.3) with its original dedup scope moved to #35] |
| v0.2 (#5–#8, #20, #39, #40) | Compounding wiki: skeleton schema + validation-on-write, per-entry recheck commands, `stale_after` expiry, `--wiki-stats`, efficient-sweep guidance, deploy-key remote-push wiring, wiki length budget |
| v0.2.1 (#49, #50, #51) | Real-cluster validation fixes: per-call-shape request bounds (300 s exploration / 900 s structured reporting, #49), empty-`updated_wiki` classification — the contract requires the wiki every report, one named retry + stderr warning (#51), one event loop per `--loop` process (#50); in-cluster operational acceptance is deferred to the v0.2.1 release validation. Impl commits sync `AGENTS.md`'s test list |
| v0.3 (#10, #33, #34, #35, #63, #67) | Operational hardening |
| v0.3.1 (#88, #85) | Reporting reliability patch: the shape pass must complete inside the model gateway's ~900 s ceiling (#88 — 4 of the last 5 v0.3.0 patrols produced no report; the release gate), with the wiki prose/history payload reduced so the pass reads and re-emits less (#85); the rule-33 total-failure net stays as the last resort |
| v0.3.2 (#93, #97) | Reporting-cost + digest-cadence patch: the digest cadence's process-owned clock is carried across rewrites (#93), and the reporting pass's first attempt takes the #88 retry's cheap shape with `REPORT_MAX_TOKENS` 32000 → 24000 (#97) |
| v0.3.3 (#101) | Reporting-bound patch: `REPORT_MAX_TOKENS` 24000 → 28000 — the first attempt exhausted 24000 completion tokens on the v0.3.2 soak while the gateway window was nowhere near binding, so the bound gains reasoning-variance headroom; #97's cheap shape, the 900 s request bound, and the `bound B tokens` diagnostic are unchanged (rule 8b, ADR 0036) |
| v0.4.0 (#13, #86, #89, #106, #119) | Fleet memory & wiki usability: one remote repo holds many cluster wikis via per-cluster branches (#89, blocking #13's spoke-push/hub-read leg), anomaly-log character cap (#86), a pre-report patrol failure that notifies instead of staying silent (#119), and the empty-wiki reason naming bound truncation (#106) |
| v0.4.1 (#41) | Runbook references, stage 1 (`runbooks.md` rules 1–9, ADR 0043): a curated offline index gives the model candidate links. A match is cached as an entry's `runbook:` link (`wiki-memory.md` rule 12d). No fetch, no new tool, no egress destination. The topology diagram (#87) and the runbook follow-ups (#131–#134) stay in the future backlog |
| v0.4.2 (#138, #137, #142) | Patrol-reliability patch: the prompt teaches windowed log pulls and the process compacts the model-facing conversation above 16,000 approximate tokens (`patrol-engine.md` rules 3g and 8c, ADR 0044; acceptance is a soak, not a raised bound). #137 chunks the reporting pass with a per-patrol completion budget (rules 6a/7j/8c, ADR 0045) — the v0.4.1 soak's reasoning-model truncations. #142 retunes the two report bounds on the four-patrol soak evidence (ADR 0046) |
| future (#12, #14–#16, #31, #87, #99, #131–#134) | Remediation handoff to AgenticRuns (+ its optional-module shape, #31), CRD dispatcher, pluggable investigation engine, MCP-memory decision record, topology diagram (#87), pluggable wiki backend (#99), runbook retrieval and its follow-ups (#131–#134) |

- **v0.3 (#10, #33, #34, #35, #63, #67)** — Operational hardening: cost control (token soft-stop, soft turn target decoupled from the hard budget, head+tail truncation; scoping settled whole-cluster by ADR 0027), secret hardening — all Kubernetes Secret access and the local-file/credential-flag bypass banned in the guard + taught in the prompt/report contract (#33, ADR 0028), data-exfiltration prevention — the derived default-deny egress allowlist plus the guard's endpoint-override refusal (#34,
  ADR 0030), state-change notification dedup + periodic digest reminder for long-unfixed entries (#35), per-call-shape completion-token bounds + visible empty-result reasons (rules 7c + 8b), model-facing wiki size feedback so the model prunes the over-budget wiki (rule 29a)

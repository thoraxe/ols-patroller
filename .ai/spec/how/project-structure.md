# Project Structure

## Module Map

The entire implementation is one file: `patrol.py` (~1100 lines), a PEP 723 uv script
(`uv run patrol.py` resolves dependencies from inline metadata: `deepagents>=0.7`,
`langchain-openai>=1.0`, `pydantic>=2`, `pyyaml>=6` [DONE: #5 —
frontmatter parsing], `apprise>=1.9` [DONE: #9 — multi-sink notifications;
`requests` drops from the top-level set, transitive via apprise]; Python ≥ 3.11). Sections are separated by banner comments:

| Region | Key Symbols | Responsibility |
|---|---|---|
| config | constants listed below | Env-derived config + constants, read once at import; some read at call time — see Naming Conventions |
| prompts | `SYSTEM_PROMPT`, `WIKI_SEED` | Patrol framing (layered sweeps, Secret access, windowed log pulls, current state); wiki bootstrap content |
| fixtures | `FIXTURES`, `fixture_for` | Dry-cluster canned outputs (substring match, first wins), extended to model the taught sweep |
| report schema | `Finding`, `PatrolReport` | Pydantic output contract |
| guard | `kubectl_readonly`, `resolve_kubectl`, `make_kubectl_tool`, `guard_refusal` | Read-only cluster CLI tool + its langchain wrapper; the refusal predicate is pure |
| remote target | `API_SERVER`, `API_TOKEN`, `api_config_errors`, `configure_kubectl_target`, `build_kubeconfig`, `write_kubeconfig`, `remove_kubeconfig` | Optional remote target (`kubectl-guard.md` rules 12a–12e) [DONE: #122] |
| model/engine | `make_model(*, timeout=REQUEST_TIMEOUT)`, `_disable_default_subagent` | `ChatOpenAI` construction at the request bound; deepagents harness profile to kill the default subagent |
| conversation compaction | `COMPACT_TRIGGER_TOKENS`, `COMPACT_KEEP_RESULTS`, `COMPACT_RESULT_CHARS`, `COMPACT_MAX_RESULTS`, `conversation_tokens`, `compact_stale_results`, `ConversationCompactionMiddleware` | The rule 8c (#138) model-facing exploration-request compaction: the approximate-count gate and the pure tiered transform (newest whole → excerpts → notes), applied by the middleware before every exploration model call [DONE: #138] |
| output | `preview`, `notify`, `parse_notify_urls`, `report_notify_type`, `report_fields`, `REPORT_CONTRACT`, `wiki_size_note`, the notification-dedup symbols | Console/apprise output; report normalization; the reporting-pass instructions and the wiki size note |
| egress | `egress_destinations`, `resolve_hosts`, `render_egress_policy` | The egress allowlist contract (`egress-control.md` rules 4–6, ADR 0030): derivation, resolution, rendering |
| runbook index | `RUNBOOK_INDEX_FILE`, `RUNBOOK_INDEX_MAX_CHARS`, `RUNBOOK_SYMPTOM_KEYS`, `RUNBOOK_NOTE`, `parse_runbook_index`, `render_runbook_index`, `read_runbook_index`, `_runbook_url_error` | The curated offline runbook index (`runbooks.md` rules 1–9, ADR 0043): bounded YAML parsing, the deterministic model-facing render, the startup read, and the url form check shared with rule 12d [DONE: #41] |
| shape pass | `shape_report`, `ReportHead`, `WikiChunk`, `plan_wiki_chunks`, `assemble_wiki`, `chunk_section_errors` | Tool-free structured-output pass over the finished conversation, emitting one report across a head call plus wiki-chunk calls (rule 6a, #137), with the wiki repair modes [DONE: #137] |
| wiki schema | `validate_wiki`, `stamp_wiki`, `frontmatter_patrol_count`, `expire_stale_entries`, `compact_anomaly_log`, `truncate_closed_entries`, `wiki_live_entry_targets`, `stamp_last_notified`, `carry_last_notified`, `wiki_budget_warnings`, `wiki_stats`, `wiki_churn` | Skeleton validation-on-write, frontmatter stamping, expiry, stats, compaction, caps, budget |
| wiki git | `wiki_branch`, `ensure_wiki_repo`, `write_wiki_atomic`, `commit_wiki`, `push_wiki`, `push_path_warning`, `wiki_history` | Wiki durability: repo init, atomic write, one commit per changing patrol, bounded best-effort push, the startup push-path self-check, read-only history [DONE: #148] |
| patrol | `run_patrol` / `_run_patrol`, `failure_detail`, `endpoint_error_body`, `FAILURE_BODY_CHARS` | One patrol end-to-end (async). `run_patrol` is the rule-7i wrapper — its pre-report failure notification carries the failure detail and `_run_patrol` prints rule 8d's exploration-failure line [DONE: #147] |
| main | `main`, `one`, `run_wiki_stats`, `run_egress_policy` | CLI parsing + once/loop scheduling + the offline `--wiki-stats` and `--egress-policy` modes |

Module detail:

- **config**
  - `BASE_URL`, `MODEL`, `API_KEY`, `KUBECTL`.
  - `NOTIFY_URLS` — apprise sink URLs, `PATROL_NOTIFY_URLS`, parsed by the pure
    `parse_notify_urls` (`reporting-notifications.md` rules 10a–10c) [DONE: #9].
  - `MAX_STEPS`, `TOOL_TIMEOUT`.
  - `REQUEST_TIMEOUT` — exploration request bound, 300 s.
  - `REPORT_TIMEOUT` — structured reporting/repair request bound, 900 s
    (`reporting-notifications.md` rule 8a) [DONE: #49].
  - `OUT_CAP`, `READONLY_VERBS`, `WIKI_REMOTE`, `CLUSTER_ID`.
  - `PUSH_ATTEMPTS`, `PUSH_TIMEOUT`, `PUSH_BACKOFF`.
  - `STALE_AFTER` — stale-entry expiry threshold `PATROL_WIKI_STALE_AFTER`,
    default 5, `0` disables; passed to the expiry pass by `run_patrol` [DONE: #7].
  - `NOTIFY_DIGEST_AFTER` — periodic-digest threshold
    `PATROL_NOTIFY_DIGEST_AFTER`, default 7 days, `0` disables; the rule-4c
    cadence [DONE: #35].
  - `WIKI_VERSION` — skeleton schema version, 1.
  - Wiki-schema vocabularies: `WIKI_SECTIONS`, `WIKI_METADATA_SECTIONS`,
    `WIKI_FRONTMATTER_KEYS`, `WIKI_ENTRY_KEYS`, `WIKI_ENTRY_STATUSES`,
    `WIKI_ENTRY_CONFIDENCES`, `WIKI_ENTRY_RECHECK` (the recheck metadata key,
    rule 12a) [DONE: #6], `WIKI_ENTRY_VERIFIED_PATROL` (the staleness-clock
    metadata key, rule 20) [DONE: #7] [DONE: #5].
  - Stats constants: `WIKI_CHURN_WINDOW` (churn window, 5 revisions),
    `WIKI_STATS_LOPSIDED_MIN` (5), `WIKI_STATS_LOPSIDED_SHARE` (2/3) [DONE: #8].
  - Working-set budgets: `WIKI_ANOMALY_KEEP` (anomaly-log keep budget, rule 28:
    20 resolved/expired entries; passed to the compaction pass by `run_patrol`);
    `WIKI_ANOMALY_ENTRY_CHARS` (closed-entry character cap, rule 28a: 400
    characters of continuation prose, head 240 / tail 160; passed to
    `truncate_closed_entries` by `run_patrol`, read at call time) [DONE: #86];
    `WIKI_LIVE_ENTRY_CHARS` (the taught live-entry prose target, rule 29c: 400
    characters, the rule-28a number; read at call time by
    `wiki_live_entry_targets`, never enforced) and `WIKI_LIVE_ENTRY_TARGETS`
    (the note's naming cap, rule 29c: 3) [DONE: #117]; `WIKI_CHAR_BUDGET` (soft
    whole-wiki character budget, rule 29: 20,000; read at call time by
    `wiki_budget_warnings` so tests can bound it) [DONE: #40].
  - Shape-pass compaction cap: `SHAPE_TOOL_KEEP` (tool-result keep budget, rule
    7e: 500 characters since #97, 1,500 before; passed by `shape_report` to
    `compact_messages`, for every attempt of every mode — `SHAPE_TOOL_KEEP_RETRY`
    is retired) [DONE: #66] [DONE: #97].
  - Chunked reporting bounds (rules 6a/8c, #137; budget retuned by #142):
    `REPORT_PATROL_TOKENS`
    (the report pass's per-patrol completion budget: 100000 since #142,
    satisfying
    2 × `REPORT_MAX_TOKENS` ≤ 100000 ≤ 4 × `REPORT_MAX_TOKENS`) plus
    `REPORT_CHUNK_CHARS` (10000) and `REPORT_WIKI_CHUNKS` (3) sizing the
    section plan (10000 < `WIKI_CHAR_BUDGET`, 2 × 10000 ≥ `WIKI_CHAR_BUDGET`);
    hard-coded, not env-configurable [DONE: #137] [DONE: #142].
  - Conversation-growth bounds (rule 8c, #138): `COMPACT_TRIGGER_TOKENS`
    (16,000 approximate tokens), `COMPACT_KEEP_RESULTS` (1),
    `COMPACT_RESULT_CHARS` (1,000), `COMPACT_MAX_RESULTS` (10) — hard-coded,
    read at call time by `conversation_tokens` and `compact_stale_results`,
    never env-configurable [DONE: #138].
  - Egress-policy constants: `EGRESS_POLICY_NAME` (`ols-patroller-egress`) and
    `EGRESS_DNS_NAMESPACES` (`openshift-dns`, `kube-system`; the cluster-DNS
    allowance of rule 6) [DONE: #34].
  - Runbook-index surface [DONE: #41]: `RUNBOOK_INDEX_FILE` (`/runbooks.md`, the
    in-memory path the model reads), `RUNBOOK_INDEX_MAX_CHARS` (20,000-character
    cap, checked before parsing), `RUNBOOK_SYMPTOM_KEYS` (the five symptom
    facets), `RUNBOOK_RECORD_KEYS` (the closed record key set), and
    `RUNBOOK_NOTE` (the pinned conditional user-prompt note) — all hard-coded
    (`runbooks.md` rules 1–7).
  - Read once at import; read at call time: the `PUSH_*` wiki-git bounds and the
    #40 working-set budgets — see Naming Conventions.
- **prompts**
  - Patrol framing incl. the recheck-consumption guidance: run an entry's
    `recheck` first when re-verifying it [DONE: #6].
  - The layered-sweep + field-selection teaching, rules 3a–3e [DONE: #20].
  - The Secret-access teaching, rule 2a [DONE: #33].
  - The current-state teaching, rule 3f — record current state only, the wiki
    is not a patrol log (no per-patrol headline, no `History:` list, no "as of
    patrol #N" chronology; git history already records what changed when), keep
    the opening prose to a few lines [DONE: #85].
  - `WIKI_SEED` wiki bootstrap content: the seed demonstrates the skeleton —
    frontmatter placeholders + the five sections [DONE: #5].
- **fixtures** — workload-object tables, phase sweeps, the crash-loop sweep,
  warning events, with sweep keys ordered before the flat `get pods -A` key
  (rules 13–13a) [DONE: #20].
- **guard**
  - `guard_refusal(command) -> str | None` — the pure pre-execution refusal
    predicate: parse, verb, Secret-access ban (any command containing `secret`,
    names/metadata included), local-file/credential-flag ban (rule 6b)
    [DONE: #33], endpoint-override ban (`--server`/`-s`, rule 6c) [DONE: #34],
    `--raw`; `None` = accepted.
  - `kubectl_readonly` delegates its refusals to it (the #6 extraction; #33 adds
    the Secret-access and local-file/credential bans to the same predicate);
    shared with the wiki validator's recheck check [DONE: #6].
- **remote target**
  - `API_SERVER`, `API_TOKEN`.
  - `api_config_errors(server, token) -> list[str]`.
  - `configure_kubectl_target(server, token) -> Path or None`.
  - `build_kubeconfig(server, token) -> str`.
  - `write_kubeconfig(server, token) -> Path`.
  - `remove_kubeconfig(path)`.
  - `kubectl_readonly`, `make_kubectl_tool`, and `run_patrol` take a
    `kubeconfig` keyword.
  - Optional remote target (`kubectl-guard.md` rules 12a–12e) [DONE: #122].
- **model/engine** — the request bound is parametrized per call shape: the
  agent's instance and the shape pass's instance [DONE: #49].
- **output**
  - `notify` — console `🔔 NOTIFY` + apprise multi-sink, rules 10a–10c
    [DONE: #9].
  - `wiki_size_note(content, *, budget=None) -> str` — rule 29a: the model-facing
    size line — count, budget, floored percentage, and the over-budget excess +
    prune target or the headroom; when `wiki_live_entry_targets` names an entry,
    one more sentence names those entries and the taught 400-character target
    (rule 29c); empty for empty content; `budget` defaults to `WIKI_CHAR_BUDGET`
    read at call time; appended by `shape_report` to the wiki-chunk calls'
    final user message (the head call carries none) since #137, in
    report/validation-repair modes [DONE: #67] [DONE: #117] [DONE: #137].
  - `notification_entry_id(message) -> str | None` — the `[<entry id>]` tag
    parser, rule 4a.
  - `wiki_entry_states(content) -> dict[str, dict]` — the old-vs-new diff
    reader, rule 4a.
  - `filter_state_change_notifications(notifications, old_wiki, new_wiki) -> (delivered, suppressed, notified_ids)` — the state-change filter, rule 4a.
  - `digest_notifications(old_wiki, new_wiki, *, today, digest_after, exclude_ids=(), patrol_count=None, stale_after=None) -> (digest, ids)` — the
    rule-4c digest.
  - Reporting-pass instructions: the wiki skeleton format — frontmatter keys,
    section set, entry metadata line [DONE: #5]; the Watch-list recheck
    requirement + its tool-argument form [DONE: #6]; the staleness clock's
    model-facing half — `verified_patrol` is process-stamped, `last_verified`
    advances only on actual re-verification, unverified watching entries
    auto-expire [DONE: #7]; the dedup contract — notification `[id]` tags,
    state-change-only notifications, and the per-entry `severity` pair
    [DONE: #35]; the #97 concision ask inside `REPORT_CONTRACT` — one line per
    finding, no padding around the report, the wiki keeping its own prose, the
    FULL `updated_wiki` still required [DONE: #97].
- **egress**
  - `egress_destinations(base_url, notify_urls, wiki_remote) -> (hosts, notes)` —
    pure: the only definition of the destination set — the model endpoint's
    host, each apprise sink's host, the wiki remote's host; sorted, deduped,
    plus one `egress: ` stderr note per configured value that derives no host.
  - `resolve_hosts(hosts) -> list[str]` — the one impure step: each host's
    IPv4/IPv6 addresses, literals passed through, `ValueError` naming an
    unresolvable host so a partial allowlist is impossible.
  - `render_egress_policy(addresses, *, api_server=None) -> str` — pure: the
    LF-terminated default-deny `NetworkPolicy` text — `ols-patroller-egress`,
    podSelector `app: ols-patroller`, `policyTypes: [Egress]`, the DNS rule over
    `EGRESS_DNS_NAMESPACES`, the apiserver peer, one `ipBlock` per destination
    [DONE: #34].
  - Nothing here applies, edits, or reads a policy — the artifact is operator
    surface (rule 9).
- **shape pass**
  - `repair=(rejected_wiki, errors)` triggers the wiki-validation repair-pass
    prompt [DONE: #5].
  - `wiki_repair=(old_wiki, findings, notifications)` triggers the wiki-repair
    pass prompt (rule 7d) [DONE: #60].
  - Every invocation carries the compacted conversation (`compact_messages`,
    rule 7e — pure, `SHAPE_TOOL_KEEP` cap on tool-result bodies).
  - Its attempt-failure lines carry elapsed seconds, token counts, and
    `classify_exception` reasons (rules 7f/7g) [DONE: #66]
    [DONE: #88 — the token counts and the gateway-failure retry that rebuilds
    its base at the same cap — #97 retired the smaller retry constant].
- **wiki schema**
  - `validate_wiki(content) -> list[str]` — empty = valid; rules 10–12 + the
    recheck check of rule 12a [DONE: #6]; the frontmatter gate judges presence,
    closed key set, and the `wiki_version` value alone — the process-owned values
    are unjudged and `WIKI_SEED` itself passes the gate [DONE: #62].
  - `stamp_wiki(content, patrol_count, last_patrol, cluster_id) -> str` —
    rewrites the process-owned frontmatter fields, preserves `wiki_version` and
    the body byte-for-byte.
  - `frontmatter_patrol_count(content) -> int` — the on-disk wiki's
    patrol_count if a positive integer, else 0.
  - `expire_stale_entries(content, old_wiki, patrol_count, stale_after) -> (rewritten content, [(entry id, age)])` — rules 20–22: maintains the
    per-entry `verified_patrol` clock from the old on-disk wiki — new id or
    advanced `last_verified` → the current write's count, else carried,
    missing/garbled → grace — and flips stale watching Watch-list entries into
    the end of the Anomaly log with the auto-expired annotation; pure,
    fence-aware like the validator.
  - `compact_anomaly_log(content, keep) -> (rewritten content, [pruned entry ids])` — rule 28: prunes resolved/expired Anomaly-log entries beyond the
    last `keep` in document order — whole items, the same extents the expiry
    pass moves; watching entries, the Watch-list, prose, and the frontmatter
    untouched; pure, fence-aware like the validator [DONE: #40].
  - `truncate_closed_entries(content, cap) -> (rewritten content, [truncated entry ids])` — rule 28a: caps a resolved/expired Anomaly-log entry's
    continuation prose at `cap` characters — whole lines from the head share
    `cap * 3 // 5` and from the tail share, the middle replaced by one
    `_truncated:` marker line naming the dropped characters and git retention;
    whole fenced blocks kept or dropped as one unit; the metadata line, watching
    entries, the Watch-list, the prose sections, and the frontmatter untouched;
    its own marker ignored when measuring, so a second pass is a no-op; `cap = 0`
    is marker-only; pure, fence-aware like the validator [DONE: #86].
  - `wiki_live_entry_targets(content, *, target=None, limit=None) -> list[tuple[str, int]]` — rule 29c: the taught live-entry target reader — the
    `(id, characters)` pairs of watching entries over `target` in both metadata
    sections, fence-aware, sorted by descending characters with ties in
    Watch-list-then-Anomaly-log document order and capped at `limit`; the
    rule-28a `len(line)` measure less the `_truncated:` marker line; closed
    entries never returned, `[]` without a metadata section; `target`/`limit`
    default to `WIKI_LIVE_ENTRY_CHARS`/`WIKI_LIVE_ENTRY_TARGETS` at call time;
    pure, teaching only [DONE: #117].
  - `stamp_last_notified(content, ids, day) -> str` — rule 4d: rewrites or
    appends the process-owned `last_notified` date pair for the notified ids;
    nothing else touched; pure, fence-aware [DONE: #35].
  - `carry_last_notified(new_wiki, old_wiki) -> str` — rule 4d, #93; sits beside
    `stamp_last_notified` in the notification-dedup region: restores the old
    on-disk `last_notified` onto every entry present in both wikis and drops
    model-written pairs the old wiki carries no clock for; byte-for-byte
    otherwise; pure, fence-aware [DONE: #93].
  - `wiki_budget_warnings(content) -> list[str]` — rule 29: empty within the
    soft character budget, else one warning naming the count, the budget, and
    the summarize-and-prune instruction; pure [DONE: #40].
  - `wiki_stats(content) -> dict` — rule 25: the three document stats —
    verification rate over the Watch-list via `verified_patrol` == frontmatter
    `patrol_count`, status counts over both metadata sections, confidence counts
    + the lopsided warning, plus #40's size keys `char_count`/`over_budget` (ten
    keys total); pure and defensive.
  - `wiki_churn(revisions) -> list[str] | None` — rule 26: flags ids present
    throughout whose prose changed in every adjacent revision-pair with status
    unchanged; prose-only, byte-exact; `None` under two revisions [DONE: #8].
  - Responsibility: skeleton validation-on-write + frontmatter stamping
    [DONE: #5]; the recheck check judges Watch-list `recheck` pairs (required)
    and Anomaly-log ones (at most one) with the guard's refusal grammar
    (`guard_refusal`, shared code, never execution) [DONE: #6]; stale-entry
    expiry [DONE: #7]; wiki health stats [DONE: #8]; anomaly-log compaction +
    the closed-entry character cap + the soft length budget [DONE: #40]
    [DONE: #86]; PyYAML (`pyyaml>=6`) parses the frontmatter (`WIKI_VERSION` and
    the schema vocabularies are config-region constants).
- **wiki git**
  - `wiki_branch(cluster_id) -> str` — rule 4a1: `WIKI_BRANCH_PREFIX` + the
    slug; `ValueError` naming an invalid value [DONE: #89].
  - `ensure_wiki_repo(wiki_dir, branch) -> bool` — True = git backing on; inits
    a fresh repo on `branch`, adopts an existing repo as-is — never checks out,
    creates, or renames a branch [DONE: #89].
  - `write_wiki_atomic(wiki_path, content)` — raises on failure; writes
    UTF-8/LF/no-BOM bytes explicitly, rule 4c [DONE: #77].
  - `commit_wiki(wiki_path, findings, cluster_id) -> bool` — findings = the
    finding dicts produced by `report_fields`; False = nothing changed or no
    repo; never inits one.
  - `push_wiki(wiki_dir, remote) -> bool` — False = push gave up; pushes the
    current branch to the same-named remote branch, never force [DONE: #89].
  - `push_path_warning(remote, ssh_command, in_cluster) -> str | None` — rule
    4e1: the pure startup push-path self-check over the wiki replication
    configuration. `PATROL_WIKI_REMOTE` naming an SSH remote (`ssh`/`git+ssh`
    schemes, the scp-like `[user@]host:path` form) is checked for an unusable
    push path — in-cluster with an unset or blank `GIT_SSH_COMMAND`, or a
    command whose named identity files (`-i` values, `-o IdentityFile=`
    values, shlex-parsed) are all missing or unreadable — returning one
    warning line for stderr; `None` otherwise. A warning, never a block: the
    push stays best-effort and local-first [DONE: #148].
  - `wiki_history(wiki_path, window) -> list[str]` — rule 27: the wiki file's
    blobs at the last `window` commits that changed it, oldest→newest; empty
    when no repo, no commits, or any git failure — never a partial window; each
    blob is decoded in-process as UTF-8, an undecodable blob yielding the empty
    list [DONE: #8] [DONE: #77 — the explicit in-process blob decode].
  - Responsibility: repo init at startup on the cluster branch (file-only
    fallback), atomic write, one commit per wiki-changing patrol, bounded
    best-effort same-named push [DONE: #3] [DONE: #89]; read-only history access
    for the churn stat [DONE: #8]. The wiki read sites (`run_patrol`'s startup
    read, `run_wiki_stats`) decode UTF-8 explicitly — never the ambient locale
    (rule 4g) [DONE: #77].
- **patrol**
  - One patrol end-to-end (async). `run_patrol` is the rule-7i (#119) wrapper:
    an exception raised before the patrol delivers a report or a failure
    notification sends one FAILURE `notify` naming the failure detail
    (#147: `str(exc)` plus the endpoint's response body via the pure
    `failure_detail` — one line, the body capped at `FAILURE_BODY_CHARS`)
    and re-raises unchanged; `_run_patrol` prints rule 8d's
    exploration-failure stderr line before the raise and is the lifecycle
    below.
- **main**
  - Loop mode runs every patrol of the process on one process-lifetime event
    loop: a loop coroutine awaits each patrol — try/except per patrol — and
    sleeps the interval between them; `--once` keeps its single `asyncio.run`
    and re-raises patrol failures [DONE: #50].
  - Offline `--wiki-stats` mode (rules 23–27): branches after argparse, before
    the env check / kubectl resolution / repo init; prints the four numbers and
    exits [DONE: #40 — plus the size line, rule 24] [DONE: #8].
  - Offline `--egress-policy` mode (rules 7–7e): same slot, `PATROL_BASE_URL`
    its only required input, policy YAML on stdout and diagnostics on stderr,
    argparse conflicts with `--loop`/`--wiki-stats` [DONE: #34].
  - `main()` also reconfigures stdout/stderr to UTF-8/LF before the first line
    (rule 9b) [DONE: #77].

Other paths:

| Path | Role |
|---|---|
| `docs/prior-art.md` | Landscape survey + positioning (drives roadmap #12, #15) |
| `README.md` | User-facing docs: quickstart, per-patrol walkthrough, engine/wiki/safety explainers, config table, smoke-test results; the in-cluster deployment section — incl. the optional deploy-key remote-push procedure [DONE: #39] and the optional storage-class override procedure [DONE: #68] — is contract surface; the release-pinned default/local-override section and the `## Releasing` procedure are contract surface too [DONE: #102] |
| `wiki/` | Runtime artifact — the wiki directory: `cluster-wiki.md` + its git repo; **gitignored**, never commit [DONE: #3 — was a bare `cluster-wiki.md` beside `patrol.py`] |
| `tests/` | Contract tests; the test map is below the table. |
| `tests/test_remote_api.py` | Remote-target contract tests (#122): the config matrix, private kubeconfig, startup wiring, and the guard-refusal coverage that stays in `test_egress_control.py` / `test_secret_access.py`. |
| `tests/test_conversation_growth.py` | Conversation-growth contract tests (#138): the rule 8c constants and their no-env pin, the `compact_stale_results` tier matrix (keep window, head+tail excerpt, note command precedence, dict shapes, purity, id/order preservation), the rule 3g log clause in `SYSTEM_PROMPT`, and the rule 13/13a windowed-log fixtures; the engine wiring is the #138 e2e in `test_patrol_deepagents.py`. |
| `tests/test_chunked_reporting.py` | Chunked reporting-pass contract tests (#137, rules 6a/7j/8c): the `REPORT_PATROL_TOKENS`/`REPORT_CHUNK_CHARS`/`REPORT_WIKI_CHUNKS` constants and their four inequality guards; the `ReportHead`/`WikiChunk` schemas; the planner/assembly/gate matrices; the `shape_report` head-then-chunk wiring; and the rule-8c budget stop and spend line. |
| `pyproject.toml`, `uv.lock` | Project + dev dependency groups for the test environment (`uv run --group dev pytest tests/`); mirrors `patrol.py`'s PEP 723 inline metadata (range constraints) — the image instead installs the exactly-pinned `requirements.txt` [DONE: #1] |
| `Containerfile` | In-cluster image build recipe: ubi9-minimal base, version-pinned + checksum-verified `oc`/`kubectl` client, pip install from `requirements.txt`, non-root random-UID, default command `--loop --interval 21600 --wiki /wiki/cluster-wiki.md` [DONE: #1] [DONE: #25] (`what/container-image.md`) |
| `requirements.txt` | Exact pins (`name==version`) of the PEP 723 top-level runtime set; installed into the image at build time [DONE: #1] |
| `manifests/` | In-cluster deployment kustomize root (#2) — resources and templates below |
| `.github/workflows/image.yml` | Image CI (#2, #36) — build, publish, and release-retag path below |

Other-path detail:

- **`manifests/`**
  - Namespace, ServiceAccount, ClusterRoleBinding to the built-in
    `cluster-reader`, RWO PVC `ols-patroller-wiki` (1Gi, default storage class,
    mounted at `/wiki`), gitignored `secret.yaml` (+ committed
    `secret.yaml.example` template), single-replica `Recreate` Deployment
    running `--loop --interval 21600 --wiki /wiki/cluster-wiki.md` with literal
    env for unbuffered stdout and a git-safe `/wiki` (`PYTHONUNBUFFERED`,
    `GIT_CONFIG_*`).
  - Kustomization with the `images:` override to the CI-published image (the
    current release tag by default since #102, a local override for latest —
    [DONE: #102]).
  - Committed `deploy-key-patch.yaml.example` template for the optional
    remote-push wiring (gitignored operator copy + `patches:` opt-in) [DONE: #2]
    [DONE: #24, #25, #28] [deploy-key template: DONE: #39].
  - Committed `pvc-patch.yaml.example` template for the optional storage-class
    override (gitignored operator copy + `patches:` opt-in) [DONE: #68].
  - Committed `egress-networkpolicy.yaml.example` template for the optional
    default-deny egress allowlist (gitignored operator artifact, rendered by
    `--egress-policy`, applied out-of-band with `oc apply -f` — never a
    kustomization resource) [DONE: #34] (`what/in-cluster-deployment.md` rules
    8/8b, `what/egress-control.md`) [release-pinned default + local override:
    DONE: #102].
- **`.github/workflows/image.yml`**
  - On `push` to `main` only (event-guarded build job), builds from the
    repo-root `Containerfile` (`file: ./Containerfile`, `linux/amd64`) and
    publishes `ghcr.io/thoraxe/ols-patroller` with `main` + `sha-<SHA>` tags via
    the built-in `GITHUB_TOKEN`.
  - Published `v*` releases and the `workflow_dispatch` manual retag path
    (required `tag` input) apply the release tag by a registry-side manifest
    copy (`docker buildx imagetools create`) of the tagged commit's `sha-<SHA>`
    image — the tag resolved from the tag itself, never `github.sha`; never a
    rebuild (ADR `decisions/0010-release-retag-not-rebuild.md`) [DONE: #2]
    [DONE: #36] (`what/container-image.md` rules 13–19) [release pinning:
    rule 19, DONE: #102].

### Test map

- `conftest.py` (repo-root import path)

- `test_spec_docs.py` — spec-document shape (rules 11–13: the 500-character cap
  on non-fenced lines across `.ai/spec/` and the top-level docs, one cell count
  per table block (only an escaped pipe is a literal; a pipe in a code span
  still separates cells), fence awareness, and the
  README's pinned shape rules) [DONE: #124]

- `test_wiki_git.py` — wiki git persistence unit tests (#3 spec PR); plus the
  push-path self-check matrix of #148 (rule 4e1: `push_path_warning` over SSH
  remote forms, the in-cluster unset-command leg, the identity-file
  spellings, and the no-check legs) [DONE: #148]

- `test_wiki_layout.py` — the fleet wiki layout (#89: the `wiki_branch` slug matrix, the startup
  config error and its offline-mode ordering, init on the cluster branch, adopted-repo branch
  preservation, same-named push, never-force, divergence without force, two spokes on one remote, and
  single-branch isolation) [DONE: #89]

- `test_container_image.py` — Containerfile/`requirements.txt` static contract tests [DONE: #1].
  `test_manifests.py` (kustomize manifest contract, incl. the deploy-key wiring rules 16a–16d [DONE:
  #39]; plus #102's exact release-tag default and the README local-override pins [DONE: #102]; plus
  #148's README apply-hazard and post-apply verification procedure pins — rules 16c step 7, 16e,
  and 17 step 6 [DONE: #148])

- `test_image_ci.py` (post-merge workflow

- release-retag contract, plus #102's documented release-pin order) [DONE: #2] [DONE: #36] [DONE:
  #102]. `test_cli_defaults.py` — patrol.py default-surface contract (interval default, `--quiet`
  flag) [DONE: #25, #27]. `test_kubectl_guard.py` — guard unit tests: refusals, execution semantics,
  CLI resolution, dry mode, driven directly against `kubectl_readonly` (safety-model.md rule 6a);
  `test_secret_access.py` — the #33 Secret-access-ban matrix: every Secret form (names/metadata, value
  formats, flag positions) refused with the exact message, the over-broad substring cases,
  pre-execution/dry-fixture preemption, non-secret reads unaffected, the local-file/credential-flag
  ban (`-f`/`--filename`, kubeconfig/token/cert flags, template-file formats), the combined-shorthand
  output-value cases of #79 (rule 6b's option-letter walk ending on `o`, so `-Ao`/`-Aho`/`-wo` before
  a template-file value is refused like `-o`), the per-verb boolean walk of #83 (`p` is `--previous`
  on `logs`, so `-po`/`-pfo` before a template-file value is refused like `-o` while `logs -p`/`-pf`
  stay accepted), and the system-prompt

- report-contract teaching (kubectl-guard.md rules 5–6b, patrol-engine.md rule 2a,
  reporting-notifications.md rule 5) [DONE: #33] [DONE: #79] [DONE: #83]. `test_patrol_deepagents.py`
  — scripted fake-model e2e: an in-process OpenAI-compatible endpoint (httpx.MockTransport) serves
  scripted completions to a real `ChatOpenAI`/deepagents stack (the seam is `make_model`,
  monkeypatched), complete patrols run via `main()` with `--dry-cluster` and a tmp wiki/repo/remote;
  asserts the wire tool surface, both termination paths through the shape pass, guard refusals as the
  model sees them, and the wiki-git wiring (safety-model.md rules 6b–6c, wiki-memory.md rule 4f)
  [DONE: #4]; the recheck repair path (a Watch-list entry missing its `recheck` triggers exactly one
  repair pass whose prompt carries the error) [DONE: #6]; the #7 expiry wiring across patrols (a stale
  entry flips into the Anomaly log, a re-verified entry's clock resets) [DONE: #7].
  `test_wiki_schema.py` — wiki skeleton unit tests (#5 spec PR): `validate_wiki` accept/reject matrix
  over rules 10–12, `stamp_wiki` field rewrite

- body preservation, seed/contract/dependency surfaces [DONE: #5], plus the recheck matrix over rule
  12a (required in Watch-list, optional in Anomaly log, guard-grammar and tool-argument-form
  rejection, duplicate, prose-line-does-not-count, validator/guard single-source equivalence) [DONE:
  #6]. `test_wiki_expiry.py` — stale-entry expiry unit tests (#7 spec PR): the `verified_patrol` clock
  matrix (new / carried / reset / cross-section / grace) and the expiry flip (boundary age,
  move-with-annotation, non-watching and Anomaly-log entries untouched, `0` disables, fence-awareness,
  minimal rewrite) over `expire_stale_entries`, plus the `STALE_AFTER` config surface [DONE: #7].
  `test_wiki_stats.py` — wiki health stats unit

- CLI tests (#8 spec PR): the `wiki_stats` matrix (verification rate incl. clock equality and empty
  Watch-list, resolution counts across sections, confidence counts and the lopsided thresholds,
  defensive parsing), the `wiki_churn` matrix (all-pairs flag, stamp/date immunity, status stability,
  full-window presence, section move, fence awareness, order, minimum revisions), `wiki_history`
  window slicing over a real repo, and the `--wiki-stats` subprocess contract (all four lines,
  env-free, missing wiki, `--loop` conflict, no repo init, invalid-wiki warning, churn `none`,
  `--once` precedence, branch-order pin) [DONE: #8]. `test_sweep_efficiency.py` — efficient-sweep unit
  tests (#20 spec PR): the system prompt's layered-sweep and field-selection teaching (rules 3a–3e)
  and the dry-cluster fixture contract (rules 13–13a: workload tables, phase sweeps, crash-loop sweep,
  warning events, flat-table fallback, firehose unserved) [DONE: #20]; the truncation-marker recovery
  hint (guard rule 11) lands in `test_kubectl_guard.py` with the other rule-11 checks [DONE: #20].
  `test_wiki_budget.py` — wiki length-budget unit

- CLI tests (#40 spec PR): the `compact_anomaly_log` matrix (prune beyond the last keep in document
  order, whole items; watching entries and the Watch-list untouched; within-budget no-op; `keep = 0`;
  minimal rewrite; fence awareness; flipped-entries-survive via expire→compact composition), the
  `wiki_budget_warnings` matrix (empty within budget, one warning naming count

- budget

- instruction over; length never gates `validate_wiki`), the `wiki_stats` size keys
  (`char_count`/`over_budget`), the `--wiki-stats` size line

- over-budget warning (subprocess, env-free), and the `REPORT_CONTRACT` working-set pins [DONE: #40];
  the patrol-tail wiring (expire → compact → truncate → stamp, prune and truncation console lines, the
  stderr warning, the repair-pass budget inclusion, and the two-patrol
  prune-recoverability-from-git-history check) lands in `test_patrol_deepagents.py` with the other e2e
  checks [DONE: #40]; the #86 matrix (the `WIKI_ANOMALY_ENTRY_CHARS` pin, the truncation head/tail

- marker-count

- minimal-rewrite

- watching-exemption

- cap-0

- document-order

- idempotence

- auto-expired-tail cases, fence awareness three ways — dropped, fitted whole, counted toward the
  share — and the contract's verbatim closed-entry clause) is in `test_wiki_budget.py`, and its
  write-path wiring (the truncated write

- one console line, the minimal-write exclusion, and truncation recoverable from git history) in
  `test_patrol_deepagents.py` [DONE: #86]; the #67 size-note matrix (under/over budget, empty content,
  budget parameter), the contract's consequence-chain/shrink pins, and the shape-pass prompt wiring
  (report mode uses the on-disk wiki, repair mode the rejected wiki, wiki-repair mode none) [DONE:
  #67]; the #117 live-entry target matrix (the `WIKI_LIVE_ENTRY_CHARS`/`WIKI_LIVE_ENTRY_TARGETS` pins,
  `wiki_live_entry_targets` over watching-only entries, the strict boundary, the cap, tie and free
  section order, fence awareness, marker exclusion, call-time defaults, and empty input), the size
  note's live clause within and over budget plus the validation-repair pass naming the rejected
  wiki's entries, the wiki-repair pass carrying no live clause, and the contract's three verbatim
  clauses [DONE: #117]; the #49 two-model wiring (agent 300 s / shape 900 s through the `make_model` seam) [DONE:
  #49]; the #51 empty-wiki paths (retry-and-recover, still-empty warning with findings preserved,
  repair-still-empty falling to the keep-old-wiki outcome) [DONE: #51]; the #111 plain-prose clause
  pin (the verbatim plain-English clause in `REPORT_CONTRACT` and its absence from `SYSTEM_PROMPT`)
  [DONE: #111]. `test_request_bounds.py` — request-bound unit tests (#49 spec PR): the two bound
  constants (40000 reporting since #142; 28000 from #101), the #142 patrol-budget constant with its
  two inequality guards, the `test_reporting_bound_headroom_and_gateway_window`
  inequality guard of #142 (headroom over the exhausted 28k bound, and the ~900 s gateway window at
  the ~100 tok/s measured on the chunked payload shape), and the `make_model` timeout passthrough [DONE: #49] [DONE: #97]
  [DONE: #101] [DONE: #142]. `test_empty_report.py` — empty-report unit tests (#51 spec PR): the report contract's
  wiki-required pins and the empty-wiki classification matrix over `shape_report` with a stub
  structured model (named corrective retry, double-empty returns the report, composition and repair
  sharing, generic-retry and zero-findings guards) [DONE: #51]; its #63 `classify_empty_result` matrix
  (default reporting bound, `finish_reason=length`, at/under the bound, garbled metadata) plus #97's
  reporting default and 20k-floor regression guard, and the attempt-failure log lines' `bound B tokens` field — 40000 since #142 [DONE: #97] [DONE: #101] [DONE: #142]; the #50 one-event-loop loop-mode run (two
  patrols through `main() --loop`, one loop, clean ctrl-c, a failed patrol logged and the loop
  continuing) [DONE: #50]; the #60 wiki-repair mode over `shape_report` (the prompt carries the old
  wiki verbatim plus the observed findings, the minimal-merge ask, the shared empty-wiki retry) [DONE:
  #60]; and the #106 bound-truncation qualifier over `shape_report` (rule 7h: the
  `hit_completion_bound` and `empty_wiki_reason` matrices, the rule-7c/rule-7h agreement pin, the
  qualified and unqualified attempt-failure lines, and the qualifier reaching the report,
  validation-repair, and wiki-repair modes through the one construction site) [DONE: #106]. Since
  #137 the matrix serves the chunked pass — the head and chunk calls, the per-call labels on every
  attempt-failure line, the truncated-empty-chunk qualifier in every mode, and the repair/wiki-repair
  chunk prompts carrying their wiki in play's designated sections [DONE: #137].
  `test_patrol_deepagents.py` also gains the #60 tail wiring (the wiki-repair pass's prompt and
  never-delivered findings, the repaired wiki writing through the standard tail, the double failure
  minimal-writing the old wiki with the clock advanced, and the legacy no-frontmatter wiki writing
  nothing) [DONE: #60]; since #137 its `ScriptedEndpoint` serves the chunked pass (a `ReportHead`
  call answered from the current scripted report's findings and notifications, each `WikiChunk` call
  serving the report's `updated_wiki`), the shape-request counts are head-then-chunk, and the repair
  pass's findings never re-emit — the first report's deliver [DONE: #137].
  `test_chunked_reporting.py` — the #137 contract in full: the `REPORT_PATROL_TOKENS` /
  `REPORT_CHUNK_CHARS` / `REPORT_WIKI_CHUNKS` constants and their four inequality guards, the
  `ReportHead`/`WikiChunk` model-facing schemas, the `plan_wiki_chunks` planner matrix (seed and
  empty wikis plan one group, greedy canonical packing, a section never split, max-chunks overflow,
  the wiki in play measured), the `assemble_wiki` and `chunk_section_errors` gates (fence-aware),
  the `shape_report` wiring (the verbatim framing clause, the head's findings on the chunk prompts,
  the size note on the chunk calls only, the per-call labels with repair suffixes, the empty- and
  invalid-chunk retries, the head double-failure returning `None`), and the rule-8c budget stop and
  spend line [DONE: #137]. `test_manifests.py` gains the #61 pull-policy invariant (mutable kustomization
  tag → container `imagePullPolicy: Always`; a `sha-…`/digest pin is the other legal form) [DONE:
  #61]. `test_wiki_schema.py` gains the #62 matrix (any value for the process-owned frontmatter fields
  passes the gate; `validate_wiki(WIKI_SEED)` is empty) [DONE: #62]. `test_shape_input.py` —
  shape-pass input-compaction and failure-visibility unit tests (#66 spec PR): the `compact_messages`
  matrix (tool-result truncation with marker, langchain

- dict forms, order/roles/non-tool text preserved, input unmutated, `keep_chars` parameter), the
  `SHAPE_TOOL_KEEP` constant pin (500 since #97, with the retired retry cap asserted absent), the
  shape-pass prompt compaction (all modes, retry corrective appended after), the `classify_exception`
  matrix (5xx/timeout → `gateway failure (…)`, 4xx/plain keep their string), the elapsed-seconds
  log-line pin plus #97's `bound` field (40000 since #142), and #97's cheap-first-attempt pins (the
  contract's concision sentence on every attempt of every mode, and the rebuilt retry at the same
  cap); the total-failure tail wiring (FAILURE notification

- rule-33 minimal write) lands in `test_patrol_deepagents.py` [DONE: #66].
  `test_notification_dedup.py` — notification-dedup unit tests (#35 spec PR): the
  `notification_entry_id` matrix; the `wiki_entry_states` reader (both metadata sections, optional
  severity/last_notified, duplicate-first, fence-aware); the `filter_state_change_notifications`
  matrix (new entry, severity change, status change, removal, standing unchanged suppressed,
  untagged/unattributable fail-open, order and `notified_ids`); the `digest_notifications` matrix
  (disabled, age/cadence boundaries, resolved/excluded/soon-to-expire, ordering, singular/plural
  message); the `stamp_last_notified` matrix (in-place rewrite, append, targeted ids only, byte
  preservation, fence-aware); the `NOTIFY_DIGEST_AFTER` config surface; `validate_wiki`'s
  severity-pair matrix; and the `REPORT_CONTRACT` dedup pins [DONE: #35]. The patrol-tail wiring
  (suppressed console/stderr, digest delivered, `last_notified` written, per-entry clock carried
  across patrols) lands in `test_patrol_deepagents.py` [DONE: #35]; #93's carry matrix (old clock
  restored over a dropped or invented model value, pairs dropped where the old wiki has no clock,
  present/new/removed/unparseable, section move, fence awareness, first occurrence, byte preservation,
  idempotence) and the two cadence wirings (a dropped rewrite carries the old value instead of
  re-stamping; three patrols over dropping rewrites digest once) are in `test_notification_dedup.py` /
  `test_patrol_deepagents.py` [DONE: #93]. `test_host_portability.py` — host-portable text I/O tests
  (#77 spec PR): `write_wiki_atomic` produces UTF-8/LF/no-BOM bytes under a hostile locale (round-trip
  byte equality), `--wiki-stats` reads a UTF-8 wiki and emits UTF-8/LF stdout under a hostile ASCII
  locale, and a legacy non-UTF-8 wiki is decoded leniently rather than crashing; the subprocess helper
  starts from `os.environ`, deletes `PATROL_*`, and disables Python's UTF-8 mode (rules 4c/4g/9b, ADR
  0029); `wiki_history` degrades to the empty list on an undecodable blob (rule 27); the
  `.python-version` 3.12 dev-pin guard for a bare `uv run`; the e2e adds the two legacy legs — a
  cp1252 wiki loads at patrol start and a total-failure patrol over one writes nothing (rule 31)
  [DONE: #77]. `test_egress_control.py` (`#34`): the `egress_destinations` matrix (per-channel host
  derivation — model URL, apprise schemes incl. the host-less token-in-netloc note, the scp-like wiki
  remote — dedup/order/notes), `resolve_hosts` (literals passed through, `ValueError` on an
  unresolvable host, `localhost` resolving without a network), the `render_egress_policy` shape
  (podSelector, `policyTypes`, DNS rule, apiserver peer present/absent, `/32`+`/128`, byte-stability),
  the `--egress-policy` subprocess contract (stdout is YAML only, env-free legs, missing
  `PATROL_BASE_URL`, argparse conflicts, the `--loop`/`--wiki-stats` conflict, and rule 7d's
  empty-stdout failure), the guard's endpoint-override refusal (every spelling, dry-mode preemption,
  `--server-print` accepted — including #83's per-verb walk, where `logs -ps`/`-fps`/`-pfs=` are
  refused past the boolean `p`), and the static pins (committed template shape, gitignored operator
  copy, README procedure, no `egress-networkpolicy` reference in `patrol.py`) [DONE: #34]. The suite's
  harness is host-portable, shared through `tests/support.py` (`fake_cli`, `patrol_free_env`,
  `hostile_locale_env`): fake cluster CLIs are `.cmd`/Python launchers rather than POSIX shell
  scripts, test wiki fixtures write UTF-8, and a test asserting POSIX-only semantics is marked
  explicitly. `test_runbooks.py` (`#41`): the pinned constants and note, the
  `parse_runbook_index` matrix (record/field naming, every problem in one
  `ValueError`, the file-level vs record prefixes, the cap checked first, the
  empty list), `render_runbook_index` determinism, the `runbook` pair validator
  matrix (duplicate, scheme, host, whitespace, `|`, backtick, userinfo, form not
  membership), the expiry/truncation preservation pins, the `REPORT_CONTRACT`
  clause, and the startup config errors (flag and env, exit 1, before any wiki
  touch, offline modes exempt) [DONE: #41].

## Key Entry Points

- `uv run patrol.py` → `main()` → argparse → env check →
  `wiki_branch(CLUSTER_ID)` (a config error, after the offline modes and before
  any wiki touch) → `api_config_errors(API_SERVER, API_TOKEN)` (rule 12d, in the
  same slot, before any wiki touch) → `read_runbook_index(Path(args.runbook_index
  or PATROL_RUNBOOK_INDEX))` (rules 1–4: the opt-in index, flag over env, a
  config error that names the setting, the path, and every problem, in the same
  pre-wiki-touch slot) [DONE: #41] → the push-path self-check
  (`push_path_warning(WIKI_REMOTE, GIT_SSH_COMMAND,
  KUBERNETES_SERVICE_HOST-set)` — rule 4e1: one stderr warning when the SSH
  push path is unusable, after the offline modes and the fatal config checks,
  before the wiki repo is ensured; never blocks) [DONE: #148] →
  `configure_kubectl_target` (the private
  kubeconfig for the process, removed in a `finally` at exit — including after a
  failed patrol) [DONE: #122] → resolve kubectl →
  `ensure_wiki_repo(wiki_path.parent, branch)` (git backing
  on/off for the process; a fresh repo inits on the cluster branch, an adopted
  repo keeps its own) [DONE: #3] [DONE: #89] → `one()` →
  `asyncio.run(run_patrol(...))`.
- `--loop` runs the whole process on one event loop: `asyncio.run` over a loop
  coroutine that awaits each patrol (try/except per patrol — an exception is
  logged and the loop continues) and `time.sleep`s the interval between patrols
  (a blocking wait is deliberate: the loop has no concurrent work while idle,
  and a blocking sleep is trivially ctrl-c-interruptible); `KeyboardInterrupt`
  stops cleanly. The console surface is pinned: the catch-and-continue line
  `[patrol] patrol failed (<detail>); continuing loop` (stderr — `<detail>`
  the #147 failure detail, the same `failure_detail` the rule-7i
  notification carries) and the stop
  line `[patrol] stopped.`. `--once` (default) keeps its single `asyncio.run`
  and re-raises patrol failures [DONE: #50 — was a fresh `asyncio.run` per
  patrol inside `one()`, which stranded loop-bound engine state on a closed
  loop].
- Container: `ENTRYPOINT ["python3.12", "patrol.py"]` with default
  `CMD ["--loop", "--interval", "21600", "--wiki", "/wiki/cluster-wiki.md"]`;
  dependencies were pip-installed from `requirements.txt` at build — nothing
  resolves or installs at container start [DONE: #1] [DONE: #25].
- `run_patrol()` wraps `_run_patrol()`, the whole patrol lifecycle: load wiki → in-flight AgenticRuns →
  build agent → stream exploration → shape pass → wiki validation (one repair
  pass on failure, carrying the rejected wiki's budget warning when over
  budget) → findings/notify delivery → stale-entry expiry (`expire_stale_entries`,
  passed the on-disk wiki and `STALE_AFTER`) [DONE: #7] → anomaly-log
  compaction (`compact_anomaly_log`, passed `WIKI_ANOMALY_KEEP`)
  [DONE: #40] → notify clock carry (`carry_last_notified`, on-disk wiki)
  [DONE: #93] → notify stamp (`stamp_last_notified`, notified ids + patrol
  date) [DONE: #35] → frontmatter stamping → the soft-budget warning
  (`wiki_budget_warnings` on the final wiki, stderr — post-stamp, rule 29)
  [DONE: #40] →
  wiki write → commit/push [wiki gate + stamp: DONE: #5].
- The `run_patrol()` wrapper owns rule 7i (#119, ADR 0040): an exception
  raised before the patrol delivers a report or a failure notification makes
  one `notify(..., notify_type="FAILURE")` call naming the failure detail
  (#147 — `str(exc)` plus the endpoint's response body, one line, via the
  pure `failure_detail`) and then re-raises the same exception, so `--once`
  still exits nonzero and loop mode's catch-and-continue line still logs it
  carrying the same detail. The shared `delivered_marker`
  dict is set at rule 33's total-failure notification and at rule 16's
  report delivery, so one patrol sends at most one failure notification and
  a post-delivery failure stays log-only. No wiki write, commit, or clock
  advance happens on this leg — rule 33's minimal-write net does not apply.
  `KeyboardInterrupt` is a `BaseException`, so ctrl-c is not covered.
- `--wiki-stats` branches in `main()` right after argparse, before the env check,
  kubectl resolution, and `ensure_wiki_repo`: read the wiki (die naming the path
  when absent) → one stderr warning when it fails `validate_wiki` →
  `wiki_stats(content)` → `wiki_churn(wiki_history(wiki_path, WIKI_CHURN_WINDOW))`
  → print the block (rule 24) → exit 0 [DONE: #8].

## Naming Conventions

- Single-file layout is intentional (hacky PoC); growth planned is additive
  (tests/, image, manifests) rather than a package split.
- Section banners (`# ----…---- name`) divide the file; keep new code in the
  matching section.
- Env vars are prefixed `PATROL_`; cluster-tool, wiki-git, and wiki-schema
  constants live in the config region. Wiki-git push constants (`PUSH_ATTEMPTS`,
  `PUSH_TIMEOUT`, `PUSH_BACKOFF`) are read at call time so tests can bound retries.
  The cluster-branch prefix `WIKI_BRANCH_PREFIX` (`cluster/`) is a hard-coded
  layout constant, not env-configurable (rule 4a1) [DONE: #89].
  The working-set budgets (`WIKI_ANOMALY_KEEP`, `WIKI_CHAR_BUDGET`) follow the
  same call-time pattern — passed to the compaction pass by `run_patrol`, read
  inside `wiki_budget_warnings` — so tests can bound them [DONE: #40]. The
  taught live-entry target follows it too: `WIKI_LIVE_ENTRY_CHARS` and
  `WIKI_LIVE_ENTRY_TARGETS` are read inside `wiki_live_entry_targets` at call
  time, and nothing enforces them [DONE: #117].

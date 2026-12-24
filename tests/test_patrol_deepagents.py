"""Fake-model e2e — the deepagents engine contract, end-to-end (#4).

Drives complete patrols through the REAL engine stack — ChatOpenAI + openai SDK +
create_deep_agent + guard + shape pass + wiki git tail — with only the HTTP
endpoint scripted: an in-process OpenAI-compatible fake over httpx.MockTransport
serves canned chat completions and records every request body, so the tests
assert on the wire behavior the model actually sees. The cluster is answered by
--dry-cluster fixtures; the model seam is `make_model` (monkeypatched to return
a ChatOpenAI pointed at the fake endpoint). No network, no PATROL_* env, no
cluster; the wiki, its repo, and any remote are test-local temporaries.

Covers (safety-model.md rules 6b-6c, wiki-memory.md rules 4f and 15-19):

- tool surface exactly [read_file, kubectl_readonly]; execute/task rejected
  as invalid tools listing that surface
- guard refusals (mutation verb, Secret access) reaching the model as REFUSED
  tool results it can recover from
- natural termination AND budget cut both flowing through the same chunked
  shape pass (#137: a ReportHead call then WikiChunk calls, both forced
  tool choice, report
  contract present, completion vs cut-off prefix); budget-cut conversations
  mark never-executed commands
- wiki wiring deferred from #3: repo ensured at startup via main(), one commit
  per accepted wiki write (a byte-identical model rewrite still commits under
  #5 — the stamp advances patrol_count), push only when a remote is
  configured, a failed reporting pass minimal-writes and notifies (#66
  rule 33 — flipped from the pre-#66 leaves-untouched pin)
- wiki skeleton wiring of #5: an invalid updated_wiki triggers exactly one
  repair pass carrying the validation errors and the rejected wiki, the
  repaired wiki is written with process-stamped frontmatter (patrol_count
  derived from the on-disk wiki, legacy wikis counting 0), and a twice-invalid
  wiki leaves the old wiki byte-for-byte intact with the patrol's findings
  still delivered
- recheck wiring of #6 (rule 12a): a Watch-list entry missing its recheck
  command fails validation and gets the same one-repair-pass treatment, the
  recheck error riding in the repair prompt
- stale-entry expiry wiring of #7 (rules 20-22): the expiry pass runs on
  accepted writes, between delivery and the stamp — a watch-list entry
  carried unchanged past PATROL_WIKI_STALE_AFTER flips to expired and lands
  at the end of the Anomaly log with its recheck and an auto-expired
  annotation (clock carried), a re-verified entry's clock resets, and the
  flip logs a console line
- working-set budget wiring of #40 (rules 28-29): the compaction pass runs
  after expiry and before the stamp — a resolved/expired Anomaly log over
  WIKI_ANOMALY_KEEP is written pruned to the last keep closed entries with
  one console line per prune, an over-budget wiki still writes and commits
  with one stderr warning (the budget never gates), and a repair pass
  carries the rejected wiki's budget warning alongside the structural
  errors
- closed-entry character-cap wiring of #86 (rule 28a): an over-cap closed
  Anomaly-log entry is written truncated on whole lines with a
  `_truncated:` marker, one console line per truncated entry names the
  cap, a watching entry in the same section keeps its prose, and the
  written wiki still validates; a minimal-write patrol over an over-cap
  entry truncates nothing (no model-authored content); and two patrols
  prove the dropped prose stays recoverable from the wiki repo's history
- one-event-loop loop mode of #50 (system-overview rule 5): two patrols
  through main() --loop on a single event loop, both writing, clean
  ctrl-c exit; a failed patrol is logged and the loop continues on the
  same loop
- request-bound wiring of #49 (reporting-notifications.md rule 8a):
  run_patrol builds the agent's model at the exploration bound and the
  shape pass's at the reporting bound, both through the make_model seam
- token-bound wiring of #63 (reporting-notifications.md rule 8b): the
  same two make_model calls carry the per-call-shape max_tokens too —
  the agent's at the exploration bound, the shape pass's at the
  reporting bound
- empty-wiki classification wiring of #51 (reporting-notifications.md
  rule 7b): a wiki-less report is retried once with a corrective message
  naming it; a good retry recovers; a still-empty retry delivers
  findings, writes nothing, and warns on stderr
- still-empty safety net wiring of #60 (wiki-memory.md rules 30-32): the
  wiki-repair pass's prompt carries the old wiki verbatim plus the
  observed findings and its own findings are never delivered; a valid
  repaired wiki writes through the standard tail; a wiki-repair failure
  minimal-writes the old wiki with the clock advanced; a legacy
  no-frontmatter wiki writes nothing at all
- current-state prompt teaching of #85 (wiki-memory.md rule 29b,
  patrol-engine.md rule 3f): the patrol the model actually receives
  carries the clause telling it to record current state only — no
  per-patrol headline log, no History: list, no "as of patrol #N"
  chronology — because git history is the record of what changed when
- notify-clock carry wiring of #93 (reporting-notifications.md rule 4d):
  the write path restores the old on-disk last_notified onto every entry
  present in both wikis before the stamp, so a model rewrite that drops
  the optional pair carries the OLD date forward (never a fresh stamp on
  a quiet patrol), and three patrols over dropping rewrites digest once
  instead of on every other patrol
- pre-report failure-notification wiring of #119 (reporting-notifications.md
  rule 7i): a patrol that raises before the reporting pass — a wire-level
  401 on the first exploration turn, the failure the issue observed on a
  redeploy with an expired key — delivers one FAILURE notification naming
  the error, then re-raises, so loop mode's catch-and-continue line still
  logs it and the loop goes on, `--once` still exits nonzero, and the
  failing patrol writes no wiki (rule 33's minimal-write net does not
  apply); a raise from the reporting pass's own prompt assembly, from
  its validation-repair call, or from its wiki-repair call is pre-report
  too and takes the same leg; a model that cannot be constructed at all
  takes it as well; the total-failure leg keeps its one FAILURE
  notification and gains no second one, even when its minimal write
  raises (three guard tests, green before the implementation)
- failure-detail wiring of #147 (reporting-notifications.md rule 7i's
  amendment + patrol-engine.md rule 8d): the pre-report failure surfaces
  carry the endpoint's response body composed onto `str(exc)` as one line
  (the model-construction seam pins the exact composed line over a body
  `str(exc)` does not carry; the wire-level 401 keeps its body — the SDK's
  own string embeds it — and stays one notification), the re-raise is the
  original exception, and the exploration stream's raise prints one stderr
  line naming the failing model call's index — `call 1` under --quiet,
  `call 2` after one completed turn (the fixture's `agent_error` gains an
  `after` count)
- runbook-index wiring of #41 (`runbooks.md` rules 5-6): a configured index
  becomes a rendered in-memory `/runbooks.md` the model reads with its
  existing `read_file` tool, the user prompt carries the runbook note
  (never the index text), the report contract carries the pair clause, and
  the written wiki keeps a `runbook:` pair; with no index there is no note
  and no readable file
- push-path self-check wiring of #148 (wiki-memory.md rule 4e1): a
  configured SSH remote with an unusable push path — a `GIT_SSH_COMMAND`
  naming a missing identity file, or in-cluster with the command unset
  (the stripped-wiring incident condition) — prints one startup warning,
  and the patrol still runs and the push still runs; off-cluster, no
  remote, and the offline modes stay silent

The `--raw` guard refusal is not e2e-covered: it is unit-checked in
test_kubectl_guard.py (kubectl-guard.md rule 6a, #11).

Run: uv run --group dev pytest tests/ -q
"""
import asyncio
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
import yaml
from langchain_openai import ChatOpenAI

import patrol


# --------------------------------------------------------------- scripted endpoint

def _assistant_tool_call(name, args, call_id):
    """An OpenAI-protocol assistant message carrying one tool call."""
    return {"role": "assistant", "content": None,
            "tool_calls": [{"id": call_id, "type": "function",
                            "function": {"name": name,
                                         "arguments": json.dumps(args)}}]}


def _assistant_text(content):
    return {"role": "assistant", "content": content}


class ScriptedEndpoint:
    """In-process OpenAI-compatible endpoint (httpx.MockTransport).

    Agent-loop requests are answered from a scripted list of assistant turns;
    when the list runs out, `on_empty` decides ("summary" = plain final text,
    "toolcall" = keep calling kubectl_readonly forever, driving the budget cut).
    A request that forces tool_choice on `ReportHead` or `WikiChunk` is the
    chunked shape pass (#137, reporting-notifications.md rule 6a): the head
    call is answered with the current scripted report's findings and
    notifications; each wiki-chunk call is answered with the current scripted
    report's `updated_wiki` as its `content` and then advances to the next
    scripted report (clamped to the last) — every e2e wiki is small, so one
    pass invocation is exactly one head plus one chunk call, and a chunk
    retry or a repair pass simply consumes the next scripted report.
    `report_mode="fail"` answers any shape call with unusable plain text
    ("fail" — exercises the retry-then-give-up contract). `reports` (a list)
    serves the chunk calls in order — report first, then the #5 repair pass
    — so a patrol can be scripted to emit an invalid wiki and then a
    corrected one. Every request body is recorded in `requests`.

    `agent_error=(status, count[, after])` answers `count` agent-loop requests
    with that HTTP error status instead (the shape pass is unaffected) — the
    wire-level model failure path of #119, e.g. a `401` from an expired key.
    `after` (default 0) is the number of successful agent turns served before
    the error fires (#147): `(401, 1, 1)` lets one turn complete, then fails
    the second model call.
    """

    def __init__(self, turns=(), report=None, on_empty="summary", report_mode="ok",
                 reports=None, prompt_tokens=10, agent_error=None):
        self.turns = list(turns)
        self.report = report
        self.on_empty = on_empty
        self.report_mode = report_mode
        self.reports = list(reports) if reports is not None else None
        self.prompt_tokens = prompt_tokens  # #10: fake per-turn input-token usage
        self.agent_error = agent_error      # #119/#147: (status, remaining[, after])
        self._agent_seen = 0                # #147: successful agent turns served
        self._chunk_idx = 0                 # #137: the served chunk's report
        self.requests: list[dict] = []

    # -- wire plumbing -----------------------------------------------------
    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        choice = body.get("tool_choice")
        forced = (choice.get("function", {}).get("name")
                  if isinstance(choice, dict) else None)
        if forced in ("ReportHead", "WikiChunk"):   # the chunked shape pass
            if self.report_mode == "fail":
                msg = _assistant_text("I would rather not produce a report.")
            else:
                seq = self.reports if self.reports is not None else [self.report]
                served = seq[min(self._chunk_idx, len(seq) - 1)]
                if forced == "ReportHead":
                    payload = {"findings": served["findings"],
                               "notifications": served["notifications"]}
                    msg = _assistant_tool_call("ReportHead", payload, "call_head")
                else:
                    msg = _assistant_tool_call(
                        "WikiChunk", {"content": served["updated_wiki"]},
                        "call_chunk")
                    self._chunk_idx += 1   # a served chunk consumes its report
            return self._completion(msg, "tool_calls" if self.report_mode != "fail" else "stop",
                                    stream=bool(body.get("stream")))
        if self.agent_error is not None:
            status, remaining = self.agent_error[:2]
            after = self.agent_error[2] if len(self.agent_error) > 2 else 0
            if remaining > 0 and self._agent_seen >= after:
                self.agent_error = ((status, remaining - 1)
                                    + tuple(self.agent_error[2:]))
                return httpx.Response(status, json={
                    "error": {"message": "invalid api key",
                              "type": "invalid_request_error",
                              "code": "invalid_api_key"}})
        self._agent_seen += 1
        if self.turns:
            msg = self.turns.pop(0)
        elif self.on_empty == "toolcall":
            msg = _assistant_tool_call("kubectl_readonly", {"command": "get nodes"}, "call_loop")
        else:
            msg = _assistant_text("Patrol complete. Stopping of my own accord.")
        finish = "tool_calls" if msg.get("tool_calls") else "stop"
        return self._completion(msg, finish, stream=bool(body.get("stream")))

    def _completion(self, message, finish, stream):
        if stream:  # SSE chunks, in case the stack switches to streamed calls
            chunks = []
            if message.get("content"):
                chunks.append({"delta": {"role": "assistant", "content": message["content"]}})
            for tc in message.get("tool_calls") or []:
                chunks.append({"delta": {"tool_calls": [dict(tc)]}})
            chunks.append({"delta": {}, "finish_reason": finish})
            events = []
            for c in chunks:
                chunk = {"id": "chatcmpl-fake", "object": "chat.completion.chunk",
                         "created": 1700000000, "model": "fake-model",
                         "choices": [dict(c, index=0)]}
                events.append("data: " + json.dumps(chunk) + "\n\n")
            return httpx.Response(200, content="".join(events).encode() + b"data: ",
                                  headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={
            "id": "chatcmpl-fake", "object": "chat.completion",
            "created": 1700000000, "model": "fake-model",
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": {"prompt_tokens": self.prompt_tokens,
                      "completion_tokens": 5,
                      "total_tokens": self.prompt_tokens + 5},
        })

    def model(self, timeout: float | None = None,
             max_tokens: int | None = None) -> ChatOpenAI:
        """A real ChatOpenAI wired to this endpoint — the make_model seam.
        Accepts (and ignores) the per-call-shape bound kwargs of #49/#63
        (timeout, max_tokens): both are client-side config, invisible on
        the wire, so the fake endpoint never enforces them — the
        make_model call itself is the assertion
        surface."""
        transport = httpx.MockTransport(self.handler)
        return ChatOpenAI(
            model="fake-model", base_url="http://fake.test/v1", api_key="test-key",
            temperature=0.3, max_tokens=1000,
            http_client=httpx.Client(transport=transport),
            http_async_client=httpx.AsyncClient(transport=transport),
        )

    # -- recorded-request views ---------------------------------------------
    @property
    def agent_requests(self):
        """Chat requests from the agent loop (kubectl_readonly offered)."""
        return [r for r in self.requests
                if any(t.get("function", {}).get("name") == "kubectl_readonly"
                       for t in r.get("tools") or [])]

    @property
    def shape_requests(self):
        """Chat requests from the chunked shape pass (ReportHead or WikiChunk
        forced) — the head call first, then the chunk calls."""
        return [r for r in self.requests
                if isinstance(r.get("tool_choice"), dict)
                and r["tool_choice"].get("function", {}).get("name")
                in ("ReportHead", "WikiChunk")]

    @staticmethod
    def tool_results(request) -> str:
        """Concatenated tool-result messages a request carries (what the model saw)."""
        return "\n".join(str(m.get("content")) for m in request.get("messages", [])
                         if m.get("role") == "tool")

    @staticmethod
    def last_user_prompt(request) -> str:
        for m in reversed(request.get("messages", [])):
            if m.get("role") == "user":
                return str(m.get("content"))
        return ""

    @staticmethod
    def conversation_text(request) -> str:
        """All message text a request carries (user + assistant + tool)."""
        return "\n".join(str(m.get("content")) for m in request.get("messages", []))


# --------------------------------------------------------------- shared fixtures

def wiki_text(marker="e2e wiki marker", patrol_count=9):
    """A skeleton-valid updated_wiki (wiki-memory.md rules 10-12a: the
    Watch-list entry carries its recheck command, rule 12a). The
    frontmatter values are deliberately the model's own guesses (patrol_count
    9, a bogus cluster id) so tests can prove the process stamp overrides
    them on write."""
    return (
        "---\n"
        "wiki_version: 1\n"
        "cluster_id: model-guess\n"
        f"patrol_count: {patrol_count}\n"
        'last_patrol: "2026-10-16T00:00:00+00:00"\n'
        "---\n"
        "# Cluster Wiki\n"
        "\n"
        "## Topology\n"
        f"- {marker} (kubectl get nodes, 2026-10-16, high)\n"
        "\n"
        "## Baselines\n"
        "_(none)_\n"
        "\n"
        "## Watch-list\n"
        "- id: W-1 · status: watching · first_seen: 2026-10-15 · last_verified: 2026-10-16 · source: kubectl get nodes · confidence: high · recheck: get nodes\n"
        "  worker-1 has been NotReady for 40 days.\n"
        "\n"
        "## Open questions\n"
        "- (none yet)\n"
        "\n"
        "## Anomaly log\n"
        "- id: A-1 · status: watching · first_seen: 2026-10-15 · last_verified: 2026-10-16 · source: kubectl get pods -A · confidence: medium\n"
        "  demo-app crashlooping.\n"
    )


def frontmatter(text):
    """The parsed YAML frontmatter of a wiki document."""
    lines = text.split("\n")
    assert lines[0] == "---", "not a frontmatter document"
    return yaml.safe_load("\n".join(lines[1:lines.index("---", 1)]))


def expiry_wiki_text(watch_body, anomaly_body="_(empty)_", marker="e2e wiki marker", patrol_count=9):
    """A skeleton-valid updated_wiki (rules 10-12a) whose Watch-list body is
    supplied — for #7 expiry scenarios (entries with controlled dates) — and
    whose Anomaly-log body may be supplied too (for #40 budget scenarios,
    entries with controlled counts). The frontmatter values are the model's
    own guesses; the process stamp and the expiry pass own the truth."""
    return (
        "---\n"
        "wiki_version: 1\n"
        "cluster_id: model-guess\n"
        f"patrol_count: {patrol_count}\n"
        'last_patrol: "2026-10-16T00:00:00+00:00"\n'
        "---\n"
        "# Cluster Wiki\n"
        "\n"
        "## Topology\n"
        f"- {marker} (kubectl get nodes, 2026-10-16, high)\n"
        "\n"
        "## Baselines\n"
        "_(none)_\n"
        "\n"
        "## Watch-list\n"
        f"{watch_body}\n"
        "\n"
        "## Open questions\n"
        "- (none yet)\n"
        "\n"
        "## Anomaly log\n"
        f"{anomaly_body}\n"
    )


WATCH_V1 = (
    "- id: W-1 · status: watching · first_seen: 2026-10-15 · last_verified: 2026-10-16"
    " · source: kubectl get nodes · confidence: high · recheck: get nodes\n"
    "  worker-1 has been NotReady for 40 days.\n"
    "- id: W-2 · status: watching · first_seen: 2026-10-15 · last_verified: 2026-10-16"
    " · source: kubectl get pods -A · confidence: medium · recheck: get pods -A\n"
    "  demo-app crashlooping."
)


REPORT = {
    "findings": [
        {"severity": "warn", "summary": "worker-1 NotReady for 40d",
         "evidence": "get nodes: worker-1 NotReady 40d"},
        {"severity": "info", "summary": "demo-app crashlooping",
         "evidence": "get pods -A: CrashLoopBackOff 128 restarts"},
    ],
    "notifications": ["worker-1 has been NotReady for 40 days"],
    "updated_wiki": wiki_text(),
}

# A patrol that explores, trips both guard refusals and both absent-tool calls,
# then writes its plain-text final summary (natural termination).
NATURAL_TURNS = [
    _assistant_tool_call("kubectl_readonly", {"command": "get nodes"}, "call_1"),
    # guard: mutating verb must be REFUSED by the tool layer
    _assistant_tool_call("kubectl_readonly",
                         {"command": "delete pod demo-6b5c-xyz -n demo-app"}, "call_2"),
    # guard: Secret access must be REFUSED — names/metadata form pins the
    # full ban (#33), not just value reads
    _assistant_tool_call("kubectl_readonly",
                         {"command": "get secret demo-secret -n demo-app -o name"}, "call_3"),
    # absent tools: shell and subagent must not exist in the tool surface
    _assistant_tool_call("execute", {"command": "ls /"}, "call_4"),
    _assistant_tool_call("task", {"description": "go wild"}, "call_5"),
    # natural termination: plain-text final summary ends the agent loop
    _assistant_text("PATROL FINAL SUMMARY: worker-1 NotReady (warn); "
                    "demo-app crashlooping (info). Wiki update ready."),
]


def git(*args, cwd):
    """Run git in cwd, raising on failure — tests assert on real git state."""
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True,
                          text=True, check=True)


def commit_count(cwd) -> int:
    """Commits in the repo (0 for a freshly initted one)."""
    return int(git("rev-list", "--count", "--all", cwd=cwd).stdout.strip() or 0)


def run_patrol_cli(monkeypatch, endpoint, wiki, *extra_args, wiki_remote="",
                   model_factory=None, digest_after=0, cluster_id="e2e-cluster",
                   runbook_index_env=""):
    """Run one full patrol through main() — argparse, env check, startup repo
    ensure, the engine loop, the shape pass, and the wiki git tail — with the
    model pointed at the scripted endpoint. Module-level config read from env
    at import (BASE_URL/MODEL/API_KEY/CLUSTER_ID/NOTIFY_URLS/WIKI_REMOTE) is
    pinned explicitly so an ambient PATROL_* environment cannot leak
    network calls into the e2e (rule 6c). `model_factory` overrides the
    make_model patch (e.g. a recording wrapper asserting on the #49 bound).
    `digest_after` is pinned too (default 0 = digest disabled) so the
    fixture dates cannot make unrelated e2e patrols emit a #35 digest; the
    dedicated dedup tests opt in with the production cadence. `runbook_index_env`
    pins `PATROL_RUNBOOK_INDEX` (default empty = off) so an ambient value cannot
    alter a no-index patrol; the runbook tests opt in with a path."""
    monkeypatch.setattr(patrol, "make_model", model_factory or endpoint.model)
    monkeypatch.setattr(patrol, "BASE_URL", "http://fake.test/v1")
    monkeypatch.setattr(patrol, "MODEL", "fake-model")
    monkeypatch.setattr(patrol, "API_KEY", "test-key")
    monkeypatch.setattr(patrol, "CLUSTER_ID", cluster_id)
    monkeypatch.setattr(patrol, "NOTIFY_URLS", [])
    monkeypatch.setattr(patrol, "WIKI_REMOTE", wiki_remote)
    monkeypatch.setattr(patrol, "API_SERVER", "", raising=False)
    monkeypatch.setattr(patrol, "API_TOKEN", "", raising=False)
    monkeypatch.setattr(patrol, "NOTIFY_DIGEST_AFTER", digest_after, raising=False)
    # #77: dry-cluster e2e never executes the CLI; pin it so resolve_kubectl
    # does not need `bash -lc` on the dev host (accidental Windows dependency).
    monkeypatch.setattr(patrol, "KUBECTL", "oc")
    monkeypatch.setenv("PATROL_RUNBOOK_INDEX", runbook_index_env)
    monkeypatch.setattr(sys, "argv",
                        ["patrol.py", "--once", "--dry-cluster", "--wiki", str(wiki),
                         *extra_args])
    patrol.main()


# --------------------------------------------------------------- engine contract

def test_natural_termination_full_patrol(tmp_path, monkeypatch, capsys):
    """Explore -> refusals -> invalid tools -> plain summary -> shape pass ->
    findings/notify -> wiki written and committed. The wire tool surface is
    exactly [read_file, kubectl_readonly] on every agent turn."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS, report=REPORT)
    # explicit budget: an ambient PATROL_MAX_STEPS must not flip this scenario
    # into a budget cut (rule 6c determinism)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    # wiki written with the report's updated_wiki and committed once
    assert "e2e wiki marker" in wiki.read_text(encoding="utf-8")
    log = git("log", "-1", "--format=%ae|%s", cwd=wiki.parent).stdout.strip()
    assert log == "patrol@e2e-cluster|patrol 1: 2 findings, 1 warn"

    # #5: written in the skeleton, with process-stamped frontmatter — the
    # model's guesses (patrol_count 9, cluster_id model-guess) were overridden
    fm = frontmatter(wiki.read_text(encoding="utf-8"))
    assert fm["wiki_version"] == 1
    assert fm["cluster_id"] == "e2e-cluster"
    assert fm["patrol_count"] == 1
    datetime.fromisoformat(fm["last_patrol"])  # the patrol-start timestamp

    # every agent-turn request offers exactly the two allowed tools
    assert endpoint.agent_requests, "no agent requests recorded"
    for r in endpoint.agent_requests:
        offered = sorted(t["function"]["name"] for t in r["tools"])
        assert offered == ["kubectl_readonly", "read_file"], (
            f"tool surface must be exactly [read_file, kubectl_readonly], got {offered}")
    # and there is no third kind of request: everything recorded is either an
    # agent turn or the shape pass (no hidden tool-bearing call escapes the
    # surface check above)
    assert (len(endpoint.agent_requests) + len(endpoint.shape_requests)
            == len(endpoint.requests)), (
        "every model request must be an agent turn or a shape-pass request")

    # guard refusals reached the model as tool results it recovers from
    seen = "\n".join(endpoint.tool_results(r) for r in endpoint.agent_requests)
    assert "REFUSED" in seen and "not a read-only verb" in seen, (
        "the mutation-verb refusal must reach the model")
    assert "REFUSED" in seen and "Secret access is off-limits" in seen, (
        "the Secret-access refusal must reach the model")

    # execute/task were rejected as invalid tools listing the real surface
    assert "execute is not a valid tool" in seen
    assert "task is not a valid tool" in seen
    assert "read_file" in seen and "kubectl_readonly" in seen

    # the chunked shape pass (#137): the head call first (ReportHead only,
    # forced choice, contract text, completion prefix, and the patrol's plain
    # summary in the history), then the wiki-chunk call (WikiChunk only)
    shapes = endpoint.shape_requests
    assert len(shapes) == 2, f"expected head + chunk shape-pass requests, got {len(shapes)}"
    head, chunk = shapes
    assert [t["function"]["name"] for t in head["tools"]] == ["ReportHead"]
    assert head["tool_choice"] == {"type": "function", "function": {"name": "ReportHead"}}
    assert [t["function"]["name"] for t in chunk["tools"]] == ["WikiChunk"]
    assert chunk["tool_choice"] == {"type": "function", "function": {"name": "WikiChunk"}}
    prompt = endpoint.last_user_prompt(head)
    assert "Produce the final PatrolReport" in prompt          # report contract
    assert "completed and wrote its final summary" in prompt   # completion prefix
    assert "PATROL FINAL SUMMARY" in endpoint.conversation_text(head)  # summary fed to the pass
    assert "Produce the final PatrolReport" in endpoint.last_user_prompt(chunk)

    # delivery: findings + notification printed
    out = capsys.readouterr().out
    assert "findings (2):" in out
    assert "[warn] worker-1 NotReady for 40d" in out
    assert "🔔 NOTIFY: worker-1 has been NotReady for 40 days" in out


def test_budget_cut_flows_through_same_shape_pass(tmp_path, monkeypatch, capsys):
    """A model that never stops exploring is cut by the step budget; the SAME
    shape pass produces the report (cut-off prefix), never-executed commands
    are marked, and the wiki is still written and committed."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    endpoint = ScriptedEndpoint(report=REPORT, on_empty="toolcall")
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "2")

    # the cut happened and was reported
    out = capsys.readouterr().out
    assert "exploration budget" in out and "exhausted" in out

    # same shape pass, cut-off prefix, dangling tool calls marked not-executed
    shapes = endpoint.shape_requests
    assert len(shapes) == 2                      # the head call, then the chunk
    s = shapes[0]
    assert [t["function"]["name"] for t in s["tools"]] == ["ReportHead"]
    prompt = endpoint.last_user_prompt(s)
    assert "Produce the final PatrolReport" in prompt
    assert "CUT OFF" in prompt and "not executed" in prompt
    assert "step budget exhausted; command not executed." in endpoint.tool_results(s)

    # the report still landed: wiki written, committed once, stamped
    assert "e2e wiki marker" in wiki.read_text(encoding="utf-8")
    assert commit_count(wiki.parent) == 1
    fm = frontmatter(wiki.read_text(encoding="utf-8"))
    assert fm["patrol_count"] == 1 and fm["cluster_id"] == "e2e-cluster"

    # and the model genuinely never wrote a final summary: no assistant text
    # in the conversation the shape pass received (it was cut mid-tool-loop)
    assert "FINAL SUMMARY" not in endpoint.conversation_text(s)


def test_user_prompt_carries_decoupled_soft_target(tmp_path, monkeypatch, capsys):
    """Rule 8a (#10): the user prompt states the soft turn target
    (SOFT_TARGET_TURNS, 20) distinctly from the hard max_steps budget — was
    `~{max_steps} turns` (one number wearing both hats) before #10."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS, report=REPORT)
    # max-steps 8: distinct from both the target (20) and the default budget
    # (30), so the two numbers in the prompt cannot be confused
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    agents = endpoint.agent_requests
    assert agents, "no agent requests recorded"
    prompt = endpoint.last_user_prompt(agents[0])
    # the soft target, as its own constant's value, in its own sentence
    assert "~20 turns (soft target)" in prompt
    # the hard budget, quoted as specced (rule 8a), with the CLI's actual value
    assert "The hard budget is 8 turns" in prompt
    # and the patrol completed normally (the target is advice, not a cut)
    assert "e2e wiki marker" in wiki.read_text(encoding="utf-8")


def test_token_soft_stop_ends_exploration_like_a_budget_cut(tmp_path, monkeypatch, capsys):
    """Rule 8b (#10): crossing the cumulative input-token budget ends
    exploration through the budget-cut path — same shape pass, dangling
    tool calls closed, report still written — and the warning names the
    consumed tokens and the budget."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    # each turn claims 400k input tokens; the budget is 600k, so turn 2
    # crosses it — long before the 30-turn step budget could
    endpoint = ScriptedEndpoint(report=REPORT, on_empty="toolcall",
                                prompt_tokens=400_000)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "30",
                   "--token-budget", "600000")

    # the cut happened and was reported with its numbers
    out = capsys.readouterr().out
    assert "token budget" in out
    assert "600000" in out and "800000" in out
    # and it was the TOKEN cut, not the step budget (30 turns never exhausted)
    assert "exhausted" not in out

    # exploration stopped early: a handful of agent turns, not the step
    # budget's worth
    assert 2 <= len(endpoint.agent_requests) <= 4, (
        f"token cut must stop exploration early, got {len(endpoint.agent_requests)} turns")

    # the same shape pass ran (budget-cut prefix, closed tool calls)
    shapes = endpoint.shape_requests
    assert len(shapes) == 2                      # the head call, then the chunk
    s = shapes[0]
    assert "CUT OFF" in endpoint.last_user_prompt(s)
    assert "step budget exhausted; command not executed." in endpoint.tool_results(s)

    # the report still landed: wiki written and committed
    assert "e2e wiki marker" in wiki.read_text(encoding="utf-8")
    assert commit_count(wiki.parent) == 1


def test_token_budget_zero_disables_the_soft_stop(tmp_path, monkeypatch, capsys):
    """Rule 8b (#10): --token-budget 0 disables the token stop — a
    token-hungry model runs to the step-budget cut exactly as before."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    endpoint = ScriptedEndpoint(report=REPORT, on_empty="toolcall",
                                prompt_tokens=10_000_000)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "2",
                   "--token-budget", "0")

    out = capsys.readouterr().out
    assert "token budget" not in out
    assert "exploration budget" in out and "exhausted" in out
    assert "e2e wiki marker" in wiki.read_text(encoding="utf-8")


def test_failed_reporting_pass_minimal_writes_and_notifies(tmp_path, monkeypatch, capsys):
    """#66 rule 33 (flipped from the pre-#66 pin): the shape pass fails
    twice (retry included) -> no report -> warning + one FAILURE
    notification + the rule-31 minimal-write fallback. The wiki-repair
    pass is skipped on this leg (no observed findings to merge), so the
    shape-request count stays at 2 — and a fresh deployment writes the
    stamped seed: the clock starts honest instead of frozen."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1], report=REPORT,
                                report_mode="fail")
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    captured = capsys.readouterr()
    assert "reporting pass produced no report" in captured.out
    # the retry happened: two shape requests, both answered unusably —
    # and no wiki-repair pass behind them (rule 33: nothing to merge)
    assert len(endpoint.shape_requests) == 2
    # rule 7's #66 amendment: the failure notification, message verbatim
    assert ("🔔 NOTIFY: patrol produced no report — both reporting-pass "
            "attempts failed (see pod logs)") in captured.out
    # no findings block — there is no report to print findings from
    assert "findings (" not in captured.out
    # rule 31's file-absent clause: the fallback stamps-and-writes the seed
    assert "minimal write" in captured.out
    assert wiki.exists()
    assert frontmatter(wiki.read_text(encoding="utf-8"))["patrol_count"] == 1
    assert commit_count(wiki.parent) == 1


def test_failed_reporting_pass_advances_the_clock_on_disk(tmp_path, monkeypatch, capsys):
    """#66 rule 33, on-disk leg: a total-failure patrol over an existing
    wiki runs the accepted-write tail on the OLD wiki — content otherwise
    unchanged, patrol_count advanced, one commit. A chronically 504ing
    gateway degrades to honest staleness, never frozen staleness."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    (tmp_path / "wiki").mkdir()
    wiki.write_text(wiki_text("on-disk marker", patrol_count=9), encoding="utf-8", newline="\n")
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1], report=REPORT,
                                report_mode="fail")
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    captured = capsys.readouterr()
    assert "reporting pass produced no report" in captured.out
    assert "minimal write" in captured.out
    final = wiki.read_text(encoding="utf-8")
    assert "on-disk marker" in final          # the old content stands
    assert frontmatter(final)["patrol_count"] == 10
    assert commit_count(wiki.parent) == 1


def test_minimal_write_leaves_over_cap_closed_entries_whole(
        tmp_path, monkeypatch, capsys):
    """#86 rule 28a's scope: the minimal-write legs run no truncation. They
    write no model-authored content, and rule 32 says memory content stays
    unchanged. An on-disk wiki carrying an over-cap closed entry comes back
    with its whole prose, one `_truncated:`-free Anomaly log, and the clock
    advanced."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    (tmp_path / "wiki").mkdir()
    long_prose = "\n".join(f"  prose line {n} " + "x" * 100
                           for n in range(1, 9))
    assert len(long_prose) > patrol.WIKI_ANOMALY_ENTRY_CHARS
    anomaly = (
        "- id: A-1 · status: expired · first_seen: 2026-10-01"
        " · last_verified: 2026-10-16 · source: kubectl get pods -A"
        " · confidence: low\n" + long_prose)
    wiki.write_text(expiry_wiki_text(WATCH_V1, anomaly, patrol_count=9),
                    encoding="utf-8", newline="\n")
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1], report=REPORT,
                                report_mode="fail")
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    captured = capsys.readouterr()
    assert "minimal write" in captured.out
    final = wiki.read_text(encoding="utf-8")
    assert "_truncated:" not in final        # no model-authored write, no cut
    assert "prose line 5 " in final           # the over-cap prose stands whole
    assert frontmatter(final)["patrol_count"] == 10
    assert commit_count(wiki.parent) == 1


# ------------------------------------- pre-report failure notification (#119)

def test_exploration_exception_notifies_and_the_loop_continues(tmp_path, monkeypatch, capsys):
    """Rule 7i (#119): a patrol that raises before the reporting pass is not
    silent. A wire-level 401 (the issue's expired-key failure) ends the first
    patrol's exploration; the process delivers exactly one FAILURE
    notification naming the error, the loop's unchanged catch-and-continue
    line still logs it, the loop goes on, and the failing patrol writes
    nothing — while the healthy second patrol writes and commits as usual."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    endpoint = ScriptedEndpoint(report=REPORT, agent_error=(401, 1))
    runs = []
    real_run = patrol.run_patrol
    # rule 10b/rule 7i: the failure notification carries notify_type="FAILURE"
    calls = []
    real_notify = patrol.notify

    def recording_notify(messages, *, notify_type="WARNING"):
        calls.append((list(messages), notify_type))
        real_notify(messages, notify_type=notify_type)

    async def recording_run(**kw):
        runs.append(1)
        await real_run(**kw)
        if len(runs) == 2:
            raise KeyboardInterrupt            # ctrl-c after the second patrol

    monkeypatch.setattr(patrol, "notify", recording_notify)
    monkeypatch.setattr(patrol, "run_patrol", recording_run)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--loop", "--interval", "0")

    captured = capsys.readouterr()
    # one FAILURE notification, naming the error, with the pinned wording
    failures = [line for line in captured.out.splitlines()
                if "patrol failed before the report — " in line]
    assert len(failures) == 1, (
        f"expected exactly one pre-report failure notification, got {failures!r}")
    assert failures[0].startswith(
        "[patrol] 🔔 NOTIFY: patrol failed before the report — ")
    # #147: the failure detail carries the endpoint's body (the SDK's own
    # string already embeds the JSON body here — the pin is that the body
    # text is present and the line stays one line)
    assert "invalid api key" in failures[0]
    assert failures[0].endswith("(see pod logs)")
    # and it went through notify as a FAILURE — one call for that message
    failure_calls = [(msgs, kind) for msgs, kind in calls
                     if any("patrol failed before the report" in m for m in msgs)]
    assert len(failure_calls) == 1, failure_calls
    assert failure_calls[0][1] == "FAILURE"
    assert len(failure_calls[0][0]) == 1, failure_calls[0][0]

    # the error is still logged — by the loop's line carrying the same detail
    # (#147), which follows the notification and still lets the loop continue
    loop_line = next(line for line in captured.err.splitlines()
                     if "patrol failed (" in line and "continuing loop" in line)
    assert loop_line.startswith("[patrol] patrol failed (Error code: 401")
    assert "invalid api key" in loop_line
    # #147 (patrol-engine.md rule 8d): the failing model call names its turn
    turn_line = next(line for line in captured.err.splitlines()
                     if "exploration model call" in line)
    assert turn_line.startswith("[patrol] exploration model call 1 failed (Error code: 401")
    assert "invalid api key" in turn_line
    assert "continuing loop" in captured.err
    assert len(runs) == 2                     # the loop continued
    assert commit_count(wiki.parent) == 1     # only the healthy patrol wrote
    assert len(endpoint.shape_requests) == 2  # the failed patrol never reported
                                                # (the healthy patrol's head + chunk)


def test_pre_report_failure_reraises_and_writes_nothing_in_once_mode(
        tmp_path, monkeypatch, capsys):
    """Rule 7i (#119), `--once`: the notification goes out first and the same
    exception still escapes — the error is never swallowed. The patrol writes
    no wiki, makes no commit, and advances no clock: rule 33's minimal-write
    net does not apply to a patrol that never attempted a report, so the
    on-disk wiki stays byte-for-byte intact."""
    (tmp_path / "wiki").mkdir()
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    wiki.write_text(wiki_text("on-disk marker", patrol_count=9),
                    encoding="utf-8", newline="\n")
    before = wiki.read_bytes()
    endpoint = ScriptedEndpoint(report=REPORT, agent_error=(401, 1))

    with pytest.raises(Exception, match="401") as excinfo:
        run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")
    assert "Error code: 401" in str(excinfo.value)

    captured = capsys.readouterr()
    failures = [line for line in captured.out.splitlines()
                if "patrol failed before the report — " in line]
    assert len(failures) == 1 and "401" in failures[0]
    # #147: the failure detail carries the endpoint's body (embedded in the
    # SDK's own string here), and the notification stays one line
    assert "invalid api key" in failures[0]
    # #147 (patrol-engine.md rule 8d): the failing model call names its turn
    assert ("[patrol] exploration model call 1 failed (Error code: 401"
            in captured.err)
    # the re-raise is the SDK's own exception, never the composed detail
    assert "—" not in str(excinfo.value)
    assert "invalid api key" in str(excinfo.value)
    # no write, no stamp, no commit, no minimal write
    assert wiki.read_bytes() == before
    assert frontmatter(wiki.read_text(encoding="utf-8"))["patrol_count"] == 9
    assert commit_count(wiki.parent) == 0
    assert "minimal write" not in captured.out
    assert endpoint.shape_requests == []      # the reporting pass never ran


def test_model_construction_raise_with_body_pins_the_rich_detail_line(
        tmp_path, monkeypatch, capsys):
    """Rule 7i's #147 amendment: when `str(exc)` does not already carry the
    body — the production shape the issue observed, `Error code: 401` alone —
    the failure detail composes the string and the body on ONE line. Driven
    through the model-construction seam (the process raises its own
    exception); a body with a newline proves the collapse."""
    (tmp_path / "wiki").mkdir()
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    wiki.write_text(wiki_text("on-disk marker", patrol_count=9),
                    encoding="utf-8", newline="\n")
    before = wiki.read_bytes()
    endpoint = ScriptedEndpoint(report=REPORT)

    def failing_make_model(**kwargs):
        err = RuntimeError("Error code: 401")
        err.body = "invalid api key\nquota window exceeded"
        raise err

    with pytest.raises(RuntimeError, match="Error code: 401") as excinfo:
        run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8",
                       model_factory=failing_make_model)

    # the re-raise is the original exception, never the composed detail
    assert str(excinfo.value) == "Error code: 401"

    captured = capsys.readouterr()
    failures = [line for line in captured.out.splitlines()
                if "patrol failed before the report — " in line]
    assert failures == [
        "[patrol] 🔔 NOTIFY: patrol failed before the report — "
        "Error code: 401 — invalid api key quota window exceeded (see pod logs)"
    ], failures
    assert wiki.read_bytes() == before        # no write, no stamp
    assert commit_count(wiki.parent) == 0     # no commit


def test_exploration_failure_line_names_the_failing_turn(
        tmp_path, monkeypatch, capsys):
    """Rule 8d (#147): the exploration stream's raise prints one stderr line
    naming the failing model call's index, then re-raises. A 401 on the first
    call reads `call 1` even under --quiet; a 401 after one completed turn
    reads `call 2` — the issue's undiagnosable pattern (one good turn, then
    the failure) becomes readable from pod logs."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"

    # first call fails, quiet mode — the line still prints (rule 8d)
    endpoint = ScriptedEndpoint(report=REPORT, agent_error=(401, 1))
    with pytest.raises(Exception, match="401"):
        run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8", "--quiet")
    captured = capsys.readouterr()
    turn_lines = [line for line in captured.err.splitlines()
                  if "exploration model call" in line]
    assert len(turn_lines) == 1, turn_lines
    assert turn_lines[0].startswith(
        "[patrol] exploration model call 1 failed (Error code: 401")
    assert "invalid api key" in turn_lines[0]

    # one completed turn, then the second model call fails: call 2
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1], agent_error=(401, 1, 1))
    with pytest.raises(Exception, match="401"):
        run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")
    captured = capsys.readouterr()
    turn_lines = [line for line in captured.err.splitlines()
                  if "exploration model call" in line]
    assert len(turn_lines) == 1, turn_lines
    assert turn_lines[0].startswith(
        "[patrol] exploration model call 2 failed (Error code: 401")
    assert "invalid api key" in turn_lines[0]
    assert commit_count(wiki.parent) == 0     # the failed patrol wrote nothing


def test_reporting_pass_setup_raise_takes_the_pre_report_leg(
        tmp_path, monkeypatch, capsys):
    """Rule 7i (#119), scope clause: the rule covers the reporting pass's own
    setup, not exploration only. A per-attempt failure is classified inside the
    pass and returns `None`, but the prompt assembly before the attempt loop can
    raise. That raise is not a classified failure, so it is a pre-report
    failure: one FAILURE notification, the same error re-raised, and no write
    (not rule 33's total-failure leg)."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS, report=REPORT)

    def failing_compaction(*args, **kwargs):
        raise RuntimeError("prompt assembly failed")

    # the real setup seam: `shape_report` compacts the conversation before its
    # per-attempt `try`, so the raise escapes the pass instead of classifying
    monkeypatch.setattr(patrol, "compact_messages", failing_compaction)
    with pytest.raises(RuntimeError, match="prompt assembly failed"):
        run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    captured = capsys.readouterr()
    failures = [line for line in captured.out.splitlines()
                if "patrol failed before the report — " in line]
    assert len(failures) == 1, (
        f"expected exactly one pre-report failure notification, got {failures!r}")
    assert "prompt assembly failed" in failures[0]
    assert failures[0].endswith("(see pod logs)")
    assert commit_count(wiki.parent) == 0     # no write, no commit
    assert "patrol produced no report" not in captured.out  # not rule 33's leg
    assert endpoint.shape_requests == []      # the pass raised before any call


def test_wiki_repair_raise_takes_the_pre_report_leg(tmp_path, monkeypatch, capsys):
    """Rule 7i (#119), scope clause: a raise in the rule-7d wiki-repair pass is
    pre-report too. A still-empty report engages the repair pass; a raise there
    means the patrol delivered nothing at all, so one FAILURE notification
    fires, the same error re-raises, and the minimal write never runs."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                reports=[EMPTY_WIKI_REPORT])
    real_shape = patrol.shape_report
    calls = []

    async def shape_then_raise(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            return await real_shape(*args, **kwargs)
        raise RuntimeError("wiki-repair prompt assembly failed")

    monkeypatch.setattr(patrol, "shape_report", shape_then_raise)
    with pytest.raises(RuntimeError, match="wiki-repair prompt assembly failed"):
        run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    captured = capsys.readouterr()
    failures = [line for line in captured.out.splitlines()
                if "patrol failed before the report — " in line]
    assert len(failures) == 1, (
        f"expected exactly one pre-report failure notification, got {failures!r}")
    assert "wiki-repair prompt assembly failed" in failures[0]
    assert len(calls) == 2                    # the report pass, then the repair
    assert commit_count(wiki.parent) == 0     # the minimal write never ran
    # the empty-wiki report's findings never delivered: no report landed
    assert "worker-1 has been NotReady for 40 days" not in captured.out


def test_validation_repair_raise_takes_the_pre_report_leg(tmp_path, monkeypatch, capsys):
    """Rule 7i (#119), scope clause: the reporting pass's repair modes are in
    the rule too. A first report whose wiki fails skeleton validation triggers
    the rule-7a repair call; a raise there means no report was delivered, so
    the patrol sends one FAILURE notification, re-raises, and writes nothing.
    The first report's findings never deliver — rule 7a delivers only after the
    repair decision resolves."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    rejected = wiki_text("REJECTED-WIKI-MARKER").replace(
        "patrol_count: 9\n", "patrol_count: 9\nbogus_key: 1\n")
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                reports=[dict(REPORT, updated_wiki=rejected)])
    real_shape = patrol.shape_report
    calls = []

    async def shape_then_raise(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            return await real_shape(*args, **kwargs)
        raise RuntimeError("repair prompt assembly failed")

    monkeypatch.setattr(patrol, "shape_report", shape_then_raise)
    with pytest.raises(RuntimeError, match="repair prompt assembly failed"):
        run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    captured = capsys.readouterr()
    failures = [line for line in captured.out.splitlines()
                if "patrol failed before the report — " in line]
    assert len(failures) == 1, (
        f"expected exactly one pre-report failure notification, got {failures!r}")
    assert "repair prompt assembly failed" in failures[0]
    assert len(calls) == 2                    # the report parsed, the repair raised
    assert commit_count(wiki.parent) == 0     # no write, no commit
    # the first report's findings were never delivered: no report landed
    assert "worker-1 has been NotReady for 40 days" not in captured.out


def test_model_construction_raise_takes_the_pre_report_leg(tmp_path, monkeypatch, capsys):
    """Rule 7i (#119), scope clause: the rule starts at the top of the patrol,
    not at exploration. A model that cannot be constructed — a bad endpoint or
    key configuration — is a pre-report failure: one FAILURE notification, the
    same error re-raised, and no wiki write."""
    (tmp_path / "wiki").mkdir()
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    wiki.write_text(wiki_text("on-disk marker", patrol_count=9),
                    encoding="utf-8", newline="\n")
    before = wiki.read_bytes()
    endpoint = ScriptedEndpoint(report=REPORT)

    def failing_make_model(**kwargs):
        raise RuntimeError("no endpoint configured")

    with pytest.raises(RuntimeError, match="no endpoint configured"):
        run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8",
                       model_factory=failing_make_model)

    captured = capsys.readouterr()
    failures = [line for line in captured.out.splitlines()
                if "patrol failed before the report — " in line]
    assert len(failures) == 1, (
        f"expected exactly one pre-report failure notification, got {failures!r}")
    assert "no endpoint configured" in failures[0]
    assert wiki.read_bytes() == before        # no write, no stamp
    assert commit_count(wiki.parent) == 0     # no commit
    assert endpoint.requests == []            # no model call ever went out


def test_total_failure_leg_delivers_no_duplicate_failure_notification(
        tmp_path, monkeypatch, capsys):
    """Rule 7i (#119) guard: the reporting-pass total-failure leg already
    notifies (rule 33), and `shape_report` returns `None` instead of raising —
    so the pre-report leg adds no second FAILURE notification there. This pin
    is green before the implementation by design: it protects the existing
    leg while the new one lands."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1], report=REPORT,
                                report_mode="fail")
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    captured = capsys.readouterr()
    failure_lines = [line for line in captured.out.splitlines()
                     if "patrol produced no report" in line
                     or "patrol failed before the report" in line]
    assert len(failure_lines) == 1, (
        f"the total-failure leg delivers exactly one failure notification, "
        f"got {failure_lines!r}")
    assert ("patrol produced no report — both reporting-pass attempts failed "
            "(see pod logs)") in failure_lines[0]
    assert "patrol failed before the report" not in captured.out


def test_post_delivery_exception_keeps_the_log_only_behavior(
        tmp_path, monkeypatch, capsys):
    """Rule 7i (#119) boundary guard: the new leg covers the pre-report phase
    only. A patrol whose report was delivered and whose wiki write then fails
    keeps today's behavior — the exception escapes unchanged, the loop logs
    it, and no FAILURE notification fires: the human already received the
    report. Green before the implementation by design."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS, report=REPORT)

    def failing_write(path, content):
        raise OSError("disk full")          # rule 4c: the write's error propagates

    monkeypatch.setattr(patrol, "write_wiki_atomic", failing_write)
    with pytest.raises(OSError, match="disk full"):
        run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    captured = capsys.readouterr()
    # the report was delivered before the write failed ...
    assert "🔔 NOTIFY: worker-1 has been NotReady for 40 days" in captured.out
    # ... and the pre-report leg did not add a failure notification
    assert "patrol failed before the report" not in captured.out


def test_total_failure_write_error_adds_no_second_failure_notification(
        tmp_path, monkeypatch, capsys):
    """Rule 7i (#119) boundary guard, rule-33 leg: the total-failure leg
    delivers its own FAILURE message and then runs the minimal write. An
    exception in that write is not *before* a failure notification — the human
    already has rule 33's message — so no second FAILURE notification fires.
    Green before the implementation by design."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1], report=REPORT,
                                report_mode="fail")

    def failing_write(path, content):
        raise OSError("disk full")

    monkeypatch.setattr(patrol, "write_wiki_atomic", failing_write)
    with pytest.raises(OSError, match="disk full"):
        run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    captured = capsys.readouterr()
    failure_lines = [line for line in captured.out.splitlines()
                     if "patrol produced no report" in line
                     or "patrol failed before the report" in line]
    assert len(failure_lines) == 1, (
        f"rule 33's message stays the patrol's only failure notification, "
        f"got {failure_lines!r}")
    assert "patrol produced no report" in failure_lines[0]


# --------------------------------------------------------------- wiki wiring (#3)

def test_wiki_git_wiring_end_to_end(tmp_path, monkeypatch, capsys):
    """The wiring deferred from #3's unit tests, driven through main(), with
    the #5 skeleton semantics: startup repo ensure, one commit per accepted
    wiki write (the stamp advances patrol_count, so even a byte-identical
    model rewrite writes and commits), push only when a remote is configured."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"      # directory does not exist yet
    remote_a = tmp_path / "remote-a.git"
    remote_b = tmp_path / "remote-b.git"
    for r in (remote_a, remote_b):
        git("init", "--bare", "-b", "main", str(r), cwd=tmp_path)

    def report_with(wiki_body):
        return dict(REPORT, updated_wiki=wiki_text(wiki_body))

    # patrol 1: wiki v1 -> written (stamped), committed, pushed to remote_a
    run_patrol_cli(monkeypatch, ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                                 report=report_with("v1")), wiki,
                   "--max-steps", "8", wiki_remote=str(remote_a))
    assert (wiki.parent / ".git").is_dir(), "main() must ensure the wiki repo at startup"
    head1 = git("rev-parse", "HEAD", cwd=wiki.parent).stdout.strip()
    assert commit_count(wiki.parent) == 1
    assert frontmatter(wiki.read_text(encoding="utf-8"))["patrol_count"] == 1
    assert git("rev-parse", "--verify", "refs/heads/cluster/e2e-cluster",
               cwd=remote_a).stdout.strip() == head1, "commit must be pushed to the remote"

    capsys.readouterr()  # scope the no-push assertion below to patrol 2 alone

    # patrol 2: byte-identical MODEL rewrite -> the stamp advances
    # patrol_count (1 -> 2), so the file changes and it commits; no remote
    # configured -> no push happens
    run_patrol_cli(monkeypatch, ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                                 report=report_with("v1")), wiki,
                   "--max-steps", "8")
    assert commit_count(wiki.parent) == 2
    assert frontmatter(wiki.read_text(encoding="utf-8"))["patrol_count"] == 2
    out = capsys.readouterr().out
    assert "wiki push" not in out, "no push may be attempted without PATROL_WIKI_REMOTE"

    # patrol 3: changed wiki + a different remote -> commit lands, pushed there
    run_patrol_cli(monkeypatch, ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                                 report=report_with("v2")), wiki,
                   "--max-steps", "8", wiki_remote=str(remote_b))
    assert commit_count(wiki.parent) == 3
    head3 = git("rev-parse", "HEAD", cwd=wiki.parent).stdout.strip()
    assert git("rev-parse", "--verify", "refs/heads/cluster/e2e-cluster",
               cwd=remote_b).stdout.strip() == head3


def test_fleet_two_spokes_one_remote_path(tmp_path, monkeypatch):
    """Rules 4f1/4f2 (#89): two patrols, two wiki repos, one remote path — each
    lands on its own cluster branch, with no cross-cluster commit or push."""
    remote = tmp_path / "fleet.git"
    git("init", "--bare", "-b", "main", str(remote), cwd=tmp_path)
    shas = {}
    for cluster, marker in (("e2e-alpha", "ALPHA"), ("e2e-beta", "BETA")):
        wiki = tmp_path / cluster / "wiki" / "cluster-wiki.md"
        run_patrol_cli(
            monkeypatch,
            ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                             report=dict(REPORT, updated_wiki=wiki_text(marker))),
            wiki, "--max-steps", "8", wiki_remote=str(remote),
            cluster_id=cluster)
        assert commit_count(wiki.parent) == 1
        shas[cluster] = git("rev-parse", "HEAD", cwd=wiki.parent).stdout.strip()

    assert sorted(git("for-each-ref", "--format=%(refname)", "refs/heads",
                      cwd=remote).stdout.split()) == \
        ["refs/heads/cluster/e2e-alpha", "refs/heads/cluster/e2e-beta"]
    for cluster in ("e2e-alpha", "e2e-beta"):
        assert git("rev-parse", "--verify", f"refs/heads/cluster/{cluster}",
                   cwd=remote).stdout.strip() == shas[cluster]
    alpha_remote = git("show", "cluster/e2e-alpha:cluster-wiki.md",
                       cwd=remote).stdout
    beta_remote = git("show", "cluster/e2e-beta:cluster-wiki.md",
                      cwd=remote).stdout
    assert "ALPHA" in alpha_remote and "BETA" not in alpha_remote
    assert "BETA" in beta_remote and "ALPHA" not in beta_remote
    # no cross-cluster commit: each local repo holds only its own branch
    alpha_dir = tmp_path / "e2e-alpha" / "wiki"
    assert git("for-each-ref", "--format=%(refname)", "refs/heads",
               cwd=alpha_dir).stdout.split() == ["refs/heads/cluster/e2e-alpha"]


# --------------------------------------------------------------- wiki skeleton (#5)

def test_invalid_wiki_triggers_one_repair_pass(tmp_path, monkeypatch, capsys):
    """A report whose updated_wiki fails skeleton validation gets exactly one
    repair pass — a chunked re-invocation carrying the validation errors and
    the rejected wiki's sections — and the repaired wiki is the final one:
    it is written (stamped), while the first report's findings and
    notifications still deliver (#137: the repair call no longer re-emits
    them — the process carries the first report's forward)."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    rejected = wiki_text("REJECTED-WIKI-MARKER").replace(
        "patrol_count: 9\n", "patrol_count: 9\nbogus_key: 1\n")
    repaired = dict(REPORT,
                    updated_wiki=wiki_text("repaired marker"),
                    findings=[{"severity": "warn", "summary": "repaired finding",
                               "evidence": "e2e"}],
                    notifications=["repaired notification"])
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                reports=[dict(REPORT, updated_wiki=rejected),
                                         repaired])
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    # head + chunk for the report, then one chunk call for the repair pass
    shapes = endpoint.shape_requests
    assert len(shapes) == 3, f"expected head + chunk + repair, got {len(shapes)}"
    repair_text = endpoint.conversation_text(shapes[2])
    assert "Produce the final PatrolReport" in repair_text  # a shape-pass call
    assert "bogus_key" in repair_text                       # the validation errors
    assert "REJECTED-WIKI-MARKER" in repair_text            # the rejected wiki

    # the repaired wiki won; the FIRST report's findings and notifications
    # deliver (#137: the repair call no longer re-emits them)
    assert "repaired marker" in wiki.read_text(encoding="utf-8")
    fm = frontmatter(wiki.read_text(encoding="utf-8"))
    assert fm["patrol_count"] == 1 and fm["cluster_id"] == "e2e-cluster"
    out = capsys.readouterr().out
    assert "[warn] worker-1 NotReady for 40d" in out
    assert "🔔 NOTIFY: worker-1 has been NotReady for 40 days" in out
    assert "repaired finding" not in out          # never re-emitted (#137)
    assert "repaired notification" not in out
    assert commit_count(wiki.parent) == 1


def test_missing_recheck_triggers_one_repair_pass(tmp_path, monkeypatch, capsys):
    """#6 rule 12a: a Watch-list entry without a recheck: command is a
    validation failure — it gets the same one repair pass as any skeleton
    error, with the recheck error in the repair prompt, and the repaired
    (recheck-carrying) wiki is the one written and committed."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    rejected = wiki_text("REJECTED-WIKI-MARKER").replace(
        " · recheck: get nodes", "")          # W-1 loses its recheck pair
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                reports=[dict(REPORT, updated_wiki=rejected),
                                         dict(REPORT,
                                              updated_wiki=wiki_text("repaired marker"))])
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    # head + chunk for the report, then one chunk call for the repair pass
    shapes = endpoint.shape_requests
    assert len(shapes) == 3, f"expected head + chunk + repair, got {len(shapes)}"
    repair_text = endpoint.conversation_text(shapes[2])
    assert "recheck" in repair_text            # the recheck validation error
    assert "REJECTED-WIKI-MARKER" in repair_text  # the rejected wiki

    # the repaired report won: its wiki (with the recheck) is on disk
    assert "repaired marker" in wiki.read_text(encoding="utf-8")
    assert " · recheck: get nodes" in wiki.read_text(encoding="utf-8")
    assert commit_count(wiki.parent) == 1


def test_twice_invalid_wiki_keeps_old_wiki(tmp_path, monkeypatch, capsys):
    """Both the report's wiki and the repair's wiki fail validation -> the old
    wiki stands byte-for-byte, nothing is committed, a warning is logged, and
    the patrol's findings and notifications still deliver (rule 19)."""
    wiki_dir = tmp_path / "wiki"
    wiki_dir.mkdir()
    wiki = wiki_dir / "cluster-wiki.md"
    old_wiki = wiki_text("old world", patrol_count=5)
    wiki.write_text(old_wiki, encoding="utf-8", newline="\n")

    rejected = wiki_text("REJECTED-WIKI-MARKER").replace(
        "patrol_count: 9\n", "patrol_count: 9\nbogus_key: 1\n")
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                reports=[dict(REPORT, updated_wiki=rejected),
                                         dict(REPORT, updated_wiki=rejected)])
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    assert len(endpoint.shape_requests) == 3   # head + chunk + the one repair pass
    assert wiki.read_text(encoding="utf-8") == old_wiki        # byte-for-byte
    assert commit_count(wiki_dir) == 0         # startup-ensured repo, no commits

    # the patrol's observations survived the wiki rejection
    captured = capsys.readouterr()
    assert "[warn] worker-1 NotReady for 40d" in captured.out
    assert "🔔 NOTIFY: worker-1 has been NotReady for 40 days" in captured.out
    # and the rejection was warned about, not silent
    assert re.search(r"(?i)wiki", captured.err)
    assert re.search(r"(?i)valid|reject|keep", captured.err)


def test_stamp_derives_patrol_count_from_disk(tmp_path, monkeypatch):
    """Rule 17: patrol_count = the on-disk wiki's value + 1 (never the model's
    guess), and a legacy pre-#5 wiki without frontmatter counts as 0 — the
    first skeleton write stamps 1."""
    wiki_dir = tmp_path / "wiki"
    wiki_dir.mkdir()
    wiki = wiki_dir / "cluster-wiki.md"

    # on-disk wiki at patrol_count 5 -> next write stamps 6
    wiki.write_text(wiki_text("v0", patrol_count=5), encoding="utf-8", newline="\n")
    run_patrol_cli(monkeypatch, ScriptedEndpoint(
        turns=NATURAL_TURNS[:1],
        report=dict(REPORT, updated_wiki=wiki_text("v1", patrol_count=99))), wiki,
        "--max-steps", "8")
    assert frontmatter(wiki.read_text(encoding="utf-8"))["patrol_count"] == 6

    # legacy pre-#5 wiki (no frontmatter at all) counts as 0 -> stamps 1
    wiki.write_text("# Cluster Wiki\n\n## Topology\n- legacy prose-only wiki\n", encoding="utf-8", newline="\n")
    run_patrol_cli(monkeypatch, ScriptedEndpoint(
        turns=NATURAL_TURNS[:1],
        report=dict(REPORT, updated_wiki=wiki_text("v2", patrol_count=99))), wiki,
        "--max-steps", "8")
    assert frontmatter(wiki.read_text(encoding="utf-8"))["patrol_count"] == 1
    assert "v2" in wiki.read_text(encoding="utf-8")


def test_patrol_reads_a_legacy_locale_encoded_wiki(tmp_path, monkeypatch, capsys):
    """Rule 4g (#77): `run_patrol`'s startup read decodes a pre-#77/legacy
    wiki leniently instead of dying — the patrol runs and its accepted write
    lands as UTF-8. The bytes include 0x81, undefined in cp1252 and invalid
    as UTF-8, so a locale read crashes on Windows and a strict UTF-8 read
    crashes everywhere; only the lenient explicit-UTF-8 read survives."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    wiki.parent.mkdir()
    legacy = wiki_text("legacy memory", patrol_count=4).encode("cp1252")
    legacy = legacy.replace(b"legacy memory", b"legacy \x81 memory", 1)
    wiki.write_bytes(legacy)

    run_patrol_cli(monkeypatch, ScriptedEndpoint(
        turns=NATURAL_TURNS[:1],
        report=dict(REPORT, updated_wiki=wiki_text("legacy memory",
                                                   patrol_count=4))),
        wiki, "--max-steps", "8")

    final = wiki.read_text(encoding="utf-8")   # strict: the write is UTF-8
    assert "legacy memory" in final
    assert frontmatter(final)["patrol_count"] == 5


def test_total_failure_on_a_legacy_wiki_writes_nothing(tmp_path, monkeypatch, capsys):
    """Rule 31's #77 legacy leg: the minimal-write fallback writes only
    skeleton-valid content. A legacy cp1252 wiki decodes leniently (rule 4g)
    but its ` · ` separators become U+FFFD, so it is not re-written — rule 4's
    keep-old-wiki outcome, byte-identical on disk, no commit."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    wiki.parent.mkdir()
    legacy = wiki_text("legacy memory", patrol_count=4).encode("cp1252")
    legacy = legacy.replace(b"legacy memory", b"legacy \x81 memory", 1)
    wiki.write_bytes(legacy)

    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1], report=REPORT,
                                report_mode="fail")
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    assert wiki.read_bytes() == legacy, \
        "a leniently-decoded legacy wiki must not be re-written by the fallback"
    assert commit_count(wiki.parent) == 0
    assert len(endpoint.shape_requests) == 2, \
        "the legacy leg must not burn a validation-repair round (rule 31)"
    captured = capsys.readouterr()
    assert "reporting pass produced no report" in captured.out


# --------------------------------------------------------------- stale-entry expiry (#7)

def test_stale_entry_expires_and_reverified_entry_survives(tmp_path, monkeypatch, capsys):
    """#7 rules 20-22 wired through main(): patrol 1 writes two fresh entries
    (clocks stamped 1). Patrol 2 re-verifies W-1 (last_verified advances ->
    clock resets to 2) and carries W-2 unchanged (clock carried 1;
    STALE_AFTER=1 -> age 1 flips): W-2 lands expired at the end of the Anomaly
    log with its recheck and the auto-expired annotation, W-1 stays watching,
    the flip logs a console line, and both writes commit."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    monkeypatch.setattr(patrol, "STALE_AFTER", 1)

    def report_with(watch_body):
        return dict(REPORT, updated_wiki=expiry_wiki_text(watch_body))

    # patrol 1: two fresh entries -> written with clocks stamped at 1
    run_patrol_cli(monkeypatch, ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                                 report=report_with(WATCH_V1)), wiki,
                   "--max-steps", "8")
    assert frontmatter(wiki.read_text(encoding="utf-8"))["patrol_count"] == 1
    assert wiki.read_text(encoding="utf-8").count("verified_patrol: 1") == 2

    capsys.readouterr()  # scope the patrol-2 assertions to patrol 2

    # patrol 2: W-1 re-verified (date advanced), W-2 copied unchanged
    watch_v2 = WATCH_V1.replace(
        "- id: W-1 · status: watching · first_seen: 2026-10-15 · last_verified: 2026-10-16",
        "- id: W-1 · status: watching · first_seen: 2026-10-15 · last_verified: 2026-10-17")
    run_patrol_cli(monkeypatch, ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                                 report=report_with(watch_v2)), wiki,
                   "--max-steps", "8")

    final = wiki.read_text(encoding="utf-8")
    assert frontmatter(final)["patrol_count"] == 2
    assert patrol.validate_wiki(final) == []

    wl = final.split("## Watch-list", 1)[1].split("## Open questions", 1)[0]
    al = final.split("## Anomaly log", 1)[1]
    # W-2 flipped out of the Watch-list; W-1 survives with a reset clock
    assert "id: W-2" not in wl
    assert "id: W-1" in wl and "status: watching" in wl
    assert "verified_patrol: 2" in wl
    # W-2 expired into the Anomaly log: carried clock, recheck kept, annotation
    assert "id: W-2 · status: expired" in al
    assert "recheck: get pods -A" in al
    assert "verified_patrol: 1" in al
    assert "auto-expired at patrol 2: unverified for 1 patrols" in al
    assert "_(empty)_" in al  # the placeholder line is untouched prose

    assert commit_count(wiki.parent) == 2  # one commit per accepted write
    # expiry is wiki housekeeping, never a finding or notification (rule 21):
    # the findings block still reports the report's own two findings, and no
    # notification mentions the expired entry
    out = capsys.readouterr().out
    assert "findings (2):" in out
    assert not any("NOTIFY" in l and "W-2" in l for l in out.splitlines())
    # one console line per flip, naming the id and its unverified-patrol count
    flip_lines = [l for l in out.splitlines() if "auto-expired" in l]
    assert len(flip_lines) == 1
    assert "W-2" in flip_lines[0] and "unverified for 1" in flip_lines[0]


# --------------------------------------------------------------- working-set budget (#40)

def test_anomaly_log_compaction_wiring(tmp_path, monkeypatch, capsys):
    """#40 rule 28 wired through main(): a report whose Anomaly log carries
    more resolved/expired entries than WIKI_ANOMALY_KEEP is written pruned —
    the last `keep` closed entries survive, earlier ones vanish from the
    written wiki (git history retains them), one console line per prune
    names the id and the budget, and the written wiki still validates."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    monkeypatch.setattr(patrol, "WIKI_ANOMALY_KEEP", 2)
    anomaly_body = "\n".join(
        f"- id: A-{i} · status: expired · first_seen: 2026-10-01"
        f" · last_verified: 2026-10-16 · source: kubectl get pods -A"
        f" · confidence: low\n  history entry {i}." for i in range(1, 5))
    report = dict(REPORT, updated_wiki=expiry_wiki_text(WATCH_V1, anomaly_body))
    run_patrol_cli(monkeypatch, ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                                 report=report), wiki,
                   "--max-steps", "8")

    final = wiki.read_text(encoding="utf-8")
    assert patrol.validate_wiki(final) == []
    al = final.split("## Anomaly log", 1)[1]
    assert "id: A-3" in al and "id: A-4" in al         # the last keep=2 survive
    assert "id: A-1" not in al and "id: A-2" not in al  # pruned from the working set
    assert commit_count(wiki.parent) == 1               # the accepted (pruned) write committed
    out = capsys.readouterr().out
    prune_lines = [l for l in out.splitlines() if "pruned" in l]
    assert len(prune_lines) == 2, out
    assert "A-1" in prune_lines[0] and "A-2" in prune_lines[1]
    assert "keep budget 2" in prune_lines[0]
    assert "git history retains it" in prune_lines[0]   # the retention phrase
    # pruning is wiki housekeeping, never a finding or notification (rule 28)
    assert "findings (2):" in out
    assert not any("NOTIFY" in l and "A-1" in l for l in out.splitlines())


def test_pruned_entries_recoverable_from_git_history(tmp_path, monkeypatch, capsys):
    """#40 rule 28's archive half, two patrols: patrol 1 (keep 4) writes four
    closed Anomaly-log entries; patrol 2 (keep 2) prunes the two oldest from
    the working set — and they stay readable in the wiki repo's previous
    commit. The stance, made exact: git history is the archive; the wiki is
    the working set."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    monkeypatch.setattr(patrol, "STALE_AFTER", 5)  # determinism: no flips here
    anomaly_body = "\n".join(
        f"- id: A-{i} · status: expired · first_seen: 2026-10-01"
        f" · last_verified: 2026-10-16 · source: kubectl get pods -A"
        f" · confidence: low\n  history entry {i}." for i in range(1, 5))
    report = dict(REPORT, updated_wiki=expiry_wiki_text(WATCH_V1, anomaly_body))

    monkeypatch.setattr(patrol, "WIKI_ANOMALY_KEEP", 4)   # patrol 1: all fit
    run_patrol_cli(monkeypatch, ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                                 report=report), wiki,
                   "--max-steps", "8")
    assert "id: A-1" in wiki.read_text(encoding="utf-8")

    monkeypatch.setattr(patrol, "WIKI_ANOMALY_KEEP", 2)   # patrol 2: budget cut
    run_patrol_cli(monkeypatch, ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                                 report=report), wiki,
                   "--max-steps", "8")
    final = wiki.read_text(encoding="utf-8")
    assert "id: A-1" not in final and "id: A-2" not in final  # pruned on write
    assert "id: A-3" in final and "id: A-4" in final
    assert commit_count(wiki.parent) == 2

    # the pruned entries stay recoverable from the wiki repo's history
    history = patrol.wiki_history(wiki, 2)
    assert len(history) == 2
    assert "id: A-1" in history[0] and "id: A-2" in history[0]
    assert "id: A-1" not in history[1]


def test_closed_entry_truncation_wiring(tmp_path, monkeypatch, capsys):
    """#86 rule 28a wired through main(): a report whose Anomaly log carries a
    closed entry far over WIKI_ANOMALY_ENTRY_CHARS is written truncated — the
    metadata line survives whole, a marker line names git retention, one
    console line per truncated entry names the id and the cap, a watching
    entry in the same section keeps its prose untouched, and the written wiki
    still validates."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    monkeypatch.setattr(patrol, "WIKI_ANOMALY_ENTRY_CHARS", 200)
    long_prose = "\n".join(f"  prose line {n} " + "x" * 60
                           for n in range(1, 9))
    anomaly_body = (
        "- id: A-1 · status: expired · first_seen: 2026-10-01"
        " · last_verified: 2026-10-16 · source: kubectl get pods -A"
        f" · confidence: low\n{long_prose}\n"
        "- id: A-2 · status: watching · first_seen: 2026-10-01"
        " · last_verified: 2026-10-16 · source: kubectl get pods -A"
        f" · confidence: low\n{long_prose}")
    report = dict(REPORT, updated_wiki=expiry_wiki_text(WATCH_V1, anomaly_body))
    run_patrol_cli(monkeypatch, ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                                 report=report), wiki,
                   "--max-steps", "8")

    final = wiki.read_text(encoding="utf-8")
    assert patrol.validate_wiki(final) == []
    al = final.split("## Anomaly log", 1)[1]
    assert "id: A-1" in al and "id: A-2" in al   # both entries survive
    assert "_truncated:" in al and "git history has the full entry" in al
    # the watching entry keeps every line; the closed one lost its middle
    assert al.count("prose line 4 ") == 1, al
    assert al.count("prose line 8 ") == 2, al
    assert commit_count(wiki.parent) == 1        # the accepted (truncated) write committed
    out = capsys.readouterr().out
    trunc_lines = [line for line in out.splitlines()
                   if "truncated in the Anomaly log" in line]
    assert len(trunc_lines) == 1, out
    assert "A-1" in trunc_lines[0]
    assert "closed-entry cap 200" in trunc_lines[0]
    # truncation is wiki housekeeping, never a finding or notification
    assert "findings (2):" in out
    assert not any("NOTIFY" in line and "A-1" in line
                   for line in out.splitlines())


def test_truncated_prose_recoverable_from_git_history(tmp_path, monkeypatch, capsys):
    """#86 rule 28a's archive half, two patrols: patrol 1 (cap large) writes
    the over-cap closed entry whole; patrol 2 (cap 200) truncates it — and the
    dropped prose stays readable in the wiki repo's previous commit. The
    marker's retention phrase is then true: the entry was accepted memory
    before the cut. An entry introduced in the same write is rule 28's
    caveat instead."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    monkeypatch.setattr(patrol, "STALE_AFTER", 5)     # determinism: no flips
    long_prose = "\n".join(f"  prose line {n} " + "x" * 60
                           for n in range(1, 9))
    anomaly_body = (
        "- id: A-1 · status: expired · first_seen: 2026-10-01"
        " · last_verified: 2026-10-16 · source: kubectl get pods -A"
        f" · confidence: low\n{long_prose}")
    report = dict(REPORT, updated_wiki=expiry_wiki_text(WATCH_V1, anomaly_body))

    monkeypatch.setattr(patrol, "WIKI_ANOMALY_ENTRY_CHARS", 100_000)
    run_patrol_cli(monkeypatch, ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                                 report=report), wiki,
                   "--max-steps", "8")
    assert "prose line 5 " in wiki.read_text(encoding="utf-8")

    monkeypatch.setattr(patrol, "WIKI_ANOMALY_ENTRY_CHARS", 200)
    run_patrol_cli(monkeypatch, ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                                 report=report), wiki,
                   "--max-steps", "8")
    final = wiki.read_text(encoding="utf-8")
    assert "_truncated:" in final and "prose line 5 " not in final
    assert commit_count(wiki.parent) == 2

    # the dropped prose stays recoverable from the wiki repo's history
    history = patrol.wiki_history(wiki, 2)
    assert len(history) == 2
    assert "prose line 5 " in history[0]
    assert "prose line 5 " not in history[1]


def test_over_budget_wiki_writes_with_stderr_warning(tmp_path, monkeypatch, capsys):
    """#40 rule 29 wired: the budget is soft — an over-budget wiki is
    accepted, written, committed, and stamped like any other; the overshoot
    surfaces as one stderr warning naming the budget, and the patrol's
    findings still deliver."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    monkeypatch.setattr(patrol, "WIKI_CHAR_BUDGET", 500)
    big = wiki_text("big but valid")
    assert len(big) > 500 and patrol.validate_wiki(big) == []
    run_patrol_cli(monkeypatch, ScriptedEndpoint(
        turns=NATURAL_TURNS[:1], report=dict(REPORT, updated_wiki=big)),
        wiki, "--max-steps", "8")

    assert "big but valid" in wiki.read_text(encoding="utf-8")   # written anyway (soft)
    assert commit_count(wiki.parent) == 1        # committed anyway
    captured = capsys.readouterr()
    assert "findings (2):" in captured.out       # the patrol delivered
    assert "over" in captured.err and "length budget" in captured.err
    assert "500" in captured.err                 # the budget is named


def test_shape_pass_prompt_carries_the_wiki_size_feedback(tmp_path, monkeypatch, capsys):
    """#67 rule 29a wired into `run_patrol`: the report pass's prompt carries
    the on-disk wiki's deterministic size note after REPORT_CONTRACT — the
    model sees the exact count, the budget, and the excess it must prune."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    wiki.parent.mkdir(parents=True)
    monkeypatch.setattr(patrol, "WIKI_CHAR_BUDGET", 500)
    on_disk = wiki_text("on-disk memory marker")
    assert len(on_disk) > 500 and patrol.validate_wiki(on_disk) == []
    wiki.write_text(on_disk, encoding="utf-8", newline="\n")
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1], report=REPORT)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    shapes = endpoint.shape_requests
    assert len(shapes) == 2, f"expected head + chunk shape-pass requests, got {len(shapes)}"
    prompt = endpoint.last_user_prompt(shapes[1])   # the chunk call carries the note
    note = patrol.wiki_size_note(on_disk)
    assert note and prompt.endswith("\n\n" + note)
    assert f"{len(on_disk)} characters" in prompt
    assert "OVER budget" in prompt and "Prune at least" in prompt
    assert "Current wiki size:" not in endpoint.last_user_prompt(shapes[0])
    capsys.readouterr()


# -------------------------------- current state, not patrol history (#85, rule 3f)

def test_patrol_prompt_names_git_history_as_the_record(tmp_path, monkeypatch, capsys):
    """#85 (wiki-memory.md rule 29b, patrol-engine.md rule 3f) wired into
    `run_patrol`: the system prompt the model actually receives tells it to
    record current state only — the wiki is not a patrol log, and git
    history is the record of what changed when."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1], report=REPORT)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    assert endpoint.agent_requests, "no agent requests recorded"
    system = "\n".join(str(m.get("content"))
                       for m in endpoint.agent_requests[0]["messages"]
                       if m.get("role") == "system")
    flat = " ".join(system.split())
    assert "Record current state only" in flat
    assert "The wiki is not a patrol log" in flat
    assert "git history already records what changed when" in flat
    assert "per-patrol headline" in flat and "History: list" in flat
    assert 'as of patrol #N' in flat
    capsys.readouterr()


def test_repair_prompt_carries_the_budget_warning(tmp_path, monkeypatch, capsys):
    """#40 rule 29's repair half: when a repair pass runs, the rejected
    wiki's budget warning rides the error list (the repair prompt carries
    the structural errors AND the over-budget warning), but acceptance
    stays structural — the repaired, still over-budget wiki is written."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    monkeypatch.setattr(patrol, "WIKI_CHAR_BUDGET", 500)
    rejected = wiki_text("REJECTED-WIKI-MARKER").replace(
        "patrol_count: 9\n", "patrol_count: 9\nbogus_key: 1\n")
    assert len(rejected) > 500
    endpoint = ScriptedEndpoint(
        turns=NATURAL_TURNS[:1],
        reports=[dict(REPORT, updated_wiki=rejected),
                 dict(REPORT, updated_wiki=wiki_text("repaired marker"))])
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    shapes = endpoint.shape_requests
    assert len(shapes) == 3, f"expected head + chunk + repair, got {len(shapes)}"
    repair_text = endpoint.conversation_text(shapes[2])
    assert "bogus_key" in repair_text        # the structural errors
    assert "length budget" in repair_text     # the budget warning rides along
    assert "summarize" in repair_text
    # acceptance stayed structural: the over-budget repaired wiki was written
    assert "repaired marker" in wiki.read_text(encoding="utf-8")
    assert commit_count(wiki.parent) == 1


def test_wiki_flag_default_is_the_wiki_directory():
    """The --wiki default points at wiki/cluster-wiki.md beside patrol.py (the
    wiki directory is the repo root) — wiki-memory.md rule 1. Argparse wraps the
    long default across lines in --help, so the default is pinned on the
    argparse wiring (same pattern as test_cli_defaults.py)."""
    source = Path(patrol.__file__).read_text(encoding="utf-8")
    m = re.search(r'"--wiki",\s*default=str\(Path\(__file__\)\.parent\s*/\s*"wiki"\s*/\s*"cluster-wiki\.md"\)',
                  source)
    assert m, "--wiki must default to wiki/cluster-wiki.md beside patrol.py"


# ------------------------------------------------- one event loop per process (#50)

def test_loop_mode_runs_patrols_on_one_event_loop(tmp_path, monkeypatch, capsys):
    """#50 (system-overview rule 5) wiring: loop mode runs every patrol of
    the process on one event loop — a fresh asyncio.run per patrol strands
    loop-bound engine state on a closed loop (real-cluster validation caught
    a one-time 'Event loop is closed' failure on the second patrol). Two
    patrols run through main() --loop; the second completion raises
    KeyboardInterrupt exactly where ctrl-c would."""
    endpoint = ScriptedEndpoint(report=REPORT)
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    loops = []
    real_run = patrol.run_patrol

    async def recording_run(**kw):
        loops.append(asyncio.get_running_loop())
        await real_run(**kw)
        if len(loops) == 2:
            raise KeyboardInterrupt  # ctrl-c after the second patrol

    monkeypatch.setattr(patrol, "run_patrol", recording_run)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--loop", "--interval", "0")

    assert len(loops) == 2
    assert loops[0] is loops[1]                   # one loop for all patrols
    assert commit_count(wiki.parent) == 2         # both patrols wrote + committed
    assert frontmatter(wiki.read_text(encoding="utf-8"))["patrol_count"] == 2
    captured = capsys.readouterr()
    assert "[patrol] stopped." in captured.out    # clean ctrl-c exit
    assert "Event loop is closed" not in captured.err


def test_loop_mode_continues_after_a_failed_patrol(tmp_path, monkeypatch, capsys):
    """#50 (system-overview rule 5) wiring: the one-loop restructure keeps
    loop mode's catch-and-continue — a patrol exception is logged and the
    loop goes on, on the same event loop (the per-patrol try/except must
    sit inside the loop body, not around it)."""
    endpoint = ScriptedEndpoint(report=REPORT)
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    loops = []
    real_run = patrol.run_patrol

    async def recording_run(**kw):
        loops.append(asyncio.get_running_loop())
        if len(loops) == 1:
            raise RuntimeError("boom")            # first patrol fails
        await real_run(**kw)
        if len(loops) == 2:
            raise KeyboardInterrupt                # ctrl-c after the second

    monkeypatch.setattr(patrol, "run_patrol", recording_run)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--loop", "--interval", "0")

    assert len(loops) == 2                         # the loop continued
    assert loops[0] is loops[1]                    # ...on the same event loop
    captured = capsys.readouterr()
    assert "patrol failed (boom); continuing loop" in captured.err
    assert "[patrol] stopped." in captured.out    # still a clean ctrl-c exit
    assert commit_count(wiki.parent) == 1          # only patrol 2 wrote

# ---------------------------------------------------- request bounds (#49)

def test_shape_pass_model_carries_the_reporting_bound(tmp_path, monkeypatch, capsys):
    """#49 rule 8a wiring: run_patrol builds two model instances through the
    make_model seam — the agent's at the exploration bound, the shape pass's
    at the reporting bound."""
    endpoint = ScriptedEndpoint(report=REPORT)
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    bounds = []
    real_model = endpoint.model

    def recording_model(**kwargs):
        bounds.append(kwargs.get("timeout"))
        return real_model()

    run_patrol_cli(monkeypatch, endpoint, wiki, model_factory=recording_model)
    # order pins the assignment: the agent's model (built first) carries the
    # exploration bound, the shape pass's the reporting bound — a swap fails
    assert bounds == [patrol.REQUEST_TIMEOUT, patrol.REPORT_TIMEOUT]


def test_repair_reuses_the_shape_pass_model(tmp_path, monkeypatch, capsys):
    """#49 (agent-engine.md): the repair call reuses the shape pass's model
    instance — a repair scenario still makes exactly two make_model calls
    (agent + shape), never a third for the repair."""
    rejected = wiki_text("REJECTED-WIKI-MARKER").replace(
        "patrol_count: 9\n", "patrol_count: 9\nbogus_key: 1\n")
    endpoint = ScriptedEndpoint(
        turns=NATURAL_TURNS[:1],
        reports=[dict(REPORT, updated_wiki=rejected),
                 dict(REPORT, updated_wiki=wiki_text("repaired marker"))])
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    bounds = []
    real_model = endpoint.model

    def recording_model(**kwargs):
        bounds.append(kwargs.get("timeout"))
        return real_model()

    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8",
                   model_factory=recording_model)
    assert len(endpoint.shape_requests) == 3      # head + chunk + the repair pass
    assert bounds == [patrol.REQUEST_TIMEOUT, patrol.REPORT_TIMEOUT]
    assert "repaired marker" in wiki.read_text(encoding="utf-8")


def test_shape_pass_model_carries_the_reporting_token_bound(tmp_path, monkeypatch, capsys):
    """#63 rule 8b wiring: the same two make_model calls, both bounds —
    the agent's model carries the exploration timeout AND token bound, the
    shape pass's the reporting pair."""
    endpoint = ScriptedEndpoint(report=REPORT)
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    calls = []
    real_model = endpoint.model

    def recording_model(**kwargs):
        calls.append((kwargs.get("timeout"), kwargs.get("max_tokens")))
        return real_model(**kwargs)

    run_patrol_cli(monkeypatch, endpoint, wiki, model_factory=recording_model)
    # order pins the assignment: agent first, shape pass second — a swap or
    # a missing token bound fails
    assert calls == [(patrol.REQUEST_TIMEOUT, patrol.REQUEST_MAX_TOKENS),
                     (patrol.REPORT_TIMEOUT, patrol.REPORT_MAX_TOKENS)]


# --------------------------------------------- empty-wiki classification (#51)

# A structurally valid report whose updated_wiki is empty — the #51 failure
# shape observed in real-cluster validation (the field's lenient default
# parses an omission to "").
EMPTY_WIKI_REPORT = {
    "findings": [
        {"severity": "crit", "summary": "control-plane operators degraded",
         "evidence": "get clusteroperators: multiple Degraded=True"},
    ],
    "notifications": ["control-plane operators degraded"],
    "updated_wiki": "",
}


def test_empty_wiki_report_retries_and_recovers(tmp_path, monkeypatch, capsys):
    """#51 rule 7b wiring, chunked (#137): a chunk call whose content is
    empty is a failed attempt — one retry whose corrective message names
    the empty chunk; the retry's wiki is assembled onto the head's findings
    (the head's findings are the patrol's findings — the retry only
    supplies the wiki)."""
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                reports=[EMPTY_WIKI_REPORT, REPORT])
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    shapes = endpoint.shape_requests
    assert len(shapes) == 3, (f"expected head + chunk + empty-chunk retry, "
                              f"got {len(shapes)}")
    corrective = endpoint.last_user_prompt(shapes[2])
    assert "updated_wiki" in corrective and "empty" in corrective.lower()

    out = capsys.readouterr().out
    assert "control-plane operators degraded" in out   # the head's findings deliver
    assert "e2e wiki marker" in wiki.read_text(encoding="utf-8")  # the retry's wiki was written
    assert commit_count(wiki.parent) == 1


def test_still_empty_wiki_warns_and_preserves_findings(tmp_path, monkeypatch, capsys):
    """#51 rule 7b wiring: when the retry also omits the wiki, the report is
    not discarded — findings and notifications deliver, the rule-7b warning
    fires first, and then the #60 safety net takes over: the wiki-repair
    pass runs (with its own retry), and its double failure minimal-writes
    the stamped seed (a fresh deployment — no file on disk)."""
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                reports=[EMPTY_WIKI_REPORT, EMPTY_WIKI_REPORT,
                                         EMPTY_WIKI_REPORT, EMPTY_WIKI_REPORT])
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    # head + empty chunk + its retry + wiki-repair chunk + its empty retry
    assert len(endpoint.shape_requests) == 5
    captured = capsys.readouterr()
    assert "control-plane operators degraded" in captured.out   # findings deliver
    assert "🔔 NOTIFY: control-plane operators degraded" in captured.out
    # rule 7b's verbatim warning still fires first (rule 32) — visible, never silent
    assert ("[patrol] WARNING: reporting pass returned an empty updated_wiki; "
            "keeping the previous wiki, writing nothing") in captured.err
    # rule 31's file-absent clause: the fallback stamps-and-writes the seed
    assert "minimal write" in captured.out
    assert wiki.exists()
    assert frontmatter(wiki.read_text(encoding="utf-8"))["patrol_count"] == 1
    assert commit_count(wiki.parent) == 1


def test_repair_that_stays_wiki_less_falls_to_keep_old_wiki(tmp_path, monkeypatch, capsys):
    """#51 rule 7b's repair clause, still-empty leg: a repair that stays
    wiki-less after its named retry falls to rule 16's keep-old-wiki
    outcome — the first report's findings deliver, the old wiki stands,
    and the wiki-rejection warning fires (the first report's wiki was
    non-empty; it failed validation, not emission)."""
    rejected = wiki_text("REJECTED-WIKI-MARKER").replace(
        "patrol_count: 9\n", "patrol_count: 9\nbogus_key: 1\n")
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                reports=[dict(REPORT, updated_wiki=rejected),
                                         EMPTY_WIKI_REPORT, EMPTY_WIKI_REPORT])
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    shapes = endpoint.shape_requests
    assert len(shapes) == 4  # head + chunk + repair chunk + its empty retry
    captured = capsys.readouterr()
    assert "worker-1 NotReady" in captured.out    # the FIRST report's findings
    assert "control-plane operators degraded" not in captured.out
    assert not wiki.exists()                      # the old wiki stands
    assert "wiki update rejected" in captured.err # rule 16's warning
    assert "empty updated_wiki" not in captured.err  # NOT rule 7b's


# ------------------------------------------- still-empty safety net (#60)

# The wiki-repair pass's report: only its wiki is used — its findings and
# notifications are NEVER delivered (the call never saw the cluster).
WIKI_REPAIR_REPORT = {
    "findings": [
        {"severity": "info", "summary": "wiki-repair-only finding",
         "evidence": "never observed"},
    ],
    "notifications": ["wiki-repair-only notification"],
    "updated_wiki": wiki_text("wiki-repair-marker"),
}


def test_still_empty_runs_the_wiki_repair_pass(tmp_path, monkeypatch, capsys):
    """#60 rule 30 wiring: after the still-empty outcome (two wiki-less
    reports) the tail runs one wiki-repair pass whose prompt carries the
    old wiki verbatim and the observed findings; the observed report's
    findings deliver (the repair's never do), and the repaired wiki
    writes through the standard tail."""
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                reports=[EMPTY_WIKI_REPORT, EMPTY_WIKI_REPORT,
                                         WIKI_REPAIR_REPORT])
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    shapes = endpoint.shape_requests
    assert len(shapes) == 4, (f"expected head + chunk + retry + wiki-repair "
                              f"pass, got {len(shapes)}")
    prompt = endpoint.last_user_prompt(shapes[3])
    # the old wiki (the seed — no file on disk) rides verbatim (rule 30)
    assert "No patrols have run yet." in prompt
    # the observed report's findings ride (rule 30)
    assert "control-plane operators degraded" in prompt
    captured = capsys.readouterr()
    # the OBSERVED findings deliver; the repair's never do (rule 30)
    assert "control-plane operators degraded" in captured.out
    assert "wiki-repair-only finding" not in captured.out
    assert "wiki-repair-only notification" not in captured.out
    # rule 7b's warning still fires first (rule 32)
    assert ("[patrol] WARNING: reporting pass returned an empty updated_wiki; "
            "keeping the previous wiki, writing nothing") in captured.err
    # the repaired wiki writes through the standard tail (expire → compact
    # → stamp → write → commit)
    assert "wiki-repair-marker" in wiki.read_text(encoding="utf-8")
    assert frontmatter(wiki.read_text(encoding="utf-8"))["patrol_count"] == 1
    assert commit_count(wiki.parent) == 1


def test_wiki_repair_failure_minimal_writes_the_old_wiki(tmp_path, monkeypatch, capsys):
    """#60 rule 31 wiring: when the wiki-repair pass also comes back
    wiki-less (after its own retry), the minimal-write fallback runs the
    accepted-write tail on the old wiki — body preserved, patrol_count
    advanced, last_patrol refreshed, one commit, one console line."""
    old = wiki_text("on-disk-marker", patrol_count=3)
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    wiki.parent.mkdir(parents=True)
    wiki.write_text(old, encoding="utf-8", newline="\n")
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                reports=[EMPTY_WIKI_REPORT] * 4)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    # head + empty chunk + its retry + wiki-repair chunk + its empty retry
    assert len(endpoint.shape_requests) == 5
    captured = capsys.readouterr()
    assert "control-plane operators degraded" in captured.out  # findings deliver
    assert "minimal write" in captured.out                      # rule 32's line
    written = wiki.read_text(encoding="utf-8")
    assert "on-disk-marker" in written          # the old body stands (rule 31)
    fm = frontmatter(written)
    assert fm["patrol_count"] == 4              # the clock advanced (rule 31)
    assert fm["last_patrol"] != "2026-10-16T00:00:00+00:00"  # refreshed
    assert fm["cluster_id"] == "e2e-cluster"    # stamped (rule 17)
    assert commit_count(wiki.parent) == 1


def test_minimal_write_on_a_legacy_wiki_writes_nothing(tmp_path, monkeypatch, capsys):
    """#60 rule 31's legacy clause: a wiki with no frontmatter block has
    no clock to advance — the fallback is a no-op and the keep-old-wiki
    outcome stands (rule 4), the rule-7b warning alone."""
    legacy = "# Just markdown\n\n## Topology\n- old notes\n"
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    wiki.parent.mkdir(parents=True)
    wiki.write_text(legacy, encoding="utf-8", newline="\n")
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                reports=[EMPTY_WIKI_REPORT] * 4)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    captured = capsys.readouterr()
    assert "control-plane operators degraded" in captured.out
    assert wiki.read_text(encoding="utf-8") == legacy           # untouched (rule 31)
    assert commit_count(wiki.parent) == 0


def test_minimal_write_on_a_fresh_deployment_writes_the_stamped_seed(
        tmp_path, monkeypatch, capsys):
    """#60 rule 31's file-absent clause + rule 14a's exception: a brand-new
    deployment whose first patrol double-fails minimal-writes the seed —
    stamped (gate-clean content, honest clock), the one case where the
    seed reaches disk."""
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                reports=[EMPTY_WIKI_REPORT] * 4)
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    assert len(endpoint.shape_requests) == 5
    captured = capsys.readouterr()
    assert "minimal write" in captured.out
    assert wiki.exists(), "the stamped seed must be written (rule 31)"
    written = wiki.read_text(encoding="utf-8")
    assert "No patrols have run yet." in written   # the seed body
    fm = frontmatter(written)
    assert fm["patrol_count"] == 1                  # stamped, honest clock
    assert fm["cluster_id"] == "e2e-cluster"
    assert commit_count(wiki.parent) == 1


# --------------------------------------------------- notification dedup (#35)

def dedup_watch_body(status="watching", severity="warn",
                     first_seen="2026-10-15", last_verified="2026-10-20",
                     last_notified=None):
    """A Watch-list body whose one entry carries the #35 severity pair
    (rule 12b) — and, when given, the process-owned notify clock (rule 12c,
    #93's carry fixture)."""
    line = ("- id: W-1 · status: " + status + " · first_seen: " + first_seen
            + " · last_verified: " + last_verified
            + " · source: kubectl get nodes · confidence: high"
            + " · recheck: get nodes · severity: " + severity)
    if last_notified is not None:
        line += " · last_notified: " + last_notified
    return line + "\n  worker-1 has been NotReady for 40 days."


def dedup_wiki(**kw):
    """A skeleton-valid report wiki for the dedup scenarios."""
    return expiry_wiki_text(dedup_watch_body(**kw))


def test_notification_dedup_suppresses_standing_and_delivers_changes(
        tmp_path, monkeypatch, capsys):
    """#35 rules 4a/4d wired through main(): patrol 1's new entry notifies
    and stamps last_notified; patrol 2's identical standing entry is
    wiki-only (no NOTIFY line, one stderr count); patrol 3's severity
    escalation and patrol 4's resolution notify again. The wiki remains the
    diff baseline across accepted writes."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"

    def report(notifications, **wiki_kw):
        return dict(REPORT, notifications=notifications,
                    updated_wiki=dedup_wiki(**wiki_kw))

    # patrol 1 — new entry: notify, stamp the notify clock
    run_patrol_cli(monkeypatch, ScriptedEndpoint(
        turns=NATURAL_TURNS[:1],
        report=report(["[W-1] worker-1 NotReady"]),
    ), wiki, "--max-steps", "8")
    out = capsys.readouterr().out
    assert "🔔 NOTIFY: [W-1] worker-1 NotReady" in out
    today = datetime.now().strftime("%Y-%m-%d")
    assert f"last_notified: {today}" in wiki.read_text(encoding="utf-8")

    # patrol 2 — standing unchanged: wiki-only
    capsys.readouterr()
    run_patrol_cli(monkeypatch, ScriptedEndpoint(
        turns=NATURAL_TURNS[:1],
        report=report(["[W-1] worker-1 NotReady"]),
    ), wiki, "--max-steps", "8")
    captured = capsys.readouterr()
    assert "🔔 NOTIFY: [W-1] worker-1 NotReady" not in captured.out
    assert ("suppressed 1 standing-unchanged notification(s) (wiki-only)"
            in captured.err)
    assert frontmatter(wiki.read_text(encoding="utf-8"))["patrol_count"] == 2

    # patrol 3 — severity escalation: notify again
    capsys.readouterr()
    run_patrol_cli(monkeypatch, ScriptedEndpoint(
        turns=NATURAL_TURNS[:1],
        report=report(["[W-1] worker-1 degraded to critical"], severity="crit"),
    ), wiki, "--max-steps", "8")
    captured = capsys.readouterr()
    assert "🔔 NOTIFY: [W-1] worker-1 degraded to critical" in captured.out
    assert "suppressed" not in captured.err  # no line when N == 0

    # patrol 4 — resolution: notify again
    capsys.readouterr()
    run_patrol_cli(monkeypatch, ScriptedEndpoint(
        turns=NATURAL_TURNS[:1],
        report=report(["[W-1] worker-1 resolved"], status="resolved",
                      severity="crit"),
    ), wiki, "--max-steps", "8")
    captured = capsys.readouterr()
    assert "🔔 NOTIFY: [W-1] worker-1 resolved" in captured.out
    assert frontmatter(wiki.read_text(encoding="utf-8"))["patrol_count"] == 4
    assert commit_count(wiki.parent) == 4


def test_periodic_digest_wiring_stamps_the_notify_clock(
        tmp_path, monkeypatch, capsys):
    """#35 rules 4c/4d wired through main(): a standing entry older than the
    cadence gets one process-authored digest (its model notification is
    suppressed), and the accepted write stamps last_notified so the next
    patrol is quiet until the window rolls."""
    old = expiry_wiki_text(dedup_watch_body(first_seen="2026-10-01"),
                           patrol_count=3)
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    wiki.parent.mkdir(parents=True)
    wiki.write_text(old, encoding="utf-8", newline="\n")

    run_patrol_cli(monkeypatch, ScriptedEndpoint(
        turns=NATURAL_TURNS[:1],
        report=dict(REPORT, notifications=["[W-1] worker-1 NotReady"],
                    updated_wiki=dedup_wiki(first_seen="2026-10-01")),
    ), wiki, "--max-steps", "8", digest_after=7)

    captured = capsys.readouterr()
    assert "suppressed 1 standing-unchanged notification(s) (wiki-only)" in captured.err
    assert "[W-1] worker-1 NotReady" not in captured.out
    assert ("🔔 NOTIFY: [digest] 1 entry unfixed for more than 7 days: W-1"
            in captured.out)
    written = wiki.read_text(encoding="utf-8")
    today = datetime.now().strftime("%Y-%m-%d")
    assert f"last_notified: {today}" in written
    assert frontmatter(written)["patrol_count"] == 4


def test_notify_clock_is_carried_across_a_rewrite_that_omits_it(
        tmp_path, monkeypatch, capsys):
    """#93 rule 4d: the model drops the optional, process-owned
    `last_notified` pair on every rewrite, so the write path must carry the
    old on-disk value forward — otherwise the digest cadence resets and the
    same entries re-digest every other patrol. The carried value is the old
    one, never a fresh stamp (this entry is not notified this patrol)."""
    clock = (datetime.now() - timedelta(days=4)).strftime("%Y-%m-%d")
    first_seen = (datetime.now() - timedelta(days=60)).strftime("%Y-%m-%d")
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    wiki.parent.mkdir(parents=True)
    wiki.write_text(expiry_wiki_text(
        dedup_watch_body(first_seen=first_seen, last_notified=clock),
        patrol_count=3), encoding="utf-8", newline="\n")

    run_patrol_cli(monkeypatch, ScriptedEndpoint(
        turns=NATURAL_TURNS[:1],
        report=dict(REPORT, notifications=[],
                    # the model's rewrite omits last_notified entirely
                    updated_wiki=dedup_wiki(first_seen=first_seen)),
    ), wiki, "--max-steps", "8", digest_after=7)

    captured = capsys.readouterr()
    assert "[digest]" not in captured.out       # carried clock: 4 days < 7
    written = wiki.read_text(encoding="utf-8")
    assert f"last_notified: {clock}" in written  # the OLD value, carried
    today = datetime.now().strftime("%Y-%m-%d")
    assert f"last_notified: {today}" not in written  # not a fresh stamp


def test_digest_cadence_survives_rewrites_that_drop_the_clock(
        tmp_path, monkeypatch, capsys):
    """#93's acceptance: after a digest at patrol N, patrol N+1 rewrites and
    drops the pair, and patrol N+2 does NOT digest the same entries — the
    cadence survives the rewrites. The pre-#93 outcome was a digest at every
    other patrol (N, N+2, N+4)."""
    clock = (datetime.now() - timedelta(days=20)).strftime("%Y-%m-%d")
    first_seen = (datetime.now() - timedelta(days=60)).strftime("%Y-%m-%d")
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    wiki.parent.mkdir(parents=True)
    wiki.write_text(expiry_wiki_text(
        dedup_watch_body(first_seen=first_seen, last_notified=clock),
        patrol_count=3), encoding="utf-8", newline="\n")

    digests = 0
    for _ in range(3):
        endpoint = ScriptedEndpoint(
            turns=NATURAL_TURNS[:1],
            report=dict(REPORT, notifications=[],
                        updated_wiki=dedup_wiki(first_seen=first_seen)),
        )
        run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8",
                       digest_after=7)
        out = capsys.readouterr().out
        digests += out.count("[digest] 1 entry unfixed for more than 7 days: W-1")

    # patrol 1 digests (20 days overdue); patrols 2 and 3 stay quiet because
    # patrol 1's stamp is carried through both dropping rewrites
    assert digests == 1
    today = datetime.now().strftime("%Y-%m-%d")
    written = wiki.read_text(encoding="utf-8")
    assert f"last_notified: {today}" in written
    assert frontmatter(written)["patrol_count"] == 6


def test_notification_dedup_fails_open_on_the_minimal_write_leg(
        tmp_path, monkeypatch, capsys):
    """#35 rule 4a's fail-open clause: when the patrol cannot write a new
    wiki (the #60 minimal-write fallback), old and new content are the same,
    but the observed notification must still deliver — there is no new state
    to dedup against, and a failed write must never swallow the news."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    wiki.parent.mkdir(parents=True)
    wiki.write_text(expiry_wiki_text(dedup_watch_body(), patrol_count=3), encoding="utf-8", newline="\n")
    report = dict(EMPTY_WIKI_REPORT,
                  notifications=["[W-1] worker-1 NotReady"])
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1], reports=[report] * 4)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    captured = capsys.readouterr()
    assert "minimal write" in captured.out
    assert "🔔 NOTIFY: [W-1] worker-1 NotReady" in captured.out
    assert "suppressed 1 standing-unchanged" not in captured.err


# ------------------------------------------------------- runbook index wiring (#41)

RUNBOOK_INDEX_TEXT = (
    "runbooks:\n"
    "  - id: demo-app-crashloop\n"
    "    title: Demo app crash loop\n"
    "    url: https://docs.example.com/runbooks/demo-app-crashloop\n"
    "    summary: Check the demo app image and resource limits.\n"
    "    symptoms:\n"
    "      reason: CrashLoopBackOff\n"
    "      kind: Pod\n"
)

RUNBOOK_TURNS = [
    _assistant_tool_call("read_file", {"file_path": "/runbooks.md"}, "call_rb"),
    _assistant_text("PATROL FINAL SUMMARY: demo-app crashloops (warn); "
                    "matched the demo runbook."),
]


def runbook_wiki():
    """The report's wiki with a `runbook:` pair on W-1 (wiki-memory rule 12d)."""
    return wiki_text().replace(
        "recheck: get nodes",
        "recheck: get nodes · runbook: "
        "https://docs.example.com/runbooks/demo-app-crashloop",
    )


def test_runbook_index_reaches_the_model_through_read_file(
        tmp_path, monkeypatch, capsys):
    """runbooks.md rules 5-6 + wiki-memory rule 12d: a configured index is a
    rendered in-memory file the model reads with its existing `read_file` tool,
    the user prompt carries the note instead of the index text, and the written
    wiki keeps the pair the contract taught."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    index = tmp_path / "runbooks.yaml"
    index.write_text(RUNBOOK_INDEX_TEXT, encoding="utf-8", newline="\n")
    report = dict(REPORT, updated_wiki=runbook_wiki())
    endpoint = ScriptedEndpoint(turns=RUNBOOK_TURNS, report=report)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8",
                   "--runbook-index", str(index))

    prompt = endpoint.last_user_prompt(endpoint.agent_requests[0])
    assert "=== RUNBOOK INDEX ===" in prompt
    assert "/runbooks.md" in prompt
    assert "docs.example.com" not in prompt, \
        "the note is teaching; the index text stays in the readable file"

    seen = "\n".join(endpoint.tool_results(r) for r in endpoint.agent_requests)
    assert "# Runbook index" in seen
    assert "demo-app-crashloop" in seen
    assert "https://docs.example.com/runbooks/demo-app-crashloop" in seen

    # the contract teaches the pair; the index text stays in the tool result
    shape = endpoint.shape_requests[0]
    assert "runbook: <url> pair" in endpoint.conversation_text(shape)
    non_tool = "\n".join(str(m.get("content")) for m in shape.get("messages", [])
                          if m.get("role") != "tool")
    assert "CHECK THE DEMO APP IMAGE" not in non_tool.upper()

    written = wiki.read_text(encoding="utf-8")
    assert ("runbook: https://docs.example.com/runbooks/demo-app-crashloop"
            in written)


def test_no_runbook_index_means_no_note_and_no_file(tmp_path, monkeypatch, capsys):
    """runbooks.md rules 1 and 5: with no index, no note joins the prompt and
    `/runbooks.md` does not exist in the agent's state."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    endpoint = ScriptedEndpoint(
        turns=[_assistant_tool_call("read_file", {"file_path": "/runbooks.md"},
                                    "call_rb"),
               _assistant_text("PATROL FINAL SUMMARY: nothing matched.")],
        report=REPORT)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    prompt = endpoint.last_user_prompt(endpoint.agent_requests[0])
    assert "RUNBOOK INDEX" not in prompt
    seen = "\n".join(endpoint.tool_results(r) for r in endpoint.agent_requests)
    assert "/runbooks.md" in seen
    assert "not found" in seen.lower()


def test_runbook_index_env_variable_reaches_the_model(tmp_path, monkeypatch, capsys):
    """runbooks.md rule 1: `PATROL_RUNBOOK_INDEX` alone configures the index —
    the same note and readable file as the flag."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    index = tmp_path / "runbooks.yaml"
    index.write_text(RUNBOOK_INDEX_TEXT, encoding="utf-8", newline="\n")
    endpoint = ScriptedEndpoint(turns=RUNBOOK_TURNS,
                                report=dict(REPORT, updated_wiki=runbook_wiki()))
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8",
                   runbook_index_env=str(index))

    prompt = endpoint.last_user_prompt(endpoint.agent_requests[0])
    assert "=== RUNBOOK INDEX ===" in prompt
    seen = "\n".join(endpoint.tool_results(r) for r in endpoint.agent_requests)
    assert "demo-app-crashloop" in seen


def test_runbook_index_flag_wins_over_the_environment(tmp_path, monkeypatch, capsys):
    """runbooks.md rule 1: the flag wins over `PATROL_RUNBOOK_INDEX`."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    env_index = tmp_path / "env-runbooks.yaml"
    env_index.write_text(
        "runbooks:\n"
        "  - id: env-only-runbook\n"
        "    title: Env only\n"
        "    url: https://docs.example.com/runbooks/env-only-runbook\n"
        "    summary: This record must not reach the model.\n",
        encoding="utf-8", newline="\n")
    flag_index = tmp_path / "flag-runbooks.yaml"
    flag_index.write_text(RUNBOOK_INDEX_TEXT, encoding="utf-8", newline="\n")
    endpoint = ScriptedEndpoint(turns=RUNBOOK_TURNS,
                                report=dict(REPORT, updated_wiki=runbook_wiki()))
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8",
                   "--runbook-index", str(flag_index),
                   runbook_index_env=str(env_index))

    seen = "\n".join(endpoint.tool_results(r) for r in endpoint.agent_requests)
    assert "demo-app-crashloop" in seen
    assert "env-only-runbook" not in seen


def test_empty_runbook_index_seeds_nothing(tmp_path, monkeypatch, capsys):
    """runbooks.md rules 3/5/6: a valid empty list turns the feature off —
    no note and no readable `/runbooks.md`."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    index = tmp_path / "runbooks.yaml"
    index.write_text("runbooks: []\n", encoding="utf-8", newline="\n")
    endpoint = ScriptedEndpoint(
        turns=[_assistant_tool_call("read_file", {"file_path": "/runbooks.md"},
                                    "call_rb"),
               _assistant_text("PATROL FINAL SUMMARY: the index is empty.")],
        report=REPORT)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8",
                   "--runbook-index", str(index))

    prompt = endpoint.last_user_prompt(endpoint.agent_requests[0])
    assert "RUNBOOK INDEX" not in prompt
    seen = "\n".join(endpoint.tool_results(r) for r in endpoint.agent_requests)
    assert "not found" in seen.lower()


# ------------------------------------------------- conversation growth (#138)

def _tool_messages(request):
    """The tool-result messages one request carries, in order."""
    return [m for m in request.get("messages", []) if m.get("role") == "tool"]


def test_conversation_compaction_shapes_the_model_request_not_the_report(
        tmp_path, monkeypatch, capsys):
    """Rule 8c (#138): above the trigger the model sees the tiered compaction —
    the oldest result past the body window becomes a one-line note naming its
    command, the next an excerpt, the newest ones whole — while the reporting
    pass still receives the whole conversation: every result's text (its own
    rule 7e compaction at 500 characters is separate) and every non-tool
    message. The constants are read at call time, which is what lets this e2e
    drive them."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    monkeypatch.setattr(patrol, "COMPACT_TRIGGER_TOKENS", 1)
    monkeypatch.setattr(patrol, "COMPACT_KEEP_RESULTS", 1)
    monkeypatch.setattr(patrol, "COMPACT_MAX_RESULTS", 2)
    monkeypatch.setattr(patrol, "COMPACT_RESULT_CHARS", 20)
    endpoint = ScriptedEndpoint(turns=[
        _assistant_tool_call("kubectl_readonly", {"command": "get nodes"}, "call_1"),
        _assistant_tool_call("kubectl_readonly",
                             {"command": "get clusteroperators"}, "call_2"),
        _assistant_tool_call("kubectl_readonly",
                             {"command": "get namespaces"}, "call_3"),
        _assistant_text("PATROL FINAL SUMMARY: sweep complete."),
    ], report=REPORT)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    turns = endpoint.agent_requests
    assert len(turns) == 4, f"expected 4 agent turns, got {len(turns)}"

    # turn 1: one result, inside the keep window — untouched
    first = _tool_messages(turns[1])
    assert len(first) == 1 and "compacted" not in first[0]["content"]
    assert "worker-1   NotReady" in first[0]["content"]

    # turn 2: two results — the older one is excerpted, the newest kept whole
    second = _tool_messages(turns[2])
    assert len(second) == 2
    assert second[0]["content"].startswith(first[0]["content"][:10])
    assert second[0]["content"].endswith(first[0]["content"][-10:])
    assert "[compacted by the patroller: first 10 and last 10 of" in second[0]["content"]
    assert "compacted" not in second[1]["content"]

    # turn 3: three results — the oldest falls outside the 2-result body window
    third = _tool_messages(turns[3])
    assert len(third) == 3
    assert third[0]["content"] == (
        "[compacted away by the patroller: `get nodes` returned "
        f"{len(first[0]['content'])} characters]")
    assert "[compacted by the patroller: first 10 and last 10 of" in third[1]["content"]
    assert "compacted" not in third[2]["content"]

    # the reporting pass carries the whole conversation: no exploration
    # compaction marker, all three results, and the untouched non-tool text
    shapes = endpoint.shape_requests
    assert len(shapes) == 2                      # the head call, then the chunk
    assert len(_tool_messages(shapes[0])) == 3
    report_payload = endpoint.tool_results(shapes[0])
    assert "compacted by the patroller" not in report_payload
    assert "compacted away by the patroller" not in report_payload
    assert "worker-1   NotReady" in report_payload          # get nodes
    assert "monitoring      4.16.7" in report_payload       # get clusteroperators
    assert "demo-app                 Active" in report_payload  # get namespaces
    conversation_text = endpoint.conversation_text(shapes[0])
    assert "PATROL FINAL SUMMARY: sweep complete." in conversation_text

    # the patrol still lands its report and its wiki
    assert "e2e wiki marker" in wiki.read_text(encoding="utf-8")
    assert commit_count(wiki.parent) == 1


def test_conversation_compaction_is_off_below_the_trigger(
        tmp_path, monkeypatch, capsys):
    """Rule 8c (#138): a short patrol never sees a marker — the pass runs only
    above `COMPACT_TRIGGER_TOKENS`. The tier bounds are tightened so an
    unconditional pass would visibly compact these results; the trigger stays
    far above the conversation, so no marker may appear."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    monkeypatch.setattr(patrol, "COMPACT_KEEP_RESULTS", 1)
    monkeypatch.setattr(patrol, "COMPACT_MAX_RESULTS", 2)
    monkeypatch.setattr(patrol, "COMPACT_RESULT_CHARS", 20)
    endpoint = ScriptedEndpoint(turns=[
        _assistant_tool_call("kubectl_readonly", {"command": "get nodes"}, "call_1"),
        _assistant_tool_call("kubectl_readonly",
                             {"command": "get clusteroperators"}, "call_2"),
        _assistant_tool_call("kubectl_readonly",
                             {"command": "get namespaces"}, "call_3"),
        _assistant_text("PATROL FINAL SUMMARY: sweep complete."),
    ], report=REPORT)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    seen = "\n".join(endpoint.tool_results(r) for r in endpoint.agent_requests)
    assert "compacted by the patroller" not in seen
    assert "compacted away by the patroller" not in seen
    assert "e2e wiki marker" in wiki.read_text(encoding="utf-8")


def test_compaction_trigger_counts_the_whole_conversation(
        tmp_path, monkeypatch, capsys):
    """Rule 8c (#138): the trigger counts the conversation's messages, not just
    its tool results. Here the wiki in the user mission alone crosses the
    trigger while the two small tool results stay far below it, so the older
    result is still excerpted."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    wiki.parent.mkdir(parents=True)
    wiki.write_text(wiki_text() + "\n" + ("prior patrol prose. " * 2_000) + "\n",
                    encoding="utf-8", newline="\n")
    monkeypatch.setattr(patrol, "COMPACT_TRIGGER_TOKENS", 8_000)
    monkeypatch.setattr(patrol, "COMPACT_KEEP_RESULTS", 1)
    monkeypatch.setattr(patrol, "COMPACT_RESULT_CHARS", 20)
    endpoint = ScriptedEndpoint(turns=[
        _assistant_tool_call("kubectl_readonly", {"command": "get nodes"}, "call_1"),
        _assistant_tool_call("kubectl_readonly",
                             {"command": "get clusteroperators"}, "call_2"),
        _assistant_text("PATROL FINAL SUMMARY: sweep complete."),
    ], report=REPORT)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    turns = endpoint.agent_requests
    assert len(turns) == 3
    second = _tool_messages(turns[2])
    assert len(second) == 2
    assert "[compacted by the patroller: first 10 and last 10 of" in second[0]["content"]
    assert "compacted" not in second[1]["content"]


def _run_growth_patrol(tmp_path, monkeypatch, name, trigger):
    """One dry-cluster patrol under the given compaction trigger, in its own
    wiki directory so every run starts from the same seed wiki (identical
    user-prompt length)."""
    wiki = tmp_path / name / "wiki" / "cluster-wiki.md"
    monkeypatch.setattr(patrol, "COMPACT_TRIGGER_TOKENS", trigger)
    monkeypatch.setattr(patrol, "COMPACT_KEEP_RESULTS", 1)
    monkeypatch.setattr(patrol, "COMPACT_MAX_RESULTS", 10)
    monkeypatch.setattr(patrol, "COMPACT_RESULT_CHARS", 20)
    endpoint = ScriptedEndpoint(turns=[
        _assistant_tool_call("kubectl_readonly", {"command": "get nodes"}, "call_1"),
        _assistant_tool_call("kubectl_readonly",
                             {"command": "get clusteroperators"}, "call_2"),
        _assistant_text("PATROL FINAL SUMMARY: sweep complete."),
    ], report=REPORT)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")
    return endpoint


def test_compaction_trigger_boundary_is_strictly_exceeded(
        tmp_path, monkeypatch, capsys):
    """Rule 8c (#138): the gate is `>`, not `>=`, and the count is the sum of
    the stored messages' character lengths over 4 (tool-call arguments and the
    system prompt excluded). Measured from an uncompacted run, the same
    conversation at exactly the count stays whole; one token lower compacts.
    The system message is left out of the measurement, so an implementation
    that counts it fails the `at` leg."""
    measure = _run_growth_patrol(tmp_path, monkeypatch, "measure", 10 ** 9)
    chars = sum(len(m.get("content") or "")
                for m in measure.agent_requests[2]["messages"]
                if m.get("role") != "system")
    count = chars // 4

    at = _run_growth_patrol(tmp_path, monkeypatch, "at", count)
    seen = "\n".join(endpoint_tool_text(at))
    assert "compacted" not in seen, "a count equal to the trigger must not fire"

    above = _run_growth_patrol(tmp_path, monkeypatch, "above", count - 1)
    seen = "\n".join(endpoint_tool_text(above))
    assert "[compacted by the patroller: first 10 and last 10 of" in seen, (
        "a count above the trigger must fire")


def endpoint_tool_text(endpoint):
    """The tool-result text of every agent request, in order."""
    return [endpoint.tool_results(r) for r in endpoint.agent_requests]


# ------------------------------------------------- push-path self-check (#148)


SCP_REMOTE = "git@example.invalid:you/cluster-wiki.git"


def _bounded_push(monkeypatch, tmp_path):
    """Bound the tail's push over an unresolvable SSH remote: one attempt,
    one second, no backoff — the startup-warning assertions never wait on a
    real ssh timeout."""
    monkeypatch.setattr(patrol, "PUSH_ATTEMPTS", 1)
    monkeypatch.setattr(patrol, "PUSH_TIMEOUT", 1)
    monkeypatch.setattr(patrol, "PUSH_BACKOFF", 0)


def test_startup_push_path_warning_missing_identity_file(
        tmp_path, monkeypatch, capsys):
    """Rule 4e1 (#148): a configured SSH remote whose GIT_SSH_COMMAND names
    a missing identity file prints the startup warning exactly once; the
    patrol still runs and the push still runs per its own bounds — the check
    never disables the push and never blocks the patrol (local-first)."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                report=dict(REPORT,
                                            updated_wiki=wiki_text()))
    monkeypatch.setenv("GIT_SSH_COMMAND",
                       f"ssh -i {tmp_path / 'missing-key'} "
                       "-o StrictHostKeyChecking=accept-new")
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST", raising=False)
    _bounded_push(monkeypatch, tmp_path)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8",
                   wiki_remote=SCP_REMOTE)

    captured = capsys.readouterr()
    warnings = [ln for ln in captured.err.splitlines()
                if "wiki push path unusable" in ln]
    assert len(warnings) == 1, (
        f"the startup push-path warning must print exactly once, got "
        f"{captured.err!r}")
    assert "missing-key" in warnings[0]
    # the push still ran and failed per its own bounds — never disabled
    assert "wiki push attempt 1/1 failed" in captured.err
    # and the patrol completed: the wiki wrote and committed
    assert "e2e wiki marker" in wiki.read_text(encoding="utf-8")
    assert commit_count(wiki.parent) == 1


def test_startup_push_path_warning_unset_command_in_cluster(
        tmp_path, monkeypatch, capsys):
    """Rule 4e1 (#148): the stripped-wiring incident condition — in-cluster
    (KUBERNETES_SERVICE_HOST set), PATROL_WIKI_REMOTE names an SSH remote and
    GIT_SSH_COMMAND is unset: one startup warning names both settings, and
    the patrol still completes (local-first)."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                report=dict(REPORT,
                                            updated_wiki=wiki_text()))
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.96.0.1")
    monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)
    _bounded_push(monkeypatch, tmp_path)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8",
                   wiki_remote=SCP_REMOTE)

    captured = capsys.readouterr()
    warnings = [ln for ln in captured.err.splitlines()
                if "wiki push path unusable" in ln]
    assert len(warnings) == 1, (
        f"expected one startup warning, got {captured.err!r}")
    assert "PATROL_WIKI_REMOTE" in warnings[0]
    assert "GIT_SSH_COMMAND" in warnings[0]
    # local-first: the patrol ran to completion — wiki written and committed
    assert "e2e wiki marker" in wiki.read_text(encoding="utf-8")
    assert commit_count(wiki.parent) == 1


def test_startup_push_path_silent_off_cluster_without_command(
        tmp_path, monkeypatch, capsys):
    """Rule 4e1 (#148): off-cluster, an unset GIT_SSH_COMMAND is legitimate
    (ambient ssh keys) — no startup warning; the patrol runs and only the
    push's own bounds speak."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                report=dict(REPORT,
                                            updated_wiki=wiki_text()))
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST", raising=False)
    monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)
    _bounded_push(monkeypatch, tmp_path)
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8",
                   wiki_remote=SCP_REMOTE)

    captured = capsys.readouterr()
    assert "wiki push path unusable" not in captured.err, (
        "off-cluster, an unset GIT_SSH_COMMAND must not warn (rule 4e1)")
    assert commit_count(wiki.parent) == 1, "the patrol completed (local-first)"


def test_startup_push_path_silent_without_remote(
        tmp_path, monkeypatch, capsys):
    """Rule 4e1 (#148): no PATROL_WIKI_REMOTE, no check — even a broken
    GIT_SSH_COMMAND present in the environment stays silent, so dev and dry
    runs without a remote are never perturbed."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    endpoint = ScriptedEndpoint(turns=NATURAL_TURNS[:1],
                                report=dict(REPORT,
                                            updated_wiki=wiki_text()))
    monkeypatch.setenv("GIT_SSH_COMMAND",
                       f"ssh -i {tmp_path / 'missing-key'}")
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.96.0.1")
    run_patrol_cli(monkeypatch, endpoint, wiki, "--max-steps", "8")

    captured = capsys.readouterr()
    assert "wiki push path unusable" not in captured.err, (
        "no remote means no push-path check (rule 4e1)")
    assert "e2e wiki marker" in wiki.read_text(encoding="utf-8")
    assert commit_count(wiki.parent) == 1


def test_offline_modes_skip_the_push_path_check(
        tmp_path, monkeypatch, capsys):
    """Rule 4e1 (#148): --wiki-stats never runs the push-path check — the
    offline mode branches before the startup config region; stats print and
    the process exits 0 with no warning."""
    wiki = tmp_path / "wiki" / "cluster-wiki.md"
    wiki.parent.mkdir(parents=True)
    wiki.write_text(patrol.WIKI_SEED, encoding="utf-8", newline="\n")
    monkeypatch.setattr(patrol, "WIKI_REMOTE", SCP_REMOTE)
    monkeypatch.setenv("GIT_SSH_COMMAND",
                       f"ssh -i {tmp_path / 'missing-key'}")
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.96.0.1")
    monkeypatch.setattr(sys, "argv",
                        ["patrol.py", "--wiki-stats", "--wiki", str(wiki)])
    patrol.main()

    captured = capsys.readouterr()
    assert "wiki push path unusable" not in captured.err, (
        "the offline stats mode must not run the push-path check (rule 4e1)")
    assert "verification" in captured.out, "stats mode must still print"

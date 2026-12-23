"""Compacted shape-pass input + visible failure timing (#66 spec PR), and
the ceiling-aware retry (#88 spec PR).

Real-cluster soak evidence (v0.2.3, ols-demo-2): the shape pass's input —
the full raw patrol conversation plus the wiki plus the contract — grew
with the wiki until the pass legitimately flirted with the model
gateway's ~900 s request ceiling: one patrol's both attempts 504ed at
~902 s, the next patrol's first attempt too, and `report is None` lost
everything (findings, notifications, wiki write) with only timestamps to
infer the ceiling from. Raising REPORT_TIMEOUT (#49) cannot help while
the *gateway* caps the request.

The contract (reporting-notifications.md rules 6, 7, 7e, 7f; #66):
- every shape-pass invocation carries the COMPACTED conversation (pure
  `compact_messages`, `SHAPE_TOOL_KEEP` 500 chars since #97, 1500 before):
  all messages kept in
  order, tool-result bodies over the cap truncated with a marker, all
  non-tool text — the patrol's final summary included — verbatim;
- every attempt-failure log line carries the attempt's elapsed seconds,
  and an exception's reason passes the pure `classify_exception`
  (OpenAI-style 5xx or a timeout marker -> `gateway failure (...)`);
- a total-failure patrol warns, delivers one FAILURE notification
  (pinned message), and minimal-writes the old wiki (the wiki-repair
  pass is skipped — no findings to merge).

#88's follow-up evidence (v0.3.0): 4 of the last 5 patrols produced no
report, both attempts dying as a 504 at ~902 s — the gateway window, not
a token bound. The contract additions (rules 7f amendment, 7g):
- the attempt-failure line also carries the attempt's token counts —
  `in I out O tokens`, `?` when there is no raw response (an exception);
- a **gateway-failure** retry rebuilds its base from the raw conversation
  at the same `SHAPE_TOOL_KEEP` cap, discards the attempt-1 message list, and
  appends one user message: mode prefix, the pinned ceiling corrective
  (verbatim), `REPORT_CONTRACT`, then the rule-29a size note last;
- non-gateway failures keep today's append-only retry plus the existing
  corrective.

#97's follow-up (the cheap shape becomes the default):
- `SHAPE_TOOL_KEEP` drops 1500 -> 500 and is the ONLY cap:
  `SHAPE_TOOL_KEEP_RETRY` is retired, so a gateway-failure retry rebuilds
  rather than shrinks (there is nothing left to shrink);
- one pinned concision ask (two sentences) joins `REPORT_CONTRACT`, so every
  attempt of every mode carries it;
- the attempt-failure line gains `bound B tokens` (`REPORT_MAX_TOKENS`;
  40000 since #142; 28000 from #101).

#147's follow-up (failure detail on the pre-report failure surfaces,
# reporting-notifications.md rule 7i's amendment): the pure
# `endpoint_error_body` / `failure_detail` matrices and the
# `FAILURE_BODY_CHARS` cap are driven here; the surface wiring (the
# notification, the loop's line, and patrol-engine.md rule 8d's
# exploration line) is driven in test_patrol_deepagents.py.

The pure-function matrices and the shape-pass prompt compaction are
driven here; the total-failure tail wiring (notification + minimal
write) is driven in test_patrol_deepagents.py.

Run: uv run --group dev pytest tests/ -q
"""
import asyncio
import re

import patrol
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage


# ------------------------------------------------------------ constants

def test_shape_tool_keep_constant():
    """Rule 7e (#66, flipped by #97): the compaction cap is a hard-coded
    constant (not env-configurable — the same convention as the rules-8a/8b
    bounds) and, since #97, the only one — 500 characters, the payload the
    #94 soak's successful retries carried."""
    assert patrol.SHAPE_TOOL_KEEP == 500


def test_retry_compaction_cap_is_retired():
    """Rule 7g (#97, flipped from #88's second constant): one cap governs
    every attempt — a second, smaller one would describe a payload no attempt
    sends, because attempt 1 now carries the retry's shape."""
    assert not hasattr(patrol, "SHAPE_TOOL_KEEP_RETRY")


# ------------------------------------------------- compact_messages matrix

def _tool(content):
    return ToolMessage(content=content, tool_call_id="call-1",
                       name="kubectl_readonly")


def _marker(keep, total):
    return (f"[truncated by the patroller: first {keep} of {total} "
            "characters — full text not shown]")


def test_compact_messages_truncates_long_tool_results():
    """Rule 7e: a tool-result body over SHAPE_TOOL_KEEP characters becomes
    its first keep chars plus the marker line — langchain messages and
    plain dicts alike, roles and order preserved."""
    big = "x" * 4000
    msgs = [SystemMessage("system prompt"),
            {"role": "user", "content": "mission"},
            _tool(big),
            {"role": "tool", "content": big},
            AIMessage("FINAL SUMMARY")]
    out = patrol.compact_messages(msgs)
    assert len(out) == 5                       # every message kept, in order
    assert out[0].content == "system prompt"   # non-tool messages verbatim
    assert out[1]["content"] == "mission"
    expected = big[:500] + "\n" + _marker(500, 4000)
    assert out[2].content == expected          # langchain ToolMessage
    assert out[3]["content"] == expected       # dict form, same rule
    assert out[4].content == "FINAL SUMMARY"   # the final summary survives
    # pure: the input list is never mutated
    assert msgs[2].content == big
    assert msgs[3]["content"] == big


def test_compact_messages_leaves_short_content_alone():
    """Rule 7e: lossy in exactly one dimension — at-or-under-cap tool
    bodies and every non-tool message pass through unchanged, object
    identity included."""
    tool_ok = _tool("y" * 500)
    msgs = [HumanMessage("mission"), tool_ok, AIMessage("summary")]
    out = patrol.compact_messages(msgs)
    assert out[0] is msgs[0] and out[1] is tool_ok and out[2] is msgs[2]
    assert out[1].content == "y" * 500


def test_compact_messages_keep_chars_is_a_parameter():
    """Rule 7e: the cap parametrizes the pure function (tests are not
    pinned to the constant)."""
    big = "z" * 100
    out = patrol.compact_messages([_tool(big)], keep_chars=10)
    assert out[0].content == "z" * 10 + "\n" + _marker(10, 100)


# --------------------------------------- shape pass carries the compacted form

class _StubShapeModel:
    """A model stub for shape_report: with_structured_output returns a
    structured runnable whose ainvoke serves scripted results and records
    every prompt it received (the compaction assertion surface)."""

    def __init__(self, results):
        self.results = list(results)
        self.prompts = []

    def with_structured_output(self, schema, method=None, include_raw=None):
        stub = self

        class _Structured:
            async def ainvoke(self, msgs):
                stub.prompts.append(list(msgs))
                served = stub.results.pop(0)
                if isinstance(served, Exception):
                    raise served
                return served

        return _Structured()


def _head(findings=(), notifications=()):
    return patrol.ReportHead(findings=list(findings),
                             notifications=list(notifications))


def _chunk(content):
    return patrol.WikiChunk(content=content)


SECTIONS = ["Topology", "Baselines", "Watch-list", "Open questions",
            "Anomaly log"]


def _gate_valid_wiki():
    """A small gate-valid wiki — one chunk on the section plan (#137)."""
    parts = ["---\nwiki_version: 1\ncluster_id: c\npatrol_count: 1\n"
             "last_patrol: null\n---\n\n# Cluster Wiki\n"]
    for name in SECTIONS:
        parts.append(f"\n## {name}\nfiller\n")
    return "".join(parts)


GOOD_WIKI = _gate_valid_wiki()


def _conversation():
    big = "x" * 4000
    return [HumanMessage("mission"),
            _tool(big),
            AIMessage("FINAL SUMMARY: all quiet")]


# Rule 7g's pinned corrective, verbatim (reporting-notifications.md).
CEILING_CORRECTIVE = (
    "Your previous attempt failed at the model gateway's request ceiling — "
    "the request took too long. Return the PatrolReport again, stated without "
    "padding: the FULL updated_wiki unchanged in content, findings at one line "
    "each, no optional prose around the report.")


def test_shape_pass_prompt_is_compacted():
    """Rule 7e: every call of the pass carries the compacted
    conversation — the tool body truncated with its marker, the final
    summary verbatim — and the corrective retry message is appended after
    compaction, untruncated. Rule 7g: a NON-gateway failure keeps exactly
    this append-only retry (the same 500-char base, the generic corrective),
    so the attempt-1 message list is extended, never rebuilt."""
    stub = _StubShapeModel([RuntimeError("nope"), _head(), _chunk(GOOD_WIKI)])
    result = asyncio.run(patrol.shape_report(
        stub, _conversation(), budget_cut=False))
    assert result.updated_wiki == GOOD_WIKI
    assert len(stub.prompts) == 3              # head retry + the chunk
    prompt = stub.prompts[0]
    tool_body = prompt[1].content
    assert tool_body.startswith("x" * 500)
    assert _marker(500, 4000) in tool_body
    assert "x" * 600 not in tool_body            # the tail is gone
    assert "FINAL SUMMARY: all quiet" in prompt[2].content
    # the retry corrective rides after the compacted base, in full
    assert "not a valid PatrolReport" in stub.prompts[1][-1]["content"]
    assert stub.prompts[1][1].content == tool_body  # base unchanged on retry
    # the ceiling-aware leg is NOT taken: the rebuild and the pinned ceiling
    # corrective belong to gateway failures alone (rule 7g)
    assert CEILING_CORRECTIVE not in stub.prompts[1][-1]["content"]
    # the chunk call carries the same compacted base (rule 7e, uniform)
    assert stub.prompts[2][1].content == tool_body


def test_gateway_failure_retry_rebuilds_at_the_same_cap_and_asks_for_brevity():
    """Rule 7g (#88, flipped by #97, per-call since #137): a gateway-failure
    retry discards the attempt-1 message list and rebuilds its base from the
    raw conversation — but at the SAME `SHAPE_TOOL_KEEP` cap as attempt 1,
    because #97 made that cheap shape the default and retired the smaller
    retry cap. It still appends one user message: the mode prefix, the
    pinned ceiling corrective, then `REPORT_CONTRACT`. Since #137 the
    rule-29a size note rides the wiki-chunk calls only (rule 6a) — the
    head's ceiling retry carries no note, and the chunk prompt ends with
    it."""
    wiki = "w" * 5000
    stub = _StubShapeModel([RuntimeError("Error code: 504 - upstream timed out"),
                            _head(), _chunk(GOOD_WIKI)])
    result = asyncio.run(patrol.shape_report(
        stub, _conversation(), budget_cut=False, current_wiki=wiki))
    assert result.updated_wiki == GOOD_WIKI
    assert len(stub.prompts) == 3
    first, retry, chunk = stub.prompts
    assert _marker(500, 4000) in first[1].content    # attempt 1: the only cap
    # attempt 2: the base was rebuilt — nothing of the attempt-1 message list
    # (its appended user message included) survives — at the same cap
    assert len(retry) == len(first) == 4             # 3 base + 1 appended
    assert retry[1].content.startswith("x" * 500)
    assert _marker(500, 4000) in retry[1].content
    assert retry[1].content == first[1].content      # no further shrink left
    assert "x" * 600 not in retry[1].content
    assert "FINAL SUMMARY: all quiet" in retry[2].content  # non-tool verbatim
    prompt = retry[-1]["content"]
    assert prompt.count(CEILING_CORRECTIVE) == 1
    assert "not a valid PatrolReport" not in prompt   # not the generic one
    # the #97 rewording replaces the old ask, it does not sit beside it: the
    # pre-#97 text asked for "the shortest valid updated_wiki", which
    # contradicts rule 5's completeness clause
    assert "shortest valid updated_wiki" not in prompt
    # the order the rule pins: prefix, corrective, contract
    assert prompt.index("You are the REPORTING PASS") < prompt.index(CEILING_CORRECTIVE)
    assert prompt.index(CEILING_CORRECTIVE) < prompt.index(patrol.REPORT_CONTRACT)
    # rule 6a (#137): the note rides the chunk call, not the head
    assert "Current wiki size:" not in prompt
    chunk_prompt = chunk[-1]["content"]
    note = patrol.wiki_size_note(wiki)
    assert note
    assert chunk_prompt.endswith("\n\n" + note)
    assert chunk_prompt.count("Current wiki size:") == 1


def test_gateway_failure_retry_applies_in_repair_and_wiki_repair_modes():
    """Rule 7g: every call's internal retry is ceiling-aware — the
    validation-repair and wiki-repair chunk calls rebuild their base too,
    and neither mode appends a size note (rule 29a; the wiki-repair mode
    never did, and the repair chunks measure their own wiki in play)."""
    gateway = RuntimeError("Error code: 504 - upstream timed out")
    stub = _StubShapeModel([gateway, _chunk(GOOD_WIKI)])
    result = asyncio.run(patrol.shape_report(
        stub, _conversation(), budget_cut=False,
        repair=(GOOD_WIKI, ["error one"])))
    assert result.updated_wiki == GOOD_WIKI
    retry = stub.prompts[1]
    assert _marker(500, 4000) in retry[1].content
    assert CEILING_CORRECTIVE in retry[-1]["content"]
    assert patrol.REPORT_CONTRACT in retry[-1]["content"]
    # every mode's retry re-states the contract, so it carries the #97 ask too
    assert CONCISION_ASK in retry[-1]["content"]
    # the mode's own framing is re-stated too — the rejected wiki's
    # designated sections ride
    assert "## Topology" in retry[-1]["content"]

    stub = _StubShapeModel([gateway, _chunk(GOOD_WIKI)])
    result = asyncio.run(patrol.shape_report(
        stub, _conversation(), budget_cut=False,
        wiki_repair=(GOOD_WIKI, [], [])))
    assert result.updated_wiki == GOOD_WIKI
    retry = stub.prompts[1]
    assert _marker(500, 4000) in retry[1].content
    assert CEILING_CORRECTIVE in retry[-1]["content"]
    assert CONCISION_ASK in retry[-1]["content"]
    assert "## Topology" in retry[-1]["content"]  # the wiki-repair ask survives
    assert "Current wiki size:" not in retry[-1]["content"]


def test_repair_and_wiki_repair_modes_are_compacted_too():
    """Rule 7e: compaction is uniform — every call of every mode (the
    rule-7a repair pass and the rule-7d wiki-repair pass) receives the
    same compacted conversation."""
    conversation = _conversation()
    stub = _StubShapeModel([_chunk(GOOD_WIKI)])
    result = asyncio.run(patrol.shape_report(
        stub, conversation, budget_cut=False,
        repair=(GOOD_WIKI, ["error one"])))
    assert result.updated_wiki == GOOD_WIKI
    assert _marker(500, 4000) in stub.prompts[0][1].content
    assert "x" * 600 not in stub.prompts[0][1].content

    stub = _StubShapeModel([_chunk(GOOD_WIKI)])
    result = asyncio.run(patrol.shape_report(
        stub, conversation, budget_cut=False,
        wiki_repair=(GOOD_WIKI, [], [])))
    assert result.updated_wiki == GOOD_WIKI
    assert _marker(500, 4000) in stub.prompts[0][1].content


# ------------------------------------------------ classify_exception matrix

def test_classify_exception_matrix():
    """Rule 7f: the pure classifier — an OpenAI-style 5xx status or a
    timeout marker becomes `gateway failure (...)`; anything else (4xx,
    plain errors) keeps the exception's own string."""
    classify = patrol.classify_exception
    # the #66 evidence, verbatim shape
    assert classify(RuntimeError("Error code: 504 - upstream timed out")) == \
        "gateway failure (Error code: 504 - upstream timed out)"
    assert classify(RuntimeError("Error code: 503")) == \
        "gateway failure (Error code: 503)"
    # timeout markers, case-insensitive
    assert classify(TimeoutError("Request timed out.")) == \
        "gateway failure (Request timed out.)"
    assert classify(RuntimeError("Connection timeout after 900s")) == \
        "gateway failure (Connection timeout after 900s)"
    # 4xx and plain errors keep their own string
    assert classify(RuntimeError("Error code: 429 - rate limited")) == \
        "Error code: 429 - rate limited"
    assert classify(ValueError("boom")) == "boom"


# ------------------------------------------- failure detail matrix (#147)

class _FakeResponse:
    def __init__(self, text):
        self.text = text


def test_failure_body_chars_constant():
    """Rule 7i's #147 amendment: the body cap is hard-coded at 300
    characters, like the rules-8a/8b bounds — not env-configurable."""
    assert patrol.FAILURE_BODY_CHARS == 300


def test_endpoint_error_body_matrix():
    """Rule 7i's #147 amendment: the pure body extractor — duck-typed over
    the SDK's `body`/`response` attributes (the SDK's exception types are
    not importable guarantees, same as classify_exception), walking the
    `__cause__` chain, first non-empty candidate wins, whitespace
    collapsed, capped at FAILURE_BODY_CHARS."""
    body = patrol.endpoint_error_body
    # the flattened shape this SDK's APIStatusError carries: body is the
    # error object itself (no "error" wrapper) — message at the top level
    e = RuntimeError("Error code: 401")
    e.body = {"message": "invalid api key", "code": "invalid_api_key"}
    assert body(e) == "invalid api key"
    # the wrapped shape: {"error": {"message": ...}}
    e = RuntimeError("Error code: 401")
    e.body = {"error": {"message": "invalid api key"}}
    assert body(e) == "invalid api key"
    # error as a plain string
    e = RuntimeError("Error code: 429")
    e.body = {"error": "quota exceeded"}
    assert body(e) == "quota exceeded"
    # body as a bare string (older SDKs, non-JSON bodies)
    e = RuntimeError("Error code: 401")
    e.body = "invalid api key"
    assert body(e) == "invalid api key"
    # a dict body with no usable field falls through to response.text
    e = RuntimeError("Error code: 401")
    e.body = {"oops": "no message"}
    e.response = _FakeResponse('{"oops":"no message"}')
    assert body(e) == '{"oops":"no message"}'
    # response.text alone
    e = RuntimeError("Error code: 401")
    e.response = _FakeResponse("invalid api key")
    assert body(e) == "invalid api key"
    # the __cause__ walk: a wrapped SDK exception under a higher layer
    e = RuntimeError("agent step failed")
    cause = RuntimeError("Error code: 401")
    cause.body = {"message": "invalid api key"}
    e.__cause__ = cause
    assert body(e) == "invalid api key"
    # whitespace is collapsed: one line, single spaces
    e = RuntimeError("Error code: 401")
    e.body = "invalid\n  api\t key\nquota exceeded"
    assert body(e) == "invalid api key quota exceeded"
    # whitespace-only body reads as absent
    e = RuntimeError("Error code: 401")
    e.body = "   \n  "
    assert body(e) == ""
    # nothing anywhere, or unusable attribute types: empty string, never a
    # raise
    assert body(RuntimeError("boom")) == ""
    e = RuntimeError("boom")
    e.body = 42                      # non-dict, non-string body
    e.response = object()            # no .text
    assert body(e) == ""


def test_endpoint_error_body_cap():
    """Rule 7i's #147 amendment: the extracted body is capped at
    FAILURE_BODY_CHARS, the marker naming the dropped character count —
    a multi-line gateway body never becomes a multi-line log line."""
    e = RuntimeError("Error code: 401")
    e.body = "x" * 400
    assert patrol.endpoint_error_body(e) == "x" * 300 + " [... 100 more characters]"
    long_multi = ("line\n" * 100).strip()   # collapses to 499 characters
    e = RuntimeError("Error code: 401")
    e.body = long_multi
    collapsed = " ".join(long_multi.split())
    assert patrol.endpoint_error_body(e) == \
        collapsed[:300] + f" [... {len(collapsed) - 300} more characters]"


def test_failure_detail_matrix():
    """Rule 7i's #147 amendment: the detail composes `str(exc)`, ` — `, and
    the body — only when the body is absent from the string — and collapses
    whitespace, so the detail is always one line. It never raises."""
    detail = patrol.failure_detail
    # the production shape the issue observed: str carries no body, so the
    # body is appended — the six-day 401 outage would have read its cause
    # off this one line
    e = RuntimeError("Error code: 401")
    e.body = "invalid api key"
    assert detail(e) == "Error code: 401 — invalid api key"
    # no body anywhere: the string alone
    assert detail(RuntimeError("boom")) == "boom"
    # body already inside the string (this SDK embeds the JSON body in
    # str(exc)): no duplication — the string IS the detail
    e = RuntimeError("Error code: 401 - {'error': {'message': 'invalid api key'}}")
    e.body = {"message": "invalid api key"}
    assert detail(e) == str(e)
    # whitespace collapse applies to the whole detail, string included
    e = RuntimeError("Error code: 401\n")
    e.body = "invalid\napi key"
    assert detail(e) == "Error code: 401 — invalid api key"
    # never raises on odd inputs
    e = RuntimeError()
    e.body = None
    assert detail(e) == ""


def test_failure_line_carries_elapsed_and_gateway_reason(capsys):
    """Rule 7f: the attempt-failure log line carries the attempt's elapsed
    seconds and the classified gateway reason — the ceiling is measurable
    from pod logs. Rule 7f's #88 amendment: it also carries the attempt's
    token counts, `?` on the exception leg (there is no raw response); #97
    adds the completion bound the attempt ran under (40000 since #142), so a
    tail is comparable across image versions."""
    stub = _StubShapeModel([RuntimeError("Error code: 504 - upstream timed out"),
                            RuntimeError("Error code: 504 - upstream timed out")])
    result = asyncio.run(patrol.shape_report(
        stub, [HumanMessage("mission")], budget_cut=False))
    assert result is None                        # nothing parsed, twice
    err = capsys.readouterr().err
    assert re.search(r"attempt 1 failed \(gateway failure "
                     r"\(Error code: 504 - upstream timed out\), took \d+ s, "
                     r"in \? out \? tokens, bound 40000 tokens\)", err)
    assert re.search(r"attempt 2 failed \(gateway failure "
                     r"\(Error code: 504 - upstream timed out\), took \d+ s, "
                     r"in \? out \? tokens, bound 40000 tokens\)", err)


# ------------------------------------------ the cheap first attempt (#97)

CONCISION_ASK = (
    "Be concise: one line per finding with a short evidence citation, and no "
    "optional prose padding around the report — the wiki keeps its own section "
    "and entry prose. Brevity governs how you say it, never what you include: "
    "every finding, notification, and the FULL updated_wiki are still required.")


def test_report_contract_carries_the_concision_ask():
    """Rule 5 (#97): the pinned concision wording lives in REPORT_CONTRACT,
    verbatim — so the rule-7g retry, which re-states the contract, cannot
    carry a different ask than the attempt that follows it. Its wiki clause
    is pinned too: the ask may never read as a licence to strip the wiki's
    free prose (wiki-memory.md rules 13, 29b)."""
    assert CONCISION_ASK in patrol.REPORT_CONTRACT
    assert "the wiki keeps its own section and entry prose" in patrol.REPORT_CONTRACT


def test_every_attempt_of_every_mode_carries_the_concision_ask():
    """Rule 5 (#97): the ask reaches the model on the first attempt of the
    report, validation-repair, and wiki-repair modes, and again on the
    gateway-failure retry (contract re-stated after the corrective)."""
    for kwargs in ({}, {"repair": (GOOD_WIKI, ["error one"])},
                   {"wiki_repair": (GOOD_WIKI, [], [])}):
        stub = _StubShapeModel([_head(), _chunk(GOOD_WIKI)])
        asyncio.run(patrol.shape_report(
            stub, _conversation(), budget_cut=False, **kwargs))
        assert CONCISION_ASK in stub.prompts[0][-1]["content"], kwargs

    stub = _StubShapeModel([RuntimeError("Error code: 504 - upstream timed out"),
                            _head(), _chunk(GOOD_WIKI)])
    asyncio.run(patrol.shape_report(stub, _conversation(), budget_cut=False))
    retry_prompt = stub.prompts[1][-1]["content"]
    assert CONCISION_ASK in retry_prompt
    assert retry_prompt.index(CEILING_CORRECTIVE) < retry_prompt.index(CONCISION_ASK)

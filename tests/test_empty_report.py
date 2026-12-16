"""Empty PatrolReport — the wiki-required contract and its classification
(#51 spec PR; flipped to the chunked pass by #137).

Real-cluster validation caught the failure twice: a local patrol
delivered 8 findings but omitted `updated_wiki` (the field's lenient
default parsed it to ""); an in-cluster patrol returned a valid
PatrolReport with zero findings and an empty wiki after a 59-tool-call
exploration — 508k input tokens, no write, no commit, no output line.
The process could not distinguish "the model chose not to update
anything" from "the model failed to emit what it meant to".

The contract (reporting-notifications.md rules 5 + 7b, ADR 0019): the
report contract requires `updated_wiki` on every report ("nothing
changed" is expressed by returning the wiki unchanged, never by omitting
it); a parsed result with an empty `updated_wiki` is a failed reporting
attempt — one retry with a corrective message naming the empty wiki; a
still-empty retry delivers its findings, writes nothing, and warns on
stderr. The pydantic field keeps its lenient default (the parser never
enforces — findings survive a wiki-omitting parse).

Since #137 the pass emits chunked (rules 6a/7j): the classification
generalizes to the wiki-chunk call — a parsed chunk with empty `content`
is the failed attempt, its reason keeps rule 7b's `empty wiki` wording
(qualified by rule 7h at the bound), and a chunk sequence that never
completes arrives at the tail as an empty `updated_wiki`, so the warning
and the wiki-repair net behind it are unchanged. Driven here against
`shape_report` with a stub structured model serving the head and chunk
calls; the wiring-level e2e lives in test_patrol_deepagents.py. The
empty-result reason classification (#63, rule 7c) is also driven here:
the pure classifier matrix over fake raw responses, and the per-call
attempt-failure log lines carrying the classified reason plus (#88,
rule 7f) the attempt's token counts and (#97) the completion bound it
ran under — flipped to 28000 by #101, retuned to 40000 by #142.

The bound-truncation qualifier (#106, rule 7h) is driven here too: the
parsed-empty-chunk reason names the truncation (`empty wiki (truncated at
max_tokens)`) when the attempt reached its completion bound on rule 7c's
owned predicate, in every mode of the pass — with the retry, corrective,
findings-preserving return, and unqualified under-bound wording pinned as
unchanged.

Run: uv run --group dev pytest tests/ -q
"""
import asyncio
import re

import patrol
from langchain_core.messages import AIMessage


# ------------------------------------------------------ contract pins

# Rule 5's #85 narrowing of the #51 copy-verbatim ask, verbatim
# (reporting-notifications.md rule 5; wiki-memory.md rule 29b).
NO_HISTORY_COPY_CLAUSE = (
    "copy unchanged sections verbatim except that patrol-history prose is "
    "never carried forward."
)


def test_report_contract_requires_the_wiki():
    """Rule 5 (#51): the report contract demands the full wiki on every
    report and states an empty updated_wiki is never a valid answer.
    Rule 5's #85 narrowing: the copy-verbatim ask carries the
    patrol-history exception, so a no-change patrol cannot be read as a
    licence to reproduce a History: list (wiki-memory.md rule 29b)."""
    contract = patrol.REPORT_CONTRACT
    assert "updated_wiki is required on every report" in contract
    assert NO_HISTORY_COPY_CLAUSE in " ".join(contract.split())
    assert "copy unchanged sections verbatim." not in contract, (
        "the unqualified copy-verbatim ask is superseded by the #85"
        " exception — it contradicted \"never write patrol-history prose\"")
    assert "An empty updated_wiki is never a valid answer" in contract


# ------------------------------------------------- shape-pass matrix

class _StubShapeModel:
    """A model stub for the chunked shape pass (#137): with_structured_output
    returns a structured runnable whose ainvoke serves scripted results (an
    entry may be an exception, raised) and records every prompt it received.
    It accepts (and records) the include_raw kwarg of #63 — the pass's
    observability seam. A served dict with a "parsed" key is an
    include_raw envelope; anything else is a directly-parsed result."""

    def __init__(self, results):
        self.results = list(results)
        self.prompts = []
        self.include_raw = []

    def with_structured_output(self, schema, method=None, include_raw=None):
        stub = self
        stub.include_raw.append(include_raw)

        class _Structured:
            async def ainvoke(self, msgs):
                stub.prompts.append(list(msgs))
                served = stub.results.pop(0)
                if isinstance(served, Exception):
                    raise served
                return served

        return _Structured()


SECTIONS = ["Topology", "Baselines", "Watch-list", "Open questions",
            "Anomaly log"]


def _wiki():
    """A small valid-shaped wiki — one chunk on the section plan."""
    parts = ["---\nwiki_version: 1\ncluster_id: c\npatrol_count: 1\n"
             "last_patrol: null\n---\n\n# Cluster Wiki\n"]
    for name in SECTIONS:
        parts.append(f"\n## {name}\nfiller\n")
    return "".join(parts)


GOOD_WIKI = _wiki()


def _finding(summary="worker-1 NotReady"):
    return {"severity": "warn", "summary": summary, "evidence": ""}


def _head(findings=(), notifications=()):
    return patrol.ReportHead(findings=list(findings),
                             notifications=list(notifications))


def _chunk(content):
    return patrol.WikiChunk(content=content)


def _shape(stub):
    return asyncio.run(patrol.shape_report(
        stub, [{"role": "user", "content": "patrol transcript"}], budget_cut=False))


def test_zero_findings_head_never_retries():
    """Rule 7b's keying guard, chunked (#137): the classification keys on
    the wiki content alone — a head with zero findings is a legal outcome
    (a clean cluster) and never triggers a retry; a good chunk completes
    the pass in its two calls."""
    stub = _StubShapeModel([_head(), _chunk(GOOD_WIKI)])
    result = _shape(stub)
    assert result.updated_wiki == GOOD_WIKI
    assert result.findings == []
    assert len(stub.prompts) == 2


def test_head_parse_failure_keeps_the_generic_retry_message():
    """Rule 7 (unchanged by #51, per-call since #137): an exception or None
    head result keeps the generic corrective message and the one-retry
    bound; a good retry recovers and the pass continues to the chunks."""
    stub = _StubShapeModel([RuntimeError("endpoint hung"), _head(),
                            _chunk(GOOD_WIKI)])
    result = _shape(stub)
    assert result.updated_wiki == GOOD_WIKI
    assert len(stub.prompts) == 3
    assert "not a valid PatrolReport" in stub.prompts[1][-1]["content"]


def test_empty_chunk_is_retried_with_named_corrective():
    """Rule 7b via rule 7j (#137): an empty-content chunk is a failed
    attempt — one retry whose corrective message names the empty chunk;
    a good retry recovers. The corrective is distinct from rule 7's
    generic one."""
    stub = _StubShapeModel([_head(), _chunk(""), _chunk(GOOD_WIKI)])
    result = _shape(stub)
    assert result.updated_wiki == GOOD_WIKI
    assert len(stub.prompts) == 3
    corrective = stub.prompts[2][-1]["content"]
    assert "not a valid PatrolReport" not in corrective  # distinct from rule 7's
    assert "Your wiki chunk parsed, but its content was empty. Return the " \
           "full markdown for the designated sections of updated_wiki " \
           "now." in " ".join(corrective.split())


def test_double_empty_chunk_returns_findings_with_empty_wiki():
    """Rule 7b via rule 7j (#137): a still-empty chunk retry is not
    discarded wholesale — the head's findings and notifications return
    with an empty `updated_wiki`, so the caller warns, keeps the old
    wiki, and runs the wiki-repair net. A half-assembled wiki is never
    written."""
    stub = _StubShapeModel([_head([_finding()], ["[W-1] notify"]),
                            _chunk(""), _chunk("")])
    result = _shape(stub)
    assert result is not None
    assert result.updated_wiki == ""
    assert len(result.findings) == 1
    assert result.notifications == ["[W-1] notify"]
    assert len(stub.prompts) == 3


def test_empty_chunk_then_exception_returns_the_findings():
    """Rule 7b's composition rule, chunked (#137): an empty-chunk attempt
    followed by an exception still delivers the head's findings — the
    chunk sequence ends either way, and the wiki stays empty (the
    rule-7b family), never half-assembled."""
    stub = _StubShapeModel([_head([_finding()]), _chunk(""),
                            RuntimeError("endpoint hung")])
    result = _shape(stub)
    assert result is not None
    assert result.updated_wiki == ""
    assert len(result.findings) == 1
    assert len(stub.prompts) == 3


# --------------------------------------- empty-result reasons (#63, rule 7c)

def _raw(finish_reason, output_tokens):
    """A fake raw model response in langchain's message shape: the finish
    reason lives in response_metadata, the completion-token count (reasoning
    included) in usage_metadata's output_tokens."""
    return AIMessage(
        content="",
        response_metadata={"finish_reason": finish_reason},
        usage_metadata={"input_tokens": 43_500, "output_tokens": output_tokens,
                        "total_tokens": 43_500 + output_tokens},
    )


def _envelope(raw, parsed=None, parsing_error=None):
    """An include_raw structured-output envelope: the pass observes the raw
    response alongside the (missing) parse."""
    return {"raw": raw, "parsed": parsed, "parsing_error": parsing_error}


def test_classify_empty_result_matrix():
    """Rule 7c: the pure classifier over the raw response — truncated at
    max_tokens (finish_reason 'length', or the completion-token count
    reached the bound) vs no tool call (everything else). The default bound
    is the reporting one, 40000 since #142 (28000 from #101)."""
    classify = patrol.classify_empty_result
    # The #63 root cause, verbatim shape: all tokens spent reasoning.
    assert classify(_raw("length", 16_000)) == \
        "empty result (truncated at max_tokens)"
    # Tokens at the bound even with a non-length finish reason (the
    # bound in force is the parameter, here the exploration one).
    assert classify(_raw("stop", 16_000), max_tokens=16_000) == \
        "empty result (truncated at max_tokens)"
    # Under the bound, finished, no tool call emitted.
    assert classify(_raw("stop", 200)) == "empty result (no tool call)"
    # The bound is a parameter — the reporting bound (40000, #142) is the
    # default.
    assert classify(_raw("stop", 40_000)) == \
        "empty result (truncated at max_tokens)"
    assert classify(_raw("stop", 40_000), max_tokens=128_000) == \
        "empty result (no tool call)"
    # Just under the retuned default is a *completed* response — the pin that
    # makes the default bound discriminating (39000 sits above the old 28000
    # and below the 40000 the #142 retune sets).
    assert classify(_raw("stop", 39_000)) == "empty result (no tool call)"
    # The #63 floor is a regression guard, not a magic number: a ~20k
    # completion — #63's observed successful report — is comfortably UNDER
    # the #97/#101 bound, so reasoning exhaustion cannot return.
    assert classify(_raw("stop", 20_000)) == "empty result (no tool call)"
    # Missing/garbled metadata defaults to no-tool-call, never crashes.
    assert classify(AIMessage(content="")) == "empty result (no tool call)"


def test_head_classifies_the_empty_result_reason(capsys):
    """Rule 7c, chunked (#137): a None parse invoked with include_raw=True —
    the head call's attempt-failure log line names the cause, on every
    attempt, and the pass still returns None only when nothing parsed.
    Rule 7f's #88 amendment: the line also carries the raw response's token
    counts; #97 adds the completion bound; #137 labels the call
    `report head`."""
    stub = _StubShapeModel([_envelope(_raw("length", 40_000)),
                            _envelope(_raw("stop", 100))])
    result = _shape(stub)
    assert result is None                      # nothing parsed, twice
    assert len(stub.prompts) == 2              # the one-retry bound holds
    assert stub.include_raw == [True, True]    # invoked with the raw envelope
    err = capsys.readouterr().err
    # #66 (rule 7f) flipped the pin to the elapsed suffix; #88 adds the
    # attempt's input/output token counts from the raw response; #97 adds the
    # bound the attempt ran under (40000 since #142); #137 adds the call label
    assert re.search(r"reporting pass report head attempt 1 failed "
                     r"\(empty result \(truncated at max_tokens\)"
                     r", took \d+ s, in 43500 out 40000 tokens, "
                     r"bound 40000 tokens\)", err)
    assert re.search(r"reporting pass report head attempt 2 failed "
                     r"\(empty result \(no tool call\)"
                     r", took \d+ s, in 43500 out 100 tokens, "
                     r"bound 40000 tokens\)", err)


def test_parsing_error_keeps_its_message(capsys):
    """Rule 7c: a parsing error reported in the envelope (rather than
    raised) is treated as the exception it replaces — its message is the
    reason, not a classified guess. The envelope still carries the raw
    response, so rule 7f's token counts are real, not `?` — and #97's
    amendment puts the completion bound on every attempt-failure line."""
    stub = _StubShapeModel([
        _envelope(_raw("stop", 100), parsing_error=ValueError("bad tool args"),
                  ),
        _head(), _chunk(GOOD_WIKI)])
    result = _shape(stub)
    assert result.updated_wiki == GOOD_WIKI
    err = capsys.readouterr().err
    assert re.search(r"report head attempt 1 failed \(bad tool args, "
                     r"took \d+ s, "
                     r"in 43500 out 100 tokens, bound 40000 tokens\)", err)


# ------------------------------------------- wiki-repair mode (rule 7d, #60)

# Rule 7d's #85 amendment (wiki-memory.md rule 29b), verbatim: the minimal
# merge drops patrol-history prose instead of preserving it.
NO_PATROL_HISTORY_MERGE_CLAUSE = (
    "Drop patrol-history prose while merging: no per-patrol headline log, no "
    'History: list, no "as of patrol #N" chronology — git history is the '
    "record."
)


def test_wiki_repair_mode_carries_old_wiki_and_findings():
    """Rule 7d (#60, chunked by #137): the wiki-repair chunk prompt states
    the reporting pass could not emit the wiki, carries the old wiki's
    designated sections and the observed findings/notifications, and asks
    for a minimal merge. Rule 7d's #85 amendment: the minimal merge drops
    patrol-history prose rather than preserving it — wiki-memory.md rule
    29b wins over "everything else preserved"."""
    stub = _StubShapeModel([_chunk(GOOD_WIKI)])
    result = asyncio.run(patrol.shape_report(
        stub, [{"role": "user", "content": "patrol transcript"}], budget_cut=False,
        wiki_repair=(GOOD_WIKI, ["finding one"], ["notify one"])))
    assert result.updated_wiki == GOOD_WIKI
    assert len(stub.prompts) == 1
    prompt = stub.prompts[0][-1]["content"]
    assert "## Topology" in prompt, (
        "the wiki-repair chunk prompt carries the old wiki's designated"
        " sections (rule 7d's #137 amendment)")
    assert "finding one" in prompt, "the observed findings must ride (rule 7d)"
    assert "notify one" in prompt, "the observed notifications must ride (rule 7d)"
    assert "minimal" in prompt.lower(), "the ask must be a minimal rewrite (rule 7d)"
    flat = " ".join(prompt.split())
    assert NO_PATROL_HISTORY_MERGE_CLAUSE in flat, (
        "the minimal merge must drop patrol-history prose instead of"
        " preserving it (rule 7d's #85 amendment, wiki-memory.md rule 29b)")
    assert "preserve everything else verbatim" not in flat, (
        "the unqualified preservation ask is superseded: it would carry a"
        " patrol-history HEADLINE log straight back into the wiki")
    # the #51 copy-verbatim ask reaches this prompt through REPORT_CONTRACT,
    # already narrowed by #85 — unchanged content is copied, history prose is not
    assert NO_HISTORY_COPY_CLAUSE in flat, (
        "the wiki-repair prompt must carry the narrowed copy-verbatim ask:"
        " everything else is preserved, patrol-history prose is dropped")
    assert "copy unchanged sections verbatim." not in flat


def test_wiki_repair_mode_empty_chunk_is_retried():
    """Rule 7d: the mode shares the empty-chunk classification — one named
    corrective retry before the caller's fallback applies."""
    stub = _StubShapeModel([_chunk(""), _chunk(GOOD_WIKI)])
    result = asyncio.run(patrol.shape_report(
        stub, [{"role": "user", "content": "patrol transcript"}], budget_cut=False,
        wiki_repair=(GOOD_WIKI, [], [])))
    assert result.updated_wiki == GOOD_WIKI
    assert len(stub.prompts) == 2
    corrective = stub.prompts[1][-1]["content"]
    assert "empty" in corrective.lower()


# ------------------- bound-truncation qualifier on the empty-wiki reason
# ------------------------------------------------- (rule 7h, #106, ADR 0036)

def test_hit_completion_bound_matrix():
    """Rule 7h: one pure predicate decides "reached its completion bound"
    for both reason paths — rule 7c's two signals, no stricter and no
    looser: finish_reason 'length', or the completion count at the bound.
    The bound is a parameter, defaulting to the reporting one (40000,
    #101). A missing raw response is never a truncation."""
    hit = patrol.hit_completion_bound
    assert hit(_raw("length", 100)) is True
    assert hit(_raw("stop", 40_000)) is True
    assert hit(_raw("stop", 39_999)) is False
    # the parameter, not the default, decides
    assert hit(_raw("stop", 16_000), max_tokens=16_000) is True
    assert hit(_raw("stop", 16_000)) is False
    # no raw response / no signal in it: nothing fired, nothing guessed
    assert hit(None) is False
    assert hit(AIMessage(content="")) is False
    # each signal stands alone: 'length' fires with no usage metadata at all
    assert hit(AIMessage(content="",
                         response_metadata={"finish_reason": "length"})) is True


def test_empty_wiki_reason_matrix():
    """Rule 7h: the parsed-empty-wiki reason carries the truncation
    qualifier exactly when the predicate fires, and keeps rule 7b's
    existing wording otherwise — the v0.3.2 soak's attempt 1 (out ==
    bound, reason `empty wiki`) is the shape the qualifier names."""
    reason = patrol.empty_wiki_reason
    truncated = "empty wiki (truncated at max_tokens)"
    # the soak shape: completion count at the bound, finish reason 'stop'
    assert reason(_raw("stop", 40_000)) == truncated
    # rule 7c's other signal, well under the count
    assert reason(_raw("length", 12_000)) == truncated
    # under the bound: the existing unqualified wording, unchanged
    assert reason(_raw("stop", 9_000)) == "empty wiki"
    # just under the retuned default is a completed attempt — the pin that
    # makes the default bound discriminating (39000 sits above the old
    # 28000 and below the 40000 the #142 retune sets)
    assert reason(_raw("stop", 39_000)) == "empty wiki"
    # the bound is a parameter, and it is the caller's
    assert reason(_raw("stop", 16_000), max_tokens=16_000) == truncated
    # no raw response to read (directly-parsed result) or no signal in it
    # (no 'length' finish reason, no usable count): the unqualified reason,
    # never a guess — and 'length' alone is enough, usage metadata or not
    assert reason(None) == "empty wiki"
    assert reason(AIMessage(content="")) == "empty wiki"
    assert reason(AIMessage(content="",
                           response_metadata={"finish_reason": "length"})) == \
        truncated


def test_empty_wiki_reason_agrees_with_the_empty_result_reason():
    """Rule 7h: the two reason paths share one predicate, so they can
    never disagree about what truncation is — the empty-wiki reason is
    qualified exactly when rule 7c's classifier calls the same raw
    response truncated."""
    truncated_result = "empty result (truncated at max_tokens)"
    for raw in (_raw("length", 100), _raw("stop", 40_000), _raw("stop", 39_999),
                _raw("stop", 9_000), _raw("length", 40_000), None,
                AIMessage(content=""),
                AIMessage(content="",
                          response_metadata={"finish_reason": "length"})):
        classified = patrol.classify_empty_result(raw) == truncated_result
        qualified = patrol.empty_wiki_reason(raw) == \
            "empty wiki (truncated at max_tokens)"
        assert classified is qualified, (
            "rule 7c and rule 7h must read one definition of truncation")


def test_truncated_empty_chunk_attempt_line_names_the_truncation(capsys):
    """Rule 7h via rule 7j (#137): a parsed chunk with empty content whose
    attempt reached the completion bound logs `empty wiki (truncated at
    max_tokens)` — the reason is self-diagnosing from pod logs, with rule
    7f's elapsed, token, and bound fields unchanged."""
    stub = _StubShapeModel([_head(),
                            _envelope(_raw("stop", 40_000), parsed=_chunk("")),
                            _chunk(GOOD_WIKI)])
    result = _shape(stub)
    assert result.updated_wiki == GOOD_WIKI
    assert len(stub.prompts) == 3             # rule 7b's one-retry bound
    err = capsys.readouterr().err
    assert re.search(r"reporting pass wiki chunk 1 attempt 1 failed "
                     r"\(empty wiki \(truncated at max_tokens\)"
                     r", took \d+ s, in 43500 out 40000 tokens, "
                     r"bound 40000 tokens\)", err)
    # the retry corrective is rule 7j's, not rule 7g's ceiling rebuild
    corrective = stub.prompts[2][-1]["content"]
    assert "gateway" not in corrective.lower()


def test_under_bound_empty_chunk_line_stays_unqualified(capsys):
    """Rule 7h: an empty chunk whose attempt finished under the bound keeps
    rule 7b's plain `empty wiki` reason — the qualifier is a signal, not
    decoration."""
    stub = _StubShapeModel([_head(),
                            _envelope(_raw("stop", 9_000), parsed=_chunk("")),
                            _chunk(GOOD_WIKI)])
    result = _shape(stub)
    assert result.updated_wiki == GOOD_WIKI
    err = capsys.readouterr().err
    assert re.search(r"reporting pass wiki chunk 1 attempt 1 failed "
                     r"\(empty wiki, took \d+ s, "
                     r"in 43500 out 9000 tokens, bound 40000 tokens\)", err)


def test_truncated_empty_chunk_keeps_the_retry_and_returns_findings(capsys):
    """Rule 7h's composition leg, chunked (#137): a twice-truncated empty
    chunk still retries once, still appends rule 7j's corrective to the
    attempt-1 list (append-only, rule 7g keys on gateway failures alone),
    qualifies both attempt lines — the second through finish_reason
    'length' rather than the count — and ends the sequence in the rule-7b
    family: the head's findings return with an empty wiki, so rule 33's
    total-failure leg cannot fire on this reason."""
    stub = _StubShapeModel([
        _head([_finding()]),
        _envelope(_raw("stop", 40_000), parsed=_chunk("")),
        _envelope(_raw("length", 12_000), parsed=_chunk(""))])
    result = _shape(stub)
    assert result is not None, "findings are never discarded"
    assert result.updated_wiki == ""
    assert len(result.findings) == 1
    assert len(stub.prompts) == 3
    assert stub.prompts[2][0] == {"role": "user", "content": "patrol transcript"}
    err = capsys.readouterr().err
    assert re.search(r"reporting pass wiki chunk 1 attempt 1 failed "
                     r"\(empty wiki \(truncated at max_tokens\)"
                     r", took \d+ s, in 43500 out 40000 tokens, "
                     r"bound 40000 tokens\)", err)
    assert re.search(r"reporting pass wiki chunk 1 attempt 2 failed "
                     r"\(empty wiki \(truncated at max_tokens\)"
                     r", took \d+ s, in 43500 out 12000 tokens, "
                     r"bound 40000 tokens\)", err)


def test_validation_repair_mode_qualifies_a_truncated_empty_chunk(capsys):
    """Rule 7h: the reason is built once for every mode of the pass — the
    rule-7a validation repair qualifies a truncated empty chunk under the
    same rule 7b empty-wiki classification."""
    stub = _StubShapeModel([
        _envelope(_raw("stop", 40_000), parsed=_chunk("")),
        _chunk(GOOD_WIKI)])
    result = asyncio.run(patrol.shape_report(
        stub, [{"role": "user", "content": "patrol transcript"}],
        budget_cut=False, repair=(GOOD_WIKI, ["error one"])))
    assert result.updated_wiki == GOOD_WIKI
    err = capsys.readouterr().err
    assert "empty wiki (truncated at max_tokens)" in err


def test_wiki_repair_mode_qualifies_a_truncated_empty_chunk(capsys):
    """Rule 7h: the rule-7d wiki-repair mode qualifies it too — same
    construction site, no per-mode wording."""
    stub = _StubShapeModel([
        _envelope(_raw("stop", 40_000), parsed=_chunk("")),
        _chunk(GOOD_WIKI)])
    result = asyncio.run(patrol.shape_report(
        stub, [{"role": "user", "content": "patrol transcript"}], budget_cut=False,
        wiki_repair=(GOOD_WIKI, [], [])))
    assert result.updated_wiki == GOOD_WIKI
    err = capsys.readouterr().err
    assert "empty wiki (truncated at max_tokens)" in err


def test_truncated_empty_chunk_then_exception_qualifies_and_returns(capsys):
    """Rule 7h's composition leg (rule 7b unchanged): a bound-truncated
    empty-chunk attempt followed by an exception still qualifies its own
    line, still returns the head's findings — the wiki stays empty — and
    the exception's reason keeps rule 7f's untouched shape, `?` token
    counts included."""
    stub = _StubShapeModel([
        _head([_finding()]),
        _envelope(_raw("stop", 40_000), parsed=_chunk("")),
        RuntimeError("endpoint hung")])
    result = _shape(stub)
    assert result is not None
    assert result.updated_wiki == ""
    assert len(result.findings) == 1
    assert len(stub.prompts) == 3
    err = capsys.readouterr().err
    assert re.search(r"reporting pass wiki chunk 1 attempt 1 failed "
                     r"\(empty wiki \(truncated at max_tokens\)"
                     r", took \d+ s, in 43500 out 40000 tokens, "
                     r"bound 40000 tokens\)", err)
    assert re.search(r"reporting pass wiki chunk 1 attempt 2 failed "
                     r"\(endpoint hung, took \d+ s, "
                     r"in \? out \? tokens, bound 40000 tokens\)", err)

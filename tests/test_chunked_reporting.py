"""Chunked reporting pass — head + wiki-chunk calls with a per-patrol
completion budget (#137 spec PR).

The v0.4.1 soak on a reasoning model (`glm-5-3`) measured a 13–17k-token
reasoning baseline for the reporting payload: `REPORT_MAX_TOKENS` (40000
since #142; 28000 at the time,
#101) must hold the reasoning tokens AND the whole re-emitted wiki, so any
wiki near the 20,000-character soft budget tips the pass into guaranteed
truncation — and the 504s at ~901 s show the real cap is the gateway's
~900 s request window, not the token bound. Raising the bound alone trades
truncation for a 504 that also burns the retry.

The contract (reporting-notifications.md rules 6a, 7j, 8c; ADR 0045; the
issue's option 1): the pass emits one report across a sequence of
structured-output calls, each inside the existing per-call bounds — a
`ReportHead` call (findings + notifications) then one to three `WikiChunk`
calls over the pure `plan_wiki_chunks` section plan, assembled by the pure
`assemble_wiki` and gated per chunk by the pure `chunk_section_errors`. A
hard-coded `REPORT_PATROL_TOKENS` (100000 since #142; 60000 at the
time) bounds the report pass's total
completion spend; the stop and any twice-failed chunk land in the rule-7b
family (findings deliver, wiki unchanged). The repair modes (rules 7a/7d)
are chunked on the same plan from their own wiki in play and no longer
re-emit findings.

Driven here against the pure functions and `shape_report` directly with a
stub structured model (the same harness shape as `test_empty_report.py`);
the wiring-level e2e lives in `test_patrol_deepagents.py`.

Run: uv run --group dev pytest tests/ -q
"""
import asyncio
import re

import patrol
from langchain_core.messages import AIMessage


# ------------------------------------------------------------- constants

def test_chunked_reporting_constants():
    """Rule 8c (#137, retuned by #142): the per-patrol completion budget
    and the chunk bounds, as specced hard-coded constants."""
    assert patrol.REPORT_PATROL_TOKENS == 100000
    assert patrol.REPORT_CHUNK_CHARS == 10000
    assert patrol.REPORT_WIKI_CHUNKS == 3


def test_patrol_budget_guards():
    """Rule 8c's inequality guards: two full-bound calls fit inside the
    patrol budget, the pass stays inside its 2-4-call window, and a chunk
    never asks for a whole budget-sized wiki while a budget-sized wiki
    still plans near two chunks."""
    assert 2 * patrol.REPORT_MAX_TOKENS <= patrol.REPORT_PATROL_TOKENS
    assert patrol.REPORT_PATROL_TOKENS <= 4 * patrol.REPORT_MAX_TOKENS
    assert patrol.REPORT_CHUNK_CHARS < patrol.WIKI_CHAR_BUDGET
    assert 2 * patrol.REPORT_CHUNK_CHARS >= patrol.WIKI_CHAR_BUDGET


def test_model_facing_schemas():
    """Rule 6a (#137): the two model-facing schemas — the head carries the
    findings and notifications only; the chunk carries one content field.
    The patrol-level PatrolReport (rule 1) is unchanged: the process
    assembles it."""
    assert set(patrol.ReportHead.model_fields) == {"findings", "notifications"}
    assert set(patrol.WikiChunk.model_fields) == {"content"}
    assert set(patrol.PatrolReport.model_fields) == {
        "findings", "notifications", "updated_wiki"}


# ------------------------------------------------------- the section plan

SECTIONS = ["Topology", "Baselines", "Watch-list", "Open questions",
            "Anomaly log"]


def _wiki(sizes: dict[str, int]) -> str:
    """A wiki whose canonical sections carry `sizes` filler characters."""
    parts = ["---\nwiki_version: 1\ncluster_id: c\npatrol_count: 1\n"
             "last_patrol: null\n---\n\n# Cluster Wiki\n"]
    for name in SECTIONS:
        n = sizes.get(name, 20)
        parts.append(f"\n## {name}\n" + "x" * n + "\n")
    return "".join(parts)


def test_plan_on_the_seed_is_one_group():
    """Rule 6a: a tiny wiki plans one group — the whole wiki in one chunk
    (plus the head, the pass's two-call happy path on a small wiki)."""
    plan = patrol.plan_wiki_chunks(patrol.WIKI_SEED)
    assert plan == [SECTIONS]


def test_plan_on_an_empty_wiki_is_one_group():
    """Rule 6a: an empty or missing wiki in play still plans one group of
    all five canonical sections — a fresh deployment emits one chunk."""
    assert patrol.plan_wiki_chunks("") == [SECTIONS]
    assert patrol.plan_wiki_chunks(None) == [SECTIONS]


def test_plan_packs_greedily_in_canonical_order():
    """Rule 6a: greedy packing — sections accumulate in canonical order
    while the group stays at or under the target."""
    # Topology 4000 + Baselines 4000 = 8000 <= 10000; Watch-list 3000 would
    # tip the group over, so it starts the next one.
    plan = patrol.plan_wiki_chunks(
        _wiki({"Topology": 4000, "Baselines": 4000, "Watch-list": 3000,
               "Open questions": 10, "Anomaly log": 10}))
    assert plan == [["Topology", "Baselines"],
                    ["Watch-list", "Open questions", "Anomaly log"]]


def test_plan_never_splits_a_section():
    """Rule 6a: a section over the target is never split — it forms its
    own group and the packing continues around it."""
    plan = patrol.plan_wiki_chunks(
        _wiki({"Topology": 10, "Baselines": 30000, "Watch-list": 10,
               "Open questions": 10, "Anomaly log": 10}))
    assert plan == [["Topology"], ["Baselines"], ["Watch-list", "Open questions",
                                                  "Anomaly log"]]


def test_plan_caps_at_max_chunks():
    """Rule 6a: more groups than `REPORT_WIKI_CHUNKS` merge their overflow
    into the last group — the pass never makes more than three wiki-chunk
    calls, and every canonical section appears exactly once overall."""
    plan = patrol.plan_wiki_chunks(
        _wiki({name: 30000 for name in SECTIONS}))
    assert len(plan) == patrol.REPORT_WIKI_CHUNKS
    flattened = [s for group in plan for s in group]
    assert flattened == SECTIONS


def test_plan_measures_the_wiki_in_play():
    """Rule 6a: the plan is computed from the wiki in play — the same
    planner, different content, different plan."""
    small = patrol.plan_wiki_chunks(_wiki({}))
    big = patrol.plan_wiki_chunks(_wiki({"Topology": 30000, "Baselines": 30000,
                                         "Watch-list": 30000,
                                         "Open questions": 30000,
                                         "Anomaly log": 30000}))
    assert small != big


# ------------------------------------------------- assembly and the gate

def test_assemble_wiki_joins_in_plan_order():
    """Rule 6a: the pure assembly joins the accepted chunks in plan order
    with one blank line between — the assembled wiki is the report's
    updated_wiki."""
    a = "---\nwiki_version: 1\n---\n\n## Topology\nnodes"
    b = "## Anomaly log\n_(empty)_"
    assert patrol.assemble_wiki([a, b]) == a + "\n\n" + b
    assert patrol.assemble_wiki([a]) == a


def test_chunk_section_errors_matrix():
    """Rule 6a's chunk gate: every designated section heading present as
    its exact `## <Name>` line, no other level-2 heading, frontmatter on
    the first chunk — and fence awareness (a `##` line inside a code fence
    is prose, not a heading)."""
    errors = patrol.chunk_section_errors
    ok = "## Topology\nnodes\n\n## Baselines\n_(none)_"
    assert errors(ok, ["Topology", "Baselines"], first=False) == []
    # a designated section heading missing
    assert errors("## Topology\nnodes", ["Topology", "Baselines"],
                  first=False)
    # a foreign level-2 heading
    assert errors("## Topology\nnodes\n\n## Invented\nno", ["Topology"],
                  first=False)
    # the first chunk must carry the frontmatter block
    assert errors("## Topology\nnodes", ["Topology"], first=True)
    assert errors("---\nwiki_version: 1\n---\n\n## Topology\nnodes",
                  ["Topology"], first=True) == []
    # a heading lookalike inside a fence is prose
    fenced = "## Topology\n\n```\n## Invented\n```\n"
    assert errors(fenced, ["Topology"], first=False) == []
    # empty content fails its designated sections
    assert errors("", ["Topology"], first=False)


# --------------------------------------------------- shape-pass wiring

class _StubShapeModel:
    """A model stub for the chunked shape pass: with_structured_output
    returns a structured runnable whose ainvoke serves scripted results
    (an entry may be an exception, raised), records every prompt it
    received, and records the schema each call bound. A served dict with a
    "parsed" key is an include_raw envelope; anything else is a
    directly-parsed result."""

    def __init__(self, results):
        self.results = list(results)
        self.prompts = []
        self.schemas = []

    def with_structured_output(self, schema, method=None, include_raw=None):
        stub = self
        stub.schemas.append(schema)

        class _Structured:
            async def ainvoke(self, msgs):
                stub.prompts.append(list(msgs))
                served = stub.results.pop(0)
                if isinstance(served, Exception):
                    raise served
                return served

        return _Structured()


def _finding(summary="worker-1 NotReady"):
    return {"severity": "warn", "summary": summary, "evidence": ""}


def _head(findings=(), notifications=()):
    return patrol.ReportHead(findings=list(findings),
                             notifications=list(notifications))


def _chunk(content):
    return patrol.WikiChunk(content=content)


def _envelope(parsed, output_tokens):
    """A successful include_raw envelope carrying a completion count — the
    budget's accounting source (rule 8c)."""
    return {"raw": AIMessage(content="",
                             usage_metadata={"input_tokens": 100,
                                             "output_tokens": output_tokens,
                                             "total_tokens": 100 + output_tokens}),
            "parsed": parsed, "parsing_error": None}


GOOD_WIKI = _wiki({})


def test_report_mode_emits_head_then_chunk():
    """Rule 6a: report mode makes the head call first, then the wiki-chunk
    calls over the plan of the wiki in play — one group on a small wiki,
    so two calls. The head prompt carries the contract and no size note;
    the chunk prompt names its designated sections, states the other
    sections come in later calls, and carries the head's findings."""
    stub = _StubShapeModel([_head([_finding()], ["[W-1] notify"]),
                            _chunk(GOOD_WIKI)])
    result = asyncio.run(patrol.shape_report(
        stub, [{"role": "user", "content": "patrol transcript"}],
        budget_cut=False, current_wiki=GOOD_WIKI))
    assert [s.__name__ for s in stub.schemas] == ["ReportHead", "WikiChunk"]
    assert len(stub.prompts) == 2
    head_prompt = stub.prompts[0][-1]["content"]
    chunk_prompt = stub.prompts[1][-1]["content"]
    assert patrol.REPORT_CONTRACT in head_prompt
    chunk_prompt = stub.prompts[1][-1]["content"]
    assert "Topology" in chunk_prompt and "Anomaly log" in chunk_prompt, (
        "the chunk prompt must name its designated sections (rule 6a)")
    assert ("This call returns only the designated sections; the other "
            "sections come in later calls.") in " ".join(chunk_prompt.split()), (
        "the chunk framing clause is pinned verbatim (rule 6a)")
    assert "worker-1 NotReady" in chunk_prompt, (
        "report mode's chunk prompts carry the head's findings (rule 6a)")
    # rule 6a: the size note rides the wiki-chunk calls, not the head
    note = patrol.wiki_size_note(GOOD_WIKI)
    if note:
        assert note in chunk_prompt
        assert chunk_prompt.rstrip().endswith(note), (
            "the size note stays last on the chunk prompt (rule 6a)")
    # the assembled report: findings from the head, wiki from the chunks
    assert result.findings[0].summary == "worker-1 NotReady"
    assert result.notifications == ["[W-1] notify"]
    assert result.updated_wiki == GOOD_WIKI


def test_head_failure_returns_none(capsys):
    """Rule 7j: a head call that fails both attempts ends the pass — None,
    rule 7's total failure. The attempt-failure line labels the call
    `report head`, and rule 8c's spend line still prints on this outcome."""
    stub = _StubShapeModel([RuntimeError("endpoint hung"),
                            RuntimeError("endpoint hung")])
    result = asyncio.run(patrol.shape_report(
        stub, [{"role": "user", "content": "patrol transcript"}],
        budget_cut=False))
    assert result is None
    err = capsys.readouterr().err
    assert re.search(r"reporting pass report head attempt 1 failed "
                     r"\(endpoint hung, took \d+ s, in \? out \? tokens, "
                     r"bound 40000 tokens\)", err)
    assert re.search(r"reporting pass report head attempt 2 failed", err)
    # rule 8c: the spend line prints in every outcome, total failure included
    assert re.search(r"\[patrol\] reporting pass spent 0 completion tokens "
                     r"across 2 calls \(budget 100000\)", err)


def test_empty_chunk_is_retried_with_named_corrective():
    """Rule 7j: a parsed chunk with empty content is the rule-7b family —
    one retry with the named corrective; a good retry recovers."""
    stub = _StubShapeModel([_head(), _chunk(""), _chunk(GOOD_WIKI)])
    result = asyncio.run(patrol.shape_report(
        stub, [{"role": "user", "content": "patrol transcript"}],
        budget_cut=False))
    assert result.updated_wiki == GOOD_WIKI
    assert len(stub.prompts) == 3
    corrective = stub.prompts[2][-1]["content"]
    assert "Your wiki chunk parsed, but its content was empty. Return the " \
           "full markdown for the designated sections of updated_wiki " \
           "now." in " ".join(corrective.split())


def test_double_empty_chunk_returns_findings_with_empty_wiki(capsys):
    """Rule 7j: a chunk that still fails after its retry ends the chunk
    sequence — the head's findings and notifications return with an empty
    updated_wiki (the rule-7b outcome family; a half-assembled wiki is
    never written)."""
    stub = _StubShapeModel([_head([_finding()]), _chunk(""), _chunk("")])
    result = asyncio.run(patrol.shape_report(
        stub, [{"role": "user", "content": "patrol transcript"}],
        budget_cut=False))
    assert result is not None
    assert result.updated_wiki == ""
    assert len(result.findings) == 1
    err = capsys.readouterr().err
    assert re.search(r"reporting pass wiki chunk 1 attempt 1 failed "
                     r"\(empty wiki, took \d+ s", err)
    assert re.search(r"reporting pass wiki chunk 1 attempt 2 failed "
                     r"\(empty wiki, took \d+ s", err)


def test_invalid_chunk_is_a_failed_attempt(capsys):
    """Rule 7j: a parsed chunk with rule-6a gate errors is a failed
    attempt — its reason is `invalid wiki chunk` plus the errors, and its
    corrective names them; a good retry recovers."""
    bad = "## Topology\nnodes\n\n## Invented\nno"     # a foreign section
    stub = _StubShapeModel([_head(), _chunk(bad), _chunk(GOOD_WIKI)])
    result = asyncio.run(patrol.shape_report(
        stub, [{"role": "user", "content": "patrol transcript"}],
        budget_cut=False))
    assert result.updated_wiki == GOOD_WIKI
    err = capsys.readouterr().err
    assert re.search(r"reporting pass wiki chunk 1 attempt 1 failed "
                     r"\(invalid wiki chunk", err)
    corrective = stub.prompts[2][-1]["content"]
    assert "Invented" in corrective, (
        "the corrective must name the chunk's errors (rule 7j)")


def test_repair_mode_is_chunked_and_carries_the_errors():
    """Rule 7a's #137 amendment: the validation-repair pass is chunked on
    the plan of the rejected wiki — no head call, each chunk prompt
    carrying the validation errors and the rejected wiki's designated
    sections. The repair returns the assembled wiki; it no longer
    re-emits findings or notifications."""
    rejected = _wiki({})
    stub = _StubShapeModel([_chunk(GOOD_WIKI)])
    result = asyncio.run(patrol.shape_report(
        stub, [{"role": "user", "content": "patrol transcript"}],
        budget_cut=False, repair=(rejected, ["error one"])))
    assert [s.__name__ for s in stub.schemas] == ["WikiChunk"]
    assert result.updated_wiki == GOOD_WIKI
    assert result.findings == [] and result.notifications == []
    prompt = stub.prompts[0][-1]["content"]
    assert "error one" in prompt
    assert "## Topology" in prompt, (
        "the repair chunk prompt carries the rejected wiki's designated "
        "sections (rule 7a's #137 amendment)")


def test_wiki_repair_mode_is_chunked_and_carries_findings():
    """Rule 7d's #137 amendment: the wiki-repair pass is chunked on the
    plan of the old wiki — each chunk prompt carrying the old wiki's
    designated sections plus the observed findings, asking for the
    minimal merge."""
    old = _wiki({})
    stub = _StubShapeModel([_chunk(GOOD_WIKI)])
    result = asyncio.run(patrol.shape_report(
        stub, [{"role": "user", "content": "patrol transcript"}],
        budget_cut=False, wiki_repair=(old, ["finding one"], ["notify one"])))
    assert [s.__name__ for s in stub.schemas] == ["WikiChunk"]
    assert result.updated_wiki == GOOD_WIKI
    prompt = stub.prompts[0][-1]["content"]
    assert "finding one" in prompt
    assert "## Topology" in prompt, (
        "the wiki-repair chunk prompt carries the old wiki's designated "
        "sections (rule 7d's #137 amendment)")


def test_repair_mode_failure_line_carries_the_mode_label(capsys):
    """Rule 7j: the repair modes append their suffix to the chunk label,
    so a tail reads unambiguously from pod logs."""
    stub = _StubShapeModel([_chunk(""), _chunk("")])
    asyncio.run(patrol.shape_report(
        stub, [{"role": "user", "content": "patrol transcript"}],
        budget_cut=False, repair=(_wiki({}), ["error one"])))
    err = capsys.readouterr().err
    assert "reporting pass wiki chunk 1 (repair) attempt 1 failed" in err

    stub = _StubShapeModel([_chunk(""), _chunk("")])
    asyncio.run(patrol.shape_report(
        stub, [{"role": "user", "content": "patrol transcript"}],
        budget_cut=False, wiki_repair=(_wiki({}), [], [])))
    err = capsys.readouterr().err
    assert "reporting pass wiki chunk 1 (wiki repair) attempt 1 failed" in err


# ------------------------------------------------------- the budget (8c)

def _two_chunk_wiki():
    """A wiki whose plan is two chunks: the first three sections over the
    target, the rest in the second group."""
    return _wiki({"Topology": 6000, "Baselines": 6000, "Watch-list": 10,
                  "Open questions": 10, "Anomaly log": 10})


def test_budget_stop_ends_the_sequence_and_keeps_the_wiki(capsys):
    """Rule 8c: at or above the patrol budget the pass makes no further
    calls — the findings return with an empty updated_wiki (the rule-7b
    family) and the stop is one stderr line, verbatim."""
    wiki = _two_chunk_wiki()
    assert len(patrol.plan_wiki_chunks(wiki)) == 2
    stub = _StubShapeModel([
        _envelope(_head([_finding()]), 99_000),   # head: 99000 spent
        _envelope(_chunk("---\nwiki_version: 1\n---\n\n## Topology\nx"),
                  2_000)])  # chunk 1: 101000 spent
    result = asyncio.run(patrol.shape_report(
        stub, [{"role": "user", "content": "patrol transcript"}],
        budget_cut=False, current_wiki=wiki))
    assert result is not None
    assert result.updated_wiki == ""              # chunk 2 never ran
    assert len(result.findings) == 1
    assert len(stub.prompts) == 2                 # head + chunk 1 only
    err = capsys.readouterr().err
    assert ("[patrol] reporting pass stopped at the patrol completion "
            "budget (100000 tokens)") in err
    assert ("[patrol] reporting pass spent 101000 completion tokens across "
            "2 calls (budget 100000)") in err


def test_spend_line_prints_on_success(capsys):
    """Rule 8c: the spend line prints at pass end in every outcome — a
    clean two-call pass states its spend too, so the budget is measured,
    not inferred."""
    stub = _StubShapeModel([_envelope(_head(), 5_000),
                            _envelope(_chunk(GOOD_WIKI), 4_000)])
    result = asyncio.run(patrol.shape_report(
        stub, [{"role": "user", "content": "patrol transcript"}],
        budget_cut=False))
    assert result.updated_wiki == GOOD_WIKI
    err = capsys.readouterr().err
    assert ("[patrol] reporting pass spent 9000 completion tokens across "
            "2 calls (budget 100000)") in err

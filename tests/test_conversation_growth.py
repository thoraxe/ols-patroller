"""Conversation-growth contract tests (#138).

Real-run evidence (#138): three of six measured patrols exhausted the
500,000-token soft-stop (`patrol-engine.md` rule 8b) on one etcd log
investigation. No single result hit `OUT_CAP`; the accumulated conversation
cost about 22,000 input tokens per turn for about 25 turns. So the sweep was
truncated and the wiki recorded a partial view as current.

The contracts:

- Rule 8c: the process compacts the model-facing exploration request above
  `COMPACT_TRIGGER_TOKENS`; the newest `COMPACT_KEEP_RESULTS` result stays
  whole, up to `COMPACT_MAX_RESULTS` carry a `COMPACT_RESULT_CHARS` head+tail
  excerpt plus a marker, and older ones become a one-line note naming the
  command. The pass is pure and the stored conversation is never changed.
- Rule 3g: the system prompt teaches windowed, never-repeated log pulls.
- Rules 13/13a: the windowed log fixture, and the no-fixture message for a
  flat log pull.

Unit pins live here. The engine wiring (the middleware shaping the model
request while the reporting pass keeps the whole conversation) is the e2e in
`test_patrol_deepagents.py`.

Run: uv run --group dev pytest tests/ -q
"""
import re
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

import patrol


SOURCE = (Path(__file__).resolve().parent.parent / "patrol.py").read_text(
    encoding="utf-8")


# --------------------------------------------------------------- helpers

def exchange(call_id: str, command: str, result: str) -> list:
    """One tool call paired with its result, as the engine stores them."""
    return [
        AIMessage(content="", tool_calls=[{"name": "kubectl_readonly",
                                           "args": {"command": command},
                                           "id": call_id}]),
        ToolMessage(content=result, tool_call_id=call_id, name="kubectl_readonly"),
    ]


def conversation(*results: tuple[str, str]) -> list:
    """A message list built from (command, result) pairs, oldest first."""
    messages: list = [SystemMessage(content="system prompt"),
                      HumanMessage(content="begin your patrol")]
    for i, (command, result) in enumerate(results, start=1):
        messages.extend(exchange(f"call_{i}", command, result))
    return messages


def tool_bodies(messages: list) -> list[str]:
    """The content of every tool result, in order."""
    return [m.content for m in messages if isinstance(m, ToolMessage)]


def marker(bodies: list[str]) -> list[str]:
    return [b for b in bodies if "compacted" in b]


def excerpt_of(body: str) -> str:
    """The excerpted form rule 8c defines: half the cap from each end, around
    the marker line naming both ends and the true total."""
    head = patrol.COMPACT_RESULT_CHARS // 2
    tail = patrol.COMPACT_RESULT_CHARS - head
    return (body[:head] + "\n"
            + f"[compacted by the patroller: first {head} and last {tail} "
              f"of {len(body)} characters kept]\n"
            + body[-tail:])


# --------------------------------------------------------------- constants (rule 8c)

def test_compaction_constants():
    """Rule 8c: the four hard-coded conversation-growth bounds."""
    assert patrol.COMPACT_TRIGGER_TOKENS == 16_000
    assert patrol.COMPACT_KEEP_RESULTS == 1
    assert patrol.COMPACT_RESULT_CHARS == 1_000
    assert patrol.COMPACT_MAX_RESULTS == 10


def test_compaction_constants_have_no_env_wiring():
    """Rule 8c: the bounds are hard-coded literals, never env-configurable
    (the `TOKEN_BUDGET` source-regex precedent in test_cost_control.py)."""
    for name in ("COMPACT_TRIGGER_TOKENS", "COMPACT_KEEP_RESULTS",
                 "COMPACT_RESULT_CHARS", "COMPACT_MAX_RESULTS"):
        assert re.search(rf"^{name}\s*(?::\s*int)?\s*=\s*[\d_]+", SOURCE, re.M), (
            f"{name} must be a hard-coded integer literal (patrol-engine.md rule 8c)")
    assert not re.search(r"os\.environ[^\n]*COMPACT_", SOURCE), (
        "no COMPACT_ bound may read the environment (rule 8c)")


# --------------------------------------------------------------- tier matrix (rule 8c)

def test_the_newest_result_keeps_its_body():
    """Rule 8c: the newest `COMPACT_KEEP_RESULTS` (1) result keeps its full
    body — a single result is never compacted."""
    messages = conversation(("get nodes", "N" * 5_000))
    out = patrol.compact_stale_results(messages)
    assert tool_bodies(out) == ["N" * 5_000]


def test_older_results_are_excerpted_with_a_marker():
    """Rule 8c: every result past the keep window keeps half its cap from each
    end, around the marker naming both ends and the true total."""
    messages = conversation(("get nodes", "N" * 5_000),
                            ("get clusteroperators", "C" * 5_000),
                            ("get namespaces", "S" * 5_000))
    bodies = tool_bodies(patrol.compact_stale_results(messages))
    assert bodies[0] == excerpt_of("N" * 5_000)
    assert bodies[1] == excerpt_of("C" * 5_000)
    assert bodies[2] == "S" * 5_000   # the keep window


def test_the_excerpt_keeps_both_ends_around_the_marker():
    """Rule 8c, ADR 0027: a log result's diagnostic end is its tail, so the
    excerpt keeps both ends — not the head alone."""
    body = "2026-10-16T18:00:00Z start\n" + ("filler line\n" * 2_000) \
        + "ERROR: dial tcp 10.131.0.7:5432: connect: connection refused"
    messages = conversation(("logs -n demo-app demo-6b5c-xyz", body),
                            ("get namespaces", "S" * 5_000))
    excerpt = tool_bodies(patrol.compact_stale_results(messages))[0]
    assert excerpt.startswith("2026-10-16T18:00:00Z start")
    assert excerpt.endswith("connect: connection refused")
    assert "compacted by the patroller" in excerpt
    assert len(excerpt) < len(body)


def test_results_past_the_body_window_become_a_command_note():
    """Rule 8c: at most the newest `COMPACT_MAX_RESULTS` (10) results carry a
    body; older ones become one line naming the command and its length."""
    results = [(f"get pods -n ns{i}", "X" * 5_000) for i in range(12)]
    bodies = tool_bodies(patrol.compact_stale_results(conversation(*results)))
    # oldest results 1-2 fall outside the 10-result body window
    assert bodies[0] == ("[compacted away by the patroller: `get pods -n ns0` "
                         "returned 5000 characters]")
    assert bodies[1] == ("[compacted away by the patroller: `get pods -n ns1` "
                         "returned 5000 characters]")
    # results 3-11 are inside the window but outside the keep window: excerpts
    for body in bodies[2:11]:
        assert body.startswith("X" * (patrol.COMPACT_RESULT_CHARS // 2))
        assert "of 5000 characters kept" in body
    # the newest result keeps its whole body
    assert bodies[11] == "X" * 5_000


def test_short_old_result_is_kept_whole():
    """Rule 8c: a result at or under `COMPACT_RESULT_CHARS` is not excerpted
    and not noted — only the body window tiers touch a result."""
    messages = conversation(("get version", "Client Version: 4.16.0"),
                            ("get namespaces", "S" * 5_000))
    bodies = tool_bodies(patrol.compact_stale_results(messages))
    assert bodies[0] == "Client Version: 4.16.0"
    assert marker(bodies) == []


def test_result_exactly_at_the_cap_passes_unchanged():
    """Rule 8c: the excerpt threshold is strict — a result of exactly
    `COMPACT_RESULT_CHARS` inside the window keeps its whole body."""
    messages = conversation(("get nodes", "N" * patrol.COMPACT_RESULT_CHARS),
                            ("get clusteroperators", "C" * 5_000))
    bodies = tool_bodies(patrol.compact_stale_results(messages))
    assert bodies[0] == "N" * patrol.COMPACT_RESULT_CHARS
    assert marker(bodies) == []


def test_short_result_outside_the_body_window_becomes_a_note():
    """Rule 8c: the body window wins over the short-result pass-through — the
    one result older than the newest `COMPACT_MAX_RESULTS` (10) becomes the
    note whatever its length."""
    results = [("get pods -n ns0", "No resources found.")]
    results += [(f"get pods -n ns{i}", "X" * 5_000) for i in range(1, 11)]
    bodies = tool_bodies(patrol.compact_stale_results(conversation(*results)))
    assert bodies[0] == ("[compacted away by the patroller: `get pods -n ns0` "
                         "returned 19 characters]")
    # the 10th-newest is inside the body window, so it is an excerpt
    assert bodies[1] == excerpt_of("X" * 5_000)


def test_dict_messages_are_supported():
    """Rule 8c: the transform accepts plain dicts as well as langchain
    messages (the rule 7e `compact_messages` precedent)."""
    messages = [
        {"role": "user", "content": "begin your patrol"},
        {"role": "assistant", "content": None},
        {"role": "tool", "tool_call_id": "call_1", "content": "N" * 5_000},
        {"role": "tool", "tool_call_id": "call_2", "content": "C" * 5_000},
        {"role": "tool", "tool_call_id": "call_3", "content": "S" * 5_000},
    ]
    out = patrol.compact_stale_results(messages)
    assert out[0] == messages[0]
    assert out[2]["tool_call_id"] == "call_1"
    assert out[2]["content"] == excerpt_of("N" * 5_000)
    assert out[3]["content"] == excerpt_of("C" * 5_000)
    assert out[4]["content"] == "S" * 5_000


def test_dict_note_falls_back_to_the_tool_name():
    """Rule 8c: a plain-dict result with no paired tool call and no name is
    noted as `tool`, so the note always names something."""
    messages = [{"role": "tool", "content": "Z" * 5_000}]
    for i in range(1, 11):  # push the unnamed dict result past the body window
        messages.extend(exchange(f"call_{i}", f"get pods -n ns{i}", "X" * 5_000))
    out = patrol.compact_stale_results(messages)
    assert out[0]["content"] == ("[compacted away by the patroller: `tool` "
                                 "returned 5000 characters]")


def test_a_read_file_result_is_noted_by_tool_name():
    """Rule 8c: a tool call with no `command` argument (a `read_file` pull)
    is noted by the tool name, so the note always names something."""
    messages = [
        AIMessage(content="", tool_calls=[{"name": "read_file",
                                           "args": {"file_path": "/runbooks.md"},
                                           "id": "call_r"}]),
        ToolMessage(content="R" * 5_000, tool_call_id="call_r", name="read_file"),
    ]
    for i in range(1, 11):  # push the read_file result past the body window
        messages.extend(exchange(f"call_{i}", f"get pods -n ns{i}", "X" * 5_000))
    bodies = tool_bodies(patrol.compact_stale_results(messages))
    assert bodies[0] == ("[compacted away by the patroller: `read_file` returned "
                         "5000 characters]")


def test_dict_assistant_tool_calls_pair_with_a_dict_result():
    """Rule 8c: a plain-dict assistant message pairs with its dict result
    through `tool_calls`, so the note still names the command."""
    messages = [
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "call_1", "type": "function",
             "function": {"name": "kubectl_readonly",
                          "arguments": "{\"command\": \"get nodes\"}"}}]},
        {"role": "tool", "tool_call_id": "call_1", "content": "N" * 5_000},
    ]
    for i in range(2, 12):  # push the first result past the body window
        messages.extend(exchange(f"call_{i}", f"get pods -n ns{i}", "X" * 5_000))
    out = patrol.compact_stale_results(messages)
    assert out[1]["content"] == ("[compacted away by the patroller: `get nodes` "
                                 "returned 5000 characters]")


def test_note_command_precedence_call_name_wins_over_result_name():
    """Rule 8c: the note's `{command}` takes the first existing value, in
    order — the call's `command` argument, the call's tool name, the result
    message's `name`, then `tool`. Here the call is `read_file` while the
    result message is named `kubectl_readonly`: the call's name wins."""
    messages = [
        AIMessage(content="", tool_calls=[{"name": "read_file",
                                           "args": {"file_path": "/runbooks.md"},
                                           "id": "call_r"}]),
        ToolMessage(content="R" * 5_000, tool_call_id="call_r",
                    name="kubectl_readonly"),
    ]
    for i in range(1, 11):  # push the read_file result past the body window
        messages.extend(exchange(f"call_{i}", f"get pods -n ns{i}", "X" * 5_000))
    bodies = tool_bodies(patrol.compact_stale_results(messages))
    assert bodies[0] == ("[compacted away by the patroller: `read_file` returned "
                         "5000 characters]")


def test_unpaired_result_uses_its_own_name():
    """Rule 8c: a result with no paired tool call falls back to its own
    `name` before the bare `tool` label."""
    messages = [ToolMessage(content="Q" * 5_000, tool_call_id="call_q",
                            name="kubectl_readonly")]
    for i in range(1, 11):
        messages.extend(exchange(f"call_{i}", f"get pods -n ns{i}", "X" * 5_000))
    bodies = tool_bodies(patrol.compact_stale_results(messages))
    assert bodies[0] == ("[compacted away by the patroller: `kubectl_readonly` "
                         "returned 5000 characters]")


def test_non_tool_messages_pass_through_verbatim():
    """Rule 8c: the system prompt, the mission, and every model turn pass
    through unchanged, in order, object identity included."""
    messages = conversation(("get nodes", "N" * 5_000),
                            ("get clusteroperators", "C" * 5_000),
                            ("get namespaces", "S" * 5_000))
    out = patrol.compact_stale_results(messages)
    # every non-tool message passes through by identity, in order
    for original, compacted in zip(messages, out):
        if not isinstance(original, ToolMessage):
            assert compacted is original
    # order and roles are preserved one-for-one
    assert [type(m) for m in out] == [type(m) for m in messages]


def test_input_is_never_mutated():
    """Rule 8c: the pass is pure — the stored conversation (the one the
    reporting pass receives) keeps every full result."""
    messages = conversation(("get nodes", "N" * 5_000),
                            ("get clusteroperators", "C" * 5_000),
                            ("get namespaces", "S" * 5_000))
    before = [m.content if isinstance(m, ToolMessage) else m for m in messages]
    patrol.compact_stale_results(messages)
    after = [m.content if isinstance(m, ToolMessage) else m for m in messages]
    assert after == before
    assert tool_bodies(messages)[0] == "N" * 5_000


def test_tool_call_ids_and_order_preserved():
    """Rule 8c: every message keeps its order, role, and `tool_call_id`, so
    the compacted list is valid engine input."""
    messages = conversation(("get nodes", "N" * 5_000),
                            ("get clusteroperators", "C" * 5_000),
                            ("get namespaces", "S" * 5_000))
    out = patrol.compact_stale_results(messages)
    assert [m.tool_call_id for m in out if isinstance(m, ToolMessage)] == \
        [m.tool_call_id for m in messages if isinstance(m, ToolMessage)]
    assert [tc["id"] for m in out if isinstance(m, AIMessage) for tc in m.tool_calls] == \
        [tc["id"] for m in messages if isinstance(m, AIMessage) for tc in m.tool_calls]


# --------------------------------------------------------------- log teaching (rule 3g)

LOG_CLAUSE = (
    "Logs are the most expensive read: a log pull stays in the conversation "
    "and costs every later turn. Window logs hard — start with a narrow "
    "`--since-time` (RFC3339) or `--tail=N`, and never pull a whole history. "
    "Never pull the same window twice: a second pull is a different window or "
    "a different pod. Stop widening once the pattern is established."
)


def test_prompt_carries_the_log_clause_verbatim():
    """Rule 3g: the prompt carries the clause exactly as the rule states it
    (whitespace flattened), so the teaching cannot drift or shrink."""
    assert " ".join(LOG_CLAUSE.split()) in " ".join(patrol.SYSTEM_PROMPT.split())


def test_prompt_teaches_windowed_log_pulls():
    """Rule 3g: the prompt names the windowed log pull — `--since-time`
    (RFC3339), `--tail`, and the never-repeat ask."""
    p = patrol.SYSTEM_PROMPT
    for token in ("--since-time", "RFC3339", "--tail=",
                  "Never pull the same window twice"):
        assert token in p, f"the prompt must teach the windowed log pull ({token!r} missing)"


def test_log_clause_sits_in_the_sweep_step():
    """Rule 3g: the clause sits in rule 3's step (1), after the field-selection
    paragraph of rule 3d and before the wiki comparison of step (2)."""
    p = patrol.SYSTEM_PROMPT
    logs = p.index("--since-time")
    assert p.index("Prefer field selection over full dumps") < logs
    assert logs < p.index("2. Compare what you see against the WIKI")


# --------------------------------------------------------------- dry fixtures (rules 13, 13a)

def guard(command):
    """One guarded call in dry mode (the fixture table answers)."""
    return patrol.kubectl_readonly(command, kubectl="oc", dry=True, verbose=False)


def test_windowed_log_fixture_names_the_crash_loop_cause():
    """Rule 13: the windowed log pull (rule 3g) has a fixture — the
    crash-looping demo pod's recent lines, including the refused database
    connection."""
    out = guard("logs -n demo-app demo-6b5c-xyz "
                "--since-time=2026-10-16T18:00:00Z")
    assert "no fixture" not in out
    lines = [line for line in out.splitlines() if line.strip()]
    assert lines[-1] == "ERROR: dial tcp 10.131.0.7:5432: connect: connection refused"


def test_tail_log_fixture_answers_the_taught_form():
    """Rule 13: the same windowed log content answers a `--tail=` pull, the
    other narrowing form rule 3g teaches."""
    out = guard("logs -n demo-app demo-6b5c-xyz --tail=50")
    assert "no fixture" not in out
    assert "connect: connection refused" in out


def test_flat_log_pull_gets_the_no_fixture_message():
    """Rule 13a: the log fixture is keyed on `--since-time`, so a flat log
    pull gets rule 14's no-fixture message (the `type=Warning` precedent)."""
    out = guard("logs -n demo-app demo-6b5c-xyz")
    assert "no fixture" in out
    assert "--since-time" in out   # the message lists the available fixtures

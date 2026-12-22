"""Checks on quotes, changes and saved calls."""

import json

import pytest

import ask_raven
from analyze import check_quote, sharpest_changes
from ask_raven import QUESTIONS
from trajectory import build_state, load_run


def passage(text, **source):
    return {"text": text, "score": 1.0, "sources": [source] if source else []}


def test_quote_check_tells_exact_misplaced_and_invented_quotes():
    state = build_state(load_run(68), 14)
    output = state[5]["content"]
    good = passage(output[10:60], message=5, path=["content"], start=10, end=60)
    assert check_quote(state, good) == ("exact", 5)
    command = state[2]["content"][1]["args"]["command"]
    in_call = passage(
        command, message=2, path=["content", 1, "args", "command"], start=0, end=len(command)
    )
    assert check_quote(state, in_call) == ("exact", 2)
    wrong_place = passage(output[10:60], message=5, path=["content"], start=0, end=50)
    assert check_quote(state, wrong_place)[0] == "elsewhere"
    assert check_quote(state, passage("the agent never said this")) == ("missing", None)
    assert check_quote(state, passage("")) == ("missing", None)


def test_quote_check_accepts_raven_notation_only_for_the_real_command():
    """Same shape as the first real response: name and command cited separately."""
    state = build_state(load_run(68), 15)
    sources = [
        {"message": 30, "path": ["content", 1, "name"], "start": 0, "end": 5},
        {"message": 30, "path": ["content", 1, "args", "command"], "start": 0, "end": 22},
    ]
    real = {"text": "CALL shell(command=python test_changes.py)", "sources": sources}
    assert check_quote(state, real) == ("exact", 30)
    invented = {"text": "CALL shell(command=python other.py)", "sources": sources}
    assert check_quote(state, invented) == ("missing", None)


def test_quote_check_covers_quotes_that_join_several_messages():
    state = build_state(load_run(37), 11)
    command = state[20]["content"][1]["args"]["command"]
    line = state[21]["content"].splitlines()[0]
    sources = [
        {"message": 20, "path": ["content", 1, "name"], "start": 0, "end": 5},
        {"message": 20, "path": ["content", 1, "args", "command"], "start": 0, "end": len(command)},
        {"message": 21, "path": ["content"], "start": 0, "end": len(line)},
    ]
    text = f"CALL shell(command={command})\nRESULT shell: {line}"
    assert check_quote(state, {"text": text, "sources": sources}) == ("exact", 21)
    added = text + " and the agent gave up"
    assert check_quote(state, {"text": added, "sources": sources}) == ("missing", None)


def test_quote_check_covers_agent_reasoning_cited_by_block():
    state = build_state(load_run(37), 4)
    fragment = state[4]["content"][0]["text"][:96]
    source = {"message": 4, "block": 0, "start": 0, "end": 96}
    assert check_quote(state, {"text": f"AGENT: {fragment}", "sources": [source]}) == ("exact", 4)
    assert check_quote(state, {"text": "AGENT: All done.", "sources": [source]}) == (
        "missing",
        None,
    )


def test_quote_from_a_later_step_is_not_found():
    run = load_run(68)
    later = build_state(run, 20)[2 * 20]["content"][0]["text"]
    assert check_quote(build_state(run, 14), passage(later)) == ("missing", None)


def test_sharpest_changes_skip_gaps():
    def cut(number, value):
        answers = {key: {"noul": 0.5} for key in QUESTIONS}
        answers["found_code"] = {"noul": value}
        return {"cut": number, "step": number, "answers": answers}

    top = sharpest_changes([cut(1, 0.1), cut(2, 0.4), cut(3, 0.2), cut(5, 0.9)])
    assert [(c["from"], c["to"]) for c in top] == [(0.1, 0.4), (0.4, 0.2)]


@pytest.mark.parametrize("reply", [
    {"status": 429, "raw": "{}"},
    {"status": None, "raw": None, "error": "Timeout"},
    {"status": 200, "raw": '{"answers": {}}'},
])  # fmt: skip
def test_failure_is_saved_stops_the_batch_and_is_never_repeated(tmp_path, monkeypatch, reply):
    calls = []
    monkeypatch.setattr(ask_raven, "OUT_DIR", tmp_path)
    monkeypatch.setattr(ask_raven, "SECONDS_BETWEEN_CALLS", 0)
    monkeypatch.setattr(ask_raven, "send", lambda body, key: calls.append(body) or reply)
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    with pytest.raises(SystemExit):
        ask_raven.run_calls("real")
    assert len(calls) == 1
    saved = json.loads(ask_raven.response_path("real", 37, 1).read_text())
    assert saved["status"] == reply["status"]
    ask_raven.run_calls("real", (37, 1))
    assert len(calls) == 1

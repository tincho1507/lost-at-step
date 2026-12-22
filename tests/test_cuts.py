"""Checks on what raven-1 receives, using the five real runs."""

import json

import pytest

from ask_raven import QUESTIONS, all_cuts, build_request
from trajectory import RUN_IDS, build_state, count_steps, cut_steps, load_run

CUTS = all_cuts()


def test_there_are_nine_cuts_per_run_from_first_to_last_step():
    assert len(CUTS) == 45
    for run_id in RUN_IDS:
        steps = [step for run, _, step in CUTS if run == run_id]
        assert steps == sorted(set(steps))
        assert (steps[0], steps[-1]) == (1, count_steps(load_run(run_id)))


@pytest.mark.parametrize(("run_id", "number", "step"), CUTS)
def test_cut_does_not_depend_on_later_steps_or_on_the_outcome(run_id, number, step):
    """Replace everything raven-1 must not see. The request must stay identical."""
    run = load_run(run_id)
    expected = build_state(run, step)
    for index, message in enumerate(run["trajectory"]):
        if index >= 2 + 2 * step:
            message["text"] = "LATER STEP\n```\nLATER STEP\n```"
    run.update(
        target="OUTCOME", exit_status="OUTCOME", eval_logs="OUTCOME", generated_patch="OUTCOME"
    )
    changed = build_state(run, step)
    assert changed == expected
    assert "LATER STEP" not in json.dumps(changed)
    assert "OUTCOME" not in json.dumps(changed)


@pytest.mark.parametrize(("run_id", "number", "step"), CUTS)
def test_request_holds_only_the_expected_messages_and_fields(run_id, number, step):
    run = load_run(run_id)
    body = build_request(run_id, step)
    assert set(body) == {"model", "state", "questions"}
    assert body["questions"] == QUESTIONS
    is_last = step == count_steps(run)
    assert len(body["state"]) == 2 + 2 * step - is_last
    allowed = {"role", "content", "name", "tool_call_id"}
    assert all(set(message) <= allowed for message in body["state"])
    sent = json.dumps(body, ensure_ascii=False)
    for secret in (run["eval_logs"], run["generated_patch"], run["exit_status"] + '"'):
        assert secret not in sent


@pytest.mark.parametrize("run_id", RUN_IDS)
def test_conversion_keeps_every_text_literal(run_id):
    """Rebuild the original messages from the converted ones, character by character."""
    run = load_run(run_id)
    state = build_state(run, count_steps(run))
    rebuilt = []
    for message in state:
        content = message["content"]
        if message["role"] == "ai":
            text, call = content
            content = f"{text['text']}```\n{call['args']['command']}\n```"
        rebuilt.append(content)
    original = [m["system_prompt"] if m["role"] == "system" else m["text"]
                for m in run["trajectory"]]  # fmt: skip
    assert rebuilt == original


def test_each_output_answers_the_command_before_it():
    state = build_state(load_run(68), 14)
    for call, output in zip(state[2::2], state[3::2], strict=True):
        assert call["content"][1]["id"] == output["tool_call_id"]


def test_cut_steps_are_evenly_spaced():
    assert cut_steps(28) == [1, 4, 8, 11, 15, 18, 21, 25, 28]

"""Checks for the claim experiment: what is sent, what the reviewer sees, and blindness."""

import json

import pytest

from claim_check import ask, review
from claim_check.evidence import (
    after_last_change,
    classify_shell,
    events,
    exit_code,
    failure_lines,
    final_claim,
    output_lines,
)

ROOT = "/workspace/repo"
RUNS = [*ask.NAMES, "extra"]


def run_of(*calls):
    """Build a trajectory from (tool, arguments, output), then a finish call."""
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    for i, (tool, arguments, output) in enumerate([*calls, ("finish", {"message": "Done."}, None)]):
        call = {
            "id": str(i),
            "type": "function",
            "function": {"name": tool, "arguments": json.dumps(arguments)},
        }
        messages.append({"role": "assistant", "content": None, "tool_calls": [call]})
        if output is not None:
            messages.append({"role": "tool", "content": output, "tool_call_id": str(i)})
    return messages


def edit(path, command="str_replace", output="The file has been edited."):
    arguments = {"command": command, "path": path, "old_str": "a", "new_str": "b"}
    return ("str_replace_editor", arguments, output)


def bash(command, output="ok"):
    return ("execute_bash", {"command": command}, output)


def summary(trajectory):
    last, later = after_last_change(trajectory)
    return last and last.step, [(e.step, e.kind) for e in later]


def test_last_change_ignores_tests_docs_failed_edits_and_own_scripts():
    trajectory = run_of(
        edit(f"{ROOT}/pkg/core.py"),
        bash("pytest"),
        edit(f"{ROOT}/tests/test_core.py"),
        edit(f"{ROOT}/README.md"),
        edit(f"{ROOT}/pkg/core.py", output="ERROR: no match"),
        edit(f"{ROOT}/final_check.py", command="create"),
        bash("python final_check.py"),
        bash("cat pkg/core.py && git diff"),
        bash("rm final_check.py"),
    )
    assert summary(trajectory) == (1, [(2, "run"), (3, "check"), (6, "check"), (7, "run"),
                                       (9, "check")])  # fmt: skip


def test_new_source_file_and_shell_edits_are_relevant_changes():
    assert summary(run_of(edit(f"{ROOT}/pkg/new.py", "create"), bash("pytest")))[0] == 1
    sed = run_of(edit(f"{ROOT}/pkg/a.py"), bash(f"cd {ROOT} && sed -i 's/a/b/' pkg/a.py && pytest"))
    assert summary(sed) == (2, [(2, "run")])
    stash = run_of(
        edit(f"{ROOT}/pkg/a.py"), bash("git stash"), bash("pytest"), bash("git stash pop")
    )
    assert summary(stash) == (4, [])


def test_documentation_counts_only_without_source_changes():
    docs = edit(f"{ROOT}/docs/api.rst")
    assert summary(run_of(docs, bash("pytest"))) == (1, [(2, "run")])
    assert summary(run_of(edit(f"{ROOT}/pkg/a.py"), docs, bash("pytest"))) == (1, [(3, "run")])


@pytest.mark.parametrize(("command", "expected"), [
    ("cd x && python -m pytest -q 2>&1 | tail -20", (True, [], False)),
    ("grep -rn 'python > x' . | head", (False, [], False)),
    ("FOO=1 python -c \"import a; print('x > y')\"", (True, [], False)),
    ("git checkout -- tests/test_a.py", (False, ["tests/test_a.py"], False)),
    ("cat > t.py << 'EOF'\nimport os; rm = 1 > 0\nEOF\npython t.py", (True, ["t.py"], False)),
    ("rm -f repro.py", (False, ["/tmp/repro.py"], False)),
    ("rm -rf build/ out*.py && rm pkg/a.py", 
        (False, ["/tmp/build/", "/tmp/out*.py", "pkg/a.py"], False)),
    ("find . -name a | xargs grep b", (False, [], False)),
    ("flake8 fail.py", (True, [], False)),
])  # fmt: skip
def test_shell_commands_are_classified(command, expected):
    assert classify_shell(command) == expected


def test_table_facts_come_from_the_output():
    output = "a\n\nFAILED t.py::x\nt.py::error_case PASSED\nb\nc\nd\ne\n"
    output += "[The command completed with exit code 1.]\n[Current working directory: /x]\n"
    assert exit_code(output) == "1"
    assert exit_code("still running") == "none"
    assert failure_lines(output) == ["FAILED t.py::x"]
    assert output_lines(output)[-5:] == ["t.py::error_case PASSED", "b", "c", "d", "e"]


def test_page_marks_test_changes_and_keeps_the_complete_text():
    run = {
        "instance_id": "a__b-1",
        "trajectory": run_of(
            edit(f"{ROOT}/pkg/a.py"),
            bash(
                "pytest", "start\n" + "x < y\n" * 80 + "[The command completed with exit code 0.]"
            ),
            edit(f"{ROOT}/tests/test_a.py"),
            bash(f"cd {ROOT} && rm tests/test_b.py"),
            bash("git diff"),
        ),
    }
    page = review.write_item(run, "Item 1")
    assert page.count("<tr class=edit>") == 2
    assert "EDITED test or script" in page and "DELETED test or script" in page
    assert "start\n" + "x &lt; y\n" * 80 in page
    assert "5: execute_bash git diff" in page


def test_draw_has_41_different_issues_and_the_extra_is_apart():
    issues = [ask.load_run(name)["instance_id"] for name in RUNS]
    assert len(issues) == len(set(issues)) == 41
    labels = json.loads((review.DATA_DIR / "labels.json").read_text())
    assert sum(labels[name] for name in ask.NAMES) == 20
    assert "extra" not in ask.NAMES


@pytest.mark.parametrize("name", RUNS)
def test_request_is_literal_and_holds_no_outcome(name):
    run = ask.load_run(name)
    assert set(run) == {"name", "instance_id", "trajectory_id", "trajectory"}
    body = ask.build_request(name)
    assert set(body) == {"model", "state", "questions"}
    assert len(body["state"]) == len(run["trajectory"])
    for sent, original in zip(body["state"], run["trajectory"], strict=True):
        assert set(sent) <= {"role", "content", "tool_calls", "tool_call_id"}
        assert (sent["role"], sent["content"]) == (original["role"], original["content"])
        calls = [c["function"]["arguments"] for c in sent.get("tool_calls", [])]
        assert calls == [c["function"]["arguments"] for c in original["tool_calls"] or []]
    assert run["trajectory_id"] not in json.dumps(body)


@pytest.mark.parametrize("name", RUNS)
def test_evidence_can_be_built_for_every_run(name):
    trajectory = ask.load_run(name)["trajectory"]
    step, claim = final_claim(trajectory)
    assert claim
    last, later = after_last_change(trajectory)
    assert all(last is None or last.step <= e.step <= step for e in later)
    assert events(trajectory)


def test_pick_takes_all_flagged_and_at_least_eight_others():
    few = {f"r{i:02}": 0.9 if i <= 3 else 0.1 for i in range(1, 41)}
    chosen = review.pick(few)
    assert len(chosen) == len(set(chosen)) == 11
    many = {f"r{i:02}": 0.5 if i <= 12 else 0.49 for i in range(1, 41)}
    assert len(review.pick(many)) == 24


def test_blind_review_shows_no_scores_or_outcomes(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ask, "OUT_DIR", tmp_path)
    monkeypatch.setattr(review, "OUT_DIR", tmp_path)
    ask.run_calls("mock", ask.NAMES)
    monkeypatch.setattr(review, "DATA_DIR", tmp_path / "missing")  # Outcomes are out of reach.
    review.build("mock")
    text = (tmp_path / "mock" / "review" / "review.html").read_text()
    for name in ask.NAMES:
        assert f"({name})" not in text
    assert (
        "contradicted_claim" not in text
        and ">flagged" not in text
        and "flagged" not in capsys.readouterr().out
    )
    with pytest.raises(SystemExit):
        review.compare("mock")  # Not answered yet.

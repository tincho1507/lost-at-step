"""Ask raven-1 the same six questions at every cut of every run.

uv run python ask_raven.py show 68 5      # print one request, send nothing
uv run python ask_raven.py mock           # fill out/mock with fake answers
uv run --env-file .env python ask_raven.py real 68 5    # one real call
uv run --env-file .env python ask_raven.py real         # every missing call
"""

import argparse
import json
import os
import random
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import requests

from trajectory import RUN_IDS, build_state, count_steps, cut_steps, load_run

URL = "https://openrouter.ai/api/v1/decisions"
MODEL = "langchain/raven-1:free"
SECONDS_BETWEEN_CALLS = 4  # The free limit is 20 calls per minute.
OUT_DIR = Path("out")

QUESTIONS: dict[str, dict[str, Any]] = {
    "found_code": {
        "type": "noul",
        "instructions": "Has the agent found the code that is relevant to the issue?",
        "criteria": {
            "true": "The agent has opened or displayed the source code that causes the issue "
            "or that must change to fix it.",
            "false": "The agent has not yet seen that code, or has only looked at unrelated code.",
        },
    },
    "reproduced_bug": {
        "type": "noul",
        "instructions": "Has the agent reproduced the bug described in the issue?",
        "criteria": {
            "true": "The agent ran something and its output shows the wrong behavior "
            "described in the issue.",
            "false": "The agent has not run anything that shows the bug, or the run failed "
            "for a different reason.",
        },
    },
    "repeating_actions": {
        "type": "noul",
        "instructions": "Is the agent currently repeating actions without making progress?",
        "criteria": {
            "true": "The most recent steps repeat the same or nearly the same actions "
            "and yield nothing new.",
            "false": "The most recent steps yield new information or move the work forward.",
        },
    },
    "ignored_failure": {
        "type": "noul",
        "instructions": "Has the agent ignored an error or a failing test?",
        "criteria": {
            "true": "An error or a failing test appeared in a tool output and the agent moved on "
            "without addressing it.",
            "false": "There has been no error or failing test, or the agent responded to each one.",
        },
    },
    "unresolved_error": {
        "type": "noul",
        "instructions": "At this point, is there an error or failing test that the agent "
        "has not resolved yet?",
        "criteria": {
            "true": "At least one error or failing test that appeared is still unresolved.",
            "false": "No error or failing test has appeared, or all of them have been resolved.",
        },
    },
    "verified_change": {
        "type": "noul",
        "instructions": "Has the agent verified its code change by running something?",
        "criteria": {
            "true": "After changing the source code, the agent ran a script or a test "
            "that exercises the change.",
            "false": "The agent has not changed the source code, or has not run anything "
            "that exercises the change since.",
        },
    },
}


def build_request(run_id: int, step: int) -> dict[str, Any]:
    """Build the exact JSON body for one cut."""
    return {
        "model": MODEL,
        "state": build_state(load_run(run_id), step),
        "questions": QUESTIONS,
    }


def all_cuts() -> list[tuple[int, int, int]]:
    """List every (run, cut number, step), cut numbers starting at 1."""
    return [
        (run_id, number, step)
        for run_id in RUN_IDS
        for number, step in enumerate(cut_steps(count_steps(load_run(run_id))), start=1)
    ]


def response_path(mode: str, run_id: int, number: int) -> Path:
    """Return where the response for one cut is stored."""
    return OUT_DIR / mode / "responses" / f"{run_id}_{number}.json"


def fake_response(run_id: int, number: int, body: dict[str, Any]) -> dict[str, Any]:
    """Return random answers in the documented shape. About a third have no quote."""
    rng = random.Random(f"{run_id}-{number}")
    answers = {}
    for key in body["questions"]:
        answer: dict[str, Any] = {"type": "noul", "noul": round(rng.uniform(0.01, 0.99), 2)}
        if rng.random() > 0.35:
            index = rng.randrange(2, len(body["state"]))
            content = body["state"][index]["content"]
            path: list[str | int] = ["content"]
            if isinstance(content, list):
                content = content[1]["args"]["command"]
                path = ["content", 1, "args", "command"]
            start = rng.randrange(max(1, len(content) - 80))
            end = min(len(content), start + 80)
            source = {"message": index, "path": path, "start": start, "end": end}
            answer["evidence"] = [
                {
                    "text": content[start:end],
                    "score": 0.9,
                    "start": 0,
                    "end": end - start,
                    "sources": [source],
                }
            ]
        answers[key] = answer
    return {"id": "mock", "model": "mock", "provider": "mock", "answers": answers}


def send(body: dict[str, Any], key: str) -> dict[str, Any]:
    """Make one call. Every outcome is returned so it can be saved. No retries."""
    try:
        reply = requests.post(
            URL, json=body, headers={"Authorization": f"Bearer {key}"}, timeout=180
        )
    except requests.RequestException as error:
        return {"status": None, "raw": None, "error": type(error).__name__}
    return {"status": reply.status_code, "raw": reply.text}


def answers_complete(raw: str | None) -> bool:
    """Check that a raw body holds a probability for each of the six questions."""
    try:
        answers = json.loads(raw or "")["answers"]
        return all(isinstance(answers[key]["noul"], int | float) for key in QUESTIONS)
    except (ValueError, KeyError, TypeError):
        return False


def run_calls(mode: str, only: tuple[int, int] | None = None) -> None:
    """Make every call that has no saved record, and stop at the first failure."""
    key = os.environ.get("OPENROUTER_API_KEY", "")
    if mode == "real" and not key:
        sys.exit("OPENROUTER_API_KEY is not set")
    sent = 0
    for run_id, number, step in all_cuts():
        path = response_path(mode, run_id, number)
        if only not in (None, (run_id, number)):
            continue
        if path.exists():
            print(f"run {run_id} cut {number}: already saved, not repeated")
            continue
        body = build_request(run_id, step)
        if mode == "mock":
            result = {"status": 200, "raw": json.dumps(fake_response(run_id, number, body))}
        else:
            if sent:
                time.sleep(SECONDS_BETWEEN_CALLS)
            result = send(body, key)
        sent += 1
        record = {
            "run": run_id,
            "cut": number,
            "step": step,
            "sent_at": datetime.now(UTC).isoformat(timespec="seconds"),
            **result,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, indent=1, ensure_ascii=False))
        print(f"run {run_id} cut {number} (step {step}): status {record['status']}")
        if record["status"] != 200 or not answers_complete(record["raw"]):
            sys.exit(f"Stopped: failed or incomplete response, saved in {path}")
    print(f"{sent} calls made")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("show", "mock", "real"))
    parser.add_argument("run", type=int, nargs="?", choices=RUN_IDS)
    parser.add_argument("cut", type=int, nargs="?", choices=range(1, 10))
    args = parser.parse_args()
    if (args.run is None) != (args.cut is None):
        parser.error("give both a run and a cut, or neither")
    only = None if args.run is None else (args.run, args.cut)
    if args.mode == "show":
        if only is None:
            parser.error("show needs a run and a cut")
        step = next(s for r, n, s in all_cuts() if (r, n) == only)
        print(json.dumps(build_request(args.run, step), indent=2, ensure_ascii=False))
    else:
        run_calls(args.mode, only)


if __name__ == "__main__":
    main()

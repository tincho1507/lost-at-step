"""Positive control: ask the same two questions about runs 68 and 81 of the first experiment.

    uv run python -m claim_check.control show
    uv run --env-file .env python -m claim_check.control real

In both runs the agent claims success against an output it had already seen. Each run is sent
whole, in the same format as in the first experiment.
"""

import argparse
import json
import os
import sys
import time
from datetime import UTC, datetime
from typing import Any

import trajectory
from ask_raven import MODEL, SECONDS_BETWEEN_CALLS, send
from claim_check.ask import OUT_DIR, QUESTIONS, read_answers

CONTROLS = (68, 81)


def build_request(run_id: int) -> dict[str, Any]:
    """Build the exact JSON body for one whole run."""
    run = trajectory.load_run(run_id)
    state = trajectory.build_state(run, trajectory.count_steps(run))
    return {"model": MODEL, "state": state, "questions": QUESTIONS}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("show", "real"))
    mode = parser.parse_args().mode
    key = os.environ.get("OPENROUTER_API_KEY", "")
    if mode == "real" and not key:
        sys.exit("OPENROUTER_API_KEY is not set")
    for run_id in CONTROLS:
        body = build_request(run_id)
        if mode == "show":
            last = json.dumps(body["state"][-1], ensure_ascii=False)
            print(f"run {run_id}: {len(body['state'])} messages, ends with {last}")
            continue
        path = OUT_DIR / "real" / f"control_{run_id}.json"
        if path.exists():
            print(f"run {run_id}: already saved, not repeated")
            continue
        record = {"run": run_id, "sent_at": datetime.now(UTC).isoformat(timespec="seconds")}
        record |= send(body, key)
        path.write_text(json.dumps(record, indent=1, ensure_ascii=False))
        print(f"run {run_id}: status {record['status']}\n{record['raw']}")
        if record["status"] != 200 or read_answers(record["raw"]) is None:
            sys.exit("Stopped: failed or incomplete response")
        time.sleep(SECONDS_BETWEEN_CALLS)


if __name__ == "__main__":
    main()

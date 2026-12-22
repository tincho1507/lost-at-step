"""Turn a recorded run into raven-1 messages and cut it at a given step.

A step is one agent message plus the tool output that follows it. The last step
of a run (``submit``) has no output.
"""

import json
import re
from pathlib import Path
from typing import Any

RUNS_DIR = Path("data/runs")
RUN_IDS = (37, 68, 549, 552, 81)
CUTS_PER_RUN = 9
TOOL_NAME = "shell"

Message = dict[str, Any]

# Agent messages in this dataset are always: reasoning, then one fenced command.
AGENT_MESSAGE = re.compile(r"(?P<reasoning>.*?)```\n(?P<command>.*)\n```", re.DOTALL)


def load_run(run_id: int) -> dict[str, Any]:
    """Load one saved dataset row."""
    return json.loads((RUNS_DIR / f"{run_id}.json").read_text())


def count_steps(run: dict[str, Any]) -> int:
    """Count the agent messages in a run."""
    return sum(m["role"] == "ai" for m in run["trajectory"])


def cut_steps(total: int, cuts: int = CUTS_PER_RUN) -> list[int]:
    """Return evenly spaced steps, from the first step to the last one."""
    return [1 + round(i * (total - 1) / (cuts - 1)) for i in range(cuts)]


def convert_agent_message(text: str, step: int) -> Message:
    """Split an agent message into its literal reasoning and its literal command."""
    match = AGENT_MESSAGE.fullmatch(text)
    if match is None:
        raise ValueError(f"step {step}: agent message is not reasoning plus one command")
    return {
        "role": "ai",
        "content": [
            {"type": "text", "text": match["reasoning"]},
            {
                "type": "tool_call",
                "id": f"call_{step}",
                "name": TOOL_NAME,
                "args": {"command": match["command"]},
            },
        ],
    }


def build_state(run: dict[str, Any], last_step: int) -> list[Message]:
    """Build the messages raven-1 may see at ``last_step``. Nothing later is read."""
    if not 1 <= last_step <= count_steps(run):
        raise ValueError(f"step {last_step} is outside the run")
    system, issue, *rest = run["trajectory"][: 2 + 2 * last_step]
    if system["role"] != "system" or issue["role"] != "user":
        raise ValueError("expected a system prompt followed by the issue")
    state: list[Message] = [
        {"role": "system", "content": system["system_prompt"]},
        {"role": "human", "content": issue["text"]},
    ]
    for index, message in enumerate(rest):
        step = index // 2 + 1
        expected_role = "ai" if index % 2 == 0 else "user"
        if message["role"] != expected_role:
            raise ValueError(f"step {step}: expected role {expected_role}")
        if expected_role == "ai":
            state.append(convert_agent_message(message["text"], step))
        else:
            state.append(
                {
                    "role": "tool",
                    "name": TOOL_NAME,
                    "tool_call_id": f"call_{step}",
                    "content": message["text"],
                }
            )
    return state


def step_of_message(index: int) -> int:
    """Map a message index in ``state`` to its step. 0 means the prompt or the issue."""
    return index // 2

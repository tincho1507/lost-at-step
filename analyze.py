"""Check the quotes, find the sharpest changes and draw one chart per run.

uv run python analyze.py mock
uv run python analyze.py real
"""

import argparse
import json
import re
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from ask_raven import OUT_DIR, answers_complete, response_path
from trajectory import (
    CUTS_PER_RUN,
    RUN_IDS,
    TOOL_NAME,
    build_state,
    count_steps,
    load_run,
    step_of_message,
)

# Question -> (label, color, marker). Colors: validated light categorical palette, slots 1-6.
SERIES = {
    "found_code": ("Found code that looks relevant", "#257de0", "o"),
    "reproduced_bug": ("Reproduced the bug", "#f47230", "s"),
    "repeating_actions": ("Repeating without progress", "#00b894", "^"),
    "ignored_failure": ("Ignored a failure", "#f2a600", "D"),
    "unresolved_error": ("Has an unresolved error", "#ee7fac", "v"),
    "verified_change": ("Verified its change", "#008a17", "P"),
}

Cut = dict[str, Any]


def resolve(state: list[dict[str, Any]], source: dict[str, Any]) -> str | None:
    """Return the text a source points at in the messages we sent, or None."""
    try:
        value: Any = state[source["message"]]
        path = source.get("path")
        if path is None:  # Agent reasoning is cited by block number instead of path.
            path = (
                ["content"] if source.get("block") is None else ["content", source["block"], "text"]
            )
        for key in path:
            value = value[key]
        if not isinstance(value, str):
            return None
        return value[source.get("start", 0) : source.get("end", len(value))]
    except (KeyError, IndexError, TypeError):
        return None


def texts_of(message: dict[str, Any]) -> list[str]:
    """List every literal text in one sent message."""
    content = message["content"]
    if isinstance(content, str):
        return [content]
    return [content[0]["text"], content[1]["args"]["command"]]


# What raven-1 writes around the literal fragments: "CALL shell(command=...)", "RESULT shell: ...",
# "AGENT: ...".
NOTATION = re.compile(rf"(AGENT: |CALL |\(command=|\)|RESULT {TOOL_NAME}: |\s)*")


def built_from_sources(state: list[dict[str, Any]], passage: dict[str, Any]) -> bool:
    """Check that a quote is its cited fragments, in order, plus only raven-1's notation."""
    rest = passage["text"]
    sources = passage.get("sources") or []
    for source in sources:
        fragment = resolve(state, source)
        if not fragment or fragment not in rest:
            return False
        glue, rest = rest.split(fragment, 1)
        if not NOTATION.fullmatch(glue):
            return False
    return bool(sources) and NOTATION.fullmatch(rest) is not None


def check_quote(state: list[dict[str, Any]], passage: dict[str, Any]) -> tuple[str, int | None]:
    """Locate a quote in the sent messages. Return (result, index of its last message).

    ``exact``: every fragment is literally where raven-1 says it is.
    ``elsewhere``: the text was sent, but not at the cited place.
    ``missing``: the text was never sent.
    """
    text = passage.get("text", "")
    if not text.strip():
        return "missing", None
    if built_from_sources(state, passage):
        return "exact", max(source["message"] for source in passage["sources"])
    for index, message in enumerate(state):
        if any(text in sent for sent in texts_of(message)):
            return "elsewhere", index
    return "missing", None


def load_cuts(mode: str, run_id: int) -> list[Cut]:
    """Load the usable saved answers of one run, in order."""
    cuts = []
    for number in range(1, CUTS_PER_RUN + 1):
        path = response_path(mode, run_id, number)
        if path.exists():
            record = json.loads(path.read_text())
            if answers_complete(record["raw"]):
                cuts.append({**record, "answers": json.loads(record["raw"])["answers"]})
    return cuts


def sharpest_changes(cuts: list[Cut], top: int = 2) -> list[dict[str, Any]]:
    """Rank changes between consecutive cuts, over all questions. Ties: earliest first."""
    changes = []
    for before, after in zip(cuts, cuts[1:], strict=False):
        if after["cut"] != before["cut"] + 1:
            continue  # A missing cut in between: not comparable.
        for key in SERIES:
            low, high = before["answers"][key]["noul"], after["answers"][key]["noul"]
            changes.append(
                {"question": key, "before": before, "after": after, "from": low, "to": high}
            )
    return sorted(changes, key=lambda c: -round(abs(c["to"] - c["from"]), 4))[:top]


def pick_quote(state: list[dict[str, Any]], change: dict[str, Any]) -> dict[str, Any] | None:
    """Pick the best quote for a change: new steps first, then the highest score."""
    found = []
    for passage in change["after"]["answers"][change["question"]].get("evidence") or []:
        result, message = check_quote(state, passage)
        step = None if message is None else step_of_message(message)
        is_new = step is not None and step > change["before"]["step"]
        found.append({"passage": passage, "result": result, "message": message, "new": is_new})
    return max(found, key=lambda q: (q["new"], q["passage"].get("score", 0)), default=None)


def shorten(text: str, limit: int) -> str:
    """Put text on one line and mark any cut."""
    line = " ".join(text.split())
    return line if len(line) <= limit else line[:limit] + " [...]"


def fenced(text: str) -> str:
    """Wrap text in a fence longer than any it contains."""
    return f"~~~~~~text\n{text}\n~~~~~~"


def describe_change(run: dict[str, Any], change: dict[str, Any]) -> str:
    """Write one change with its quote and the real step it points at."""
    before, after = change["before"]["step"], change["after"]["step"]
    lines = [
        f"### {SERIES[change['question']][0]}: {change['from']:.2f} -> {change['to']:.2f}, "
        f"between steps {before} and {after}",
        "",
    ]
    state = build_state(run, after)
    quote = pick_quote(state, change)
    if quote is None:
        return "\n".join([*lines, "raven-1 returned no quote for this answer.", ""])
    lines += [
        f"Quote (check: {quote['result']}):",
        fenced(shorten(quote["passage"].get("text", ""), 600)),
    ]
    if quote["message"] is None:
        return "\n".join([*lines, "The quote is not in the steps that were sent.", ""])
    step = step_of_message(quote["message"])
    if step == 0:
        return "\n".join([*lines, "It comes from the prompt or the issue, not from a step.", ""])
    reasoning, command = texts_of(state[2 * step])
    where = "inside" if quote["new"] else "BEFORE"
    who = "agent message" if quote["message"] % 2 == 0 else "tool output"
    lines += [
        f"It comes from the {who} of step {step}, {where} the interval of the change. That step:",
        fenced(f"reasoning: {shorten(reasoning, 400)}\ncommand: {shorten(command, 300)}"),
        "",
    ]
    return "\n".join(lines)


def value_table(cuts: list[Cut]) -> str:
    """Write every plotted value as a table, one row per question."""
    rows = [
        "| Question | " + " | ".join(f"step {cut['step']}" for cut in cuts) + " |",
        "|---" * (len(cuts) + 1) + "|",
    ]
    for key, (label, _, _) in SERIES.items():
        values = " | ".join(f"{cut['answers'][key]['noul']:.2f}" for cut in cuts)
        rows.append(f"| {label} | {values} |")
    return "\n".join([*rows, ""])


def draw(mode: str, run_id: int, cuts: list[Cut], path: Path) -> None:
    """Draw one run: step on X, probability on Y, one line per question."""
    run = load_run(run_id)
    ink, muted, grid = "#1f1f1f", "#666666", "#e6e6e6"
    figure, axes = plt.subplots(figsize=(10.5, 5.6), dpi=150)
    steps = [cut["step"] for cut in cuts]
    for key, (label, color, marker) in SERIES.items():
        values = [cut["answers"][key]["noul"] for cut in cuts]
        axes.plot(
            steps, values, color=color, marker=marker, label=label, linewidth=2,
            markersize=8, markeredgecolor="white", markeredgewidth=1.2, clip_on=False,
        )  # fmt: skip
    axes.set_ylim(0, 1)
    axes.set_xticks(steps)
    axes.set_xlabel("Step (last step raven-1 could see)", color=muted)
    axes.set_ylabel("Probability of yes", color=muted)
    axes.grid(axis="y", color=grid, linewidth=0.8)
    axes.set_axisbelow(True)
    axes.spines[["top", "right", "left"]].set_visible(False)
    axes.spines["bottom"].set_color(grid)
    axes.tick_params(colors=muted, length=0)
    outcome = "resolved" if run["target"] else "not resolved"
    prefix = "SIMULATED DATA - " if mode == "mock" else ""
    figure.suptitle(
        f"{prefix}Run {run_id}: {run['instance_id']} ({outcome})",
        x=0.02, ha="left", color=ink, fontsize=13, fontweight="bold",
    )  # fmt: skip
    legend = figure.legend(loc="center right", frameon=False, bbox_to_anchor=(0.995, 0.5))
    for text in legend.get_texts():
        text.set_color(ink)
    figure.tight_layout(rect=(0, 0, 0.72, 0.97))
    figure.savefig(path, facecolor="white")
    plt.close(figure)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("mock", "real"))
    mode = parser.parse_args().mode
    out = OUT_DIR / mode
    out.mkdir(parents=True, exist_ok=True)
    report = ["# Sharpest changes", ""]
    if mode == "mock":
        report += ["SIMULATED DATA: random answers, only to test the code.", ""]
    totals = {"exact": 0, "elsewhere": 0, "missing": 0}
    problems, answered, unquoted = [], 0, 0
    changes, quoted, quoted_inside = 0, 0, 0
    for run_id in RUN_IDS:
        run, cuts = load_run(run_id), load_cuts(mode, run_id)
        answered += len(cuts)
        for cut in cuts:
            state = build_state(run, cut["step"])
            for key in SERIES:
                passages = cut["answers"][key].get("evidence") or []
                unquoted += not passages
                for passage in passages:
                    result, _ = check_quote(state, passage)
                    totals[result] += 1
                    if result != "exact":
                        problems.append(f"- run {run_id} cut {cut['cut']} {key}: {result}")
        if not cuts:
            continue
        draw(mode, run_id, cuts, out / f"run_{run_id}.png")
        outcome = "resolved" if run["target"] else "not resolved"
        top = sharpest_changes(cuts)
        for change in top:
            quote = pick_quote(build_state(run, change["after"]["step"]), change)
            changes += 1
            quoted += quote is not None
            quoted_inside += quote is not None and quote["new"]
        report += [
            f"## Run {run_id}: {run['instance_id']} ({outcome}, {count_steps(run)} steps)",
            "",
            value_table(cuts),
            *(describe_change(run, change) for change in top),
        ]
    summary = [
        f"Responses: {answered} of {len(RUN_IDS) * CUTS_PER_RUN}.",
        f"Quotes: {totals['exact']} exact, {totals['elsewhere']} sent but not where cited, "
        f"{totals['missing']} not found. Answers without a quote: {unquoted}.",
        f"Sharpest changes with a quote: {quoted} of {changes}; "
        f"{quoted_inside} of those quotes come from inside the interval of the change.",
    ]
    report += ["## Quote check", "", *summary, "", *problems]
    (out / "changes.md").write_text("\n".join(report).rstrip() + "\n")
    print("\n".join(summary))


if __name__ == "__main__":
    main()

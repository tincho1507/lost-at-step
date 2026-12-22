"""Compare raven-1's real answers with the frozen second opinion in review/.

uv run python compare_review.py
"""

import hashlib
import json
from pathlib import Path

from analyze import SERIES, load_cuts
from ask_raven import OUT_DIR

REVIEW = Path("review/claude_answers.json")
THRESHOLD = 0.5  # raven-1 counts as "yes" from here up.


def main() -> None:
    frozen = REVIEW.with_suffix(".sha256").read_text().split()[0]
    if hashlib.sha256(REVIEW.read_bytes()).hexdigest() != frozen:
        raise SystemExit("review answers changed after they were frozen")
    review = json.loads(REVIEW.read_text())
    agreed = dict.fromkeys(SERIES, 0)
    says_yes = {key: [0, 0] for key in SERIES}  # [raven-1, reviewer]
    disagreements = []
    for name, answers in review["answers"].items():
        run_id, number = map(int, name.split("_"))
        cut = next(c for c in load_cuts("real", run_id) if c["cut"] == number)
        if cut["step"] != answers["step"]:
            raise SystemExit(f"{name}: the review is about another step")
        for key in SERIES:
            mine, reason = answers[key]
            value = cut["answers"][key]["noul"]
            says_yes[key][0] += value >= THRESHOLD
            says_yes[key][1] += mine
            if (value >= THRESHOLD) == mine:
                agreed[key] += 1
            else:
                quotes = [p["text"] for p in cut["answers"][key].get("evidence") or []]
                disagreements.append(
                    f"- run {run_id}, step {cut['step']}, {SERIES[key][0]}: raven-1 {value:.2f}, "
                    f"reviewer {'yes' if mine else 'no'}. Reviewer: {reason} "
                    f"raven-1 quotes: {quotes or 'none'}"
                )
    cuts = len(review["answers"])
    lines = [
        "# raven-1 against a second opinion",
        "",
        review["about"],
        "",
        f"Agreement: {sum(agreed.values())} of {cuts * len(SERIES)}.",
        "",
        "| Question | Agree | raven-1 says yes | Reviewer says yes |",
        "|---|---|---|---|",
        *(
            f"| {SERIES[k][0]} | {agreed[k]} of {cuts} | {says_yes[k][0]} | {says_yes[k][1]} |"
            for k in SERIES
        ),
        "",
        "## Disagreements",
        "",
        *(disagreements or ["None."]),
    ]
    (OUT_DIR / "real" / "agreement.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

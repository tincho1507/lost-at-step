"""Stream the five selected runs from Hugging Face and save them unchanged."""

import json
from pathlib import Path

from datasets import load_dataset

DATASET = "nebius/SWE-agent-trajectories"
REVISION = "68195a1450865274106246d0d0296a1d6807b88e"
RUNS_DIR = Path("data/runs")

# Dataset row -> (instance_id, resolved, agent steps). Checked while streaming.
SELECTED = {
    37: ("Melevir__cognitive_complexity-15", True, 28),
    68: ("Melevir__cognitive_complexity-15", False, 28),
    81: ("PyCQA__pyflakes-761", False, 28),
    549: ("iterative__dvc-5785", True, 27),
    552: ("iterative__dvc-5785", False, 27),
}


def main() -> None:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    rows = load_dataset(DATASET, split="train", streaming=True, revision=REVISION)
    for index, row in enumerate(rows):
        if index in SELECTED:
            steps = sum(m["role"] == "ai" for m in row["trajectory"])
            found = (row["instance_id"], row["target"], steps)
            if found != SELECTED[index]:
                raise ValueError(f"row {index}: expected {SELECTED[index]}, found {found}")
            path = RUNS_DIR / f"{index}.json"
            path.write_text(json.dumps(row, indent=1, ensure_ascii=False))
            print("saved", path, *found)
        if index >= max(SELECTED):
            break


if __name__ == "__main__":
    main()

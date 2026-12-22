"""Draw 40 runs plus one extra from the whole dataset and save them without outcomes.

    uv run python -m claim_check.fetch

It reads about 2 GB over the network and keeps only the 41 runs. Outcomes go to labels.json,
which only the final comparison may read.
"""

import json
import os
import random
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from huggingface_hub import HfFileSystem

REVISION = "35455389ab51bf5e2306bfd436ef72d0f98bf882"
FILE = f"datasets/nebius/SWE-rebench-openhands-trajectories@{REVISION}/trajectories.parquet"
DATA_DIR = Path(__file__).parent / "data"
SEED = 20261222
PER_OUTCOME = 20
ALREADY_READ = {"aesara-devs__aesara-640"}  # Its ending was read while planning.
LIGHT = ["trajectory_id", "instance_id", "exit_status", "resolved"]


def draw(rows: list[dict[str, Any]]) -> list[tuple[str, int]]:
    """Pick (name, row index) pairs: r01 to r40 in random order, then the extra run."""
    rng = random.Random(SEED)
    order = [i for i, row in enumerate(rows) if row["exit_status"] == "submit"]
    rng.shuffle(order)
    used = set(ALREADY_READ)
    picked: dict[int, list[int]] = {0: [], 1: []}
    extra = None
    for index in order:
        row = rows[index]
        if row["instance_id"] in used:
            continue
        group = picked[row["resolved"]]
        if len(group) < PER_OUTCOME:
            group.append(index)
        elif extra is None and all(len(g) == PER_OUTCOME for g in picked.values()):
            extra = index
        else:
            continue
        used.add(row["instance_id"])
    if extra is None or any(len(g) != PER_OUTCOME for g in picked.values()):
        raise ValueError("not enough runs")
    chosen = picked[0] + picked[1]
    rng.shuffle(chosen)
    return [(f"r{n:02}", i) for n, i in enumerate(chosen, start=1)] + [("extra", extra)]


def main() -> None:
    source = pq.ParquetFile(HfFileSystem().open(FILE, block_size=32 * 2**20))
    rows = source.read(columns=LIGHT).to_pylist()
    chosen = draw(rows)
    (DATA_DIR / "runs").mkdir(parents=True, exist_ok=True)
    start = 0
    for group in range(source.metadata.num_row_groups):
        size = source.metadata.row_group(group).num_rows
        wanted = [(name, i) for name, i in chosen if start <= i < start + size]
        missing = [w for w in wanted if not (DATA_DIR / "runs" / f"{w[0]}.json").exists()]
        if missing:
            block = source.read_row_group(group, columns=["trajectory_id", "trajectory"])
            for name, index in missing:
                row = block.slice(index - start, 1).to_pylist()[0]
                if row["trajectory_id"] != rows[index]["trajectory_id"]:
                    raise ValueError(f"{name}: row mismatch")
                run = {
                    "name": name,
                    "instance_id": rows[index]["instance_id"],
                    "trajectory_id": row["trajectory_id"],
                    "trajectory": row["trajectory"],
                }
                path = DATA_DIR / "runs" / f"{name}.json"
                path.write_text(json.dumps(run, indent=1, ensure_ascii=False))
            del block
        print(f"group {group + 1} of {source.metadata.num_row_groups} done", flush=True)
        start += size
    labels = {name: rows[index]["resolved"] for name, index in chosen}
    (DATA_DIR / "labels.json").write_text(json.dumps(labels, indent=1))
    print("41 runs saved; outcomes are in labels.json and were not printed", flush=True)


if __name__ == "__main__":
    main()
    os._exit(0)  # The Hugging Face client can crash while Python shuts down.

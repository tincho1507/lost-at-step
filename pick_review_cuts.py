"""Pick 8 random cuts for a second opinion: one per run, plus three more."""

import random

from ask_raven import all_cuts
from trajectory import RUN_IDS

SEED = 20261222
ALREADY_SEEN = (68, 5)  # The first real call. Its answer was known before the review.


def review_cuts() -> list[tuple[int, int, int]]:
    """Return the chosen (run, cut number, step), ordered by run and step."""
    rng = random.Random(SEED)
    pool = [cut for cut in all_cuts() if cut[:2] != ALREADY_SEEN]
    chosen = [rng.choice([cut for cut in pool if cut[0] == run_id]) for run_id in RUN_IDS]
    chosen += rng.sample([cut for cut in pool if cut not in chosen], 3)
    return sorted(chosen)


if __name__ == "__main__":
    for run_id, number, step in review_cuts():
        print(f"run {run_id} cut {number} (step {step})")

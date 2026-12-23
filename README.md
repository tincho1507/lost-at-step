# lost-at-step

**Status: closed, with a negative result.** I wanted to know whether
[raven-1](https://openrouter.ai/langchain/raven-1:free), a model that answers questions about agent
runs, could show where a coding agent goes wrong in recorded runs. In two small tests it did not do so
well enough to build on.

## Test 1: at which step does a run start to fail?

I cut 5 runs at 9 points each and asked raven-1 six yes/no questions at every cut: 45 calls.

It did not work. The answers moved, often from 0.01 to 0.99, but they did not separate resolved from
unresolved runs. Resolved run 37 looked as bad as unresolved run 68, and unresolved run 552 looked as
clean as resolved run 549.

The quotes it gave as evidence were real: all 134 were found at the place cited. A real quote does not
make the answer right.

Details: [changes and quotes](out/real/changes.md), charts in `out/real/`, and a
[comparison with Claude's answers](out/real/agreement.md) for 8 cuts. Those answers are another opinion,
not the truth. They agree on 43 of 48, but always giving Claude's most common answer to each question
would score 39.

## Test 2: does the agent claim success when an output shows otherwise?

I asked this about 40 new runs, 20 resolved and 20 not, each from a different issue. raven-1 got each
whole run once, without its outcome. I then reviewed a mix of flagged and unflagged runs without knowing
which was which.

The [rule for continuing](claim_check/DECISION.md) was written before any call of this test:

| | Needed | Result |
|---|---|---|
| Flagged runs (0.5 or more) that I confirmed | at least 5 | 0 |
| Share of flagged runs confirmed | at least 75% | 0 of 1 |

raven-1 flagged a single run, with 0.68. It looks like a false alarm: the failing test checks the old
behaviour, and the agent says so in its final message. The rule said stop, so I stopped.

## What raven-1 did catch

It gives 0.99 to the question of test 2 in two runs from test 1, and quotes the right lines:

- **Run 68:** a test fails with 16 instead of 9. The agent says that 16 "is the expected result" and
  deletes the test.
- **Run 81:** the check prints the same empty output that showed the bug, and the agent calls it fixed.

**These two runs inspired the question.** They show that it can work, not how often it does.

## Limits

- The samples are small: 5 and 40 runs, with one call per input. I did not measure how much the answers
  vary between identical calls.
- I reviewed only 8 of the 39 unflagged runs, so I do not know how many cases raven-1 missed. With one
  flagged run, its precision cannot be measured either.
- I changed three answers from "yes" to "no" after reading Claude's opinion on the same items, so my final
  answers are not independent. [The original](claim_check/out/real/review/answers_original.txt) and
  [the final](claim_check/out/real/review/answers.txt) versions are both saved. The rule says stop with
  either one, because all three runs were unflagged.
- Claude helped to write the code and the questions.

## What I learned

1. A question that works on the examples that inspired it may find almost nothing in new runs.
2. Writing the stopping rule first made it easy to stop.
3. An agent can fail without any output showing it: 19 of the 20 unresolved runs were not flagged.

## Run it

Needs [uv](https://docs.astral.sh/uv/). The data and every raw response are in the repo, so nothing here
calls raven-1:

```bash
uv sync
uv run pytest
uv run python analyze.py real                       # test 1: charts and changes.md
uv run python compare_review.py                     # test 1: agreement.md
uv run python -m claim_check.review compare real    # test 2: result
```

The review page is `claim_check/out/real/review/review.html`.

To repeat the calls, put `OPENROUTER_API_KEY` in `.env` and move the saved responses away, because saved
answers are never requested again. raven-1 is free until 2027-01-01, with 50 calls per day.

```bash
uv run --env-file .env python ask_raven.py real             # test 1: 45 calls
uv run --env-file .env python -m claim_check.ask real       # test 2: 40 calls
```

`fetch_runs.py` and `claim_check/fetch.py` download the runs again. The second one reads about 2 GB.

## Related work

This is not a new idea, and these go further:

- [StopLoss](https://arxiv.org/abs/2610.25525) (Liang et al., 2026) trains a monitor on run outcomes to
  stop coding agents that are likely to fail. I read only the abstract.
- [AgentRx](https://github.com/microsoft/AgentRx) locates the critical failure step of a failed run.
- [CodeTracer](https://github.com/NJU-LINK/CodeTracer) labels incorrect and unuseful steps in coding-agent
  runs, and publishes a benchmark.
- [agent-trace-analyzer](https://github.com/hwchase17/agent-trace-analyzer) asks raven-1 questions about
  local Claude Code and Codex sessions.

## Data and licenses

Both datasets are by Nebius, under [CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/):

- [SWE-agent-trajectories](https://huggingface.co/datasets/nebius/SWE-agent-trajectories): 5 unmodified
  rows in `data/runs`. Its card also asks users of the model outputs to comply with the
  [Llama 3.1 license](https://www.llama.com/llama3_1/license/).
- [SWE-rebench-openhands-trajectories](https://huggingface.co/datasets/nebius/SWE-rebench-openhands-trajectories)
  (Trofimova et al., *OpenHands Trajectories with Qwen3-Coder-480B-A35B-Instruct*, 2025): 41 rows, the 40
  runs plus one used for a trial call, in
  `claim_check/data`. I kept only the ids and the trajectory of each, and moved the outcomes to
  `labels.json`.

`out/` and `claim_check/out/` also contain excerpts of these runs. The code inside the runs
belongs to its source repositories, under their own licenses.

# lost-at-step

A small test of one idea: cut recorded coding-agent runs at several points, ask
[raven-1](https://openrouter.ai/langchain/raven-1:free) what it sees up to each point, and look at
whether the answers show when a run starts to go wrong.

**Short answer: not with these questions.** The answers move, and their quotes are real and useful
for finding specific incidents. They did not separate resolved from unresolved runs. Five runs prove
nothing statistically.

## Setup

- Data: 5 runs from [nebius/SWE-agent-trajectories](https://huggingface.co/datasets/nebius/SWE-agent-trajectories)
  (CC-BY-4.0), 27 or 28 steps each, all from `swe-agent-llama-70b` and all submitted by the agent.
  Runs 37 (resolved) and 68 (not) share an issue, and so do 549 (resolved) and 552 (not).
  Run 81 (not resolved) has no pair.
- A step is one agent message plus the tool output after it. Each run is cut at 9 evenly spaced steps.
- raven-1 gets the literal text up to the cut. Commands become tool calls; the code fences around them
  are dropped. It never gets later steps, the outcome, the evaluation logs or the number of steps.
- Six yes/no questions per cut, in `ask_raven.py`. "Found code that looks relevant" does not mean
  that the agent found the right file.

## Run it

```bash
uv sync
uv run python fetch_runs.py              # stream the 5 runs into data/runs
uv run pytest
uv run python ask_raven.py mock          # fake answers, no calls
uv run python analyze.py mock

# Real calls. Needs OPENROUTER_API_KEY in .env.
# Saved answers are never requested again. It stops at the first failure.
uv run --env-file .env python ask_raven.py real
uv run python analyze.py real            # charts and changes.md in out/real
uv run python compare_review.py          # agreement.md in out/real
```

`fetch_runs.py` may print a Python error while exiting, after the files are saved.

## What we saw

All 45 calls succeeded. Charts are in `out/real/run_*.png`; values, sharpest changes and quotes are in
[out/real/changes.md](out/real/changes.md).

**The curves move**, often from 0.01 to 0.99 between two cuts. Some also jump back: "found code" in
run 552 goes 0.99, 0.01, 0.44, 0.99. "Reproduced the bug" stays flat in four of the five runs.

**The quotes are real.** All 134 were found in the steps sent, at the place cited. 9 of the 10
sharpest changes have a quote, and all 9 come from inside the interval of the change. The one without
a quote (run 37, unresolved error, steps 1 to 4) is left unexplained. A real quote does not make the
answer right.

**Incidents it caught**
- Run 68: the test fails at step 26 with 16 instead of 9. At step 27 the agent says 16 "is the expected
  result" and deletes the test. "Ignored a failure" goes from 0.02 to 0.97 and quotes that sentence.
  This is one step before the agent submits.
- Run 37: "repeating" reaches 0.99 while the agent sends the same malformed edit three times.

**What it missed or got wrong**
- Run 68 never opened `utils/ast.py`, the source file that resolved run 37 fixed. No question shows it.
- Run 552 made up a `docs.txt` instead of fixing the code. Only "repeating" moved, before that.
- Run 81: the check at step 26 prints the same empty output that showed the bug at step 6, and the agent
  calls it fixed. "Ignored a failure" only reaches 0.51.
- "Has an unresolved error" is 0.99 at step 1 of run 81, where the agent had only created an empty file.
- "Verified its change" says that something was run, not that it passed. It is 0.88 or more in run 37
  at steps 15 to 25, although no test had executed.

**Resolved against not resolved: no clear difference.** Resolved run 37 looks as bad as unresolved run
68: both end above 0.9 on ignored failures and unresolved errors. Unresolved run 552 shows no errors at
all, much like resolved run 549.

## Second opinion

Claude answered the same questions for 8 random cuts before seeing raven-1's answers for them. The file is
frozen with a hash. **These answers are another opinion, not the truth**, and the reviewer already knew
how each run ended. They agree on 43 of 48 answers. That number flatters both: always giving the
reviewer's most common answer to each question would score 39. Details are in
[out/real/agreement.md](out/real/agreement.md).

## Limits

- 5 runs, one agent model, 3 issues. No success probability is computed, on purpose.
- One call per cut: we do not know how much raven-1's answers vary between identical calls.
- Changes are located only to within 3 or 4 steps, unless a quote narrows them down.
- No human labelled the step where each run went wrong.

## Related work

This is not a new idea. These go further:

- [StopLoss](https://arxiv.org/abs/2610.25525) (Liang et al., 2026) trains a small monitor on run outcomes
  to stop coding agents that are likely to fail. Its abstract reports that outcome supervision lifts
  failure prediction from near chance to a useful signal. We read only the abstract.
- [AgentRx](https://github.com/microsoft/AgentRx) locates the critical failure step of a failed run by
  checking generated constraints step by step, with evidence, and then using an LLM judge.
- [CodeTracer](https://github.com/NJU-LINK/CodeTracer) labels incorrect and unuseful steps in
  coding-agent runs, and publishes a benchmark.
- [agent-trace-analyzer](https://github.com/hwchase17/agent-trace-analyzer) asks raven-1 questions about
  local Claude Code and Codex sessions and quotes the evidence. It can judge every N user messages.

## Data license

`data/runs` holds unmodified rows from the Nebius dataset, CC-BY-4.0. The code inside them belongs to
each source repository under its own license. The dataset card also asks users of the model outputs to
comply with the Llama 3.1 license.

# lost-at-step

Shows at which step a coding agent starts to fail, using raven-1 on recorded agent runs.

## Language
- Talk to me in Spanish.
- Everything in the repo is in English: code, comments, README, chart labels, and commit messages.

## How to work
- Use Python and keep the code simple.
- Do what I asked. If you notice other work worth doing, list it at the end and leave it alone.
- Run the tests for what you changed, once. Run the full suite once at the end. Don't re-run passing tests.
- Give me a one-line update when you start a major part of the work or change your plan.

## Fixed rules
- The API key is in .env. Don't open that file or print the key; let the code load it.
- Keep .env in .gitignore.
- Free raven-1 limits: 50 calls per day and 20 per minute. Failed calls count too.
- Save every raw response to disk and never repeat a call that was already made.
- Never send raven-1 the final outcome, the evaluation logs, or the total number of steps.
- Don't publish anything to GitHub unless I ask.
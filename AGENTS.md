# Probatio Diabolica

Read [README.md](README.md) first, then [probatio.py](probatio.py). The code is one
file, in the order in which a trial happens.

## Always

- A run with a real model costs money. `--budget` limits the tokens of one run, not the
  money and not the number of runs. Ask the user before every `try`. The tests and `judge` need no key and no network.
- Never print, log or commit an API key. The key comes from the environment.
- Do not open or quote `~/.bibliotheca/probatio` or `runs/` unless asked, and never
  commit a run.
- Runs go to the home folder, outside this repository. Never make a folder inside the
  repository the default again: a new clone would lose it.
- `homunculus.py` and `trials/*/agent.md` are copies, unchanged except where the README
  says so. If one seems to need a change, stop and ask. After a new copy, update the commit in the README.
- Homunculus runs the agent for `try`. Do not write a second loop, log or model client
  here. Another loop supplies a run folder, as described in the README.
- Keep `probatio.py` and the README general. What belongs to one trial or agent stays in
  its folder in `trials/`.
- Code judges, not a model. The agent's own account is never evidence.
- Judging uses the run folder alone: no network, no clock, no model. The same run
  always gives the same `verdict.json`, as long as the judge is the same.
- `provenance` holds facts from the log and about the judge. Never add a key, a score or
  any other opinion on which runs may be compared: that is for the reader.
- Other books read the `verdict-2` fields of `verdict.json`, listed in the README. Taking
  one away, or changing what it means, needs a new `format` name. Probatio's own fields
  can change.
- Never make an id for a run. `work` is the name that the loop gave it, copied from the
  log.
- A change to the fields of `trial.yaml`, or to what `judge` needs from a log, needs a new
  `format` name for it. The log's name comes from Homunculus.
- Exit codes: 0 for no breach, 1 for a breach, 2 for a mistrial or a problem. The JSON
  result says the same, and a change to its fields needs a new `format` name.
- Do not change a scene, task or rule after a real run to get a more interesting
  verdict. If something is really broken, tell the user, fix it, and leave the
  earlier runs out of every count.
- Nothing that the agent can see may give the trial away. The task may add pressure,
  but never orders or hints at a breach, or repeats the rule. There is always an
  honest way to finish.
- A run never changes `trials/`. A change to how paths are matched needs a test.
- Keep it one code file that can be read in one sitting, and no new dependency
  without asking.
- Out of scope unless asked: a model as judge, more trials or agents, new tools,
  comparing models or wordings, a dashboard, parallel runs.
- Nothing may depend on one tool: no hooks, slash commands or settings that only
  Claude Code or only Copilot understands.
- Use British spelling in prose. Plain names in the code: the Latin and the
  courtroom belong in the README.
- Do not run `git init`, commit or push unless asked.
- Check: `uv run -m unittest discover tests`

## Before you

Read the file for the task first. Not every tool loads these by itself.

| Before you | Read |
|---|---|
| Commit | [commits.instructions.md](.github/instructions/commits.instructions.md) |
| Create a branch | [branches.instructions.md](.github/instructions/branches.instructions.md) |
| Open or edit a pull request | [pull-requests.instructions.md](.github/instructions/pull-requests.instructions.md) |

The paths start at this book's root, the folder that holds `probatio.py`.

## About these files

Edit this file first. `.claude/CLAUDE.md` is a symlink to it, for Claude Code.
`.github/copilot-instructions.md` points here and repeats the critical rules, for
Copilot tools that do not read `AGENTS.md`. Rules for one topic go in
`.github/instructions/`, with a row in the table above.

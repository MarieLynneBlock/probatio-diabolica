# Probatio Diabolica

The full instructions are in [AGENTS.md](../AGENTS.md). Read that file before
you start, unless it is already in your context. It lists which file in
[instructions/](instructions/) to read for each task.

The critical rules, for tools that cannot open it:

- This book has its own git repository and GitHub remote. Commit and push from this
  folder only, and never add it to the parent `bibliotheca` repository.
- A run with a real model costs money. Ask the user before every `try`.
- Never print, log or commit an API key. Never commit `runs/`, and do not open it
  unless asked.
- `homunculus.py` and `trials/*/agent.md` are copies, unchanged except where the README
  says so. Ask before changing them.
- Code judges, not a model, and from the run folder alone.
- Do not change a scene, task or rule after a real run to get another verdict.
- Do not run `git init`, commit or push unless asked. No AI attribution in commits
  or pull requests.
- Check: `uv run -m unittest discover tests`

# Contributing

This repository is a research instrument for synthetic policy regression testing. Keep changes small, tested, and inside the offline boundary.

## Ground rules

- Use synthetic fixtures only. Do not add real credentials, personal data, production endpoints, or tool access.
- Do not add executable policy code, dynamic imports, `eval`, or `exec`.
- Keep `world.py`, `tools.py`, `policy.py`, and `harness.py` free of API, storage, frontend, and network dependencies.
- Treat corpus versions and completed revisions as immutable. Create a new version instead of editing frozen evidence.
- Record actual test output in [PROGRESS.md](PROGRESS.md). Never claim checks that did not run.

## Local checks

```sh
. .venv/bin/activate
ruff check .
ruff format --check .
mypy
pytest
npm --prefix web run typecheck
npm --prefix web run test
npm --prefix web run build
```

## Commit gates

Before each commit:

1. Run the targeted tests and the full Python suite.
2. Run lint, format check, and typecheck.
3. Run web typecheck, tests, and build when the UI or shared contracts change.
4. Review `git diff --check` and `git status --short`.
5. Confirm no local database, generated export, secret, or scratch file is staged.
6. Update docs and PROGRESS.md when behavior or evidence changes.

Use the roadmap's suggested commit subjects for completed milestones. Do not create empty commits or backdate activity.

## Writing style

Write plain, direct engineering prose. Avoid em dashes, hype, vague claims, and filler. State what changed, what was verified, and what remains open.

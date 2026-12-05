# Contributing

## Rules that hold for every change

This repository is **public**. Nothing private may appear in any file, fixture, commit message,
branch name, issue or pull request: no secrets or keys, no real names, no email addresses, no
hostnames or IP addresses, and no real org content (titles, tags, notes, dates).

- Use the reserved examples `example.com`, `example.org`, `.test`, and the placeholders
  `owner@example.com` and `advisor@example.org`. Names in fixtures and tests are synthetic
  (for example Pat Example and Alex Sample).
- Do not copy the owner's private org files or private repositories into this one.
- Fixtures are synthetic. Before each commit, read your own diff for names, addresses,
  hostnames, tokens and keys. The hygiene check below catches the common cases, not all of them.
- Work on a branch and open a pull request. Never push to `main`, never merge your own pull
  request, never force-push.
- One commit per task group, with that group's tests and documentation, and CI green before the
  next group starts. Commit messages never contain private content, comment text or item titles.
- Never skip, loosen or delete a test to make CI green. A failing leak test is a stop-ship defect.
- A new backend field, tool call, route, setting or log line gets its row in [security](security.md)
  and a test, before the change. A risk or a leak surface added to `design.md` fails
  `tests/test_security_doc.py` until the document has its row.
- Add a dependency only when you also record why in `design.md` (decision 1, "Dependencies").
  Prefer the standard library.
- The service never calls an org write tool other than `org_add_note`, and no code edits a task
  file directly.
- If the real claude-files-org behaves differently from what `design.md` assumes, update
  `design.md` in the same commit and say so in the pull request.

## Set up

Python 3.12 is required.

```bash
python3.12 -m venv .venv
```

```bash
. .venv/bin/activate
```

```bash
python -m pip install --require-hashes -r requirements-dev.lock
```

```bash
python -m pip install --no-deps -e .
```

## Run each check

CI runs exactly these, in this order.

```bash
ruff check .
```

```bash
ruff format --check .
```

```bash
mypy
```

```bash
python -m pytest
```

```bash
pip-audit --require-hashes --disable-pip -r requirements.lock
```

```bash
python scripts/hygiene_check.py --history
```

The last check reads every commit on every branch, not only the files now: a string that was
committed and then removed is still public. It does not read commit authors.

`ruff format .` fixes formatting. Tests marked `integration` need a real claude-files-org
backend and an SSH git server; they are skipped locally unless those are available (see
`docs/backend-contract.md` once task group 2 lands).

## Changing dependencies

Edit `pyproject.toml`, then regenerate both lock files (they carry hashes) with
[uv](https://docs.astral.sh/uv/):

```bash
uv pip compile pyproject.toml --generate-hashes --python-version 3.12 -o requirements.lock
```

```bash
uv pip compile pyproject.toml --extra dev --generate-hashes --python-version 3.12 -o requirements-dev.lock
```

## Settings the owner must apply by hand (task 1.5)

These live in the repository host's settings and cannot be set by a commit. They must be in place
before the backend contract work (task group 3) begins. Menu paths are for GitHub.

| # | Setting | Menu path | Why |
|---|---|---|---|
| 1 | Require a pull request before merging to `main` | Settings, Rules, Rulesets (or Branches, Branch protection rules), New branch ruleset, target `main`, "Require a pull request before merging" | Nothing reaches `main` unreviewed. |
| 2 | Require the `Lint, types, tests, audit, hygiene` status check | Same ruleset, "Require status checks to pass", add the check named in `.github/workflows/ci.yml` (after it has run once) | A failing check blocks merging. |
| 3 | Block force pushes and branch deletion on `main` | Same ruleset, "Block force pushes" and "Restrict deletions" | History cannot be rewritten. |
| 4 | Let this repository's workflows read the claude-files-org container package | Your profile, Packages, the package, Package settings, "Manage Actions access", add this repository with the Read role | The integration job pulls the backend image with its own `GITHUB_TOKEN` and `packages: read`, so no secret is stored. |
| 5 | Fallback for 4 only: an Actions secret named `BACKEND_IMAGE_PULL_TOKEN` | Your profile, Settings, Developer settings, Personal access tokens, Tokens (classic), scope `read:packages` only. Then this repository, Settings, Secrets and variables, Actions, New repository secret | Fine-grained personal tokens do not cover the container registry, so a classic token limited to `read:packages` is the only fallback. Skip this row if row 4 works. |
| 6 | Do not enable "Run workflows from fork pull requests" with secrets | Settings, Actions, General, "Fork pull request workflows" | Forks never see secrets. The integration job then reports a visible skip. |

A reviewer confirms rows 1 to 4 (and 5 if used) were applied before task group 3 begins, and
records the date in the pull request.

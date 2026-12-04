# Implementation notes: add-advisor-web-view

Working notes for the implementation of this change, kept next to the tasks so that a resumed
session (or the owner) can see what is done, what is partly done and what is blocked, and why.
A box in `tasks.md` is ticked only when the task's `Verify:` line passes. Where a task is built
but its verification needs something this environment lacks, the box stays open and the gap is
listed here.

## Environment limits met so far

- **No Docker daemon and no private image.** The unattended run had no Docker daemon, and the
  claude-files-org image is private. Everything that needs the real backend or the SSH git server
  (task group 2, parts of 3, 5 and 8, and the integration job) could not be run. Code that talks to
  the backend is written against the tool signatures in design.md decisions 6, 9 and 11 and
  tested with fakes; the spike assumptions (design.md "Assumptions to verify") are **still
  unverified**.
- **No pull request.** The apply guidance says to open a pull request. The session rules forbid
  opening one unless the owner asks, so the work is pushed to the working branch only. Checks that
  can only be proved by a first pull request (task 1.2) stay open.
- **Pinned action commits** were resolved with `git ls-remote` against the public action
  repositories: `actions/checkout` v4.2.2 and `actions/setup-python` v5.6.0.

## Status by task group

| Group | State | Notes |
|---|---|---|
| 1 Skeleton and CI | Partly done | 1.1, 1.3, 1.4, 1.6 done. 1.2 needs a first pull request to prove green and red. 1.5 is documentation only; a reviewer must confirm the repository settings were applied. |

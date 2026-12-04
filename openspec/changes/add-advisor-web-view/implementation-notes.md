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
| 2 Harness and spike | Blocked | Needs a Docker daemon, the SSH git server image and the private backend image. Nothing in this group was run. The design's assumptions 1 to 12 are unverified. `tests/support/fake_backend.py` is an in-process stand-in that encodes the *assumed* contract so later groups can be tested; it is not evidence about the real backend. |
| 3 Backend client | Partly done | 3.1, 3.2, 3.3, 3.6 done. 3.4 (startup contract check) is implemented and tested against the fake, but its Verify line asks for contract tests against the real backend, so it stays open. 3.5 needs the real backend. |
| 4 Projection | Partly done | 4.2 to 4.5 done. 4.1 (allow-list, predicate, keys) is implemented and tested for every advisor-visibility scenario, but its Verify line asks for *recorded real backend payloads* (task 2.5), which could not be recorded. It stays open until the spike has run. The fixtures under `tests/fixtures/org/` (task 2.2's content, without its Emacs or real-backend lint check) drive these tests through the in-process fake. |
| 5 Sync | Partly done | 5.1 and 5.4 done. 5.2 (read cycle) and 5.3 (states, backoff, "sync now") are implemented and tested against the in-process fake, but their Verify lines ask for integration tests against the real backend (a real conflict, a real outside-scope change, a revoked token, the 300-item cold start), so they stay open until group 2 can run. 5.5: `docs/sync.md` and its table-matches-enum test are done; the one missing piece is the cold-start cost *measured in 2.5*, which the document says is not yet measured, so the task stays open. |
| 6 Access | Partly done | 6.2 to 6.5 done (identity provider interface, Cloudflare Access verification, roles and the single `can()` check, CSRF and same-origin). 6.1 stays open until the app-managed accounts provider is registered next to Access in a provider factory. 6.6 to 6.10 (invitations, passwords, TOTP, sessions, `owner-reset`, `docs/access.md`) are not built yet. |
| 7 Pages | In progress | 7.1 done (`web/views.py`, `list.html`, `item.html`, freshness notice). 7.2 has its foundation (fixed pages, request ids, hardening headers) but not the log and backend-failure tests. 7.3 to 7.5 not started. |
| 8 Comments | In progress | 8.1 done (`comments/format.py`, tests for every format and limit scenario). |

## Decisions made without the owner (please confirm)

- **Progress counts keyword-bearing descendants only.** A plain heading with no TODO keyword is
  structure, not a task, so it is not in "N of M complete". The spec says "descendants in a
  closed state out of all of them"; this is the reading that matches org's own progress cookies.
  `projection/tree.py` explains it.
- **The owner role cannot be assigned from the settings page.** The owner comes from the
  `OWNER_EMAIL` setting; the page can only give the commenter or viewer role.
- **Access tokens need only `exp`.** `nbf` and `iat` are not required claims (design.md names
  `exp`, audience, issuer and an email claim).
- **The comment ledger is append-only.** `store/ledger.py` has no delete or update; the first
  author recorded for a comment id is permanent, so a rename never changes ownership. In the
  `own` thread scope a comment the ledger does not know is hidden from non-owners.
- **An unknown `COMMENT_THREAD_SCOPE` is read as `own`** (the stricter reading), although the
  settings loader only accepts `shared` and `own`.
- **Partial first read.** While the cold start is still reading, the pages show the items read so
  far with a "still loading" notice, never an empty list presented as "nothing shared".
- **State labels.** TODO, NEXT, WAIT, DONE and CANCELLED get plain labels (To do, Next, Waiting,
  Done, Cancelled). Any other keyword is shown exactly as it is, escaped.

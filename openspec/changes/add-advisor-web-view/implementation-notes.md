# Implementation notes: add-advisor-web-view

Working notes for the implementation of this change, kept next to the tasks so that a resumed
session (or the owner) can see what is done, what is partly done and what is blocked, and why.
A box in `tasks.md` is ticked only when the task's `Verify:` line passes. Where a task is built
but its verification needs something this environment lacks, the box stays open and the gap is
listed here.

## Environment limits met so far

- **No private backend image.** The claude-files-org image is private, so the real backend could
  not be run, and everything that needs it (task group 2, parts of 3, 5 and 8, and the integration
  job) is untested against the real thing. Code that talks to the backend is written against the
  tool signatures in design.md decisions 6, 9 and 11 and tested with fakes; the spike assumptions
  (design.md "Assumptions to verify") are **still unverified**.
- **Docker needs a hand-started daemon here.** No daemon runs by default, but
  `dockerd --storage-driver=vfs --iptables=false --bridge=none -H unix:///tmp/docker-test.sock`
  starts a throwaway one, Docker Hub pulls work, and builds work with `--network host` on a base
  image that already trusts the sandbox proxy's CA (`CONTAINER_TEST_BUILD_ARGS` in
  `tests/test_container_smoke.py`). That is how the image and the container smoke test were run for
  task 9.1. Containers run with `--network none` here (no bridge).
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
| 6 Access | Done | 6.1 to 6.10. `auth/factory.py` selects the provider from `AUTH_PROVIDER` (default `access`) and validates the settings each one needs. Accounts: `auth/passwords.py` (argon2id, length 12 to 1024, bundled common-password list), `auth/invitations.py` (single use, hashed, expiring), `auth/totp.py` (RFC 6238 vectors, single-use steps), `auth/secretbox.py` (AES-GCM, key derived from `SECRET_KEY`), `auth/throttle.py`, `auth/sessions.py`, `auth/accounts.py` (the service that ties them together and audits), `auth/accounts_provider.py` (the `__Host-session` cookie) and `web/accounts_pages.py` (login, logout, accepting an invitation, enrolling). The settings page issues and reissues invitations; `org-vitrine owner-reset` does the same for the owner from inside the container. `docs/access.md` is checked by `tests/test_access_doc.py` (every setting a provider reads is listed and explained; every command in it runs as written). Every guard has a mutation check that makes a test fail. The enrollment page is covered by the leak crawl and the form-protection meta-test but not by the automated axe run (it needs a live authenticator code); the login and invitation pages are. |
| 7 Pages | In progress | 7.1 to 7.3 done. 7.2: `tests/test_error_pages.py` triggers an internal error, missing items and addresses, refused roles and four kinds of backend failure, each with a canary in the exception, request and backend text, and checks that neither the page nor any log record carries it (mutation-checked). 7.3: `web/status_page.py` and `status.html` (owner only): sync state and code, last sync and last comment saved, outbox by status with the oldest waiting age, held comments with reattach and dismiss (audited), shared counts and the whole-file warning, the backend's write boundary in fixed words, contract problem codes, audit list, sync now. 7.4 done: `tests/test_leak_crawl.py` visits every route in the route table (so a new route is visited, or the crawl says it cannot fill a parameter) as the owner, a commenter, a viewer, a person with no role and a signed-out visitor, with hostile paths, queries and form values, a missing token or origin, a forced internal error and a failed sync, and scans status, headers, cookies and body for the canaries, raw backend ids, other people's addresses and the owner-only error code (over 500 requests; the meta-tests inject a canary into each rendered field and a raw id and show the crawl then fails; mutation-checked with a 404 page that echoes the address). `web/limits.py` adds the request body cap (256 KiB, fixed 413 page). 7.5 built, box left open: `tests/test_a11y.py` starts the service for real (uvicorn, pages filled from the fake backend, with a held comment, a conflict, a software write boundary and an archived item), drives Chromium through every page as the owner, a commenter, a viewer and a signed-out visitor in the light and dark colour schemes, runs axe-core (WCAG 2.0 to 2.2 A and AA and best practice) and a keyboard walk (skip link first and visible, every control reachable, focus outline on each), and passes with no violations of any impact. Mutation runs (muted text too pale, no skip link, no label) fail it. The default run skips it (`-m 'not a11y'`); the new `accessibility` job in `ci.yml` runs `pytest -m a11y` after `npm ci` (pinned, with a lock file) and `playwright install`. That job has never run on GitHub, so the Verify line ("runs in CI") is not proved yet. `docs/messages.md` lists every fixed message, and `tests/test_messages_doc.py` keeps it equal to the code in both directions. |
| 8 Comments | Partly done | 8.1, 8.2, 8.6 done. 8.2: `store/outbox.py` (typed queue, status machine), `comments/service.py` (acceptance, limits, ledger), tests kill the writer before each of its five steps and show one note, once. 8.3 to 8.5 are built (`sync/comment_writer.py`, `sync/step.py`: clean-worktree precondition, pull with rebase fallback, target resolution, id check, bounded stale and push retries, reconcile, hold and reattach) and tested against the in-process fake, but their Verify lines ask for integration tests against the real backend, the laptop helper and the SSH remote, so they stay open. 8.8 done (`docs/comments.md`, with `tests/test_comments_doc.py` tying the marker text, example note, limits table and agent-side sentence to the code; the sentence is copied from the merged claude-files-org#3). 8.7: `tests/test_comment_abuse.py` (50 cases: 25 org-structure lines, forged markers, long line, 30/31 lines, blank-line runs, 13 unusual-Unicode texts, a comment storm, forged item keys) passes, and each case checks through `tests/support/orgcheck.py` that only logbook notes were added and no item's state, dates, tags or properties changed. Four mutation checks (no `> ` prefix, format characters kept, no hourly limit, U+2028 not split) each make it fail. The Verify line also asks for the backend's own `org_lint` after each case; the fake has no such tool, so that half is open and the box stays unticked. |
| 9 Packaging | In progress | 9.1 built, box left open: `Dockerfile` (two stages, base pinned by tag and digest, hash-checked lock file, non-root uid 10001, bytecode compiled at build so a read-only root filesystem works, one process, health check on `/health`) and `.dockerignore` (allow-list). `tests/test_dockerfile.py` checks those promises on every machine; `tests/test_container_smoke.py` (marker `container`, new CI job `container`) builds the image and runs it with `--read-only`, `--cap-drop ALL`, `no-new-privileges`, a tmpfs and a volume, then checks health, uid, read-only root, the data volume, no published port, no logged secret, and scans every layer and the image configuration for key material (and proves the scan fails on a planted key). It passes against a local daemon and mutation runs (no `USER`, no health check) fail it; the Verify line says it must run in CI, which has not happened yet. | 9.2 done: `deploy/compose.yml` (service, backend, cloudflared; networks `backend` internal, `edge`, `egress`), a layout file (`compose.profile-a.yml`, `compose.profile-b.yml`), a provider file (`compose.access.yml`, `compose.accounts.yml`), `deploy/env.example` (placeholders only) and five unRAID templates in `deploy/unraid/`. `tests/test_deploy_templates.py` renders all four combinations with `docker compose config` in a clean environment and checks: no published port anywhere (rendered and in the text), the three networks and who is on each, every container read-only with all capabilities dropped and no-new-privileges, non-root users, pinned images (a variable with no default, and a tag that is not `latest`), secrets as files, the deploy key and the clone only in the backend, layout A strict and B dedicated, each provider's own settings only, and that the rendered service environment loads through `load_settings`. The unRAID templates are checked for no `Port` entries, hardening flags, pinned repositories, masked tokens and agreement with the compose variants. Mutation runs (a `ports:` entry, a `latest` tag, a dropped `internal: true`, a dropped `cap_drop`, a port in a template, a missing flag) each fail it. 9.3 built, box left open: `docs/deployment.md` (what runs, the three networks, the two layouts with what each protects and costs, the backend settings table, the statement that outside-scope pulls are unsupported, the residual risks). `tests/test_deployment_doc.py` parses the table and compares every row with what `docker compose config` renders for each layout, both ways (a row with no setting, a setting with no row, a different value, a setting documented as unset but present); mutation-checked. The Verify line compares with *the integration harness's* backend configuration, and that harness (group 2) does not exist, so the box stays open; the shipped compose files stand in for it. 9.4 built, box left open: `docs/operations.md` (install, rotation, upgrade, host pull, stuck-clone recovery per sync state, backup and restore, owner reset, Cloudflare outage, status page). `tests/test_operations_doc.py` runs every `bash` command in it (`check-config`, `owner-reset`, the secret generator and the SQLite backup command against a real database), requires a recovery row for every failure state and checks that the scripts and paths it names exist. The Verify line asks for a staging walk-through on a spare host and for runbook steps exercised in the integration suite; neither has happened. 9.5 built, box left open: `deploy/host/pull-clone.sh`, `heal-clone.sh`, `lib.sh` and `host.conf.example`; `tests/test_host_scripts.py` runs them for real against a bare repository, a service clone and an owner clone (22 tests: pull, replay of an unpushed commit, a dirty clone and a lock left alone, healing only after the delay, and refusals for a path that is not the work-tree root, a path that is not a clone, a different remote, a different branch and a bad configuration; six mutation runs fail it). The Verify line asks for the harness's SSH server, which does not exist (the sandbox has no `sshd` either), so the remote in the tests is a local path. 9.6 built, box left open: `.github/workflows/release.yml` (version tags only, never a fork, never a pull request, verify job then publish job with `packages: write` only there, SBOM and max provenance, no `latest`, tag must be on the default branch; actions pinned by commit) with `tests/test_release_workflow.py`; the dry run on a pre-release tag has not been done. |
| 10 Release readiness | In progress | 10.1 done: `docs/security.md` is the threat-model checklist. One row for each of the nine risks in the design and each of the eleven rows of the decision 5 leak table, each naming the tests that fail if its control breaks, a residual column for what no test here can show, and a table of the access controls the leak table does not list. `tests/test_security_doc.py` fails if a risk or a surface of `design.md` has no row (it compares with the design while the change is still in the tree), if a row names no test, only names the document's own tests, or names a test that does not exist, and the README and architecture map must link it. The walk found four surfaces with no direct test, now in `tests/test_leak_surfaces.py`: a `git_status` listing with file names and commit subjects never reaches the database, the logs or the stored sync code; the state inside a `stale` error never does either; backend `settings` values never reach the database, the logs or the contract report; and the web and auth packages import nothing from the backend package but the contract report, so raw backend output has no route to a template. Each fails under a mutation that leaks it. `line`, `cookie` and `child_count` were already covered by the allow-list tests and are cited, not re-tested. 10.3 done: the outbox is a typed queue in fact, not only in name. `Job.job_type` is a plain string (a known kind is still its `JobType` member), every comment-facing read (`with_status`, `pending_for_item`, `open_jobs`, `waiting_count`, `oldest_waiting_age`, `last_pushed_at`, `claim_next`) takes `job_type=JobType.COMMENT` by default so another kind is never shown, counted, limited or written as a comment, and `SyncStep` takes an optional list of `JobRunner`s that work after the comments and can fail without stopping the comment, the read or the tidying. `tests/test_roadmap_seams.py` queues a job of a second kind beside a comment and shows both are processed once and the comment path is unchanged; with no runner registered the second job is left alone; it also covers the reserved `attachments` field (empty, rendered nowhere) and that one table decides every action in `can` (swapping the table changes what a viewer may do with no caller changed). Six mutation runs fail it. |

## Runtime wiring

`runtime.py` builds the service (`build_runtime`), `sync/assemble.py` creates both backend clients
and the sync step (so only `sync/` reads the write token), `sync/gate.py` runs the startup
contract check before the first step and stops the worker in `misconfigured` on a mismatch, and
`cli.py` has `serve`, `check-config` and `owner-reset` (accounts provider only). A comment accepted
by the page nudges the worker so it is written within about a second instead of at the next
interval; the nudge never shortens a failure back-off.

## Decisions made without the owner (please confirm)

- **Messages were reworded** to plain sentences (the role table's errors now start with a capital and end with a full stop, for example "That person is already on the list."). The wording is the owner's to change; the test keeps `docs/messages.md` in step.
- **The accessibility check lives in `tests/a11y` (Node: axe-core 4.14.1 and Playwright 1.63.0, pinned with a lock file)** and in its own CI job, so the Python test run needs no browser. The hygiene check no longer scans `package-lock.json` for hostnames (a lock file is full of registry addresses), like the Python lock files.

- **Request bodies are capped at 256 KiB** (`web/limits.py`), above the longest comment even fully percent-encoded and far below anything that presses on memory. Not a setting. A person who may use a form is shown their own input again when it is refused (a comment's draft, an address typed into the settings); the crawl treats that as expected and sends canaries only to people the form refuses outright.

- **The status page is at `/status`,** linked from the owner's navigation. "Last push" is the newest time a comment reached `pushed` or `confirmed` in the outbox, so it reads "No comment has been saved yet" until one has, and may forget a push once confirmed comments are purged after their retention. The write boundary value `kernel` is shown as enforced by the kernel and `software` as a warning; any other value is shown as "not recognized" and never echoed (the real value set is design assumption 12 and unverified).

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
- **A note this service wrote before a restart is committed first.** If the worktree is dirty at
  the start of a write pass and the only changes are files in which a queued comment's id is
  already present, the writer commits those files (explicit path, message with the id only) before
  it pulls, because a pull over a dirty tree is refused. Any other change, or a change to a file
  that holds no such id, stops the worker in `unexpected_changes` and nothing is committed.
  This relies on the assumed `git_status` shape (a `changes` list with `path` and optional
  `in_scope`); assumption 9 in design.md covers it and the spike must confirm it.
- **Retry counts.** A stale item is re-read and retried three times after the first try; a push
  refused as non-fast-forward or stale-remote is pulled and pushed three times after the first
  try. Past those the comment goes back to `queued` with the code `stale` or `push_retry` and is
  tried again at the next step, so a busy file never blocks the other comments.
- **Pending comments in the thread.** A comment not yet in the file is shown from the outbox
  (text kept there until confirmed), labeled "Pending", or "Waiting for the owner" when held.
  The audience rules apply to it exactly as to a comment in the file. Items near the per-item
  limit may count a pushed comment twice until it is confirmed.
- **Limits apply to every role,** including the owner.
- **The forgery-check meta-test now sees included routers.** FastAPI 0.165 wraps `include_router`
  routes in a type without `path`, so the earlier meta-test skipped them silently;
  `tests/support/routes.py` flattens them and a mutation check shows the test fails when
  `require_post` stops checking the forgery token.
- **Accounts: an invitation adds the person's row when it is issued.** The people table is the
  one list of who has a role, so inviting someone puts them on it at once (with the role chosen),
  and removing the person ends their sessions, credentials and open invitations
  (`PeopleStore.on_remove`). Reissuing for the owner works with no table row.
- **Accounts made with the second factor off cannot sign in once it is required.** They have no
  secret to check, so the owner reissues their invitation. The reverse (turning it off) simply
  lets a password suffice; the service warns at every start while it is off.
- **Changing `SECRET_KEY` makes every enrolled authenticator unreadable** (the secret is sealed
  with a key derived from it, with the email as associated data). Documented in `docs/access.md`.
- **Throttle numbers** (the spec gives none): five failures for one email start a 30 second wait
  that doubles up to 15 minutes; twenty failures from one client address start a 60 second wait
  that doubles up to the same cap; an hour without a failure forgives the count. Waits are shown
  as HTTP 429 with `Retry-After`; keys are stored hashed. Failures are audited with the email as
  typed (or "(not an email address)"); blocked attempts are not audited except `login.blocked`
  once, when a wait starts.
- **The client address** comes only from the header named in `TRUSTED_IP_HEADER` (its last
  comma-separated element, which must parse as an address), otherwise from the connection itself.
- **Sessions:** idle 12 hours and absolute 7 days by default, refreshed at most once a minute,
  new identifier at every login. The pre-login forms (`/login`, `/accept/{token}`,
  `/accept/{token}/confirm`) check the same-origin proof only, since there is no identity to bind
  a forgery token to; a meta-test lists them by name so a new one is not exempt by accident.
- **Role checks that are not in `can`.** Three places still ask a role question directly rather than through `can`: who sees which comments (`comments/audience.py`), whether a viewer sees comments at all (`web/views.py`) and who sees the freshness notice (`web/freshness_view.py`). They are display rules about comment audiences, not access decisions, so 6.3's "every access decision goes through `can`" holds, but the delegation change (docs/roadmap.md) will have to turn them into permissions too.
- **A job runner never stops the comment path.** A runner that raises is held until the read and the tidying have run, then re-raised, so a broken second kind of job can only mark the sync as failed, never keep comments from being written.
- **The deployment's third network.** design.md decision 13 names `backend` and `edge`, but the backend must reach its git remote over SSH and `backend` is internal, so the compose files add `egress`, which holds the backend alone (never the service). On unRAID, whose templates attach one network, a `docker network connect` step is documented (`docs/deployment.md`).
- **Backend `user`, port and the `_FILE` form are assumptions.** The compose files give the backend `BACKEND_USER` (the uid:gid that owns the clone), assume port 8080 (`BACKEND_PORT`), and pass its two tokens as plain environment values because it is not known whether the private image reads `*_FILE`. None of this has run against the real image.

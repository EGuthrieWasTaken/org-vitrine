# Sync

How the service keeps its copy of the task list current, and what it says when it cannot.
The reasoning is in `openspec/changes/add-advisor-web-view/design.md`, decisions 6 and 9.

A page view never calls the backend. One worker does, on a schedule, and writes a snapshot
that pages read. When the backend, the network or git is unwell, pages keep showing the last
good snapshot, marked "may be out of date".

## One cycle

1. `git_pull`, fast-forward only. On `diverged` (an unpushed commit of the service's own) it
   pulls again with the rebase strategy. Any other pull failure ends the cycle.
2. List the task file with `tags=[ADVISOR_TAG]`, so untagged items are never requested.
   `state=all` returns open and closed items, and the reply carries the backend's `today`.
3. Ask the unfiltered file for one item and read only `total`, for the whole-file exposure
   check. The one item that comes back is not parsed or stored.
4. For each visible item whose revision is new or changed, `org_get_item` reads its logbook
   for advisor comments. An unchanged revision is not read again.
5. List each archive file. An archived item's visibility depends on `ARCHIVE_ITAGS`, which only
   `org_get_item` returns, so each archived item is read once and cached by revision. An
   archived item that is not visible is remembered by revision alone, with no content.
6. Write the snapshot, the revision cache, the time, the repository head and `today` in **one
   transaction**. A failure anywhere before this step changes nothing.

Private strings that cross the wire in steps 2 and 5 (ancestor titles, children under the hide
tag, the title and `ARCHIVE_OLPATH` of every archived item) are consumed by the projection and
reduced to one-way keys. They are not stored and not logged
(`tests/test_minimum_fetch.py::test_no_private_string_is_in_the_database`).

## Schedule

A cycle runs every `SYNC_INTERVAL_SECONDS` (default 60) and right after a comment is pushed.
The owner's "sync now" button asks for an extra cycle; it is accepted at most once every
30 seconds.

After a failure the worker waits `SYNC_INTERVAL_SECONDS` times two to the power of the number
of failures so far, minus one, with 20% jitter either way, and never more than 900 seconds.
States that need a person (a conflict, a change outside the folder, an unexpected change)
poll no more slowly than every 300 seconds, and a refused token no more slowly than every
600 seconds, so the page recovers soon after the problem is fixed. A rate-limit reply's
`Retry-After` is a floor.

A wrong configuration (`misconfigured`) is not retried on its own, because nothing changes
until the owner fixes the settings. "Sync now" and a restart both try again: starting the service
makes the next cycle due at once, whatever schedule the last run stored, so the startup check
against the backend always runs before the page is trusted again.

## States

The current state is shown to the owner only. Everyone else sees one fixed sentence when the
data may be out of date.

| State | Meaning | The page | The worker | The owner does |
|---|---|---|---|---|
| `ok` | The last cycle succeeded and the snapshot is complete. | Shows "as of" the sync time. | Next cycle in one interval. | Nothing. |
| `loading` | No cycle has finished yet, or the last one stopped early at its read limit. | Shows what is loaded and says it is still loading. | Next cycle in one interval; each cycle reads at most the budget minus 10 items. | Wait; a large history takes a few cycles. |
| `degraded` | The backend, the network or git is briefly unavailable, or answered oddly. | Last snapshot, marked out of date. | Backs off and retries. | Look at the backend container if it lasts. |
| `conflict` | A pull would conflict with the service's own unpushed commit. The tree is untouched. | Last snapshot, marked out of date. Comments keep queueing. | Retries slowly. | Resolve on the host, or reset the service's clone (docs/operations.md). |
| `behind_outside_scope` | The remote changed files outside the backend's folder (strict layout). | Last snapshot, marked out of date. | Retries slowly. | Run the host-side pull. |
| `unexpected_changes` | Uncommitted or out-of-scope changes the service did not make. | Last snapshot, marked out of date. | Retries slowly; never commits what it did not write. | Inspect the clone on the host. |
| `auth_failed` | The bearer token or the deploy key was refused. | Last snapshot, marked out of date. | Retries slowly. | Rotate the token or key, then "sync now". |
| `misconfigured` | The backend refused the Host header, the task file is not there, or the backend does not match the settings. | The owner sees the last snapshot, marked out of date. When the backend does not match the settings, everyone else is told the page is not available and sees no items, because the data may be misparsed. | Stops retrying on its own. | Fix the settings and restart, or "sync now". |

The state is stored (table `sync_state`) so it survives a restart.

## What each failure does

The code is the backend's own error code. The table is checked against the classifier
(`tests/test_sync_docs.py::test_the_failure_table_agrees_with_the_classifier`). HTTP 429 is
`degraded` with the backend's `Retry-After` honored and the service's own call budget halved
for a while. HTTP 421 is `misconfigured`. HTTP 401 and 403 are `auth_failed`. HTTP 5xx and
connection errors are `degraded`.

| Code | State | Why |
|---|---|---|
| `conflict` | `conflict` | Both sides changed the same lines. |
| `outside_scope` | `behind_outside_scope` | The pull would touch files outside the folder. |
| `outside_scope_commits` | `unexpected_changes` | A commit touches files outside the folder. |
| `dirty_worktree` | `unexpected_changes` | Uncommitted changes would be overwritten. |
| `auth_failed` | `auth_failed` | The token or key was refused. |
| `not_found` | `misconfigured` | The task file does not exist. |
| `contract_mismatch` | `misconfigured` | The backend's tags, keywords or timezone differ from the settings. |
| `git_busy` | `degraded` | Another git process holds the lock. |
| `locked` | `degraded` | Another git process holds the lock. |
| `uploads_in_flight` | `degraded` | An upload is in progress on the backend. |
| `network` | `degraded` | The backend could not be reached. |
| `timeout` | `degraded` | The backend did not answer in time. |

An item that disappears between the list and its read (a host-side pull moved the clone) is
`degraded` with the code `item_changed_during_read`, not `misconfigured`
(`tests/test_read_cycle.py::test_an_item_that_vanishes_between_list_and_read_is_a_transient_failure`).
A code the service does not know is recorded as `unknown`, and an unexpected exception as
`internal`; neither carries backend text.

## Renamed and refiled items

A page address is made from the item's backend id, so an item that is renamed or refiled gets a new address, and its comments (which live in its logbook) go with it. The address it had is not forgotten: the service keeps every public key it has ever shown, as a key and the time it was first seen and nothing else (no title, path or id), in `published_keys`. A request for one of those keys that no longer matches an item gets the fixed "This item has moved" page instead of the plain not-found page, so a person who followed an old link is told to look again from the list. The page is the same for every role and says nothing about the item. A key that never belonged to an item, and a backend id, still get the plain not-found page, and so does every non-owner while the backend does not match the settings. Tests: `tests/test_moved_page.py`.

## Freshness

Every page shows when its data was read. It says the data may be out of date when the last
good sync is older than `STALE_AFTER_SECONDS` (default 300) or the last cycle failed. Only the
owner sees the reason.

## Cost of a cold start

A first sync costs one pull, one list for the task file, one count, one list per archive file,
and one `org_get_item` for each visible item and each archived item. The service budgets
itself at half of the backend's rate limit (300 calls a minute by default), and a cycle reads
at most that budget minus 10 items, so a larger history loads over several cycles and says
"still loading" until it is done (`tests/test_read_cycle.py::test_a_cold_start_with_300_items_stays_within_the_budget_and_loads_progressively`).
Steady-state cycles read only items whose revision changed
(`tests/test_read_cycle.py::test_an_unchanged_file_costs_no_item_reads`).

**The cold-start cost against the real backend is not yet measured.** Task 2.5 (the spike) has
not run, because it needs the backend image and a Docker daemon. The test above runs against
the in-process stand-in, which encodes the assumed contract, so it shows the service's own call
count, not the backend's latency or whether it honors `limit` together with `total`.

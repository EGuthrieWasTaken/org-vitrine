## ADDED Requirements

### Requirement: Pages are served from a snapshot
The service SHALL read tasks through the backend only in a background worker, SHALL store the projected result as a snapshot together with the time and repository head it was read at, and SHALL serve every page from that snapshot. A page view MUST NOT call the backend.

#### Scenario: Visitors do not spend the backend budget
- **WHEN** many page views arrive within a minute
- **THEN** the number of backend calls in that minute is unchanged

#### Scenario: Backend outage
- **WHEN** the backend is unreachable
- **THEN** pages are still served from the last snapshot

### Requirement: The worker syncs on a schedule and on demand
The worker SHALL run a sync cycle at a configured interval (default 60 seconds), SHALL run one soon after a comment is pushed, and SHALL run one when the owner presses "sync now", which is itself rate limited. A cycle SHALL re-read an item's detail only when its revision has changed.

#### Scenario: Unchanged file
- **WHEN** a cycle finds every revision unchanged
- **THEN** it reads no item detail

#### Scenario: Cold start
- **WHEN** the service starts with no snapshot and many items
- **THEN** it loads them progressively within its call budget and pages say the data is still loading

### Requirement: The worker never leaves unexplained local changes
Before writing, the worker SHALL require that git status shows no uncommitted change in the backend's folder. If it does, the worker SHALL stop writing, enter the state `unexpected_changes`, show it to the owner, and keep queueing comments.

#### Scenario: Stray edit
- **WHEN** an operator edited the org file inside the service's clone by hand
- **THEN** the worker does not commit it and the owner's status page shows `unexpected_changes`

### Requirement: Only the files the service changed are committed
The service SHALL commit with an explicit list of the files its own write touched, and MUST NOT commit without such a list. A commit message SHALL contain only a fixed phrase and the comment id, and MUST NOT contain comment text or item titles.

#### Scenario: One comment, one file
- **WHEN** a comment is written to the task file
- **THEN** the resulting commit contains exactly that file, and its message names only the comment id

#### Scenario: Another file changed in scope
- **WHEN** a different file in the folder has an uncommitted change when a comment is written
- **THEN** that file is not part of the commit, and the worker reports `unexpected_changes` before starting

### Requirement: A stale revision is retried, not overwritten
When the backend refuses a note as stale, the worker SHALL re-read the item, check again that it is the same item and still visible, and retry with the new revision, at most three times. It MUST NOT discard another writer's change.

#### Scenario: Agent edited the same item
- **WHEN** an agent changes an item's state between the worker's read and its write
- **THEN** the worker re-reads, adds the note on the new revision, and the agent's state change is preserved

#### Scenario: Persistent staleness
- **WHEN** three retries in a row are stale
- **THEN** the comment returns to the queue for the next cycle and is not lost

### Requirement: Diverged branches are reconciled without losing either side
When a pull is refused because the service has an unpushed commit the remote lacks, the worker SHALL pull again with the rebase strategy, so its own commit is replayed on top. When a push is refused because the remote moved, the worker SHALL pull and push again, at most three times.

#### Scenario: Remote moved during the write
- **WHEN** the owner pushes from the laptop after the worker's pull and before its push
- **THEN** the worker pulls, replays its commit, pushes, and both changes are in the remote

### Requirement: A merge conflict wedges the worker, not the data
When a pull is refused as a conflict, the worker SHALL leave the clone untouched, enter the state `conflict`, keep every comment in the outbox, keep serving the last snapshot marked as possibly out of date, and show the owner the recovery steps. The worker SHALL resume by itself once a pull succeeds.

#### Scenario: Conflict then recovery
- **WHEN** a conflict is resolved on the host
- **THEN** the next cycle succeeds, the queued comments are written, and the state returns to healthy

#### Scenario: Reset of the service's clone
- **WHEN** the service's clone is reset to the remote and a queued comment's note was lost with it
- **THEN** the comment is written again exactly once

### Requirement: Changes outside the backend's scope are reported, not forced
When a pull is refused because the remote changed files outside the backend's scope, the worker SHALL enter the state `behind_outside_scope`, keep queueing comments, and show the owner that a host-side pull is needed. The service MUST NOT depend on the backend's setting that allows outside-scope pulls.

#### Scenario: Owner pushes an unrelated change
- **WHEN** the owner pushes a change to a file outside the org folder, in a same-repository deployment
- **THEN** the status page shows `behind_outside_scope`, and after the host-side pull the next cycle succeeds

### Requirement: Failures back off and are visible
The worker SHALL retry transient failures (network, timeouts, server errors, lock contention) with exponential backoff and a cap, SHALL honor a retry-after delay on rate limiting, and SHALL record the last error code and time. Authentication failure and misconfiguration SHALL stop retries and be shown to the owner.

#### Scenario: Rate limited
- **WHEN** the backend answers 429 with a retry delay
- **THEN** the worker waits at least that long and lowers its call rate

#### Scenario: Bad token
- **WHEN** the backend refuses the bearer token
- **THEN** the state becomes `auth_failed` and the owner's status page says so

### Requirement: Item identity is never made durable by changing the file
The service MUST NOT add identifier properties to the org file, and MUST NOT call any backend tool that changes tasks other than adding a note. After an item is renamed or refiled, the service SHALL treat the new id as a different item for page addresses and SHALL keep earlier comments, which live in the item's logbook, attached to it.

#### Scenario: Renamed item
- **WHEN** the owner renames a heading and syncs
- **THEN** the item appears under its new address with its comments, and the old address shows the fixed "moved" page

#### Scenario: No identifiers written
- **WHEN** the integration suite runs a full flow and diffs the org file
- **THEN** every added line belongs to a comment note

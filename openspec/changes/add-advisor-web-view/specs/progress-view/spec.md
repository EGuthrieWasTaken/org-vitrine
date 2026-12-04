## ADDED Requirements

### Requirement: The page shows state, dates and effort
For each visible item the page SHALL show its title, its TODO state with open items distinguished from closed ones, its scheduled date and time, its deadline, its closed date, and its effort when present. Items SHALL be grouped as they are nested in the file, counting only visible ancestors.

#### Scenario: An open item with dates
- **WHEN** a visible item is in state TODO, scheduled for 2026-03-10 and due 2026-03-14
- **THEN** the page shows the state, both dates and no closed date

#### Scenario: A completed item
- **WHEN** a visible item is DONE and was closed on 2026-02-02
- **THEN** the page shows it as completed with that closed date

#### Scenario: Nesting under a visible parent only
- **WHEN** a visible item has a visible parent and an untagged grandparent
- **THEN** it is shown under the parent, and the grandparent's title is not shown

### Requirement: Overdue items are marked
The page SHALL mark an open item as overdue when its scheduled date or its deadline is before the backend's current date, and SHALL list overdue items together at the top of the list view. The service MUST take "today" from the backend's response, in the owner's configured timezone, and MUST NOT use its own clock to decide.

#### Scenario: Past deadline
- **WHEN** the backend reports today as 2026-03-15 and an open item has a deadline of 2026-03-14
- **THEN** the item is marked overdue and appears in the overdue group

#### Scenario: Closed items are never overdue
- **WHEN** a DONE item has a deadline in the past
- **THEN** it is not marked overdue

#### Scenario: Different server timezone
- **WHEN** the service's host clock is in another timezone than the backend's
- **THEN** overdue marking is unchanged, because it uses the backend's date

### Requirement: Progress is computed from visible items
The page SHALL show progress for each visible item that has visible descendants, as the number of those descendants in a closed state out of all of them, including descendants that were archived (see below). A closed state SHALL count as complete, as org's own progress cookies do, and SHALL still be labeled with its own keyword. The service MUST NOT use the backend's progress cookie or child count, because they include hidden items.

#### Scenario: Three of four complete
- **WHEN** a visible project has four visible children and three are in closed states
- **THEN** the page shows 3 of 4 complete

#### Scenario: Hidden child does not change the figure
- **WHEN** one more child of the project carries the hide tag
- **THEN** the figure is still 3 of 4, and nothing shows that a hidden child exists

#### Scenario: Cancelled work is labeled
- **WHEN** a child is in state CANCELLED
- **THEN** it counts as closed and is labeled Cancelled, not Done

### Requirement: Completed work stays visible after archiving
The service SHALL read the archive files and show visible archived items in a read-only "Completed and archived" section. An archived item SHALL be visible when its own tags, or the inherited tags recorded when it was archived, include the shared tag and not the hide tag. An archived item whose recorded original location matches a visible project SHALL count in that project's progress. The recorded original location MUST be compared in a way that never shows its text to a non-owner.

#### Scenario: Archived child of a visible project
- **WHEN** a project has six closed children that were archived and four remaining children
- **THEN** the project's progress counts all ten children

#### Scenario: Visibility inherited at archive time
- **WHEN** an archived item has no tags of its own and its recorded inherited tags include `advisor`
- **THEN** it appears in the archived section

#### Scenario: Archived item of an untagged project
- **WHEN** an archived item has neither own tags nor recorded inherited tags that include `advisor`
- **THEN** it appears nowhere

#### Scenario: Parent was renamed
- **WHEN** an archived item's recorded original location no longer matches any visible project
- **THEN** it appears in the flat archived section and counts in no project

#### Scenario: Comments are closed on archived items
- **WHEN** a commenter views an archived item
- **THEN** no comment form is offered

### Requirement: Every page says how fresh it is
Every page SHALL show when its data was last read from the backend. When the last successful read is older than a configured threshold, or the most recent attempt failed, every page SHALL say that the data may be out of date, with fixed text. Only the owner SHALL see the reason.

#### Scenario: Healthy
- **WHEN** the last sync succeeded two minutes ago
- **THEN** pages show the time and no warning

#### Scenario: Backend unreachable
- **WHEN** the backend has been unreachable for ten minutes
- **THEN** pages still show the last snapshot, marked as possibly out of date, and the advisor sees no technical detail

#### Scenario: Loading
- **WHEN** the first sync has not finished
- **THEN** pages say the data is still loading rather than showing an empty list as if nothing were shared

### Requirement: The owner has a status page
The owner's status page SHALL show the sync state and its last error code, the time of the last successful sync and last push, the comment outbox by status, comments needing attention with options to reattach or dismiss each, the number of visible items and any whole-file exposure warning, the backend's reported write boundary, and the audit list of role changes. It MUST NOT show raw backend output.

#### Scenario: Wedged
- **WHEN** a pull is refused because of a conflict
- **THEN** the owner's status page shows the state "conflict", the age of the oldest waiting comment and the recovery steps

#### Scenario: Reattach
- **WHEN** a comment needs attention and the owner picks the correct item
- **THEN** the comment is queued for that item and the advisor's thread shows it as pending

### Requirement: Empty and unfamiliar states are handled
The page SHALL show a plain message when no items are visible, and SHALL show items in states it does not recognize using the keyword text, without failing.

#### Scenario: Nothing shared yet
- **WHEN** no item carries the `advisor` tag
- **THEN** the advisor sees a message that nothing has been shared yet

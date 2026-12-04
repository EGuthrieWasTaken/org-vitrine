## ADDED Requirements

### Requirement: Non-owners see only advisor-tagged subtrees
The service SHALL show a non-owner an item only when the tag `advisor` is among the item's own or inherited tags. An item with no `advisor` tag, own or inherited, MUST NOT appear in any response to a non-owner, in any form.

#### Scenario: Tagged heading exposes its children
- **WHEN** a heading is tagged `advisor` and has untagged child items
- **THEN** the heading and its children are visible, because the children inherit the tag

#### Scenario: Untagged item is invisible
- **WHEN** a heading and all its ancestors lack the `advisor` tag
- **THEN** no page, fragment, error message or log line shows its title, state or dates

#### Scenario: Visible item under an untagged parent
- **WHEN** an item tagged `advisor` sits under a parent that is not tagged
- **THEN** the item is shown as a top-level entry and the parent's title appears nowhere

### Requirement: A subtree can be hidden under a visible parent
When a hide tag is configured (by default `noadvisor`), an item that carries it, own or inherited, SHALL NOT be visible to non-owners even when it also inherits the advisor tag.

#### Scenario: Hidden child of a visible project
- **WHEN** a child of an `advisor` project is tagged `noadvisor`
- **THEN** the child and its descendants are absent from every non-owner response, and no count shows that they exist

#### Scenario: Hide tag turned off
- **WHEN** the deployment configures no hide tag
- **THEN** every item under a visible heading is visible, and a `noadvisor` tag has no effect

### Requirement: Pages are built from an allow-list
The service SHALL build everything it renders from a fixed set of named fields: a public item key, title, state, whether the item is open, allow-listed tags, scheduled date, deadline, closed date, effort, progress figures computed from visible items, and comments. It MUST NOT build pages by removing fields from a backend response.

#### Scenario: Backend adds a field
- **WHEN** the backend begins returning a new field in its item payload
- **THEN** the field does not appear on any page until it is added to the allow-list on purpose

### Requirement: Backend-only fields are never forwarded
The service MUST NOT send to a non-owner the item `path`, `line`, `cookie`, child count, `properties`, any `ARCHIVE_*` value, the backend's `settings`, the backend's `stale` error contents, raw file names or paths, or raw git output.

#### Scenario: Ancestor titles
- **WHEN** a visible item's backend path contains the title "Private Ancestor Canary"
- **THEN** that string appears in no body, header, cookie, URL or log line of any non-owner exchange

#### Scenario: Archive properties
- **WHEN** an archived visible item has an original outline path property naming an untagged parent
- **THEN** that parent title appears in no non-owner exchange

#### Scenario: Counts of hidden children
- **WHEN** a visible project has a hidden child
- **THEN** the project's displayed progress and child counts are computed from visible items only

#### Scenario: Stale error content
- **WHEN** the backend refuses an edit as stale and returns the item's current state
- **THEN** the user sees a fixed message and none of that state

### Requirement: Backend ids never reach a browser
Pages, links, forms and cookies SHALL use opaque public keys that cannot be computed without a server secret. A raw backend id MUST NOT appear in any response, because it is a hash of a path that includes private titles.

#### Scenario: Link to an item
- **WHEN** a page links to an item
- **THEN** the link contains a public key and no `o_` id

#### Scenario: Guessing
- **WHEN** a caller submits a backend id as an item address
- **THEN** the service answers with the fixed not-found page

### Requirement: Free text is not shown unless approved
The service SHALL NOT show item bodies or logbook notes that are not advisor comments. Tags SHALL be shown only if they are on the configured allow-list, which is empty by default.

#### Scenario: Body text
- **WHEN** a visible item has body text and logbook entries for reschedules
- **THEN** none of that text appears in any non-owner response

#### Scenario: Private tag
- **WHEN** a visible item carries a tag that is not on the allow-list
- **THEN** the tag is not shown

### Requirement: Visibility is checked again at write time
The service SHALL re-evaluate an item's visibility and identity from fresh backend data immediately before writing a comment to it. A comment MUST NOT be written to an item that is no longer visible to non-owners.

#### Scenario: Tag removed after the page loaded
- **WHEN** a commenter submits a comment on an item whose `advisor` tag was removed after the page was rendered
- **THEN** nothing is written to the item and the comment is held for the owner

### Requirement: Whole-file exposure is flagged
The service SHALL warn the owner when every item the backend lists is visible to non-owners, because that usually means a file-wide tag was set by mistake.

#### Scenario: File-wide tag
- **WHEN** the visible count equals the total count and exceeds a small threshold
- **THEN** the owner's status page shows a warning, and non-owners see no change

### Requirement: Errors and logs carry no task content
Error pages SHALL use fixed text and a request id. Logs MUST record request ids, public item keys, role names and error codes, and MUST NOT record item titles, comment text or backend payloads.

#### Scenario: Server error
- **WHEN** rendering a page fails
- **THEN** the response contains a request id and no exception text

#### Scenario: Log review
- **WHEN** the test suite runs a full flow and collects the service's logs
- **THEN** none of the canary strings from the fixture appear in them

### Requirement: The owner sees the advisor's view
The owner's pages SHALL show exactly what a non-owner would see, plus operational status, so the owner can check what is shared. The service MUST NOT store, show or log items that are not visible to non-owners.

#### Scenario: Owner preview
- **WHEN** the owner opens the item list
- **THEN** the items shown are the same as an advisor sees, and an untagged item is absent

### Requirement: Visibility policy is set by configuration
The deployment SHALL decide, through configuration with safe defaults, which tag marks an item as shared (default `advisor`), which tag hides a subtree under a shared parent (default `noadvisor`, and none when set empty), and which tags non-owners may see on an item (default none). The service MUST NOT hard-code these names, and the scenarios in this capability use the defaults.

#### Scenario: Renamed share tag
- **WHEN** the shared tag is configured as `shared` and an item is tagged `shared`
- **THEN** the item is visible, and an item tagged `advisor` is not

#### Scenario: Tag allow-list
- **WHEN** the visible-tags list is `research` and a visible item carries the tags `research` and `partner`
- **THEN** only `research` is shown

#### Scenario: Unsafe configuration
- **WHEN** the shared tag and the hide tag are configured to the same name
- **THEN** the service exits with a message naming the settings

#### Scenario: Tag missing in the backend
- **WHEN** a configured tag is not in the backend's allowed tag list
- **THEN** the service reports `misconfigured` to the owner and shows non-owners no items

## Why

The owner's advisor wants to follow progress on tasks and projects and to comment on them, but the tasks live in an Emacs org file that only the owner and the owner's AI agents can reach. Sending status by hand is slow and goes stale. This change adds a small web page the advisor can open, without giving the advisor, or the service behind the page, any way to damage the org file or to reach anything else in the owner's repository.

## What Changes

- **New service, `org-vitrine`.** A separate, self-hosted web service (Python 3.12, FastAPI, server-rendered pages, SQLite, one Docker container). It does not live inside claude-files, because an extension can only add MCP tools and claude-files authenticates with two shared tokens and has no users.
- **Read path.** The service reads tasks only through the `org_*` and `git_*` MCP tools of a second claude-files-org instance, never from the file directly. It keeps a cache of what it read and renders pages from that cache.
- **Write path.** The only write is an advisor comment, stored with `org_add_note`, labeled with the author's name, committed with `git_commit(paths=...)` for the files it changed, and pushed. A comment is first saved in a durable outbox, so it is never lost when git is busy, diverged or conflicted.
- **Roles and login.** Owner, commenter and viewer, with no access by default. The login provider is a deployment setting: Cloudflare Access (the default, where the service verifies the signed token, not a bare header) or invitation-only app-managed accounts with a second factor. Roles are managed on an owner-only settings page and stored in the service's own database, not in the org file.
- **Visibility.** Non-owners see only subtrees tagged `:advisor:` (the tag name, an optional hide tag and the tags shown to non-owners are settings), and only through an allow-list of fields. Untagged parent titles, archive properties, line numbers and counts of hidden items never reach a non-owner.
- **What the page shows.** State, scheduled dates, deadlines, overdue items and progress, including completed work and archived items, which stay on the page after they leave the inbox file.
- **Credential boundary.** The service holds only the second instance's two bearer tokens. That instance has its own clone and its own deploy key. The change documents the exact deployment settings, and what the git scope rules protect and what they cost (design.md, "Credential boundary").
- **Deployment and CI.** Docker on unRAID behind a Cloudflare Tunnel, free to run. GitHub Actions from the first implementation task, including integration tests against a real claude-files-org container with an sshd service container as the git remote.
- **Roadmap.** `docs/roadmap.md` sketches two later changes (file attachments stored outside git, and owner-only AI delegation) and the seams this change leaves open for them.

This change is **planning only**. It produces the OpenSpec documents and the roadmap. It writes no application code.

## Capabilities

### New Capabilities

- `advisor-access`: choosing the login provider, Cloudflare Access identity, the three roles, no access by default, and the owner-only settings page.
- `app-managed-accounts`: the alternative login provider: invitations, passwords, a second factor, throttling, sessions and recovery without email.
- `advisor-visibility`: which items a non-owner may see, and the allow-list projection that guarantees nothing else leaks.
- `progress-view`: what the page shows (state, dates, overdue, progress, completed and archived work) and how fresh it is.
- `advisor-comments`: composing, hardening, labeling and storing a comment, and never losing one.
- `org-sync`: pulling, committing and pushing through the git tools, `stale` revisions, diverged branches, conflicts, and item identity across renames and refiling.
- `org-backend-boundary`: the credentials the service holds, how it calls `/mcp` (auth header, Host header, shared rate limit) and the git scope profile that backs it.
- `deployment-and-ci`: the container, the tunnel, the free-to-run constraint, and continuous integration against a real backend.

### Modified Capabilities

None. This repository has no existing specs.

## Impact

- **This repository.** New `openspec/` tree, `docs/roadmap.md`. Later changes add `src/`, `tests/`, a `Dockerfile` and `.github/workflows/`.
- **claude-files-org (second instance).** A new deployment of an existing image, with different settings. `advisor` must be added to `ORG_TAGS` on both instances. No code change is needed there for this change. One small change, approved by the owner, belongs to that repository: a line in its agent-facing instructions saying that notes starting with the advisor marker are untrusted text. It is a separate pull request there (task 8.9).
- **The owner's org repository.** Receives commits from the service: one note per advisor comment, nothing else. The owner's laptop and agents keep syncing through git as before.
- **Cloudflare.** One Tunnel, and with the default provider one Access application, both on the free plan. No Cloudflare API token is stored in the service.
- **unRAID.** Two containers on a private Docker network: the existing-style claude-files-org instance (no published port) and the web service.

## Out of Scope

- Editing, creating, closing, rescheduling or archiving tasks from the web. The only org write is `org_add_note`.
- Editing or deleting a comment from the web. The org file is append-only for the service; the owner changes it in Emacs.
- File attachments and AI delegation. They are designed not to be blocked by this change (docs/roadmap.md) and are not built here.
- Email or push notification of new comments (decided: not in the first release).
- Multiple org files for multiple owners, or per-person visibility rules beyond the three roles.
- A mobile app, a public API, or an export format.
- Any change to claude-files or claude-files-org code.

## Decisions

The ten open questions were answered by the owner. Answers 5 to 8 are environment variables, so the owner can change them per deployment without a code change (design.md decision 15).

1. **What the advisor sees of an item.** Decided: title, state, scheduled date, deadline, closed date, effort, progress, and advisor comments. Not the body, and not other logbook notes.
2. **Notification of new comments.** Decided: none in the first release. New comments show on the owner's status page and in the org logbook.
3. **Archived work.** Decided: a read-only "Completed and archived" section from the archive files, counted in project progress, with comments closed. The archive files go in the second instance's `ORG_FILES`.
4. **Git layout.** Decided: a dedicated org repository is the target. The same-repository layout with strict scope and a host-side pull is the supported interim. `GIT_PULL_OUTSIDE_SCOPE=true` is not supported. Splitting the repository is the owner's work, outside this change.
5. **Login provider.** Setting `AUTH_PROVIDER`: `access` (default, Cloudflare Access) or `accounts` (app-managed). Both are specified and built (capabilities `advisor-access` and `app-managed-accounts`).
6. **Hiding part of a shared subtree.** Setting `ADVISOR_HIDE_TAG`: default `noadvisor`, empty turns the feature off. The shared tag itself is `ADVISOR_TAG` (default `advisor`).
7. **Tags shown to non-owners.** Setting `ADVISOR_VISIBLE_TAGS`: default none.
8. **Who sees which comments.** Settings `VIEWER_SEES_COMMENTS` (default `true`) and `COMMENT_THREAD_SCOPE` (`shared`, the default, or `own`). The owner always sees all.
9. **Companion change to claude-files-org.** Approved: one sentence in its agent-facing instructions. A separate pull request in that repository (task 8.9).
10. **CI access to the claude-files-org image.** Approved. The preferred mechanism stores no secret: grant this repository's workflows read access in the package settings. Fine-grained personal tokens do not cover the container registry, so the fallback is a classic token limited to `read:packages`, stored as an Actions secret. The integration job skips with a visible notice when the image cannot be pulled (design.md decision 12).

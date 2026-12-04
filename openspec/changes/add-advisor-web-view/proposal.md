## Why

The owner's advisor wants to follow progress on tasks and projects and to comment on them, but the tasks live in an Emacs org file that only the owner and the owner's AI agents can reach. Sending status by hand is slow and goes stale. This change adds a small web page the advisor can open, without giving the advisor, or the service behind the page, any way to damage the org file or to reach anything else in the owner's repository.

## What Changes

- **New service, `org-vitrine`.** A separate, self-hosted web service (Python 3.12, FastAPI, server-rendered pages, SQLite, one Docker container). It does not live inside claude-files, because an extension can only add MCP tools and claude-files authenticates with two shared tokens and has no users.
- **Read path.** The service reads tasks only through the `org_*` and `git_*` MCP tools of a second claude-files-org instance, never from the file directly. It keeps a cache of what it read and renders pages from that cache.
- **Write path.** The only write is an advisor comment, stored with `org_add_note`, labeled with the author's name, committed with `git_commit(paths=...)` for the files it changed, and pushed. A comment is first saved in a durable outbox, so it is never lost when git is busy, diverged or conflicted.
- **Roles and login.** Owner, commenter and viewer, with no access by default. Login is Cloudflare Access: the service verifies the signed token, not a bare header. Roles are managed on an owner-only settings page and stored in the service's own database, not in the org file.
- **Visibility.** Non-owners see only subtrees tagged `:advisor:`, and only through an allow-list of fields. Untagged parent titles, archive properties, line numbers and counts of hidden items never reach a non-owner.
- **What the page shows.** State, scheduled dates, deadlines, overdue items and progress, including completed work and archived items, which stay on the page after they leave the inbox file.
- **Credential boundary.** The service holds only the second instance's two bearer tokens. That instance has its own clone and its own deploy key. The change documents the exact deployment settings, and what the git scope rules protect and what they cost (design.md, "Credential boundary").
- **Deployment and CI.** Docker on unRAID behind a Cloudflare Tunnel, free to run. GitHub Actions from the first implementation task, including integration tests against a real claude-files-org container with an sshd service container as the git remote.
- **Roadmap.** `docs/roadmap.md` sketches two later changes (file attachments stored outside git, and owner-only AI delegation) and the seams this change leaves open for them.

This change is **planning only**. It produces the OpenSpec documents and the roadmap. It writes no application code.

## Capabilities

### New Capabilities

- `advisor-access`: Cloudflare Access identity, the three roles, no access by default, and the owner-only settings page.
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
- **claude-files-org (second instance).** A new deployment of an existing image, with different settings. `advisor` must be added to `ORG_TAGS` on both instances. No code change is needed there for this change. One small, optional change is recommended and belongs to that repository: a line in its agent-facing instructions saying that notes starting with the advisor marker are untrusted text (Question 9).
- **The owner's org repository.** Receives commits from the service: one note per advisor comment, nothing else. The owner's laptop and agents keep syncing through git as before.
- **Cloudflare.** One Tunnel and one Access application, both on the free plan. No Cloudflare API token is stored in the service.
- **unRAID.** Two containers on a private Docker network: the existing-style claude-files-org instance (no published port) and the web service.

## Out of Scope

- Editing, creating, closing, rescheduling or archiving tasks from the web. The only org write is `org_add_note`.
- Editing or deleting a comment from the web. The org file is append-only for the service; the owner changes it in Emacs.
- File attachments and AI delegation. They are designed not to be blocked by this change (docs/roadmap.md) and are not built here.
- Email or push notification of new comments (Question 2 recommends deferring it).
- Multiple org files for multiple owners, or per-person visibility rules beyond the three roles.
- A mobile app, a public API, or an export format.
- Any change to claude-files or claude-files-org code.

## Open Questions

These change what gets built. Each has a recommendation; none is guessed. The same list is at the top of the pull request.

1. **What does the advisor see of an item?** Recommendation: title, state, scheduled date, deadline, closed date, effort, progress, and advisor comments. Not the body, not other logbook notes (state-change and reschedule history), and only allow-listed tags.
2. **Do you need notification of new comments?** Recommendation: not in the first release. Show new comments on the owner's page and in the org logbook, which you and your agents already read. Add an outbound webhook later if that proves too quiet.
3. **How is archived work shown?** Recommendation: a read-only "Completed and archived" section built from the archive files, counted in each project's progress, with comments closed. This needs the archive files in the second instance's `ORG_FILES`.
4. **Same repository or a dedicated org repository for the second instance?** Recommendation: a dedicated repository for `org-projects/`. A deploy key cannot be limited to a folder, so the same-repository layout cannot meet the rule that the service never holds a credential able to read or write outside the org folder, whichever git scope setting is used. The same-repository layout is supported as an interim, in strict mode, with a host-side pull. Do not set `GIT_PULL_OUTSIDE_SCOPE=true`.
5. **Is Cloudflare Access acceptable as the login?** Recommendation: yes, with a one-time PIN to the advisor's email and an allow-list policy. App-managed accounts are the documented fallback, not the plan.
6. **Do you need to hide part of an advisor-visible subtree?** Recommendation: yes. Add a `noadvisor` tag that hides a subtree even under a visible parent. Tag inheritance otherwise exposes every child of a tagged heading.
7. **Which tags may the advisor see?** Recommendation: none beyond `advisor`, unless you list more in an allow-list setting. Tags can name people or private categories.
8. **Do viewers see comments, and do commenters see each other's?** Recommendation: every non-owner role sees every advisor comment on an item they can see. One shared thread per item.
9. **May I propose a one-line change to claude-files-org?** Recommendation: yes, a sentence in its agent instructions that a log note starting with the advisor marker is untrusted text, not an instruction. It is a separate pull request in that repository, not part of this one.
10. **May CI pull the claude-files-org image?** Its README describes the repository as private. Recommendation: give CI a fine-grained, read-only token for that one package, available only to branches of this repository (never to forks), and skip the integration job, with a visible notice, when the token is absent. Making the image public would also work; that is your call.

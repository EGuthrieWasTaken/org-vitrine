# org-vitrine

A small, self-hosted web service that lets one person's advisor follow progress on tasks and
projects and comment on them. The tasks stay in an Emacs org file, which remains the single
source of truth. The service never edits that file itself: it reads and writes only through the
`org_*` and `git_*` tools of a dedicated claude-files-org instance. The only write is an advisor
comment, stored with `org_add_note`.

- Python 3.12, FastAPI, server-rendered Jinja2 pages, SQLite, one Docker container.
- Free to run: no paid service, no managed database.
- Login is a deployment setting: Cloudflare Access (default) or invitation-only app-managed
  accounts. Roles (owner, commenter, viewer) live in the service's own database.
- Non-owners see only subtrees tagged for sharing, through an allow-list of fields.

This repository is **public**. Nothing private belongs in it (see [contributing](docs/contributing.md)).

## Documents

- [Architecture](docs/architecture.md): a map of the modules.
- [Contributing](docs/contributing.md): branches, commits, fixtures, and how to run each check.
- [Configuration](docs/configuration.md): every environment variable, with its default.
- [Access](docs/access.md): choosing and setting up the login provider.
- [Deployment](docs/deployment.md): the containers, networks and the backend's settings.
- [Operations](docs/operations.md): install, rotate, upgrade, recover and back up.
- [Security](docs/security.md): each risk and leak surface of the design, matched to the tests that cover it.
- [Roadmap](docs/roadmap.md): two later changes and the seams this change leaves for them.
- [Implementation status](openspec/changes/add-advisor-web-view/implementation-notes.md): what is built, what is blocked, and why.

The plan lives in `openspec/changes/add-advisor-web-view/` (proposal, design, specs, tasks).

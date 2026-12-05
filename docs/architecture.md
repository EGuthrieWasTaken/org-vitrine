# Architecture

A short map of the code. The reasoning is in `openspec/changes/add-advisor-web-view/design.md`;
this page only says where things live.

```
browser -> web layer -> projection -> snapshot (SQLite) <- sync worker -> backend client -> claude-files-org
                \-> roles / identity                           \-> outbox (comments)
```

Two rules shape the layout:

1. A browser only receives data that passed through the projection. The projection is the only
   code that builds template data, from named fields (an allow-list), never by removing fields.
2. A page view never calls the backend. Only the sync worker does, so visitors cannot spend the
   backend's shared rate limit.

| Module (`src/org_vitrine/`) | What it does | Design |
|---|---|---|
| `app.py` | Application factory, security headers, routes wiring | decision 1 |
| `settings.py` | Every environment variable, typed, validated, documented | decision 15 |
| `backend/` | Thin MCP client over httpx, error mapping, rate budget, startup contract check | decision 11 |
| `projection/` | Visibility predicate, `PublicItem` allow-list, tree, progress, archive matching | decisions 5, 7 |
| `store/` | SQLite schema, migrations, snapshot, sync state | decision 1, 6 |
| `sync/` | Read cycle, outbox worker, write sequence, state machine | decisions 6, 9, 10 |
| `auth/` | Identity providers (Cloudflare Access, app-managed accounts), roles, forgery protection | decisions 3, 4 |
| `comments/` | Sanitizing, note format, parser, limits, audience | decision 8 |
| `web/` | Routes, templates, error pages, owner status page | decisions 5, 6 |
| `runtime.py` | Builds the running service from the settings: database, provider, sync worker (its lifespan), application | decisions 1, 6, 11 |
| `cli.py` | `serve`, `check-config` and `owner-reset` (accounts provider only) commands | decision 3 |

Only `sync/` may import the backend's write client; a test enforces it (`tests/test_write_boundary.py`).
`sync/assemble.py` is where both backend clients are created, so the write token is read nowhere else.
The worker runs inside the application's lifespan; before its first step it runs the startup contract
check (`sync/gate.py`), and a mismatch stops it in the `misconfigured` state.

Documents that grow with the code: [configuration](configuration.md) (generated from
`settings.py`), `sync.md`, `access.md`, `backend-contract.md`, `comments.md`, `deployment.md`,
`operations.md`, [security](security.md) (the threat-model checklist) and `messages.md`, each
added by the task group that builds the behavior it describes.

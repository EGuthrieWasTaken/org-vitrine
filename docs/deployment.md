# Deployment

How the service, its dedicated backend and the tunnel fit together on one Docker host (unRAID or
any other), and exactly how the backend must be configured. The files are in `deploy/`; the steps
to install, upgrade and recover are in [operations](operations.md); logging in is in [access](access.md).

## What runs

| Container | Image | Networks | Holds |
|---|---|---|---|
| `org-vitrine` | this repository's image, pinned by version | `backend`, `edge` | The SQLite volume at `/data`, the two backend tokens and `SECRET_KEY` as files. Never the deploy key. |
| `org-backend` | the owner's claude-files-org image, pinned by version | `backend`, `egress` | Its own git clone, the deploy key and `known_hosts` (read-only). |
| `cloudflared` | the Cloudflare image, pinned by version | `edge` | The tunnel token, as a file. |

- `backend` is a Docker network with `internal: true`: nothing on it can reach out, and nothing outside
  can reach in. Only the service and its backend are on it, so nothing else can spend the backend's
  shared rate limit.
- `edge` joins the service and `cloudflared`. The Access provider needs the way out it gives the
  service (to fetch Cloudflare's public keys); the accounts provider does not use it.
- `egress` holds the backend alone, so that it can reach its git remote over SSH. It is not shared with
  the service.
- No container publishes a host port. The tunnel is the only way in; point its public hostname at
  the container `org-vitrine`, port 8000, in the Zero Trust dashboard.
- Every container runs as a non-root user with a read-only root filesystem, every capability
  dropped, `no-new-privileges` and a tmpfs for `/tmp`. The compose files and the unRAID templates
  say so, and `tests/test_deploy_templates.py` fails if one stops saying it.
- Images are pinned by an exact version (a digest is better). The compose files refuse to start
  without `VITRINE_IMAGE`, `BACKEND_IMAGE` and `CLOUDFLARED_IMAGE`, and nothing in them defaults to
  a moving tag.

Choose one file per column and join them (`COMPOSE_FILE` in your private `.env`, see
`deploy/env.example`):

| Base | Layout | Login provider |
|---|---|---|
| `compose.yml` | `compose.profile-a.yml` or `compose.profile-b.yml` | `compose.access.yml` or `compose.accounts.yml` |

On unRAID the compose files run through the Compose Manager plugin. The XML templates in
`deploy/unraid/` do the same job one container at a time, with one catch: unRAID attaches a single
network to a container. Create the networks `backend` (internal), `edge` and `egress` first; after
the first start of the service run `docker network connect backend org-vitrine`, and of the backend
`docker network connect --alias org-backend.test backend org-backend`, and again after every update
(an update recreates the container). The compose files have no such step.

## The backend's layouts

The service must never hold a credential that can read or write outside the org folder, and the
repository behind that folder also holds the owner's Emacs configuration. A deploy key cannot be
limited to a folder, so what can be done depends on the layout.

| Layout | Settings | What it protects | What it costs |
|---|---|---|---|
| **A. Strict, same repository** (interim) | Nested mounts (root read-only, `.git` and `org-projects` writable) and `GIT_PULL_OUTSIDE_SCOPE=false` | The kernel stops any file-tool bug from writing outside `org-projects`. The backend never authors anything outside it. | The key is still repository-wide, and the whole repository is readable inside the container. The backend wedges whenever the owner pushes outside `org-projects`, until someone pulls on the host (see [operations](operations.md)). |
| **B. Dedicated repository** (recommended) | One repository that holds only the org folder; the clone is the served folder, with no `GIT_REPO_ROOT` | A stolen key can touch only org files. No outside-scope wedge exists, and nothing else is readable in the container. | A migration of the owner's laptop and primary instance to the new repository. That is the owner's own work, outside this change. |

The service is identical under both: only the backend's mounts and settings differ, so a deployment
can start on A and move to B without a code change.

**Pulls that bring in changes outside the org folder are not supported.** The setting
`GIT_PULL_OUTSIDE_SCOPE=true` ends the wedge in layout A, but it needs the repository root mounted
read-write, which gives up the kernel-enforced boundary, and it leaves the repository-wide key as it
was. The service never relies on it, the templates never set it, and the status page warns when the
backend reports a software-only write boundary in layout A.

## Settings for the backend instance

Values in angle brackets are chosen at deployment time and never committed. `unset` means the
setting is not given at all. The same table is what `compose.profile-a.yml`, `compose.profile-b.yml`
and `compose.yml` render; `tests/test_deployment_doc.py` fails if a row and the rendered
configuration disagree, or if a setting appears on one side only.

| Setting | Layout A | Layout B | Why |
|---|---|---|---|
| `DATA_ROOT` | `/repo/org-projects` | `/repo` | The served folder. |
| `GIT_REPO_ROOT` | `/repo` | unset | Scope is derived from the difference, so B's scope is the whole (tiny) repository. |
| `GIT_PULL_OUTSIDE_SCOPE` | `false` | unset | Refused in A (see above) and not applicable in B. |
| `REQUIRE_MOUNT` | `true` | `true` | `DATA_ROOT` must be a mount point in both layouts. |
| `ENABLE_GIT_READ` | `true` | `true` | The service pulls through the tools. |
| `ENABLE_GIT_WRITE` | `true` | `true` | The service commits and pushes through the tools. |
| `GIT_REMOTE` | `origin` | `origin` | The one remote. |
| `GIT_BRANCH` | `<branch>` | `<branch>` | Pinned, so a checkout on the host cannot redirect writes. |
| `SSH_KEY_PATH` | `/run/keys/deploy_key` | `/run/keys/deploy_key` | A deploy key, one per instance, mounted read-only. |
| `SSH_KNOWN_HOSTS_PATH` | `/run/keys/known_hosts` | `/run/keys/known_hosts` | Mandatory: there is no trust on first use. |
| `GIT_AUTHOR_NAME` | `<service name>` | `<service name>` | Commits from the web are recognizable in history. Never a real person. |
| `GIT_AUTHOR_EMAIL` | `<service address>` | `<service address>` | The same. |
| `GIT_MAX_CHANGED_FILES` | `5` | `5` | A commit that grows past a comment's worth of files is refused. |
| `ALLOW_DELETE` | `false` | `false` | The service never deletes. |
| `ENABLE_DOCS` | `false` | `false` | No `/docs` or `/openapi.json` on the backend. |
| `API_TOKEN` | `<read-write token>` | `<read-write token>` | Two random values, distinct from the primary instance's. Only the sync worker holds this one. |
| `API_TOKEN_READONLY` | `<read-only token>` | `<read-only token>` | The request path holds only this one. |
| `RATE_LIMIT_PER_MINUTE` | `600` | `600` | One bucket for REST and the tool endpoint, checked before authentication. The service budgets itself at half. |
| `MCP_PUBLIC_HOSTNAME` | `<name>:8080` | `<name>:8080` | Switches on the host check. The match is exact, port included; the service connects using exactly this name. |
| `ORG_FILES` | `inbox.org,archive/inbox.org_archive` | `inbox.org,archive/inbox.org_archive` | Only the task file and its archive, relative to `DATA_ROOT`. |
| `ORG_ARCHIVE_DIR` | `archive` | `archive` | Relative to `DATA_ROOT`. |
| `ORG_TAGS` | `<tag list>` | `<tag list>` | The primary instance's list plus the shared tag and the hide tag. Add them on both instances. |
| `ORG_TODO_KEYWORDS` | `<primary instance's>` | `<primary instance's>` | Same file, same parse. The service checks this at startup. |
| `ORG_TAG_GROUPS` | `<primary instance's>` | `<primary instance's>` | The same. |
| `ORG_TIMEZONE` | `<primary instance's>` | `<primary instance's>` | The same. |
| `ORG_INBOX_HEADING` | `<primary instance's>` | `<primary instance's>` | The same. |
| `ORG_EFFORT_VALUES` | `<primary instance's>` | `<primary instance's>` | The same. |
| `ORG_EMACS_ROOT` | `/repo` | `/repo` | Used only when archiving, which the service never does. |

Mounts. Layout A: the clone at `/repo` read-only, with `/repo/.git` and `/repo/org-projects`
mounted writable inside it. Layout B: the clone at `/repo`, writable. In both, `deploy_key` and
`known_hosts` are mounted read-only at `/run/keys/`, into the backend only, and the backend
publishes no port. The image is the owner's claude-files-org image at a pinned version, never
`latest`.

The service itself is configured with the backend's internal URL (the name in
`MCP_PUBLIC_HOSTNAME`, with `http://` in front) and the two tokens, and nothing else about git. Its
settings are in [configuration](configuration.md).

## What the hardening cannot promise

- **The read-write token can use every tool on the backend folder,** not only `org_add_note`: a
  compromised service could rewrite the org file. The request-handling code is given only the
  read-only token, only the sync worker holds the other one, and a test
  (`tests/test_write_boundary.py`) fails if any other module imports the write client. Both live in one
  process, so this limits mistakes, not an attacker who has code execution.
- **In layout A a compromised backend container can use the repository-wide deploy key.** Layout B
  shrinks that to the org repository, which holds no executable content; a malicious change to an
  org file is still possible. Keep the Emacs defaults that guard against it: `enable-local-eval` not
  `t`, `org-confirm-babel-evaluate` on, no automatic evaluation of `elisp:` links.
- **Anything an advisor writes reaches the agents that read the file.** The comment format marks and
  prefixes it ([comments](comments.md)); agents still read the text.
- **The hardening flags on the backend are applied as the design says but have not been run
  against the real private image**: whether it starts read-only with a tmpfs `/tmp` as the user you
  name is something the first install must confirm.
- **If Cloudflare is down under the Access provider, nobody can log in.** The accounts provider
  removes that dependency but exposes login code to the internet ([access](access.md)).
- **Cost.** A free Cloudflare Tunnel and Access plan, a free container registry for a public
  repository, and hardware that is already running.

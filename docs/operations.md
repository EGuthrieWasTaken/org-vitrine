# Operations

Install, rotate, upgrade, recover and back up. What the containers are is in
[deployment](deployment.md), logging in is in [access](access.md), and what each sync state means is
in [sync](sync.md).

<!-- Commands in `bash` blocks are run by tests/test_operations_doc.py, so they work as written
(inside `docker exec <container>` they are the same commands). Commands in `console` blocks need
your Docker host, your git remote or your Cloudflare account, and are not run by tests. -->

Replace `org-vitrine` and `org-backend` below with your container names. Every value that looks
like `<this>` is yours to choose and never goes into git.

## Install

1. **Choose a layout and a provider** ([deployment](deployment.md), [access](access.md)). Layout B and
   Cloudflare Access are the recommended pair.
2. **Create the backend's own clone** with its own deploy key. Make a key pair for this instance
   only, add the public half as a deploy key with write access to the repository, and keep the
   private half in the keys folder, readable by the backend's user only.

   ```console
   ssh-keygen -t ed25519 -N "" -C "org-vitrine backend" -f <keys-dir>/deploy_key
   ```

3. **Pin the git host's key.** Write `known_hosts` from the host key the git host publishes. Check
   the fingerprint against the host's own documentation before you trust it; never accept a key on
   first use.

   ```console
   ssh-keyscan -t ed25519 <git-host> > <keys-dir>/known_hosts
   ssh-keygen -lf <keys-dir>/known_hosts
   ```

4. **Clone** the repository into `ORG_CLONE_DIR` as the user in `BACKEND_USER`, using that key and
   `known_hosts`, and check out the branch you named in `GIT_BRANCH`.
5. **Make two random secrets for the backend, one for the service, and write the secret files**
   (`backend_token_ro`, `backend_token_rw`, `secret_key`, `tunnel_token` in `SECRETS_DIR`), each
   readable by the container that uses it. Use a command like this for each value:

   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

   The backend's two tokens are given to it as `BACKEND_API_TOKEN_RO` and `BACKEND_API_TOKEN_RW` and
   to the service as the two token files; they are the same pair.
6. **Make the data folder** `VITRINE_DATA_DIR` owned by `10001:10001`, mode `0700`.
7. **Create the three networks** if you use the unRAID templates (the compose files create them):
   `backend` with `internal` on, `edge` and `egress`.
8. **Fill in a private `.env`** from `deploy/env.example`, then check the service's settings before you
   start anything. The command prints the problems it finds, by name, and never a value:

   ```bash
   org-vitrine check-config
   ```

9. **Start** the three containers and open the status page (`/status`, owner only). It should say the
   sync is `ok` after a minute or two. A large history needs a few cycles ("loading").
10. **Create the tunnel route** in Cloudflare: the public hostname to the container `org-vitrine`,
    port 8000. With Cloudflare Access, add the application and its email allow-list ([access](access.md)).
    With accounts, the owner has no password yet: run the reset command once to get the first link.

    ```bash
    docker exec -it org-vitrine org-vitrine owner-reset
    ```

11. **Mark the first items** for sharing with the shared tag on the primary instance, and add the
    advisor on the settings page.

If the service says `misconfigured`, it is nearly always one of: the backend's keywords or
timezone differ from `ORG_TODO_KEYWORDS` and `ORG_TIMEZONE`, the shared tag is missing from the
backend's `ORG_TAGS`, or the name in `BACKEND_URL` differs from `MCP_PUBLIC_HOSTNAME`.

## Rotate tokens and keys

Secrets are read when a container starts, so every rotation ends with a restart. Nothing is lost:
the service keeps comments it has not yet written in its own database.

- **Backend tokens.** Make two new values, change `BACKEND_API_TOKEN_RO` and `BACKEND_API_TOKEN_RW`
  and the two token files together, restart the backend, then the service. In between the service
  reports `auth_failed`; "Sync now" retries.
- **The deploy key.** Make a new pair, add the new public key to the repository, replace
  `deploy_key`, restart the backend, check that a sync works, then delete the old key from the
  repository.
- **The tunnel token.** Roll it in the Zero Trust dashboard, replace `tunnel_token`, restart
  `cloudflared`.
- **`SECRET_KEY`.** Replace the file and restart the service. This changes the public address of
  every item (links people saved stop working), invalidates open forms, and with the accounts provider
  makes every enrolled authenticator unreadable: reissue each person's invitation, the owner's too.
  Do it only if the key was exposed.
- **Access audience tag or team domain.** Change the two settings when you change the application
  in Cloudflare, and restart the service.

## Upgrade

Versions are pinned, so an upgrade is a decision you make.

1. Back up the data volume (below).
2. Change the tag in `VITRINE_IMAGE` (or `BACKEND_IMAGE`) to the version you mean to run. Read that
   release's notes first.
3. Pull and recreate only that container.

   ```console
   docker compose pull org-vitrine
   docker compose up -d org-vitrine
   ```

4. Open the status page. The service changes its own database on start, one step at a time and
   forward only, so going back to an older image means restoring the backup from step 1 as well.
5. For the backend, upgrade the version on a copy first. At startup the service checks that every
   tool it uses is still there with the arguments it passes, and the status page lists any contract
   problem by code. Never run the backend on `latest`.

## The host-side pull (strict layout only)

In layout A the backend refuses to pull changes outside the org folder, so when you push anything
else, its own pushes start failing until someone pulls on the host. `deploy/host/pull-clone.sh` does
that. It runs as the user that owns the clone, on a timer (every few minutes; the unRAID User Scripts
plugin works), and it refuses to run unless the path, the remote and the branch are exactly what you
configured.

```console
cp deploy/host/host.conf.example /etc/org-vitrine/host.conf
bash deploy/host/pull-clone.sh /etc/org-vitrine/host.conf
```

It never removes a lock and never touches a clone that has uncommitted changes (the backend may be
mid-write); it exits with 75 and tries again at the next run. In layout B there is nothing to
schedule.

## Recover a stuck clone

The clone is disposable. The service keeps every comment that is not yet `confirmed` in its own
database and writes it again, and the check for the comment's id prevents a duplicate, so
discarding the clone and its unpushed commit loses nothing. The backend has no tool that can reset
a clone, so this is done on the host. Find the state on the status page, then:

| State | What happened | What to do |
|---|---|---|
| `conflict` | You and the service changed the same lines. | Either resolve it by hand in the service's clone with `git pull --rebase` (fix the files, `git rebase --continue`), or let the heal script reset the clone to the remote. |
| `behind_outside_scope` | The remote changed files outside the org folder (layout A). | Run `pull-clone.sh`, then "Sync now". Schedule it so you do not have to. |
| `unexpected_changes` | The clone holds changes the service did not make. | Look at `git status` in the service's clone to see what and why. If you do not want them, let the heal script reset the clone. |
| `auth_failed` | The bearer token or the deploy key was refused. | Rotate it (above), restart, "Sync now". |
| `misconfigured` | The backend refused the host name, or its settings differ from the service's. | Fix the setting the status page names and restart. |
| `degraded` | The network, the backend or git is briefly unavailable. | Usually nothing; look at the backend container if it lasts. |

`deploy/host/heal-clone.sh` resets the service's own clone to the remote after it has looked stuck
for `HEAL_AFTER_SECONDS` (an hour by default). "Stuck" means its history is not an ancestor of the
remote's tip, or its work tree has changes. It only records the time the first time it sees that,
forgets it as soon as the clone is healthy, and refuses to run unless `CLONE_PATH`, its origin and
its branch are the configured ones, so a wrong path in a timer line cannot reset your other clone.

```console
bash deploy/host/heal-clone.sh /etc/org-vitrine/host.conf
```

To do the same by hand, in the service's clone: `git fetch origin <branch>` and then
`git reset --hard FETCH_HEAD`. Never do this in your own working copy.

## Back up and restore

The org content is in git. What only the service holds is its database: people and roles, the audit
list, comments not yet confirmed, and sync state. Back it up with SQLite's own online copy, which is
safe while the service runs (a plain file copy of a database in use is not):

```bash
docker exec org-vitrine python -c "import sqlite3; s = sqlite3.connect('/data/org-vitrine.db'); d = sqlite3.connect('/data/backup.db'); s.backup(d); d.close(); s.close()"
```

Then move `backup.db` out of the data folder to somewhere else and delete it from there. To
restore, stop the service, put the file back as `org-vitrine.db`, delete `org-vitrine.db-wal` and
`org-vitrine.db-shm`, make sure the owner is `10001:10001`, and start the service. Without a backup
the service starts empty: add the people again, and comments that were not yet written are lost,
which is why you back up before an upgrade.

## Reset the owner (accounts provider)

If the owner loses the authenticator or the password, someone with access to the container runs:

```bash
docker exec -it org-vitrine org-vitrine owner-reset
```

It ends the owner's password, code secret and sessions and prints one single-use link. It is the
only recovery that needs no email. Under Cloudflare Access the command refuses to run: the owner
signs in through Access.

## When Cloudflare is down

- **With Cloudflare Access, nobody can reach or log in to the site.** The tunnel is the only way
  in. The service itself carries on: it keeps syncing, keeps queueing and writing comments, and
  keeps its last snapshot. When the tunnel returns, pages work again. Nothing is lost.
- **With accounts, the same is true of reaching the site,** since the tunnel is still the way in. What the
  accounts provider removes is the dependency on Access for identity.
- **If the tunnel container is the problem,** look at its logs, check that `tunnel_token` is current, and
  recreate it. The service does not need a restart.

## Read the status page

`/status` (owner only) shows the sync state and its code, the time of the last good sync and the
last comment saved, the outbox by status with the age of the oldest waiting comment, held comments
(reattach or dismiss), the backend's write boundary, contract problems by code, and the recent
audit list. Before you change anything on the host, look there first.

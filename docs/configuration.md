# Configuration

Every deployment setting is an environment variable, read once at startup and validated. A wrong
value stops the service with a message that names the setting and never prints its value. A
secret can also be given as a file: set `<NAME>_FILE` instead of `<NAME>` (not both).

No default points at a real host, address or person. The list below is generated from
`src/org_vitrine/settings.py` (`python -m org_vitrine.settings`) and a test keeps the two equal,
so a setting cannot be read without being documented here, or documented without being read.

<!-- BEGIN SETTINGS -->
| Setting | Default | Required | What it decides |
|---|---|---|---|
| `AUTH_PROVIDER` | `access` | no | Login provider: `access` (Cloudflare Access) or `accounts` (app-managed). |
| `OWNER_EMAIL` | none | yes | The configured owner. |
| `ACCESS_TEAM_DOMAIN` | none | with `access` | Team host that issues the signed token, such as `team.cloudflareaccess.com`. |
| `ACCESS_AUD` | none | with `access` | Audience tag the signed token must carry. |
| `ACCOUNTS_REQUIRE_TOTP` | `true` | no | Second factor for the `accounts` provider. Turning it off logs a warning at every start. |
| `ACCOUNTS_INVITE_TTL_HOURS` | `72` | no | How long an invitation link stays valid. |
| `ACCOUNTS_SESSION_IDLE_HOURS` | `12` | no | A session ends after this long without a request. |
| `ACCOUNTS_SESSION_MAX_DAYS` | `7` | no | A session ends this long after login whatever its use. |
| `TRUSTED_IP_HEADER` | none | no | Header the tunnel sets with the client address. Used only for throttling. |
| `PUBLIC_BASE_URL` | none | with `accounts` | The public address. Must be `https` unless `DEV_ALLOW_INSECURE_HTTP` is on. |
| `DEV_ALLOW_INSECURE_HTTP` | `false` | no | Development only: allow a plain `http` public address with the `accounts` provider. |
| `ADVISOR_TAG` | `advisor` | no | Tag that marks a subtree as shared. |
| `ADVISOR_HIDE_TAG` | `noadvisor` | no | Tag that hides a subtree under a shared parent. Empty turns the feature off. |
| `ADVISOR_VISIBLE_TAGS` | empty | no | Comma-separated tags non-owners may see on an item. |
| `VIEWER_SEES_COMMENTS` | `true` | no | Whether the viewer role can read comments. |
| `COMMENT_THREAD_SCOPE` | `shared` | no | `shared`: every non-owner sees every comment. `own`: a non-owner sees only their own. |
| `COMMENT_MAX_CHARS` | `2000` | no | Largest comment, in characters. |
| `COMMENT_MAX_LINES` | `30` | no | Largest comment, in lines. |
| `COMMENT_RATE_PER_HOUR` | `10` | no | Comments one user may submit per hour. |
| `COMMENT_RATE_PER_DAY` | `40` | no | Comments one user may submit per day. |
| `COMMENT_MAX_PER_ITEM` | `50` | no | Advisor comments one item may hold. |
| `OUTBOX_MAX_WAITING` | `200` | no | New comments are refused while this many wait in the outbox. |
| `BACKEND_URL` | none | yes | Internal base URL of the dedicated backend, using the name in its `MCP_PUBLIC_HOSTNAME`. |
| `BACKEND_TOKEN_RO` | none | yes | The backend's read-only bearer token. Also read from the file named by `BACKEND_TOKEN_RO_FILE`. |
| `BACKEND_TOKEN_RW` | none | yes | The backend's read-write bearer token. Only the sync worker holds it. Also read from the file named by `BACKEND_TOKEN_RW_FILE`. |
| `BACKEND_EXPECTED_KEYWORDS` | none | yes | TODO keywords the backend must report, in order, with `|` kept as written. |
| `BACKEND_EXPECTED_TIMEZONE` | none | yes | Timezone the backend must report. |
| `BACKEND_BUDGET_FRACTION` | `0.5` | no | Share of the backend's rate limit the service may use (at most 0.5). |
| `BACKEND_RATE_LIMIT_PER_MINUTE` | `600` | no | The backend's own `RATE_LIMIT_PER_MINUTE`; the service budgets itself against it. |
| `BACKEND_TASK_FILE` | `inbox.org` | no | The task file, relative to the backend's served folder. |
| `BACKEND_ARCHIVE_FILES` | `archive/inbox.org_archive` | no | Archive files to read, relative to the served folder. Empty means none. |
| `SYNC_INTERVAL_SECONDS` | `60` | no | Seconds between sync cycles. |
| `STALE_AFTER_SECONDS` | `300` | no | Pages say the data may be out of date after this long without a good sync. |
| `SECRET_KEY` | none | yes | Server secret for public item keys, forgery tokens and encrypted fields. Also read from the file named by `SECRET_KEY_FILE`. |
| `DATA_DIR` | `/data` | no | The service's volume (SQLite). |

<!-- END SETTINGS -->

## Notes

- `AUTH_PROVIDER=access` is the default and needs `ACCESS_TEAM_DOMAIN` and `ACCESS_AUD`.
  `AUTH_PROVIDER=accounts` needs `PUBLIC_BASE_URL` (`https`) instead and ignores Access settings.
- `ADVISOR_TAG` and `ADVISOR_HIDE_TAG` must differ. `ADVISOR_HIDE_TAG=` (empty) turns the hide
  tag off. Both must also be in the backend's `ORG_TAGS` (design.md decision 2).
- `BACKEND_EXPECTED_KEYWORDS` and `BACKEND_EXPECTED_TIMEZONE` must equal the backend's
  `ORG_TODO_KEYWORDS` and `ORG_TIMEZONE`, or the service reports `misconfigured`.
- `BACKEND_BUDGET_FRACTION` is capped at `0.5` because the backend's rate limit is shared.
- `BACKEND_RATE_LIMIT_PER_MINUTE`, `BACKEND_TASK_FILE`, `BACKEND_ARCHIVE_FILES` and
  `DEV_ALLOW_INSECURE_HTTP` are not in the original list of design.md decision 15; they were
  added because the service cannot budget its calls, name its files or run the `accounts`
  provider in development without them. See design.md decision 15, "Additions".

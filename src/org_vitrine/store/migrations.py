"""Schema migrations, applied in order inside one transaction each.

A migration is a plain SQL script. ``schema_version`` holds the number of the last one applied.
Never edit a migration that has shipped: add a new one. (Nothing has shipped yet, so the two
below may still be reshaped before the first release.)

Version 1 is the core: users, audit, the comment outbox and ledger, the snapshot and the sync
state. Version 2 adds the tables only the app-managed accounts provider uses (invitations,
credentials, sessions and login throttling). They exist under the Access provider too and stay
empty, so switching providers needs no migration. Version 3 remembers the public keys that were
ever shown, so an address that has since changed can say "moved" instead of "not found".

Snapshot tables hold only what a page may show plus the keys the service needs (decision 6): no
body, no raw path, no line number, no property, no untagged title.
"""

from __future__ import annotations

import sqlite3

V1_CORE = """
CREATE TABLE users (
    email        TEXT PRIMARY KEY CHECK (length(email) > 0 AND email = lower(email)),
    display_name TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (length(display_name) BETWEEN 1 AND 40),
    role         TEXT NOT NULL CHECK (role IN ('owner', 'commenter', 'viewer')),
    created_at   INTEGER NOT NULL,
    updated_at   INTEGER NOT NULL
);

CREATE TABLE audit (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    at     INTEGER NOT NULL,
    actor  TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT ''
);
CREATE INDEX audit_at ON audit (at);

CREATE TABLE outbox (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    comment_id      TEXT NOT NULL UNIQUE,
    job_type        TEXT NOT NULL DEFAULT 'comment',
    status          TEXT NOT NULL DEFAULT 'queued' CHECK (
        status IN ('queued', 'applying', 'pushed', 'confirmed', 'needs_attention', 'rejected')
    ),
    item_key        TEXT NOT NULL,
    author_email    TEXT NOT NULL,
    payload         TEXT NOT NULL,
    attempts        INTEGER NOT NULL DEFAULT 0,
    last_error_code TEXT,
    created_at      INTEGER NOT NULL,
    updated_at      INTEGER NOT NULL,
    confirmed_at    INTEGER
);
CREATE INDEX outbox_status ON outbox (status, id);

CREATE TABLE comment_ledger (
    comment_id   TEXT PRIMARY KEY,
    author_email TEXT NOT NULL,
    item_key     TEXT NOT NULL,
    created_at   INTEGER NOT NULL
);
CREATE INDEX comment_ledger_author ON comment_ledger (author_email);

CREATE TABLE snapshot_items (
    file       TEXT NOT NULL,
    backend_id TEXT NOT NULL,
    key        TEXT NOT NULL UNIQUE,
    rev        TEXT NOT NULL,
    position   INTEGER NOT NULL,
    parent_key TEXT,
    archived   INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
    created    TEXT,
    match_key  TEXT,
    olpath_key TEXT,
    data       TEXT NOT NULL,
    PRIMARY KEY (file, backend_id)
);
CREATE INDEX snapshot_items_position ON snapshot_items (archived, position);

CREATE TABLE snapshot_meta (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    synced_at     INTEGER NOT NULL,
    head          TEXT,
    today         TEXT,
    visible_count INTEGER NOT NULL,
    total_count   INTEGER,
    complete      INTEGER NOT NULL CHECK (complete IN (0, 1))
);

CREATE TABLE rev_cache (
    file       TEXT NOT NULL,
    backend_id TEXT NOT NULL,
    rev        TEXT NOT NULL,
    visible    INTEGER NOT NULL CHECK (visible IN (0, 1)),
    data       TEXT,
    PRIMARY KEY (file, backend_id),
    CHECK (visible = 1 OR data IS NULL)
);

CREATE TABLE sync_state (
    id                INTEGER PRIMARY KEY CHECK (id = 1),
    state             TEXT NOT NULL,
    since             INTEGER NOT NULL,
    last_attempt_at   INTEGER,
    last_success_at   INTEGER,
    last_error_code   TEXT,
    failures          INTEGER NOT NULL DEFAULT 0,
    next_attempt_at   INTEGER,
    sync_requested_at INTEGER
);
"""

V2_ACCOUNTS = """
CREATE TABLE invitations (
    token_hash   TEXT PRIMARY KEY,
    email        TEXT NOT NULL CHECK (email = lower(email)),
    role         TEXT NOT NULL CHECK (role IN ('owner', 'commenter', 'viewer')),
    display_name TEXT,
    issued_by    TEXT NOT NULL,
    created_at   INTEGER NOT NULL,
    expires_at   INTEGER NOT NULL,
    used_at      INTEGER
);
CREATE INDEX invitations_email ON invitations (email);

CREATE TABLE credentials (
    email           TEXT PRIMARY KEY CHECK (email = lower(email)),
    password_hash   TEXT NOT NULL,
    totp_secret_enc TEXT,
    totp_confirmed  INTEGER NOT NULL DEFAULT 0 CHECK (totp_confirmed IN (0, 1)),
    totp_last_step  INTEGER,
    created_at      INTEGER NOT NULL,
    updated_at      INTEGER NOT NULL
);

CREATE TABLE sessions (
    id_hash      TEXT PRIMARY KEY,
    email        TEXT NOT NULL CHECK (email = lower(email)),
    created_at   INTEGER NOT NULL,
    last_seen_at INTEGER NOT NULL,
    expires_at   INTEGER NOT NULL
);
CREATE INDEX sessions_email ON sessions (email);

CREATE TABLE account_throttle (
    key           TEXT PRIMARY KEY,
    failures      INTEGER NOT NULL DEFAULT 0,
    window_start  INTEGER NOT NULL,
    blocked_until INTEGER
);
"""

V3_PUBLISHED_KEYS = """
CREATE TABLE published_keys (
    key        TEXT PRIMARY KEY,
    first_seen INTEGER NOT NULL
);
"""

MIGRATIONS: tuple[str, ...] = (V1_CORE, V2_ACCOUNTS, V3_PUBLISHED_KEYS)
LATEST = len(MIGRATIONS)


def current_version(conn: sqlite3.Connection) -> int:
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_version'"
    ).fetchone()
    if not exists:
        return 0
    row = conn.execute("SELECT version FROM schema_version").fetchone()
    return int(row[0]) if row else 0


def apply(conn: sqlite3.Connection, *, up_to: int | None = None) -> int:
    """Bring ``conn`` up to ``up_to`` (default: the latest). Returns the resulting version.

    Refuses a database that is newer than this code: downgrading would silently ignore columns
    and tables the running code does not know how to protect.
    """
    target = LATEST if up_to is None else up_to
    version = current_version(conn)
    if version > LATEST:
        raise RuntimeError(
            f"the database schema (version {version}) is newer than this program "
            f"(version {LATEST}); run the matching or a newer release"
        )
    if version == 0:
        conn.executescript(
            "BEGIN;"
            "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL);"
            "INSERT INTO schema_version (version) SELECT 0 WHERE NOT EXISTS "
            "(SELECT 1 FROM schema_version);"
            "COMMIT;"
        )
    while version < target:
        script = MIGRATIONS[version]
        version += 1
        try:
            # ``version`` is an int from this module, never input, and executescript takes no
            # parameters.
            conn.executescript(
                f"BEGIN;{script}UPDATE schema_version SET version = {int(version)};COMMIT;"  # noqa: S608
            )
        except sqlite3.Error:
            if conn.in_transaction:
                conn.rollback()
            raise
    return version

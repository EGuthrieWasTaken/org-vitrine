"""Command line: ``serve`` runs the service, ``check-config`` validates the environment, and
``owner-reset`` prints a single-use link for the configured owner (accounts provider only)."""

from __future__ import annotations

import argparse
import logging
import sys
import time
from collections.abc import Sequence

import uvicorn

from org_vitrine.auth.accounts import AccountService
from org_vitrine.auth.people import PeopleStore
from org_vitrine.runtime import DB_NAME, build_runtime
from org_vitrine.settings import Settings, SettingsError, load_settings
from org_vitrine.store.audit import AuditLog
from org_vitrine.store.db import Database

DEFAULT_HOST = "0.0.0.0"  # noqa: S104 - the service listens inside its container only
DEFAULT_PORT = 8000


def _report(exc: SettingsError) -> None:
    print("The configuration is not valid:", file=sys.stderr)
    for problem in exc.problems:
        print(f"  {problem}", file=sys.stderr)


OPERATOR = "operator"


def _owner_reset(settings: Settings) -> int:
    """Issue a new invitation for the configured owner, which ends their old password, code
    secret and sessions. Needs access to the container, which is the whole point: it is how an
    owner who has lost their authenticator gets back in without any email."""
    if settings.auth_provider != "accounts":
        print(
            "owner-reset applies only when AUTH_PROVIDER is accounts. "
            "With Cloudflare Access the owner signs in through Access.",
            file=sys.stderr,
        )
        return 2
    db = Database(settings.data_dir / DB_NAME)
    try:
        audit = AuditLog(db)
        people = PeopleStore(db, owner_email=settings.owner_email, audit=audit, clock=time.time)
        accounts = AccountService(
            settings=settings, db=db, audit=audit, people=people, clock=time.time
        )
        token = accounts.reissue(actor=OPERATOR, email=settings.owner_email)
        hours = settings.accounts_invite_ttl_hours
        print(
            f"Open this link to set a new password for the owner. It works once and expires in "
            f"{hours} hours. The owner's old password, code secret and sessions no longer work."
        )
        print(accounts.link_for(token))
    finally:
        db.close()
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="org-vitrine")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the web service")
    serve.add_argument("--host", default=DEFAULT_HOST)
    serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    commands.add_parser("check-config", help="validate the environment and exit")
    commands.add_parser(
        "owner-reset",
        help="print a single-use link for the configured owner to set a new password",
    )
    args = parser.parse_args(argv)

    try:
        settings = load_settings()
    except SettingsError as exc:
        _report(exc)
        return 2

    if args.command == "check-config":
        print("The configuration is valid.")
        return 0

    if args.command == "owner-reset":
        return _owner_reset(settings)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    runtime = build_runtime(settings)
    try:
        uvicorn.run(runtime.app, host=args.host, port=args.port, access_log=False, log_config=None)
    finally:
        runtime.ctx.db.close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

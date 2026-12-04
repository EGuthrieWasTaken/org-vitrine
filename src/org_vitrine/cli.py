"""Command line: ``serve`` runs the service, ``check-config`` validates the environment."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence

import uvicorn

from org_vitrine.runtime import build_runtime
from org_vitrine.settings import SettingsError, load_settings

DEFAULT_HOST = "0.0.0.0"  # noqa: S104 - the service listens inside its container only
DEFAULT_PORT = 8000


def _report(exc: SettingsError) -> None:
    print("The configuration is not valid:", file=sys.stderr)
    for problem in exc.problems:
        print(f"  {problem}", file=sys.stderr)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="org-vitrine")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the web service")
    serve.add_argument("--host", default=DEFAULT_HOST)
    serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    commands.add_parser("check-config", help="validate the environment and exit")
    args = parser.parse_args(argv)

    try:
        settings = load_settings()
    except SettingsError as exc:
        _report(exc)
        return 2

    if args.command == "check-config":
        print("The configuration is valid.")
        return 0

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    runtime = build_runtime(settings)
    try:
        uvicorn.run(runtime.app, host=args.host, port=args.port, access_log=False, log_config=None)
    finally:
        runtime.ctx.db.close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

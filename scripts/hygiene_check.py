"""Public-repository hygiene check.

This repository is public. The check fails on anything that looks private:

* an email address whose domain is not a reserved example domain,
* a hostname in a URL, or an IP address, that is not reserved or on the public allow-list,
* a private-key header or a file name that looks like a key,
* the shape of a well-known access token,
* a ``latest`` image tag in a deployment file.

Run it on the whole working tree with ``python scripts/hygiene_check.py`` (CI does). With
``--history`` it also reads every commit on every branch: each added line, each file name that
ever existed and each commit message (a string removed later is still public). Commit authors are
not read: they are the owner's own git identity, and rewriting history is the owner's decision.
It is a stand-in for a hosted secret scanner that is free and has no external dependency,
and it is deliberately strict: when it is wrong, fix the text, not the check.
"""

from __future__ import annotations

import argparse
import ipaddress
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

RESERVED_DOMAINS = ("example.com", "example.org", "example.net")
RESERVED_SUFFIXES = (".test", ".example", ".invalid", ".localhost")

# Public hosts that documentation may legitimately name. Keep this list short and public.
PUBLIC_HOSTS = frozenset(
    {
        "github.com",
        "docs.github.com",
        "raw.githubusercontent.com",
        "ghcr.io",
        "pypi.org",
        "files.pythonhosted.org",
        "developers.cloudflare.com",
        "dash.cloudflare.com",
        "one.dash.cloudflare.com",
        "www.rfc-editor.org",
        "datatracker.ietf.org",
        "docs.docker.com",
        "hub.docker.com",
        "docs.astral.sh",
        "docs.python.org",
        "fastapi.tiangolo.com",
        "orgmode.org",
        "openspec.dev",
        "www.toptal.com",
        "localhost",
        "testserver",
    }
)
PUBLIC_HOST_SUFFIXES = (".github.io", ".cloudflareaccess.com")

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@([A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,})")
URL_HOST_RE = re.compile(
    r"\b(?:https?|ssh|git|wss?)://(?:[^/@\s'\"`<>)\]]*@)?([^/\s:'\"`<>)\]?#]+)"
)
IPV4_RE = re.compile(r"(?<![\w.\-])(\d{1,3}(?:\.\d{1,3}){3})(?![\w\-]|\.\d)")
PRIVATE_KEY_RE = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----")
SECRET_RES = (
    re.compile(r"\bghp_[A-Za-z0-9]{36}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}\b"),
    re.compile(r"\bgh[osur]_[A-Za-z0-9]{36}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{32,}\b"),
)
LATEST_RE = re.compile(
    r"(?:^\s*(?:-\s*)?image:\s*\S+:latest\b|^\s*FROM\s+\S+:latest\b)", re.MULTILINE
)

DEPLOY_FILE_RE = re.compile(
    r"(^|/)(Dockerfile[^/]*|docker-compose[^/]*\.ya?ml|compose[^/]*\.ya?ml)$|^deploy/|^\.github/workflows/"
)
KEY_FILE_RE = re.compile(r"(^|/)(id_(rsa|ed25519|ecdsa|dsa)|[^/]+\.(pem|key|p12|pfx|ppk))$")
SKIP_CONTENT_RE = re.compile(
    r"(^|/)requirements[^/]*\.lock$|(^|/)package-lock\.json$|^LICENSE$|\.(png|jpg|jpeg|gif|ico|pdf|woff2?)$"
)


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    rule: str
    detail: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: [{self.rule}] {self.detail}"


def _domain_allowed(domain: str) -> bool:
    d = domain.lower().rstrip(".")
    return (
        d in RESERVED_DOMAINS
        or any(d.endswith("." + r) for r in RESERVED_DOMAINS)
        or d.endswith(RESERVED_SUFFIXES)
        or d in PUBLIC_HOSTS
        or d.endswith(PUBLIC_HOST_SUFFIXES)
    )


def _ip_allowed(text: str) -> bool:
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return True  # not an address (for example a four-part version number)
    documentation = (
        ipaddress.ip_network("192.0.2.0/24"),
        ipaddress.ip_network("198.51.100.0/24"),
        ipaddress.ip_network("203.0.113.0/24"),
    )
    return ip.is_loopback or ip.is_unspecified or any(ip in net for net in documentation)


def suspicious_path(path: str) -> str | None:
    """Return a rule name when the file name looks like key material."""
    return "key-file" if KEY_FILE_RE.search(path) else None


def scan_text(path: str, text: str) -> list[Violation]:
    """Scan one file's text and return every violation found."""
    found: list[Violation] = []
    if SKIP_CONTENT_RE.search(path):
        return found
    for number, line in enumerate(text.splitlines(), start=1):
        for match in EMAIL_RE.finditer(line):
            domain = match.group(1)
            local = match.group(0).split("@", 1)[0]
            if local == "git" and _domain_allowed(domain):
                continue
            if not _domain_allowed(domain):
                found.append(Violation(path, number, "email", "address outside reserved domains"))
        for match in URL_HOST_RE.finditer(line):
            host = match.group(1)
            if any(ch in host for ch in "<>{}$*") or host.startswith("["):
                continue
            if re.fullmatch(r"[\d.]+", host):
                continue  # reported by the ip rule
            if not _domain_allowed(host):
                found.append(Violation(path, number, "hostname", "host outside reserved examples"))
        for match in IPV4_RE.finditer(line):
            if not _ip_allowed(match.group(1)):
                found.append(Violation(path, number, "ip", "IP address outside reserved ranges"))
        if PRIVATE_KEY_RE.search(line):
            found.append(Violation(path, number, "private-key", "private key header"))
        if any(r.search(line) for r in SECRET_RES):
            found.append(Violation(path, number, "secret", "token-shaped string"))
    if DEPLOY_FILE_RE.search(path):
        for match in LATEST_RE.finditer(text):
            number = text.count("\n", 0, match.start()) + 1
            found.append(Violation(path, number, "latest-tag", "moving image tag"))
    return found


def tracked_files(root: Path) -> list[str]:
    """Files git tracks, plus new files it would track (not ignored ones)."""
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=root,
        capture_output=True,
        check=True,
    ).stdout.decode()
    return sorted(p for p in out.split("\0") if p)


def scan_repository(root: Path) -> list[Violation]:
    found: list[Violation] = []
    for rel in tracked_files(root):
        path = root / rel
        if not path.is_file():
            continue
        rule = suspicious_path(rel)
        if rule:
            found.append(Violation(rel, 0, rule, "file name looks like key material"))
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        found.extend(scan_text(rel, text))
    return found


# Lines that git tools add to a message and that name a public service or a no-reply address.
TRAILER_RE = re.compile(r"^(Co-Authored-By|Claude-Session):", re.IGNORECASE)
COMMIT_MARK = "@@commit "


def _at(commit: str, violations: list[Violation]) -> list[Violation]:
    """The same findings, located by the commit that holds them."""
    return [Violation(f"{commit[:7]}:{v.path}", v.line, v.rule, v.detail) for v in violations]


def scan_history(root: Path) -> list[Violation]:
    """Every added line, file name and commit message on every branch, however long ago."""
    git = ["git", "-c", "core.quotepath=off"]
    found: list[Violation] = []
    messages = subprocess.run(
        [*git, "log", "--all", "--format=%H%x00%B%x01"], cwd=root, capture_output=True, check=True
    ).stdout.decode("utf-8", errors="replace")
    for record in messages.split("\x01"):
        if "\x00" not in record:
            continue
        commit, body = record.strip().split("\x00", 1)
        text = "\n".join(ln for ln in body.splitlines() if not TRAILER_RE.match(ln))
        found.extend(_at(commit, scan_text("commit message", text)))

    log = subprocess.run(
        [
            *git,
            "log",
            "--all",
            "-p",
            "--unified=0",
            "--no-color",
            "--no-renames",
            "--no-ext-diff",
            f"--format={COMMIT_MARK}%H",
        ],
        cwd=root,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8", errors="replace")
    commit = path = ""
    added: list[str] = []
    in_header = False
    named: set[str] = set()  # a key-like file name is one finding, however many commits touch it

    def flush() -> None:
        if not path:
            return
        if suspicious_path(path) and path not in named:
            named.add(path)
            found.append(
                Violation(
                    f"{commit[:7]}:{path}", 0, "key-file", "file name looks like key material"
                )
            )
        if added:
            found.extend(_at(commit, scan_text(path, "\n".join(added))))

    for line in log.splitlines():
        if line.startswith(COMMIT_MARK):
            flush()
            commit, path, added, in_header = line[len(COMMIT_MARK) :], "", [], False
        elif line.startswith("diff --git "):
            flush()
            path, added, in_header = line.rsplit(" b/", 1)[-1], [], True
        elif line.startswith("@@ "):
            in_header = False
        elif not in_header and line.startswith("+"):
            added.append(line[1:])
    flush()
    return found


def main(argv: list[str] | None = None, root: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument(
        "--history", action="store_true", help="also scan every commit on every branch"
    )
    args = parser.parse_args(argv)
    root = root or Path(__file__).resolve().parent.parent
    violations = scan_repository(root)
    if args.history:
        violations.extend(scan_history(root))
    for violation in violations:
        print(violation)
    if violations:
        print(f"hygiene check failed: {len(violations)} violation(s)", file=sys.stderr)
        return 1
    print("hygiene check passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

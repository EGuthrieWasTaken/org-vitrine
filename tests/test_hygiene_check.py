"""The public-repository hygiene check (task 1.3).

Violating samples are assembled from pieces so that this file itself passes the scan.
"""

from pathlib import Path

import pytest
from scripts import hygiene_check as hc

AT = "@"
DOT = "."


def rules(path: str, text: str) -> set[str]:
    return {v.rule for v in hc.scan_text(path, text)}


def test_clean_text_passes() -> None:
    text = (
        "Contact owner"
        + AT
        + "example.com or advisor"
        + AT
        + "example.org.\nSee https://github.com/x/y\n"
    )
    assert rules("docs/a.md", text) == set()


@pytest.mark.parametrize("domain", ["example.com", "example.org", "example.net", "mail.test"])
def test_reserved_email_domains_pass(domain: str) -> None:
    assert rules("a.md", "pat" + AT + domain) == set()


def test_real_looking_email_fails() -> None:
    assert rules("a.md", "pat" + AT + "gmail" + DOT + "com") == {"email"}


def test_hostname_in_url_outside_reserved_fails() -> None:
    assert rules("a.md", "https://" + "nas" + DOT + "mylab" + DOT + "io/x") == {"hostname"}


def test_reserved_and_public_hosts_pass() -> None:
    text = "https://example.com/a ssh://git.example.org/r http://localhost:8080 https://ghcr.io/x"
    assert rules("a.md", text) == set()


def test_placeholder_hosts_pass() -> None:
    assert rules("a.md", "https://<team>.cloudflareaccess.com/cdn-cgi/access/certs") == set()


def test_ip_address_fails_but_loopback_and_documentation_ranges_pass() -> None:
    assert rules("a.md", "host 10." + "0.0.7 here") == {"ip"}
    assert rules("a.md", "127.0.0.1 and 0.0.0.0 and 192.0.2.10 and 198.51.100.3") == set()


def test_private_key_header_fails() -> None:
    header = "-----BEGIN " + "OPENSSH PRIVATE KEY-----"
    assert rules("a.txt", header) == {"private-key"}


def test_token_shapes_fail() -> None:
    assert rules("a.txt", "token=ghp_" + "a" * 36) == {"secret"}
    assert rules("a.txt", "AKIA" + "A" * 16) == {"secret"}


def test_latest_image_tag_fails_in_deployment_files_only() -> None:
    line = "    image: ghcr.io/example/backend:latest\n"
    assert rules("deploy/compose.yml", line) == {"latest-tag"}
    assert rules("docs/notes.md", line) == set()
    assert rules("Dockerfile", "FROM python:latest\n") == {"latest-tag"}


def test_key_looking_file_names_fail() -> None:
    assert hc.suspicious_path("deploy/id_ed25519") == "key-file"
    assert hc.suspicious_path("certs/server.pem") == "key-file"
    assert hc.suspicious_path("deploy/id_ed25519.pub") is None
    assert hc.suspicious_path("docs/readme.md") is None


def test_the_whole_repository_is_clean() -> None:
    root = Path(__file__).resolve().parent.parent
    violations = hc.scan_repository(root)
    assert violations == [], "\n".join(str(v) for v in violations)


def test_lock_files_are_not_scanned_for_hostnames() -> None:
    registry = "https://" + "registry" + DOT + "npmjs" + DOT + "org/axe-core/-/axe-core-1.0.0.tgz"
    assert rules("tests/a11y/package-lock.json", registry) == set()
    assert rules("docs/a.md", registry) == {"hostname"}

"""The container image runs hardened and holds no key material (task 9.1).

These tests need a Docker daemon and build the image, so the default test run skips them. CI runs
them in their own job with ``pytest -m container``. In CI ``CONTAINER_TEST_REQUIRED=1`` turns a
missing daemon into a failure, so the job can never pass by skipping. ``CONTAINER_TEST_BUILD_ARGS``
adds arguments to ``docker build`` (for a machine that needs a network or CA setting).

The container is started the way the deployment templates start it: read-only root filesystem,
every capability dropped, ``no-new-privileges``, a tmpfs for ``/tmp`` and a volume for ``/data``,
with no network and no published port.
"""

import io
import json
import os
import re
import shlex
import subprocess
import tarfile
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from scripts.hygiene_check import KEY_FILE_RE, SECRET_RES

pytestmark = pytest.mark.container

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = {
    "OWNER_EMAIL": "owner@example.com",
    "ACCESS_TEAM_DOMAIN": "team.cloudflareaccess.com",
    "ACCESS_AUD": "audience-placeholder",
    "BACKEND_URL": "http://org-backend.test:8080",
    "BACKEND_TOKEN_RO": "read-only-token-placeholder-0123456789",
    "BACKEND_TOKEN_RW": "read-write-token-placeholder-0123456789",
    "BACKEND_EXPECTED_KEYWORDS": "TODO NEXT WAIT | DONE CANCELLED",
    "BACKEND_EXPECTED_TIMEZONE": "UTC",
    "SECRET_KEY": "smoke-test-secret-key-0123456789abcdef0123456789",
}
# Environment names in the image that look like secrets but are public values set by the base image.
PUBLIC_ENV = {"GPG_KEY"}  # the fingerprint of the key that signs Python releases
WORDS = ("SECRET", "TOKEN", "PASSWORD", "PRIVATE", "CREDENTIAL", "KEY")
MAX_SCANNED = 8 * 1024 * 1024
# A key is a header followed by its encoded body. A library that only *mentions* the header, as the
# cryptography package does when it parses keys, is not key material.
KEY_BODY_RE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----\s*[A-Za-z0-9+/=]{40,}")


def docker(*args: str, check: bool = True, timeout: int = 600) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *args], capture_output=True, text=True, check=check, timeout=timeout
    )


def daemon_available() -> bool:
    try:
        return docker("info", check=False, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@pytest.fixture(scope="module")
def image() -> Iterator[str]:
    if not daemon_available():
        if os.environ.get("CONTAINER_TEST_REQUIRED") == "1":
            pytest.fail("a Docker daemon is required here (CONTAINER_TEST_REQUIRED=1)")
        pytest.skip("no Docker daemon: the container smoke test did not run")
    tag = f"org-vitrine-smoke:{uuid.uuid4().hex[:12]}"
    extra = shlex.split(os.environ.get("CONTAINER_TEST_BUILD_ARGS", ""))
    docker("build", "--build-arg", "VERSION=smoke", *extra, "-t", tag, str(ROOT))
    yield tag
    docker("image", "rm", "--force", tag, check=False)


@pytest.fixture(scope="module")
def running(image: str) -> Iterator[str]:
    name = f"vitrine-smoke-{uuid.uuid4().hex[:8]}"
    volume = f"{name}-data"
    env = [arg for key, value in SETTINGS.items() for arg in ("-e", f"{key}={value}")]
    docker(
        "run", "--detach", "--name", name, "--network", "none",
        "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--tmpfs", "/tmp", "--volume", f"{volume}:/data", *env, image,
    )  # fmt: skip
    try:
        deadline = time.monotonic() + 120
        status = ""
        while time.monotonic() < deadline:
            status = docker("inspect", "--format", "{{.State.Health.Status}}", name).stdout.strip()
            if status == "healthy":
                break
            time.sleep(2)
        else:
            pytest.fail(f"never healthy ({status}); logs:\n{docker('logs', name).stdout[-2000:]}")
        yield name
    finally:
        docker("rm", "--force", name, check=False)
        docker("volume", "rm", "--force", volume, check=False)


def test_it_becomes_healthy_with_everything_locked_down(running: str) -> None:
    flags = json.loads(
        docker("inspect", "--format", "{{json .HostConfig}}", running).stdout,
    )
    assert flags["ReadonlyRootfs"] is True
    assert flags["CapDrop"] == ["ALL"]
    assert "no-new-privileges" in " ".join(flags["SecurityOpt"])
    assert not flags["PortBindings"], "the container must publish no host port"
    assert flags["Privileged"] is False


def test_the_process_is_not_root_and_is_the_only_one(running: str) -> None:
    assert docker("exec", running, "id", "-u").stdout.strip() == "10001"
    processes = docker("top", running, "-o", "pid,comm").stdout.split("\n")[1:]
    assert len([p for p in processes if p.strip()]) == 1, "one process, no supervisor"


def test_the_root_filesystem_is_read_only_but_the_data_volume_is_not(running: str) -> None:
    refused = docker("exec", running, "sh", "-c", "touch /refused", check=False)
    assert refused.returncode != 0
    assert "Read-only file system" in refused.stderr
    assert (
        docker("exec", running, "sh", "-c", "touch /data/kept && touch /tmp/kept").returncode == 0
    )


def test_the_service_answers_and_keeps_its_database_on_the_volume(running: str) -> None:
    probe = (
        "import json, urllib.request;"
        "print(urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).read().decode())"
    )
    assert json.loads(docker("exec", running, "python", "-c", probe).stdout) == {"status": "ok"}
    names = docker("exec", running, "ls", "/data").stdout.split()
    assert "org-vitrine.db" in names


def test_the_service_logs_no_setting_value(running: str) -> None:
    logs = docker("logs", running)
    text = logs.stdout + logs.stderr
    for name, value in SETTINGS.items():
        if name.startswith(("BACKEND_TOKEN", "SECRET")):
            assert value not in text, f"{name} was logged"


def test_the_image_config_names_a_user_a_health_check_and_one_command(image: str) -> None:
    config = json.loads(docker("image", "inspect", "--format", "{{json .Config}}", image).stdout)
    assert config["User"] == "10001:10001"
    assert config["Healthcheck"]["Test"][0] == "CMD"
    assert config["Entrypoint"] == ["org-vitrine"]
    assert config["Cmd"] == ["serve"]
    assert not config.get("ExposedPorts"), "nothing is published by default"
    names = [e.split("=", 1)[0] for e in config["Env"]]
    secretish = [n for n in names if any(w in n for w in WORDS) and n not in PUBLIC_ENV]
    assert secretish == [], "the image carries no secret-looking environment value"


def layers(image: str) -> Iterator[tuple[str, tarfile.TarFile]]:
    saved = subprocess.run(
        ["docker", "save", image], capture_output=True, check=True, timeout=600
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(saved)) as outer:
        for member in outer.getmembers():
            if not member.isfile():
                continue
            data = outer.extractfile(member)
            assert data is not None
            blob = data.read()
            if not tarfile.is_tarfile(io.BytesIO(blob)):
                continue  # a manifest or the image configuration, not a layer
            with tarfile.open(fileobj=io.BytesIO(blob), mode="r:*") as inner:
                yield member.name, inner


def key_material_in(image: str) -> list[str]:
    found: list[str] = []
    for layer, tar in layers(image):
        for entry in tar.getmembers():
            if not entry.isfile():
                continue
            name = entry.name.lstrip("./")
            if KEY_FILE_RE.search(name) and not name.endswith(".pem"):
                found.append(f"{layer[:19]}: file name {name}")
            if entry.size > MAX_SCANNED:
                continue
            data = tar.extractfile(entry)
            assert data is not None
            text = data.read().decode("latin-1")
            if KEY_BODY_RE.search(text):
                found.append(f"{layer[:19]}: private key in {name}")
            if any(pattern.search(text) for pattern in SECRET_RES):
                found.append(f"{layer[:19]}: token-shaped string in {name}")
    return found


def test_no_layer_holds_key_material(image: str) -> None:
    assert key_material_in(image) == []


def test_the_layer_scan_finds_a_planted_key(image: str, tmp_path: Path) -> None:
    """The scan is only worth something if it fails when a key is there."""
    marker = "-----BEGIN " + "OPENSSH PRIVATE KEY----- " + "A" * 64
    (tmp_path / "Dockerfile").write_text(
        f"FROM {image}\nUSER 0\nRUN printf '%s\\n' '{marker}' > /tmp/planted\nUSER 10001:10001\n"
    )
    tag = f"org-vitrine-planted:{uuid.uuid4().hex[:8]}"
    extra = shlex.split(os.environ.get("CONTAINER_TEST_BUILD_ARGS", ""))
    docker("build", *extra, "-t", tag, str(tmp_path))
    try:
        assert any("planted" in hit for hit in key_material_in(tag))
    finally:
        docker("image", "rm", "--force", tag, check=False)

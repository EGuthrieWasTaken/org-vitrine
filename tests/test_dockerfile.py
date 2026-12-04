"""What the Dockerfile promises, checked without a Docker daemon (task 9.1).

``tests/test_container_smoke.py`` builds and runs the image; these tests keep the file honest on
every machine and in the default run.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / "Dockerfile").read_text()
JOINED = re.sub(r"\\\n\s*", " ", re.sub(r"^#.*\n", "", TEXT, flags=re.MULTILINE))
LINES = [line.strip() for line in JOINED.splitlines() if line.strip()]
DIGEST = re.compile(r"^[\w.\-/]+:[\w.\-]+@sha256:[0-9a-f]{64}$")


def instructions(name: str) -> list[str]:
    return [line.split(None, 1)[1] for line in LINES if line.split(None, 1)[0] == name]


def test_it_has_a_build_stage_and_a_runtime_stage() -> None:
    stages = [line for line in instructions("FROM") if " AS " in line]
    assert [s.split(" AS ")[1] for s in stages] == ["build", "runtime"]


def test_the_base_image_is_pinned_by_version_and_digest() -> None:
    default = re.search(r"^ARG PYTHON_IMAGE=(\S+)", TEXT, re.MULTILINE)
    assert default is not None
    assert DIGEST.match(default.group(1)), default.group(1)
    assert "latest" not in default.group(1)
    assert all(line.startswith("${PYTHON_IMAGE}") for line in instructions("FROM"))


def test_the_process_runs_as_a_numeric_non_root_user() -> None:
    user = instructions("USER")[-1]
    uid = user.split(":")[0]
    assert uid.isdigit() and int(uid) >= 1000
    assert LINES.index(f"USER {user}") > max(
        i for i, line in enumerate(LINES) if line.startswith("RUN")
    )


def test_it_checks_its_own_health_and_runs_one_process() -> None:
    assert any("/health" in h for h in instructions("HEALTHCHECK"))
    assert instructions("ENTRYPOINT") == ['["org-vitrine"]']
    assert instructions("CMD") == ['["serve"]']
    assert not re.search(r"supervisor|s6-|tini|&&\s*org-vitrine", TEXT)


def test_dependencies_come_from_the_hashed_lock_file() -> None:
    assert "pip install --require-hashes --no-deps -r requirements.lock" in TEXT
    assert not re.search(r"pip install[^\n]*\bfastapi\b", TEXT)


def test_nothing_is_fetched_by_url_and_no_secret_is_baked_in() -> None:
    assert not instructions("ADD"), "use COPY; ADD can fetch a URL"
    assert not re.search(r"curl|wget", TEXT)
    for line in instructions("ENV") + instructions("ARG"):
        assert not re.search(r"SECRET|TOKEN|PASSWORD|API_KEY|PRIVATE", line), line


def test_it_writes_only_to_the_data_volume() -> None:
    assert "PYTHONDONTWRITEBYTECODE=1" in TEXT
    assert "compileall" in TEXT
    assert instructions("VOLUME") == ['["/data"]']


def test_the_build_context_leaves_out_keys_tests_and_history() -> None:
    ignore = (ROOT / ".dockerignore").read_text().splitlines()
    assert ignore[ignore.index("*")] == "*", "everything is excluded unless allowed"
    allowed = {line[1:] for line in ignore if line.startswith("!")}
    assert allowed == {"requirements.lock", "pyproject.toml", "README.md", "LICENSE", "src/"}
    for pattern in ("**/*.pem", "**/*.key", "**/id_*", "**/.env*"):
        assert pattern in ignore

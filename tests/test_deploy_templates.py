"""The deployment templates under ``deploy/`` (task 9.2; design.md decision 13).

``docker compose config`` renders each combination of layout and login provider with the
placeholders in ``deploy/env.example``. The tests read the rendered result, so they check what
Docker would run, not what the text looks like. They need the Docker CLI (not a daemon). In CI
``COMPOSE_TEST_REQUIRED=1`` turns a missing CLI into a failure so they cannot pass by skipping.
"""

import json
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest

from org_vitrine.settings import SETTINGS, load_settings

ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT / "deploy"
ENV_FILE = DEPLOY / "env.example"
LAYOUTS = ("a", "b")
PROVIDERS = ("access", "accounts")
COMBINATIONS = [(layout, provider) for layout in LAYOUTS for provider in PROVIDERS]
SETTING_NAMES = {spec.name for spec in SETTINGS} | {f"{spec.name}_FILE" for spec in SETTINGS}
HARDENING = ("--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges:true", "--tmpfs")


def compose_available() -> bool:
    if shutil.which("docker") is None:
        return False
    probe = subprocess.run(["docker", "compose", "version"], capture_output=True, check=False)
    return probe.returncode == 0


def render(layout: str, provider: str) -> dict[str, Any]:
    """The rendered configuration, in a clean environment so nothing of this machine leaks in."""
    if not compose_available():
        if os.environ.get("COMPOSE_TEST_REQUIRED") == "1":
            pytest.fail("the Docker CLI with compose is required here (COMPOSE_TEST_REQUIRED=1)")
        pytest.skip("no `docker compose`: the templates were not rendered")
    files = ["compose.yml", f"compose.profile-{layout}.yml", f"compose.{provider}.yml"]
    command = ["docker", "compose", "--env-file", str(ENV_FILE)]
    for name in files:
        command += ["-f", str(DEPLOY / name)]
    clean = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/nonexistent")}
    out = subprocess.run(
        [*command, "config", "--format", "json"], capture_output=True, text=True, env=clean
    )
    assert out.returncode == 0, out.stderr
    rendered: dict[str, Any] = json.loads(out.stdout)
    return rendered


@pytest.fixture(params=COMBINATIONS, ids=[f"{lay}-{prov}" for lay, prov in COMBINATIONS])
def config(request: pytest.FixtureRequest) -> dict[str, Any]:
    layout, provider = request.param
    return render(layout, provider)


def files_of(*names: str) -> str:
    return "\n".join((DEPLOY / name).read_text() for name in names)


ALL_COMPOSE = sorted(p.name for p in DEPLOY.glob("compose*.yml"))


def test_every_combination_validates_and_names_three_services(config: dict[str, Any]) -> None:
    assert set(config["services"]) == {"org-vitrine", "org-backend", "cloudflared"}


def test_no_host_port_is_published_anywhere(config: dict[str, Any]) -> None:
    for name, service in config["services"].items():
        assert not service.get("ports"), f"{name} publishes a host port"
        assert service.get("network_mode") not in ("host",), name
    text = files_of(*ALL_COMPOSE)
    assert not re.search(r"^\s*ports:", text, re.MULTILINE)


def test_the_networks_are_the_three_the_design_names(config: dict[str, Any]) -> None:
    networks = config["networks"]
    assert networks["backend"]["internal"] is True
    assert not networks["edge"].get("internal")
    members: dict[str, set[str]] = {n: set() for n in networks}
    for name, service in config["services"].items():
        for net in service["networks"]:
            members[net].add(name)
    assert members["backend"] == {"org-vitrine", "org-backend"}
    assert members["edge"] == {"org-vitrine", "cloudflared"}
    assert members["egress"] == {"org-backend"}, "only the backend may reach the git remote"


def test_every_container_is_locked_down(config: dict[str, Any]) -> None:
    for name, service in config["services"].items():
        assert service["read_only"] is True, name
        assert service["cap_drop"] == ["ALL"], name
        assert "no-new-privileges:true" in service["security_opt"], name
        assert "/tmp" in service["tmpfs"], name
        assert not service.get("privileged"), name
        assert not service.get("cap_add"), name


def test_the_service_and_the_backend_run_as_non_root(config: dict[str, Any]) -> None:
    assert config["services"]["org-vitrine"]["user"] == "10001:10001"
    uid = config["services"]["org-backend"]["user"].split(":")[0]
    assert uid.isdigit() and int(uid) != 0


def test_images_are_pinned_and_a_moving_tag_is_refused(config: dict[str, Any]) -> None:
    for name, service in config["services"].items():
        image = service["image"]
        tag = image.rsplit(":", 1)[1] if ":" in image.rsplit("/", 1)[1] else ""
        assert "@sha256:" in image or (tag and tag != "latest"), f"{name}: {image}"
    text = files_of(*ALL_COMPOSE)
    assert not re.search(r":latest\b", text)
    for variable in ("VITRINE_IMAGE", "BACKEND_IMAGE", "CLOUDFLARED_IMAGE"):
        assert f"${{{variable}:?" in text, f"{variable} must be required, with no default"


def test_the_backend_image_in_the_example_has_a_version_tag() -> None:
    env = dict(line.split("=", 1) for line in ENV_FILE.read_text().splitlines() if "=" in line)
    for key in ("VITRINE_IMAGE", "BACKEND_IMAGE", "CLOUDFLARED_IMAGE"):
        tag = env[key].rsplit(":", 1)[1]
        assert tag != "latest" and tag, key


def test_secrets_reach_the_service_as_files_not_values(config: dict[str, Any]) -> None:
    env = config["services"]["org-vitrine"]["environment"]
    for plain in ("BACKEND_TOKEN_RO", "BACKEND_TOKEN_RW", "SECRET_KEY"):
        assert plain not in env, f"{plain} must be a file, not an inline value"
        assert f"{plain}_FILE" in env
    assert {x["source"] for x in config["services"]["org-vitrine"]["secrets"]} >= {
        "backend_token_ro",
        "backend_token_rw",
        "secret_key",
    }


def test_the_service_never_sees_the_deploy_key_or_the_tunnel_token(config: dict[str, Any]) -> None:
    service = config["services"]["org-vitrine"]
    sources = [v["source"] for v in service["volumes"]]
    assert all("deploy_key" not in s and "known_hosts" not in s for s in sources)
    assert [v["target"] for v in service["volumes"]] == ["/data"]
    assert [s["source"] for s in service["secrets"]].count("tunnel_token") == 0
    backend = config["services"]["org-backend"]
    assert not backend.get("secrets"), "the backend gets no service secret"


def test_only_the_backend_mounts_the_org_clone_and_the_key_files(config: dict[str, Any]) -> None:
    backend = config["services"]["org-backend"]
    targets = {v["target"] for v in backend["volumes"]}
    assert {"/run/keys/deploy_key", "/run/keys/known_hosts"} <= targets
    keys = [v for v in backend["volumes"] if v["target"].startswith("/run/keys/")]
    assert all(v["read_only"] is True for v in keys)
    assert config["services"]["cloudflared"].get("volumes") is None


def test_layout_a_is_strict_and_layout_b_is_the_dedicated_repository() -> None:
    a = render("a", "access")["services"]["org-backend"]
    assert a["environment"]["GIT_REPO_ROOT"] == "/repo"
    assert a["environment"]["DATA_ROOT"] == "/repo/org-projects"
    assert a["environment"]["GIT_PULL_OUTSIDE_SCOPE"] == "false"
    mounts = {v["target"]: v.get("read_only", False) for v in a["volumes"]}
    assert mounts["/repo"] is True, "the root is read-only in the strict layout"
    assert mounts["/repo/.git"] is False and mounts["/repo/org-projects"] is False
    b = render("b", "access")["services"]["org-backend"]
    assert "GIT_REPO_ROOT" not in b["environment"]
    assert b["environment"]["DATA_ROOT"] == "/repo"
    assert "GIT_PULL_OUTSIDE_SCOPE" not in b["environment"]
    assert "GIT_PULL_OUTSIDE_SCOPE=true" not in files_of(*ALL_COMPOSE).replace(": ", "=").replace(
        '"', ""
    )


def test_each_provider_variant_sets_only_its_own_settings() -> None:
    access = render("b", "access")["services"]["org-vitrine"]["environment"]
    accounts = render("b", "accounts")["services"]["org-vitrine"]["environment"]
    assert access["AUTH_PROVIDER"] == "access"
    assert {"ACCESS_TEAM_DOMAIN", "ACCESS_AUD"} <= set(access)
    assert not {"PUBLIC_BASE_URL", "TRUSTED_IP_HEADER"} & set(access)
    assert accounts["AUTH_PROVIDER"] == "accounts"
    assert accounts["PUBLIC_BASE_URL"].startswith("https://")
    assert accounts["TRUSTED_IP_HEADER"], "the tunnel's client-address header is named as trusted"
    assert not {"ACCESS_TEAM_DOMAIN", "ACCESS_AUD"} & set(accounts)


def test_the_service_environment_is_accepted_by_the_services_own_settings_check(
    config: dict[str, Any], tmp_path: Path
) -> None:
    """The templates and the settings module cannot drift: the rendered environment must load."""
    env = dict(config["services"]["org-vitrine"]["environment"])
    assert set(env) <= SETTING_NAMES, sorted(set(env) - SETTING_NAMES)
    for name, value in list(env.items()):
        if name.endswith("_FILE"):
            path = tmp_path / Path(value).name
            path.write_text("a-placeholder-secret-value-0123456789abcdef\n")
            env[name] = str(path)
    env["DATA_DIR"] = str(tmp_path)
    load_settings(env)


def test_the_backend_names_match_between_the_service_and_the_backend(
    config: dict[str, Any],
) -> None:
    backend = config["services"]["org-backend"]
    host = backend["networks"]["backend"]["aliases"][0]
    assert backend["environment"]["MCP_PUBLIC_HOSTNAME"] == f"{host}:8080"
    assert config["services"]["org-vitrine"]["environment"]["BACKEND_URL"] == f"http://{host}:8080"
    shared = ("ORG_TODO_KEYWORDS", "ORG_TIMEZONE")
    service = config["services"]["org-vitrine"]["environment"]
    assert service["BACKEND_EXPECTED_KEYWORDS"] == backend["environment"][shared[0]]
    assert service["BACKEND_EXPECTED_TIMEZONE"] == backend["environment"][shared[1]]
    assert backend["environment"]["ALLOW_DELETE"] == "false"
    assert backend["environment"]["ENABLE_DOCS"] == "false"
    assert backend["environment"]["RATE_LIMIT_PER_MINUTE"] == "600"


def test_the_example_env_defines_every_variable_the_compose_files_need() -> None:
    text = files_of(*ALL_COMPOSE)
    used = set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)", text))
    defined = {
        line.split("=", 1)[0]
        for line in ENV_FILE.read_text().splitlines()
        if "=" in line and not line.startswith("#")
    }
    optional = set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)(?::-|-)", text))
    assert used - defined - optional == set(), "variables the example does not define"
    assert defined - used - {"COMPOSE_FILE"} == set(), "variables nothing uses"


def test_no_compose_or_example_file_holds_a_real_looking_value() -> None:
    text = files_of(*ALL_COMPOSE) + ENV_FILE.read_text()
    long_values = re.findall(r"[A-Za-z0-9+/_\-]{40,}", re.sub(r"\$\{[^}]*\}", "", text))
    assert [v for v in long_values if not v.startswith("replace-with")] == []


# ---- unRAID templates ----

TEMPLATES = sorted((DEPLOY / "unraid").glob("*.xml"))


def parsed(path: Path) -> ET.Element:
    return ET.parse(path).getroot()  # noqa: S314


def configs(path: Path) -> dict[str, ET.Element]:
    return {c.get("Target", ""): c for c in parsed(path).findall("Config")}


def test_there_is_a_template_for_each_container_and_variant() -> None:
    assert {p.name for p in TEMPLATES} == {
        "org-vitrine-access.xml",
        "org-vitrine-accounts.xml",
        "org-backend-profile-a.xml",
        "org-backend-profile-b.xml",
        "org-vitrine-cloudflared.xml",
    }


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda p: p.name)
def test_a_template_publishes_no_port_and_is_hardened_and_pinned(path: Path) -> None:
    root = parsed(path)
    assert root.findtext("Privileged") == "false"
    assert root.findtext("Network") in {"edge", "egress"}
    assert not [c for c in root.findall("Config") if c.get("Type") == "Port"]
    extra = root.findtext("ExtraParams") or ""
    assert all(flag in extra for flag in HARDENING), extra
    assert "--network=host" not in extra and "-p " not in extra and "--publish" not in extra
    repository = root.findtext("Repository") or ""
    tag = repository.rsplit(":", 1)[1] if ":" in repository.rsplit("/", 1)[1] else ""
    assert tag and tag != "latest", repository


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda p: p.name)
def test_a_template_holds_placeholders_only(path: Path) -> None:
    for config in parsed(path).findall("Config"):
        value = config.text or ""
        if not value.startswith(("/", "replace-with")):
            assert len(value) < 40, f"{config.get('Target')}: a long value is not a placeholder"
        if config.get("Target", "").startswith(("API_TOKEN",)):
            assert value.startswith("replace-with"), config.get("Target")
            assert config.get("Mask") == "true"


@pytest.mark.parametrize("provider", PROVIDERS)
def test_the_service_template_matches_the_compose_variant(provider: str) -> None:
    template = configs(DEPLOY / "unraid" / f"org-vitrine-{provider}.xml")
    rendered = render("b", provider)["services"]["org-vitrine"]["environment"]
    variables = {t for t, c in template.items() if c.get("Type") == "Variable"}
    assert variables <= SETTING_NAMES
    required = {t for t, c in template.items() if c.get("Required") == "true"}
    for name in ("AUTH_PROVIDER", "OWNER_EMAIL", "BACKEND_URL", "SECRET_KEY_FILE"):
        assert name in variables
    mandatory = {n for n in rendered if n not in {"ADVISOR_TAG", "ADVISOR_HIDE_TAG"}}
    mandatory -= {"BACKEND_TASK_FILE", "BACKEND_ARCHIVE_FILES", "ACCOUNTS_REQUIRE_TOTP"}
    mandatory -= {"TRUSTED_IP_HEADER"}
    assert mandatory <= required | {"AUTH_PROVIDER"}, sorted(mandatory - required)
    assert template["AUTH_PROVIDER"].text == provider


@pytest.mark.parametrize("layout", LAYOUTS)
def test_the_backend_template_matches_the_compose_layout(layout: str) -> None:
    template = configs(DEPLOY / "unraid" / f"org-backend-profile-{layout}.xml")
    rendered = render(layout, "access")["services"]["org-backend"]["environment"]
    variables = {t for t, c in template.items() if c.get("Type") == "Variable"}
    expected = {n for n in rendered if n not in {"ORG_TODO_KEYWORDS"}} - {"ORG_TODO_KEYWORDS"}
    assert expected <= variables | {"ORG_TODO_KEYWORDS"}, sorted(expected - variables)
    assert "ORG_TODO_KEYWORDS" in variables
    for name in ("DATA_ROOT", "GIT_PULL_OUTSIDE_SCOPE", "GIT_REPO_ROOT"):
        assert (name in rendered) == (name in variables), name
    for name in variables:
        if name in rendered and name not in {"API_TOKEN", "API_TOKEN_READONLY"}:
            assert template[name].text in {rendered[name], None, ""} or name.startswith(
                ("ORG_", "MCP_", "GIT_")
            ), name

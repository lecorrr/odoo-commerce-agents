"""make env: a new .env has its secrets, and an old one keeps what its owner has decided."""

import re
import shutil
import stat
import subprocess
from ipaddress import IPv4Network
from pathlib import Path

import pytest

from commerce_hub.config import Settings

ROOT = Path(__file__).parents[2]


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "env.sh", tmp_path / "scripts")
    shutil.copy(ROOT / ".env.example", tmp_path)
    return tmp_path


def make_env(project: Path) -> str:
    script = ["/bin/sh", "scripts/env.sh"]
    done = subprocess.run(script, cwd=project, capture_output=True, check=True)  # noqa: S603
    return done.stdout.decode()


def settings(project: Path) -> dict[str, str]:
    lines = (project / ".env").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if re.match(r"[A-Z]", line))


def edit(project: Path, *without: str, **values: str) -> None:
    kept = {k: v for k, v in settings(project).items() if not k.startswith(without)} | values
    (project / ".env").write_text("".join(f"{k}={v}\n" for k, v in kept.items()), "utf-8")


def test_a_new_file_has_its_own_secrets_and_only_its_owner_reads_it(project: Path) -> None:
    make_env(project)
    written = settings(project)
    secrets = [name for name in written if re.search("PASSWORD$|SECRET$|_TOKEN$", name)]
    empty = {"META_PAGE_TOKEN", "PROM_TOKEN", "TELEGRAM_BOT_TOKEN", "TEAM_BOT_TOKEN"}  # not ours
    assert all(len(written[name]) == 48 for name in secrets if name not in empty)
    assert stat.S_IMODE((project / ".env").stat().st_mode) == 0o600


def test_a_second_run_changes_nothing(project: Path) -> None:
    make_env(project)
    before = (project / ".env").read_text(encoding="utf-8")
    assert make_env(project) == ""
    assert (project / ".env").read_text(encoding="utf-8") == before


def test_a_new_version_brings_its_variables(project: Path) -> None:
    make_env(project)
    edit(project, "WEB_PORT", "LEAD_FORM_TOKEN", "TELEGRAM_URL")
    make_env(project)
    written = settings(project)
    assert written["WEB_PORT"] == "3060"
    assert len(written["LEAD_FORM_TOKEN"]) == 48
    assert written["TELEGRAM_URL"].startswith("http://sandbox")


def test_a_deleted_address_of_the_sandbox_does_not_come_back_to_a_real_shop(
    project: Path,
) -> None:
    make_env(project)
    edit(project, "TELEGRAM_URL", "META_", "ROZETKA_", "WEB_PORT", SANDBOX="")
    make_env(project)
    written = settings(project)
    assert written["TELEGRAM_URL"] == written["META_PAGE_ID"] == written["META_APP_SECRET"] == ""
    assert (
        written["ROZETKA_URL"] == written["ROZETKA_USERNAME"] == written["ROZETKA_PASSWORD"] == ""
    )
    assert written["WEB_PORT"] == "3060"


def test_the_containers_get_addresses_that_docker_gives_to_no_other_project(project: Path) -> None:
    """It hands out the private ranges by itself, and refuses two networks that overlap."""
    make_env(project)
    script = (ROOT / "scripts" / "test-odoo.sh").read_text(encoding="utf-8")
    shop = IPv4Network(settings(project)["SUBNET"])
    odoo_tests = IPv4Network(re.findall(r"--subnet (\S+)", script)[0])
    reserved_for_tests = IPv4Network("198.18.0.0/15")
    assert shop.subnet_of(reserved_for_tests)
    assert odoo_tests.subnet_of(reserved_for_tests)
    assert not shop.overlaps(odoo_tests)


def test_the_demo_of_keycrm_is_settings_that_the_hub_takes(project: Path) -> None:
    """They stand in for lines of .env, so a variable with a new name would be lost in silence."""
    make_env(project)
    lines = (ROOT / "demo" / "keycrm.env").read_text(encoding="utf-8").splitlines()
    changed = dict(line.split("=", 1) for line in lines if not line.startswith("#"))
    assert changed.keys() <= settings(project).keys()
    from_compose = {"DATABASE_URL": "postgresql://unused", "TEAM_WEBHOOK_URL": "http://n8n"}
    together = settings(project) | changed | from_compose
    hub = Settings.model_validate({name.lower(): v for name, v in together.items() if v})
    assert hub.backoffice == "keycrm"


def test_every_variable_of_the_hub_is_explained() -> None:
    explained = set(re.findall(r"^([A-Z_0-9]+)=", (ROOT / ".env.example").read_text("utf-8"), re.M))
    # Compose fills these in by itself.
    from_compose = {"DATABASE_URL", "ODOO_URL", "ODOO_DATABASE", "TEAM_WEBHOOK_URL"}
    in_the_image = {"KNOWLEDGE_DIR"}
    wanted = {name.upper() for name in Settings.model_fields}
    assert wanted - explained == from_compose | in_the_image


def test_a_new_env_repeats_what_the_hub_does_by_itself() -> None:
    """Otherwise a shop would run with settings that nobody has measured."""
    example = (ROOT / ".env.example").read_text("utf-8")
    differing = {
        name
        for name, value in re.findall(r"^([A-Z_0-9]+)=(.+)$", example, re.M)
        if (field := Settings.model_fields.get(name.lower()))
        and str(field.default) not in ("None", value)
    }
    # The demo has a stand-in for the model, and pages and services of its own.
    assert {name for name in differing if not re.search("_(URL|PAGE)$", name)} == {"LLM_PROVIDER"}

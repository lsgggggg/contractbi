"""Validate read-only config coverage independently of the container engine."""
from pathlib import Path

import pytest

from openbi.config.settings import load_settings
from openbi.runtime.container_security import config_aliases, mount_rows, verify_config_mount
from openbi.runtime.errors import RuntimeFailure
from openbi.runtime.preflight import check_container_configuration

ROOT = Path(__file__).resolve().parents[3]
MOUNTINFO = """1 1 1:1 / / ro,relatime - xfs none rw
2 1 2:2 /work/run /run rw,relatime - xfs none rw
3 1 2:2 /work/run/config /config ro,relatime - xfs none rw
4 1 2:2 /work/run/config /run/config ro,relatime - xfs none rw"""


def test_sealed_alias_is_accepted():
    assert config_aliases(mount_rows(MOUNTINFO)) == ["/config", "/run/config"]


@pytest.mark.parametrize("mounts", [
    MOUNTINFO.replace("/run/config ro", "/run/config rw"),
    MOUNTINFO + "\n5 1 2:2 /work /evidence rw,relatime - xfs none rw",
    MOUNTINFO.replace("/config ro", "/config rw", 1),
])
def test_writable_config_alias_is_rejected(mounts):
    with pytest.raises(ValueError, match="writable_container_config"):
        config_aliases(mount_rows(mounts))


def test_nested_file_mount_cannot_override_readonly_parent():
    mounts = mount_rows(MOUNTINFO + "\n5 1 3:3 /file /config/settings.json rw - ext4 none rw")
    assert "/config" in config_aliases(mounts)
    with pytest.raises(ValueError, match="writable_container_config_mount"):
        config_aliases(mounts, Path("/config/settings.json"))


def test_symlink_and_hardlink_config_are_rejected(tmp_path):
    source = tmp_path / "original.json"
    source.write_text("{}")
    for kind in ("symlink", "hardlink"):
        link = tmp_path / kind
        getattr(link, kind + "_to")(source)
        with pytest.raises(RuntimeFailure, match="unsafe_data_dir"):
            verify_config_mount(link)
    assert source.read_text() == "{}"


def test_container_cli_uses_only_the_image_configuration(monkeypatch):
    monkeypatch.setenv("OPENBI_CONTAINER_LISTEN", "1")
    settings = load_settings(config=ROOT / "config/container.json", environ={})
    assert settings.data_dir == "/data"
    assert settings.mode == "offline" and settings.port == 18080
    with pytest.raises(RuntimeFailure, match="unsafe_data_dir"):
        check_container_configuration("/other/settings.json", None)
    with pytest.raises(RuntimeFailure, match="unsafe_data_dir"):
        check_container_configuration("/config/settings.json", "/other/env")

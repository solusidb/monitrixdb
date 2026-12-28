"""Tests for SSH key inventory and generation."""
import shutil
import subprocess

import pytest

from app.services import ssh_keys

pytestmark = pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="ssh-keygen not installed")


@pytest.fixture
def key_dirs(tmp_path, monkeypatch):
    mounted = tmp_path / "mounted"
    managed = tmp_path / "managed"
    mounted.mkdir()
    monkeypatch.setenv("SSH_KEY_DIR", str(mounted))
    monkeypatch.setenv("SSH_MANAGED_KEY_DIR", str(managed))
    return mounted, managed


def test_generate_and_list_keys(key_dirs):
    mounted, managed = key_dirs
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(mounted / "id_ed25519")], check=True)
    (mounted / "id_ed25519.pub").unlink()
    (mounted / "config").write_text("Host *\n")

    created = ssh_keys.generate_ssh_key("prod")
    assert created["path"] == str(managed / "prod")
    assert created["public_key"].startswith("ssh-ed25519 ")
    assert created["fingerprint"].startswith("SHA256:")
    assert created["secure_permissions"] is True

    keys = {k["name"]: k for k in ssh_keys.list_ssh_keys()}
    assert set(keys) == {"id_ed25519", "prod"}
    assert keys["id_ed25519"]["source"] == "mounted"
    assert keys["id_ed25519"]["public_key"].startswith("ssh-ed25519 ")
    assert "PRIVATE KEY" not in repr(keys)


def test_generate_rejects_duplicates_and_bad_names(key_dirs):
    ssh_keys.generate_ssh_key("dup")
    with pytest.raises(FileExistsError):
        ssh_keys.generate_ssh_key("dup")
    for bad in ("../escape", "a/b", "", ".hidden", "key.pub"):
        with pytest.raises(ssh_keys.SSHKeyError):
            ssh_keys.generate_ssh_key(bad)

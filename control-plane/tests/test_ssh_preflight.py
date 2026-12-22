"""Unit tests for SSH preflight check parsing and evaluation."""

from app.services.ssh_preflight import parse_preflight_output


HEALTHY_UBUNTU_OUTPUT = """
OS_ID=ubuntu
OS_VERSION=24.04
OS_PRETTY=Ubuntu 24.04.1 LTS
KERNEL=6.8.0-45-generic
ARCH=x86_64
SUDO_OK=1
SUDO_MODE=passwordless
PY_OK=1
PY_VER=Python 3.12.3
SYSTEMD_OK=1
CPU_CORES=4
MEM_KB=8164352
DISK_KB=41943040
"""


def test_parse_preflight_healthy_host():
    result = parse_preflight_output(HEALTHY_UBUNTU_OUTPUT)
    assert result["passed"] is True
    assert result["errors"] == []
    assert result["warnings"] == []
    assert result["os"]["id"] == "ubuntu"
    assert result["os"]["version"] == "24.04"
    assert result["os"]["pretty"] == "Ubuntu 24.04.1 LTS"
    assert result["checks"]["sudo"]["ok"] is True
    assert result["checks"]["sudo"]["mode"] == "passwordless"
    assert result["checks"]["python3"]["ok"] is True
    assert result["checks"]["systemd"]["ok"] is True
    assert result["checks"]["cpu"]["cores"] == 4
    assert result["checks"]["memory"]["total_mb"] == 7973
    assert result["checks"]["disk"]["free_gb"] == 40.0


def test_parse_preflight_missing_sudo_and_python():
    output = """
OS_ID=debian
OS_VERSION=12
OS_PRETTY=Debian GNU/Linux 12 (bookworm)
SUDO_OK=0
SUDO_MODE=none
PY_OK=0
PY_VER=
SYSTEMD_OK=1
CPU_CORES=2
MEM_KB=4096000
DISK_KB=20971520
"""
    result = parse_preflight_output(output)
    assert result["passed"] is False
    assert result["checks"]["sudo"]["ok"] is False
    assert result["checks"]["python3"]["ok"] is False
    assert len(result["errors"]) == 2


def test_parse_preflight_sudo_password_fallback():
    output = """
OS_ID=ubuntu
OS_VERSION=22.04
SUDO_OK=0
SUDO_MODE=none
PY_OK=1
PY_VER=Python 3.10.12
SYSTEMD_OK=1
CPU_CORES=2
MEM_KB=4096000
DISK_KB=20971520
"""
    result = parse_preflight_output(output, sudo_with_password_ok=True)
    assert result["passed"] is True
    assert result["checks"]["sudo"]["ok"] is True
    assert result["checks"]["sudo"]["mode"] == "password"


def test_parse_preflight_low_resources_warnings():
    output = """
OS_ID=rocky
OS_VERSION=9.4
SUDO_OK=1
SUDO_MODE=root
PY_OK=1
PY_VER=Python 3.9.18
SYSTEMD_OK=0
CPU_CORES=1
MEM_KB=524288
DISK_KB=2097152
"""
    result = parse_preflight_output(output)
    assert result["passed"] is True
    assert result["checks"]["disk"]["ok"] is False
    assert result["checks"]["memory"]["ok"] is False
    assert result["checks"]["systemd"]["ok"] is False
    assert len(result["warnings"]) == 3


def test_parse_preflight_empty_output_resilient():
    result = parse_preflight_output("")
    assert result["passed"] is False
    assert result["os"]["pretty"] == "Unknown Linux"
    assert len(result["errors"]) == 2

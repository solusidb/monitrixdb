"""Unit tests for SSH preflight check parsing and evaluation."""

import os
import subprocess
import sys

import pytest

from app.services.ssh_preflight import parse_preflight_output, run_ssh_preflight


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


class _LocalChannel:
    def __init__(self, proc):
        self.proc = proc

    def shutdown_write(self):
        self.proc.stdin.close()

    def recv_exit_status(self):
        return self.proc.wait(timeout=15)


class _LocalStdin:
    def __init__(self, channel):
        self.channel = channel

    def write(self, data):
        self.channel.proc.stdin.write(data.encode())

    def flush(self):
        self.channel.proc.stdin.flush()


class _LocalOutput:
    def __init__(self, channel, stream):
        self.channel = channel
        self.stream = stream

    def read(self):
        return self.stream.read()


class _LocalSSHClient:
    """Runs commands through a real local shell, mimicking paramiko.SSHClient."""

    def __init__(self, env=None):
        self.env = env

    def exec_command(self, command, timeout=None):
        proc = subprocess.Popen(
            ["sh", "-c", command],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.env,
        )
        channel = _LocalChannel(proc)
        return _LocalStdin(channel), _LocalOutput(channel, proc.stdout), _LocalOutput(channel, proc.stderr)


def test_run_ssh_preflight_executes_probe_script():
    result = run_ssh_preflight(_LocalSSHClient())
    assert result["os"]["kernel"]
    assert result["os"]["arch"]
    assert result["checks"]["cpu"]["cores"] > 0
    assert result["checks"]["disk"]["free_gb"] > 0
    if sys.platform.startswith("linux"):
        assert result["os"]["id"]
        assert result["checks"]["memory"]["total_mb"] > 0


def test_run_ssh_preflight_detects_python_and_passwordless_sudo(tmp_path):
    for name, body in {
        "id": "echo 1000",
        "sudo": "exit 0",
        "python3": "echo Python 3.12.0",
    }.items():
        stub = tmp_path / name
        stub.write_text(f"#!/bin/sh\n{body}\n")
        stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}

    result = run_ssh_preflight(_LocalSSHClient(env))
    assert result["passed"] is True
    assert result["checks"]["sudo"]["mode"] == "passwordless"
    assert result["checks"]["python3"]["version"] == "Python 3.12.0"


def test_run_ssh_preflight_reports_probe_failure():
    class _BrokenClient(_LocalSSHClient):
        def exec_command(self, command, timeout=None):
            return super().exec_command("cat >/dev/null; echo boom >&2; exit 2", timeout)

    with pytest.raises(RuntimeError, match="boom"):
        run_ssh_preflight(_BrokenClient())

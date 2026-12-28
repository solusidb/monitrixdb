"""SSH preflight check service for validating target database hosts before provisioning."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional


# Single POSIX-compatible shell probe that gathers OS, sudo, python3, systemd, CPU, RAM, and disk.
PREFLIGHT_PROBE_SCRIPT = r"""
OS_ID=""
OS_VERSION=""
OS_PRETTY=""
if [ -r /etc/os-release ]; then
  OS_ID=$(. /etc/os-release && printf '%s' "${ID:-}")
  OS_VERSION=$(. /etc/os-release && printf '%s' "${VERSION_ID:-}")
  OS_PRETTY=$(. /etc/os-release && printf '%s' "${PRETTY_NAME:-}")
fi
KERNEL=$(uname -r 2>/dev/null || true)
ARCH=$(uname -m 2>/dev/null || true)
UID_NUM=$(id -u 2>/dev/null || echo 1000)

SUDO_OK=0
SUDO_MODE="none"
if [ "$UID_NUM" = "0" ]; then
  SUDO_OK=1
  SUDO_MODE="root"
elif command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
  SUDO_OK=1
  SUDO_MODE="passwordless"
fi

PY_OK=0
PY_VER=""
if command -v python3 >/dev/null 2>&1; then
  PY_OK=1
  PY_VER=$(python3 --version 2>&1 | head -n1)
fi

SYSTEMD_OK=0
if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then
  SYSTEMD_OK=1
fi

CPU_CORES=$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || echo 0)
MEM_KB=$(awk '/^MemTotal:/ {print $2; exit}' /proc/meminfo 2>/dev/null || echo 0)
DISK_KB=$(df -Pk / 2>/dev/null | awk 'NR==2 {print $4}')

printf 'OS_ID=%s\n' "$OS_ID"
printf 'OS_VERSION=%s\n' "$OS_VERSION"
printf 'OS_PRETTY=%s\n' "$OS_PRETTY"
printf 'KERNEL=%s\n' "$KERNEL"
printf 'ARCH=%s\n' "$ARCH"
printf 'SUDO_OK=%s\n' "$SUDO_OK"
printf 'SUDO_MODE=%s\n' "$SUDO_MODE"
printf 'PY_OK=%s\n' "$PY_OK"
printf 'PY_VER=%s\n' "$PY_VER"
printf 'SYSTEMD_OK=%s\n' "$SYSTEMD_OK"
printf 'CPU_CORES=%s\n' "$CPU_CORES"
printf 'MEM_KB=%s\n' "$MEM_KB"
printf 'DISK_KB=%s\n' "${DISK_KB:-0}"
""".strip()


def _safe_int(value: Optional[str], default: int = 0) -> int:
    if value is None:
        return default
    m = re.search(r"\d+", str(value))
    return int(m.group(0)) if m else default


def parse_preflight_output(
    stdout: str,
    *,
    min_disk_gb: float = 5.0,
    min_memory_mb: int = 1024,
    sudo_with_password_ok: bool = False,
) -> Dict[str, Any]:
    """Parse key=value probe output into a structured preflight report."""
    data: Dict[str, str] = {}
    for line in (stdout or "").splitlines():
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        data[key.strip()] = val.strip()

    os_id = data.get("OS_ID", "")
    os_version = data.get("OS_VERSION", "")
    os_pretty = data.get("OS_PRETTY", "") or f"{os_id} {os_version}".strip() or "Unknown Linux"
    kernel = data.get("KERNEL", "")
    arch = data.get("ARCH", "")

    sudo_ok = data.get("SUDO_OK") == "1" or sudo_with_password_ok
    sudo_mode = data.get("SUDO_MODE", "none")
    if not (data.get("SUDO_OK") == "1") and sudo_with_password_ok:
        sudo_mode = "password"

    py_ok = data.get("PY_OK") == "1"
    py_ver = data.get("PY_VER", "")

    systemd_ok = data.get("SYSTEMD_OK") == "1"

    cpu_cores = _safe_int(data.get("CPU_CORES"), 0)
    mem_kb = _safe_int(data.get("MEM_KB"), 0)
    mem_mb = round(mem_kb / 1024) if mem_kb > 0 else 0

    disk_kb = _safe_int(data.get("DISK_KB"), 0)
    disk_free_gb = round(disk_kb / (1024 * 1024), 1) if disk_kb > 0 else 0.0

    errors: List[str] = []
    warnings: List[str] = []

    if not sudo_ok:
        errors.append("Passwordless sudo (or root login) is required for Ansible provisioning.")
    if not py_ok:
        errors.append("python3 is not installed on the target host (required by Ansible).")
    if not systemd_ok:
        warnings.append("systemd was not detected; service management tasks may fail on non-systemd hosts.")

    disk_ok = disk_free_gb >= min_disk_gb
    if disk_free_gb > 0 and not disk_ok:
        warnings.append(f"Low free disk space on /: {disk_free_gb} GB (recommended >= {min_disk_gb:.0f} GB).")

    mem_ok = mem_mb >= min_memory_mb
    if mem_mb > 0 and not mem_ok:
        warnings.append(f"Low memory detected: {mem_mb} MB (recommended >= {min_memory_mb} MB).")

    sudo_detail = (
        "Root user"
        if sudo_mode == "root"
        else "Passwordless sudo available"
        if sudo_mode == "passwordless"
        else "Sudo verified with password"
        if sudo_mode == "password"
        else "Sudo requires a password or is not installed"
    )

    checks: Dict[str, Any] = {
        "ssh": {"ok": True, "detail": "SSH connected"},
        "sudo": {"ok": sudo_ok, "mode": sudo_mode, "detail": sudo_detail},
        "python3": {
            "ok": py_ok,
            "version": py_ver or None,
            "detail": py_ver if py_ok else "python3 not found",
        },
        "systemd": {
            "ok": systemd_ok,
            "detail": "Active" if systemd_ok else "Not detected",
        },
        "disk": {
            "ok": disk_ok,
            "free_gb": disk_free_gb,
            "detail": f"{disk_free_gb} GB free on /" if disk_free_gb > 0 else "Unknown",
        },
        "memory": {
            "ok": mem_ok,
            "total_mb": mem_mb,
            "detail": f"{mem_mb} MB RAM" if mem_mb > 0 else "Unknown",
        },
        "cpu": {
            "ok": cpu_cores > 0,
            "cores": cpu_cores,
            "detail": f"{cpu_cores} vCPU" if cpu_cores > 0 else "Unknown",
        },
    }

    return {
        "passed": len(errors) == 0,
        "os": {
            "id": os_id,
            "version": os_version,
            "pretty": os_pretty,
            "kernel": kernel,
            "arch": arch,
        },
        "checks": checks,
        "warnings": warnings,
        "errors": errors,
    }


def run_ssh_preflight(
    ssh_client: Any,
    *,
    sudo_password: Optional[str] = None,
    timeout: int = 12,
) -> Dict[str, Any]:
    """Run the preflight probe over an established paramiko.SSHClient."""
    # Feed the probe on stdin so it runs unchanged regardless of the login shell.
    stdin, stdout, stderr = ssh_client.exec_command("sh -s", timeout=timeout)
    stdin.write(PREFLIGHT_PROBE_SCRIPT + "\n")
    stdin.flush()
    stdin.channel.shutdown_write()
    out_text = stdout.read().decode("utf-8", errors="replace")
    exit_status = stdout.channel.recv_exit_status()
    if exit_status != 0 or "DISK_KB=" not in out_text:
        err_text = stderr.read().decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"SSH preflight probe failed (exit {exit_status}): {err_text[:300]}")

    sudo_with_password_ok = False
    if sudo_password and "SUDO_OK=0" in out_text:
        try:
            s_in, s_out, _s_err = ssh_client.exec_command("sudo -S -p '' true", timeout=8)
            s_in.write(sudo_password + "\n")
            s_in.flush()
            s_in.channel.shutdown_write()
            sudo_with_password_ok = s_out.channel.recv_exit_status() == 0
        except Exception:
            sudo_with_password_ok = False

    return parse_preflight_output(out_text, sudo_with_password_ok=sudo_with_password_ok)

"""Inventory and generation of SSH key pairs used by the control plane.

Only public key material ever leaves this module.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_MAX_KEY_BYTES = 64 * 1024


class SSHKeyError(ValueError):
    pass


def mounted_key_dir() -> Path:
    return Path(os.path.expanduser(os.getenv("SSH_KEY_DIR") or "~/.ssh"))


def managed_key_dir() -> Path:
    configured = os.getenv("SSH_MANAGED_KEY_DIR")
    if configured:
        return Path(os.path.expanduser(configured))
    return Path(__file__).resolve().parents[2] / "var" / "ssh-keys"


def _is_private_key(path: Path) -> bool:
    if path.is_symlink() or not path.is_file() or path.name.endswith(".pub"):
        return False
    try:
        if path.stat().st_size > _MAX_KEY_BYTES:
            return False
        with path.open("rb") as fh:
            head = fh.read(64)
    except OSError:
        return False
    return head.startswith(b"-----BEGIN") and b"PRIVATE KEY-----" in head


def _public_key(path: Path) -> Optional[str]:
    pub = path.with_name(path.name + ".pub")
    if pub.is_file() and not pub.is_symlink():
        try:
            text = pub.read_text(errors="replace").strip()
            if text:
                return text.splitlines()[0]
        except OSError:
            pass
    try:
        out = subprocess.run(
            ["ssh-keygen", "-y", "-P", "", "-f", str(path)],
            capture_output=True,
            text=True,
            timeout=5,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else None


def _fingerprint(public_key: Optional[str]) -> Optional[str]:
    if not public_key:
        return None
    try:
        out = subprocess.run(
            ["ssh-keygen", "-l", "-f", "-"],
            input=public_key + "\n",
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    parts = out.stdout.split()
    return parts[1] if out.returncode == 0 and len(parts) > 1 else None


def _describe(path: Path, source: str) -> Dict[str, Any]:
    public_key = _public_key(path)
    mode = path.stat().st_mode & 0o777
    return {
        "name": path.name,
        "path": str(path),
        "source": source,
        "public_key": public_key,
        "fingerprint": _fingerprint(public_key),
        "secure_permissions": (mode & 0o077) == 0,
    }


def list_ssh_keys() -> List[Dict[str, Any]]:
    keys: List[Dict[str, Any]] = []
    seen = set()
    for directory, source in ((mounted_key_dir(), "mounted"), (managed_key_dir(), "managed")):
        if not directory.is_dir() or directory.resolve() in seen:
            continue
        seen.add(directory.resolve())
        for entry in sorted(directory.iterdir()):
            if _is_private_key(entry):
                keys.append(_describe(entry, source))
    return keys


def generate_ssh_key(name: str) -> Dict[str, Any]:
    name = (name or "").strip()
    if not _NAME_RE.match(name) or name.endswith(".pub"):
        raise SSHKeyError("Key name may only contain letters, digits, '.', '_' and '-' (max 64 chars).")
    directory = managed_key_dir()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = directory / name
    if target.exists() or target.with_name(name + ".pub").exists():
        raise FileExistsError(f"An SSH key named '{name}' already exists.")
    try:
        out = subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", f"monitrixdb-{name}", "-f", str(target)],
            capture_output=True,
            text=True,
            timeout=20,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"ssh-keygen failed: {exc}") from exc
    if out.returncode != 0:
        raise RuntimeError(f"ssh-keygen failed: {out.stderr.strip()[:200]}")
    os.chmod(target, 0o600)
    return _describe(target, "managed")

"""At-rest backup encryption helpers (OpenSSL AES-256-CBC + PBKDF2).

Passphrase resolution order:
1. advanced.encryption_passphrase (API/plan — prefer Vault-backed ops, not long-term storage)
2. BACKUP_ENCRYPTION_PASSPHRASE env
3. Vault KV at BACKUP_ENCRYPTION_VAULT_PATH (default backups/encryption)
"""
from __future__ import annotations

import logging
import os
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

CIPHER = "aes-256-cbc"
ENC_SUFFIX = ".enc"
TAR_ENC_SUFFIX = ".tar.enc"


def resolve_encryption_passphrase(advanced: Optional[Dict[str, Any]] = None) -> Optional[str]:
    advanced = advanced or {}
    for key in ("encryption_passphrase", "encryption_password", "passphrase"):
        val = advanced.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    env = (os.getenv("BACKUP_ENCRYPTION_PASSPHRASE") or "").strip()
    if env:
        return env
    vault_path = (os.getenv("BACKUP_ENCRYPTION_VAULT_PATH") or "backups/encryption").strip()
    try:
        from .vault_client import get_vault_client

        vault = get_vault_client()
        if vault:
            data = vault.get_secret(vault_path)
            if isinstance(data, dict):
                for key in ("passphrase", "password", "secret", "key"):
                    val = data.get(key)
                    if isinstance(val, str) and val.strip():
                        return val.strip()
    except Exception as exc:
        logger.debug("Vault encryption passphrase lookup failed: %s", exc)
    return None


def encryption_requested(advanced: Optional[Dict[str, Any]] = None) -> bool:
    advanced = advanced or {}
    return bool(advanced.get("encryption_enabled"))


def is_encrypted_path(path: str) -> bool:
    p = (path or "").lower()
    return p.endswith(ENC_SUFFIX) or p.endswith(TAR_ENC_SUFFIX)


def _openssl_enc_cmd(passphrase: str, decrypt: bool = False) -> list:
    cmd = [
        "openssl",
        "enc",
        f"-{CIPHER}",
        "-pbkdf2",
        "-pass",
        f"pass:{passphrase}",
    ]
    if decrypt:
        cmd.append("-d")
    else:
        cmd.append("-salt")
    return cmd


def encrypt_file(path: Path, passphrase: str, remove_plain: bool = True) -> Path:
    """Encrypt a file in place → ``path.enc``. Returns encrypted path."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(str(path))
    out = path.with_name(path.name + ENC_SUFFIX)
    cmd = _openssl_enc_cmd(passphrase, decrypt=False) + ["-in", str(path), "-out", str(out)]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
    if result.returncode != 0:
        if out.exists():
            out.unlink(missing_ok=True)
        raise RuntimeError(result.stderr or result.stdout or "openssl encrypt failed")
    if remove_plain:
        path.unlink(missing_ok=True)
    return out


def decrypt_file(path: Path, passphrase: str, dest: Optional[Path] = None) -> Path:
    path = Path(path)
    if dest is None:
        name = path.name
        if name.endswith(ENC_SUFFIX):
            name = name[: -len(ENC_SUFFIX)]
        dest = path.with_name(name)
    dest = Path(dest)
    cmd = _openssl_enc_cmd(passphrase, decrypt=True) + ["-in", str(path), "-out", str(dest)]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
    if result.returncode != 0:
        if dest.exists():
            dest.unlink(missing_ok=True)
        raise RuntimeError(result.stderr or result.stdout or "openssl decrypt failed")
    return dest


def encrypt_directory(path: Path, passphrase: str, remove_plain: bool = True) -> Path:
    """Tar a directory then encrypt → ``dirname.tar.enc``."""
    path = Path(path)
    if not path.is_dir():
        raise NotADirectoryError(str(path))
    parent = path.parent
    tar_path = parent / f"{path.name}.tar"
    enc_path = parent / f"{path.name}{TAR_ENC_SUFFIX}"
    tar_cmd = ["tar", "-C", str(parent), "-cf", str(tar_path), path.name]
    tar_res = subprocess.run(tar_cmd, capture_output=True, text=True, timeout=7200)
    if tar_res.returncode != 0:
        raise RuntimeError(tar_res.stderr or "tar failed")
    try:
        encrypt_file(tar_path, passphrase, remove_plain=True)
        # encrypt_file wrote tar_path.enc; rename to .tar.enc if needed
        produced = Path(str(tar_path) + ENC_SUFFIX)
        if produced.exists() and produced != enc_path:
            produced.rename(enc_path)
    except Exception:
        tar_path.unlink(missing_ok=True)
        raise
    if remove_plain:
        shutil.rmtree(path, ignore_errors=True)
    return enc_path


def decrypt_directory_archive(enc_path: Path, passphrase: str, dest_dir: Path) -> Path:
    """Decrypt ``.tar.enc`` into ``dest_dir`` (created). Returns dest_dir."""
    enc_path = Path(enc_path)
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bak-dec-") as tmp:
        tar_path = Path(tmp) / "bundle.tar"
        decrypt_file(enc_path, passphrase, dest=tar_path)
        tar_res = subprocess.run(
            ["tar", "-xf", str(tar_path), "-C", str(dest_dir)],
            capture_output=True,
            text=True,
            timeout=7200,
        )
        if tar_res.returncode != 0:
            raise RuntimeError(tar_res.stderr or "tar extract failed")
    # If tar contained a single top-level dir, prefer that
    children = [p for p in dest_dir.iterdir()]
    if len(children) == 1 and children[0].is_dir():
        return children[0]
    return dest_dir


def maybe_encrypt_local_artifact(
    artifact_path: Path,
    advanced: Dict[str, Any],
) -> Tuple[Path, Dict[str, Any]]:
    """
    If encryption requested, encrypt file or directory.
    Returns (new_path, crypto_meta).
    """
    meta: Dict[str, Any] = {"encrypted": False}
    if not encryption_requested(advanced):
        return artifact_path, meta
    passphrase = resolve_encryption_passphrase(advanced)
    if not passphrase:
        raise RuntimeError(
            "encryption_enabled=true but no passphrase found. "
            "Set advanced.encryption_passphrase, BACKUP_ENCRYPTION_PASSPHRASE, "
            "or Vault path BACKUP_ENCRYPTION_VAULT_PATH."
        )
    path = Path(artifact_path)
    if path.is_dir():
        out = encrypt_directory(path, passphrase, remove_plain=True)
    elif path.is_file():
        out = encrypt_file(path, passphrase, remove_plain=True)
    else:
        raise FileNotFoundError(str(path))
    name = out.name.lower()
    suffix = TAR_ENC_SUFFIX if name.endswith(TAR_ENC_SUFFIX) else (ENC_SUFFIX if name.endswith(ENC_SUFFIX) else out.suffix)
    meta = {
        "encrypted": True,
        "cipher": CIPHER,
        "pbkdf2": True,
        "artifact_suffix": suffix,
    }
    return out, meta


def openssl_encrypt_pipe(passphrase: str) -> str:
    """Shell fragment: pipe plaintext → encrypted bytes."""
    return (
        f"openssl enc -{CIPHER} -salt -pbkdf2 "
        f"-pass {shlex.quote('pass:' + passphrase)}"
    )

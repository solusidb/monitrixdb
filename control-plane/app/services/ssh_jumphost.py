"""
SSH connection helper with optional jumphost (bastion) support.

When cluster nodes are not directly reachable, connections go via a jumphost:
  Controller -> Jumphost (bastion) -> Target node
"""
import os
from typing import Any, Dict, Optional

import paramiko


def _load_private_key(key_path: str, password: Optional[str] = None) -> paramiko.PKey:
    """Load a private key file into a Paramiko PKey. Transport.connect() requires pkey, not key_filename."""
    path = os.path.expanduser(key_path)
    if not os.path.exists(path):
        raise FileNotFoundError(f"Key file not found: {path}")
    key_classes = [paramiko.RSAKey, paramiko.Ed25519Key, paramiko.ECDSAKey]
    if getattr(paramiko, "DSSKey", None) is not None:
        key_classes.append(paramiko.DSSKey)
    for key_class in key_classes:
        try:
            return key_class.from_private_key_file(path, password=password)
        except paramiko.ssh_exception.SSHException:
            continue
    raise ValueError(f"Could not load private key from {path} (tried RSA, Ed25519, ECDSA, DSS)")


def connect_ssh(
    hostname: str,
    port: int = 22,
    username: str = "root",
    key_path: Optional[str] = None,
    password: Optional[str] = None,
    timeout: int = 30,
    ssh_config: Optional[Dict[str, Any]] = None,
) -> paramiko.SSHClient:
    """
    Create SSH client to hostname:port, optionally via a jumphost.

    If ssh_config contains jumphost_host (or bastion_host), connect to the
    target through the jumphost. Otherwise connect directly.

    Args:
        hostname: Target host IP or hostname.
        port: Target SSH port.
        username: SSH user for the target (and for jumphost if jumphost_user not set).
        key_path: Path to private key (for target and jumphost if jumphost_key_path not set).
        password: Password auth (for target and jumphost if jumphost_password not set).
        timeout: Connection timeout in seconds.
        ssh_config: Optional full SSH config dict; may contain jumphost_* keys.

    Returns:
        Connected paramiko.SSHClient.
    """
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    config = ssh_config or {}
    jumphost_host = config.get("jumphost_host") or config.get("bastion_host")

    if not jumphost_host:
        # Direct connection
        connect_kwargs: Dict[str, Any] = {
            "hostname": hostname,
            "port": port,
            "username": username,
            "timeout": timeout,
        }
        if key_path:
            connect_kwargs["key_filename"] = os.path.expanduser(key_path)
        elif password:
            connect_kwargs["password"] = password
        else:
            raise ValueError("SSH key_path or password must be provided")
        client.connect(**connect_kwargs)
        return client

    # Via jumphost: connect to bastion, then open channel to target
    jumphost_port = int(config.get("jumphost_port") or 22)
    jumphost_user = config.get("jumphost_user") or username
    jumphost_key = config.get("jumphost_key_path") or key_path
    jumphost_key = os.path.expanduser(jumphost_key) if jumphost_key else None
    jumphost_pass = config.get("jumphost_password") or password

    bastion = paramiko.SSHClient()
    bastion.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        bastion_kwargs: Dict[str, Any] = {
            "hostname": jumphost_host,
            "port": jumphost_port,
            "username": jumphost_user,
            "timeout": timeout,
        }
        if jumphost_key and os.path.exists(jumphost_key):
            bastion_kwargs["key_filename"] = jumphost_key
        elif jumphost_pass:
            bastion_kwargs["password"] = jumphost_pass
        else:
            raise ValueError("Jumphost requires jumphost_key_path or jumphost_password (or re-use key_path/password)")
        bastion.connect(**bastion_kwargs)
    except Exception as e:
        bastion.close()
        raise ConnectionError(f"Failed to connect to jumphost {jumphost_host}:{jumphost_port}: {e}") from e

    try:
        chan = bastion.get_transport().open_channel(
            "direct-tcpip", (hostname, port), ("", 0), timeout=timeout
        )
    except Exception as e:
        bastion.close()
        raise ConnectionError(f"Failed to open tunnel from jumphost to {hostname}:{port}: {e}") from e

    transport = paramiko.Transport(chan)
    try:
        if key_path and os.path.exists(os.path.expanduser(key_path)):
            pkey = _load_private_key(key_path)
            transport.connect(username=username, pkey=pkey)
        elif password:
            transport.connect(username=username, password=password)
        else:
            transport.close()
            chan.close()
            bastion.close()
            raise ValueError("Target SSH key_path or password must be provided")
    except Exception as e:
        transport.close()
        chan.close()
        bastion.close()
        raise ConnectionError(f"Failed to authenticate to {hostname}:{port} via jumphost: {e}") from e

    client._transport = transport
    return client

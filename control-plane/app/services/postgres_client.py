import os
import platform
import shutil
import subprocess
import tempfile
import threading
from typing import Dict, Optional, List, Any, Tuple
from psycopg import connect
from psycopg.rows import dict_row

# Thread-safe locks and cache for PostgreSQL client installation
_install_locks: Dict[str, threading.Lock] = {}
_install_locks_lock = threading.Lock()  # Lock to protect _install_locks dict
_installed_versions: Dict[str, Optional[str]] = {}  # Cache: version -> binary_path or None (if failed)
_installed_versions_lock = threading.Lock()  # Lock to protect _installed_versions dict


def _log(message: str, logger) -> None:
    if logger:
        logger(message)


def _extract_major(version: Optional[str]) -> str:
    if not version:
        return "14"
    cleaned = "".join(ch for ch in str(version) if ch.isdigit() or ch == ".")
    if not cleaned:
        return "14"
    major = cleaned.split(".")[0]
    return major or "14"


def _detect_linux_family() -> str:
    os_release_path = "/etc/os-release"
    if not os.path.exists(os_release_path):
        return ""
    data: Dict[str, str] = {}
    with open(os_release_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or "=" not in line:
                continue
            key, value = line.split("=", 1)
            data[key.upper()] = value.strip().strip('"')
    id_like = data.get("ID_LIKE", "").lower().split()
    distro_id = data.get("ID", "").lower()
    if any(token in ("debian", "ubuntu") for token in id_like) or distro_id in ("debian", "ubuntu"):
        return "debian"
    if any(token in ("rhel", "fedora", "centos", "rocky", "almalinux") for token in id_like) or distro_id in (
        "rhel",
        "centos",
        "rocky",
        "almalinux",
    ):
        return "redhat"
    return ""


def _check_binary_version(binary_path: str, expected_major: str) -> bool:
    try:
        result = subprocess.run(
            [binary_path, "--version"],
            capture_output=True,
            text=True,
            check=True,
            timeout=5,  # Add timeout to prevent hanging
        )
        version_output = result.stdout or result.stderr or ""
        return f" {expected_major}." in version_output or version_output.strip().endswith(f" {expected_major}")
    except (subprocess.CalledProcessError, FileNotFoundError, PermissionError, subprocess.TimeoutExpired):
        return False


def _find_pg_basebackup(expected_major: str) -> Optional[str]:
    candidates = []
    candidates.extend(
        [
            shutil.which("pg_basebackup"),
            f"/usr/lib/postgresql/{expected_major}/bin/pg_basebackup",
            f"/usr/pgsql-{expected_major}/bin/pg_basebackup",
            "/usr/local/pgsql/bin/pg_basebackup",
            "/usr/local/bin/pg_basebackup",
        ]
    )
    candidates.extend(
        [
            f"/opt/homebrew/opt/postgresql@{expected_major}/bin/pg_basebackup",
            f"/usr/local/opt/postgresql@{expected_major}/bin/pg_basebackup",
        ]
    )
    for candidate in candidates:
        if not candidate:
            continue
        if os.path.exists(candidate) and os.access(candidate, os.X_OK):
            if _check_binary_version(candidate, expected_major):
                return candidate
    return None


def _run_command(cmd, logger, env=None, timeout=300) -> subprocess.CompletedProcess:
    _log(f"Executing command: {' '.join(cmd)}", logger)
    # Ensure PATH includes common locations
    if env is None:
        env = os.environ.copy()
    # Add common binary paths if not in PATH
    current_path = env.get("PATH", "")
    common_paths = [
        "/usr/bin",
        "/usr/sbin",
        "/bin",
        "/sbin",
        "/usr/local/bin",
        "/usr/local/sbin",
    ]
    for path in common_paths:
        if path not in current_path.split(os.pathsep):
            current_path = f"{current_path}{os.pathsep}{path}"
    env["PATH"] = current_path
    result = subprocess.run(
        cmd, 
        check=True, 
        env=env, 
        timeout=timeout,
        capture_output=True,
        text=True
    )
    return result


def _ensure_path(binary_path: str) -> None:
    binary_dir = os.path.dirname(binary_path)
    current_path = os.environ.get("PATH", "")
    if binary_dir and binary_dir not in current_path.split(os.pathsep):
        os.environ["PATH"] = f"{binary_dir}{os.pathsep}{current_path}"


def _prepend_sudo(cmd, logger=None):
    """
    Prepend sudo to command if not running as root.
    
    This function checks if we're running as root and only skips sudo if we're
    actually root. It also validates that sudo is available.
    
    Args:
        cmd: Command list to prepend sudo to
        logger: Optional logger for warnings
        
    Returns:
        Command list with sudo prepended if needed
    """
    # Always check if we're actually root (not just effective UID)
    is_root = False
    if hasattr(os, "geteuid"):
        try:
            # Check effective UID
            if os.geteuid() == 0:
                # Also check real UID to be sure
                if hasattr(os, "getuid") and os.getuid() == 0:
                    is_root = True
                    if logger:
                        _log("Running as root (UID=0), sudo not needed", logger)
                else:
                    # Effective UID is 0 but real UID is not - might be setuid, use sudo anyway
                    if logger:
                        _log("Warning: Effective UID is 0 but real UID is not. Using sudo for safety.", logger)
        except OSError:
            # Can't check UID, assume not root
            pass
    
    # If not root, we need sudo
    if not is_root:
        # Check if sudo is available - try multiple methods
        sudo_path = shutil.which("sudo")
        
        # If not in PATH, try common locations
        if not sudo_path:
            common_sudo_paths = [
                "/usr/bin/sudo",
                "/usr/local/bin/sudo",
                "/bin/sudo",
                "/sbin/sudo",
            ]
            for path in common_sudo_paths:
                if os.path.exists(path) and os.access(path, os.X_OK):
                    sudo_path = path
                    if logger:
                        _log(f"Found sudo at: {sudo_path} (not in PATH)", logger)
                    break
        
        # If still not found, check if we can run commands directly (maybe in container with capabilities)
        if not sudo_path:
            # Try to check if we can write to system directories (indicates root-like privileges)
            can_write_system = False
            test_paths = ["/tmp", "/var/tmp"]
            for test_path in test_paths:
                try:
                    test_file = os.path.join(test_path, f".dbone_sudo_test_{os.getpid()}")
                    with open(test_file, 'w') as f:
                        f.write("test")
                    os.unlink(test_file)
                    can_write_system = True
                    break
                except (OSError, PermissionError):
                    continue
            
            if not can_write_system:
                # Try to check if we can access /etc (another root indicator)
                try:
                    etc_test = os.listdir("/etc")
                    # If we can list /etc, we might have some privileges but still need sudo for apt
                    # Don't assume we're root
                except PermissionError:
                    pass
            
            # Final check: if we still don't have sudo, raise error
            if not sudo_path:
                error_msg = (
                    "sudo is required but not found. "
                    "Searched in PATH and common locations (/usr/bin/sudo, /usr/local/bin/sudo, /bin/sudo, /sbin/sudo).\n\n"
                    "Possible solutions:\n"
                    "1. Install sudo: apt-get install sudo (as root)\n"
                    "2. Add sudo to PATH: export PATH=$PATH:/usr/bin\n"
                    "3. Run the control plane process as root user\n"
                    "4. Ensure the control plane process has sudo access configured\n\n"
                    f"Command that needs sudo: {' '.join(cmd)}\n"
                    f"Current PATH: {os.environ.get('PATH', 'not set')}"
                )
                if logger:
                    _log(f"ERROR: {error_msg}", logger)
                raise RuntimeError(error_msg)
        
        if logger:
            _log(f"Prepending sudo to command: {' '.join(cmd)}", logger)
            _log(f"Final command will be: {sudo_path} {' '.join(cmd)}", logger)
        return [sudo_path, *cmd]
    
    # Running as root, no sudo needed
    return cmd


def _get_distribution_release() -> str:
    """Get distribution release codename for Debian/Ubuntu"""
    os_release_path = "/etc/os-release"
    if not os.path.exists(os_release_path):
        return "jammy"  # Default to Ubuntu 22.04
    
    data: Dict[str, str] = {}
    with open(os_release_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or "=" not in line:
                continue
            key, value = line.split("=", 1)
            data[key.upper()] = value.strip().strip('"')
    
    # Try VERSION_CODENAME first (Ubuntu)
    codename = data.get("VERSION_CODENAME", "")
    if codename:
        return codename
    
    # Try VERSION_ID and map to codename
    version_id = data.get("VERSION_ID", "").strip('"')
    if "24.04" in version_id:
        return "noble"
    elif "22.04" in version_id:
        return "jammy"
    elif "20.04" in version_id:
        return "focal"
    elif "18.04" in version_id:
        return "bionic"
    elif "16.04" in version_id:
        return "xenial"
    
    # Fallback
    return "jammy"


def _get_apt_command() -> Optional[str]:
    """Get the appropriate apt command (apt or apt-get) based on availability and OS version"""
    # Try 'apt' first (modern, available in Ubuntu 16.04+)
    apt_cmd = _find_binary("apt")
    if apt_cmd:
        return apt_cmd
    
    # Fallback to 'apt-get' (older systems)
    apt_get_cmd = _find_binary("apt-get")
    if apt_get_cmd:
        return apt_get_cmd
    
    return None


def _find_binary(binary_name: str) -> Optional[str]:
    """Find binary in common locations"""
    common_paths = [
        "/usr/bin",
        "/usr/sbin",
        "/bin",
        "/sbin",
        "/usr/local/bin",
    ]
    for path in common_paths:
        full_path = os.path.join(path, binary_name)
        if os.path.exists(full_path) and os.access(full_path, os.X_OK):
            return full_path
    # Try which as fallback - ensure PATH is set
    env_path = os.environ.get("PATH", "")
    if not env_path:
        # Set minimal PATH if empty
        os.environ["PATH"] = "/usr/bin:/usr/sbin:/bin:/sbin:/usr/local/bin"
    which_path = shutil.which(binary_name)
    if which_path:
        return which_path
    return None


def _setup_postgresql_repo_debian(logger) -> None:
    """Setup PostgreSQL official repository for Debian/Ubuntu"""
    _log("Setting up PostgreSQL official repository...", logger)
    
    # Get appropriate apt command (apt or apt-get)
    apt_cmd = _get_apt_command()
    if not apt_cmd:
        raise RuntimeError("Neither 'apt' nor 'apt-get' found. This system may not be Debian/Ubuntu or package manager is not installed.")
    
    _log(f"Using package manager: {apt_cmd}", logger)
    
    # Find wget, gnupg, lsb-release
    wget = _find_binary("wget") or "/usr/bin/wget"
    gpg = _find_binary("gpg") or "/usr/bin/gpg"
    
    # Install required packages
    install_cmd = _prepend_sudo([apt_cmd, "install", "-y", "wget", "gnupg", "lsb-release"], logger)
    _run_command(install_cmd, logger)
    
    # Download and add GPG key
    gpg_key_url = "https://www.postgresql.org/media/keys/ACCC4CF8.asc"
    _log(f"Adding PostgreSQL GPG key from {gpg_key_url}", logger)
    
    # Try modern method first (apt-key is deprecated)
    try:
        # Download key to temp file
        with tempfile.NamedTemporaryFile(mode='w', suffix='.asc', delete=False) as tmp_file:
            tmp_key_path = tmp_file.name
        
        # Download key
        _run_command(
            [wget, "-q", "-O", tmp_key_path, gpg_key_url],
            logger,
        )
        
        # Find mkdir and gpg
        mkdir = _find_binary("mkdir") or "/bin/mkdir"
        
        # Add key using gpg and apt-key (fallback to apt-key if needed)
        try:
            # Modern method: create keyring directory
            keyring_dir = "/etc/apt/keyrings"
            mkdir_cmd = _prepend_sudo([mkdir, "-p", keyring_dir], logger)
            _run_command(mkdir_cmd, logger)
            
            # Import key to keyring
            gpg_cmd = _prepend_sudo([gpg, "--dearmor", "-o", f"{keyring_dir}/postgresql.gpg", tmp_key_path], logger)
            _run_command(gpg_cmd, logger)
            
            # Add repository with signed-by
            release = _get_distribution_release()
            repo_line = f"deb [signed-by={keyring_dir}/postgresql.gpg] http://apt.postgresql.org/pub/repos/apt/ {release}-pgdg main"
            
            # Add repository
            repo_file = "/etc/apt/sources.list.d/pgdg.list"
            echo_cmd = _prepend_sudo(["sh", "-c", f"echo '{repo_line}' > {repo_file}"], logger)
            _run_command(echo_cmd, logger)
        except subprocess.CalledProcessError:
            # Fallback to apt-key (deprecated but works)
            _log("Using apt-key fallback method", logger)
            apt_key = _find_binary("apt-key") or "/usr/bin/apt-key"
            apt_key_cmd = _prepend_sudo([apt_key, "add", tmp_key_path], logger)
            _run_command(apt_key_cmd, logger)
            
            # Add repository
            release = _get_distribution_release()
            repo_line = f"deb http://apt.postgresql.org/pub/repos/apt/ {release}-pgdg main"
            repo_file = "/etc/apt/sources.list.d/pgdg.list"
            echo_cmd = _prepend_sudo(["sh", "-c", f"echo '{repo_line}' > {repo_file}"], logger)
            _run_command(echo_cmd, logger)
        finally:
            # Clean up temp file
            try:
                os.unlink(tmp_key_path)
            except OSError:
                pass
    except Exception as e:
        _log(f"Warning: Could not setup GPG key properly: {e}. Trying alternative method...", logger)
        # Alternative: use apt-key directly with URL (older method)
        try:
            # Download key and add using apt-key
            with tempfile.NamedTemporaryFile(mode='w', suffix='.asc', delete=False) as tmp_file:
                tmp_key_path = tmp_file.name
            
            apt_key = _find_binary("apt-key") or "/usr/bin/apt-key"
            _run_command([wget, "--quiet", "-O", tmp_key_path, gpg_key_url], logger)
            apt_key_cmd = _prepend_sudo([apt_key, "add", tmp_key_path], logger)
            _run_command(apt_key_cmd, logger)
            
            # Clean up
            try:
                os.unlink(tmp_key_path)
            except OSError:
                pass
            release = _get_distribution_release()
            repo_line = f"deb http://apt.postgresql.org/pub/repos/apt/ {release}-pgdg main"
            repo_file = "/etc/apt/sources.list.d/pgdg.list"
            echo_cmd = _prepend_sudo(["sh", "-c", f"echo '{repo_line}' > {repo_file}"], logger)
            _run_command(echo_cmd, logger)
        except Exception:
            # Last resort: try without GPG verification (not recommended but may work)
            _log("Warning: Could not add GPG key. Repository may not be trusted.", logger)
            release = _get_distribution_release()
            repo_line = f"deb http://apt.postgresql.org/pub/repos/apt/ {release}-pgdg main"
            repo_file = "/etc/apt/sources.list.d/pgdg.list"
            echo_cmd = _prepend_sudo(["sh", "-c", f"echo '{repo_line}' > {repo_file}"], logger)
            _run_command(echo_cmd, logger)
    
    # Update apt cache (apt_cmd already defined above)
    update_cmd = _prepend_sudo([apt_cmd, "update"], logger)
    _run_command(update_cmd, logger)
    _log("PostgreSQL repository setup completed", logger)


def ensure_postgres_client(version: Optional[str], logger=print, allow_fallback: bool = True) -> str:
    """
    Ensure PostgreSQL client tools for the specified version are installed.
    
    This function is thread-safe and can handle multiple concurrent requests
    for different PostgreSQL versions. It uses per-version locks to prevent
    duplicate installations and caches results to avoid redundant checks.
    
    Args:
        version: PostgreSQL version (e.g., "16", "16.2", "18")
        logger: Logger function for output
        allow_fallback: If True, will try to use any available pg_basebackup if exact version not found
        
    Returns:
        Path to pg_basebackup binary for the specified version
        
    Raises:
        RuntimeError: If client cannot be found or installed, and allow_fallback is False
    """
    major = _extract_major(version)
    _log(f"Ensuring PostgreSQL client tools for major version {major}", logger)

    # Check cache first (fast path)
    with _installed_versions_lock:
        if major in _installed_versions:
            cached_result = _installed_versions[major]
            if cached_result:
                _log(f"Using cached pg_basebackup path for PostgreSQL {major}: {cached_result}", logger)
                _ensure_path(cached_result)
                return cached_result
            else:
                # Cached as failed - don't retry immediately
                _log(f"PostgreSQL {major} client installation previously failed (cached). Re-checking...", logger)
                # Clear cache to allow retry
                del _installed_versions[major]

    # Check if binary already exists (before acquiring lock)
    existing = _find_pg_basebackup(major)
    if existing:
        _log(f"Found pg_basebackup for PostgreSQL {major} at {existing}", logger)
        _ensure_path(existing)
        # Cache the result
        with _installed_versions_lock:
            _installed_versions[major] = existing
        return existing

    # Get or create per-version lock to prevent concurrent installations
    with _install_locks_lock:
        if major not in _install_locks:
            _install_locks[major] = threading.Lock()
        version_lock = _install_locks[major]

    # Acquire version-specific lock
    with version_lock:
        # Double-check after acquiring lock (another thread might have installed it)
        existing = _find_pg_basebackup(major)
        if existing:
            _log(f"Found pg_basebackup for PostgreSQL {major} at {existing} (after lock acquisition)", logger)
            _ensure_path(existing)
            with _installed_versions_lock:
                _installed_versions[major] = existing
            return existing

        # Check cache again (another thread might have installed while we waited)
        with _installed_versions_lock:
            if major in _installed_versions and _installed_versions[major]:
                cached_result = _installed_versions[major]
                _log(f"Using cached pg_basebackup path for PostgreSQL {major} (after lock): {cached_result}", logger)
                _ensure_path(cached_result)
                return cached_result

        system = platform.system()
        _log(f"pg_basebackup for PostgreSQL {major} not found; attempting installation on {system}", logger)

        try:
            if system == "Linux":
                family = _detect_linux_family()
                if family == "debian":
                    # Get appropriate apt command (apt or apt-get)
                    apt_cmd = _get_apt_command()
                    if not apt_cmd:
                        raise RuntimeError(
                            "Neither 'apt' nor 'apt-get' found. This system may not be Debian/Ubuntu. "
                            "Please install PostgreSQL client manually or ensure package manager is available."
                        )
                    
                    _log(f"Detected package manager: {apt_cmd}", logger)
                    
                    # Setup PostgreSQL repository first (needed for newer versions like 17)
                    repo_setup_success = False
                    apt_update_failed = False
                    try:
                        _setup_postgresql_repo_debian(logger)
                        repo_setup_success = True
                    except Exception as repo_error:
                        _log(f"Warning: Could not setup PostgreSQL repository: {repo_error}. Trying direct install...", logger)
                        # Try apt update as fallback, but don't fail if it also fails
                        try:
                            update_cmd = _prepend_sudo([apt_cmd, "update"], logger)
                            _log(f"Command to execute: {' '.join(update_cmd)}", logger)
                            _run_command(update_cmd, logger)
                        except subprocess.CalledProcessError as update_error:
                            apt_update_failed = True
                            _log(f"Warning: apt update failed (return code: {update_error.returncode}). Continuing anyway...", logger)
                            # Continue - maybe package is already available or we can try install anyway
                    
                    # Try to install postgresql-client
                    _log(f"Installing postgresql-client-{major} using {apt_cmd}...", logger)
                    install_cmd = _prepend_sudo([apt_cmd, "install", "-y", f"postgresql-client-{major}"], logger)
                    _log(f"Command to execute: {' '.join(install_cmd)}", logger)
                    _run_command(install_cmd, logger)
                elif family == "redhat":
                    pkg_mgr = "dnf" if shutil.which("dnf") else "yum"
                    package_name = f"postgresql{major}"
                    install_cmd = _prepend_sudo([pkg_mgr, "-y", "install", package_name], logger)
                    _log(f"Command to execute: {' '.join(install_cmd)}", logger)
                    _run_command(install_cmd, logger)
                else:
                    raise RuntimeError(
                        f"Unsupported or undetected Linux distribution for automatic PostgreSQL {major} client installation."
                    )
            elif system == "Darwin":
                brew_bin = shutil.which("brew")
                if not brew_bin:
                    raise RuntimeError("Homebrew is required to install PostgreSQL client on macOS but was not found.")
                package = f"postgresql@{major}"
                _run_command([brew_bin, "install", package], logger)
            else:
                raise RuntimeError(f"Automatic PostgreSQL client installation is not supported on {system}.")
        except subprocess.CalledProcessError as install_error:
            error_cmd = ' '.join(install_error.cmd) if install_error.cmd else 'unknown command'
            
            # Check if sudo was included in command
            has_sudo = error_cmd.startswith('sudo ') if error_cmd else False
            if not has_sudo and 'sudo' not in error_cmd.lower():
                # Command was run without sudo - this is the problem!
                _log(f"ERROR: Command was executed without sudo: {error_cmd}", logger)
                _log(f"ERROR: This indicates _prepend_sudo() did not add sudo correctly", logger)
                _log(f"ERROR: Current user: {os.getenv('USER', 'unknown')}", logger)
                if hasattr(os, 'geteuid'):
                    try:
                        _log(f"ERROR: Effective UID: {os.geteuid()}", logger)
                    except:
                        pass
            
            # Try to extract more useful error information
            stdout_text = ''
            stderr_text = ''
            try:
                # subprocess.run with capture_output=True returns strings directly
                if hasattr(install_error, 'stdout') and install_error.stdout:
                    stdout_text = install_error.stdout if isinstance(install_error.stdout, str) else install_error.stdout.decode('utf-8', errors='replace')
                if hasattr(install_error, 'stderr') and install_error.stderr:
                    stderr_text = install_error.stderr if isinstance(install_error.stderr, str) else install_error.stderr.decode('utf-8', errors='replace')
            except Exception:
                pass
            
            # Determine which command failed
            is_update_cmd = 'update' in error_cmd.lower()
            is_install_cmd = 'install' in error_cmd.lower()
            
            # Check for permission errors
            is_permission_error = (
                'permission denied' in stderr_text.lower() or
                'are you root' in stderr_text.lower() or
                'permission denied' in stdout_text.lower()
            )
            
            # Provide more helpful error message based on command and return code
            if is_permission_error and not has_sudo:
                # Permission error and no sudo - this is the main issue
                error_msg = (
                    f"Permission denied: Command was executed without sudo privileges. "
                    f"This usually indicates:\n"
                    f"1. The process is not running as root\n"
                    f"2. sudo was not added to the command (possible bug in _prepend_sudo)\n"
                    f"3. sudo is not available or not in PATH\n\n"
                    f"Command executed: {error_cmd}\n"
                    f"Expected command: sudo {error_cmd}\n"
                    f"Return code: {install_error.returncode}\n"
                    f"Error output: {stderr_text or 'N/A'}\n\n"
                    f"Please ensure:\n"
                    f"- The control plane process has sudo access\n"
                    f"- sudo is installed and available: which sudo\n"
                    f"- Or run the control plane as root user\n"
                    f"- Install PostgreSQL client manually: sudo apt install postgresql-client-{major}"
                )
            elif is_update_cmd or install_error.returncode == 100:
                # apt update failed
                error_msg = (
                    f"Failed to update package lists (apt update failed). "
                    f"This usually indicates:\n"
                    f"1. Network connectivity issues\n"
                    f"2. Repository configuration problems\n"
                    f"3. Permission issues (sudo may be required)\n"
                    f"4. Package manager lock (another process may be using apt)\n\n"
                    f"Command: {error_cmd}\n"
                    f"Return code: {install_error.returncode}\n"
                    f"Error output: {stderr_text or 'N/A'}\n"
                    f"Standard output: {stdout_text or 'N/A'}\n\n"
                    f"Please try:\n"
                    f"- Run 'sudo apt update' manually to diagnose the issue\n"
                    f"- Check network connectivity\n"
                    f"- Ensure no other package manager processes are running\n"
                    f"- Check repository configuration: cat /etc/apt/sources.list.d/*.list\n"
                    f"- Install PostgreSQL client manually: sudo apt install postgresql-client-{major}"
                )
            elif is_install_cmd:
                # apt install failed
                error_msg = (
                    f"Failed to install PostgreSQL client {major}. "
                    f"This usually indicates:\n"
                    f"1. Package not found in repositories (may need PostgreSQL official repo)\n"
                    f"2. Package lists are outdated (apt update may have failed earlier)\n"
                    f"3. Dependency conflicts\n"
                    f"4. Insufficient disk space\n"
                    f"5. Permission issues\n\n"
                    f"Command: {error_cmd}\n"
                    f"Return code: {install_error.returncode}\n"
                    f"Error output: {stderr_text or 'N/A'}\n"
                    f"Standard output: {stdout_text or 'N/A'}\n\n"
                    f"Please try:\n"
                    f"- Ensure apt update succeeded: sudo apt update\n"
                    f"- Check if package exists: apt search postgresql-client-{major}\n"
                    f"- Install PostgreSQL client manually: sudo apt install postgresql-client-{major}\n"
                    f"- Or install from PostgreSQL official repository if needed"
                )
            else:
                # Other command failed
                error_msg = (
                    f"Failed to install PostgreSQL client {major}. "
                    f"Command: {error_cmd}, "
                    f"Return code: {install_error.returncode}, "
                    f"Output: {stdout_text or 'N/A'}, "
                    f"Error: {stderr_text or 'N/A'}. "
                    f"Please install it manually: sudo apt install postgresql-client-{major}"
                )
            raise RuntimeError(error_msg) from install_error

        installed = _find_pg_basebackup(major)
        if installed:
            _log(f"Successfully provisioned pg_basebackup for PostgreSQL {major} at {installed}", logger)
            _ensure_path(installed)
            # Cache successful installation
            with _installed_versions_lock:
                _installed_versions[major] = installed
            return installed

        # Cache failed installation (None means failed)
        with _installed_versions_lock:
            _installed_versions[major] = None
        
        # If allow_fallback, try to find any pg_basebackup version
        if allow_fallback:
            _log(f"Installation failed for PostgreSQL {major}, trying to find any available pg_basebackup...", logger)
            # Try to find any pg_basebackup (version-agnostic)
            any_pg_basebackup = shutil.which("pg_basebackup")
            if any_pg_basebackup:
                _log(f"Found pg_basebackup at {any_pg_basebackup} (version may not match exactly)", logger)
                _ensure_path(any_pg_basebackup)
                return any_pg_basebackup
            
            # Try common locations using glob
            import glob
            common_patterns = [
                f"/usr/lib/postgresql/*/bin/pg_basebackup",
                f"/usr/pgsql-*/bin/pg_basebackup",
                "/usr/local/pgsql/bin/pg_basebackup",
            ]
            for pattern in common_patterns:
                matches = glob.glob(pattern)
                if matches:
                    # Check if any match is executable
                    for found in matches:
                        if os.path.exists(found) and os.access(found, os.X_OK):
                            _log(f"Found pg_basebackup at {found} (version may not match exactly)", logger)
                            _ensure_path(found)
                            return found
        
        error_msg = (
            f"PostgreSQL client tools for major version {major} could not be located after installation. "
            f"Verify that pg_basebackup {major} is available and reachable on PATH.\n\n"
            f"Troubleshooting:\n"
            f"1. Install PostgreSQL client manually: sudo apt install postgresql-client-{major}\n"
            f"2. Ensure sudo is available: which sudo\n"
            f"3. Run control plane as root or with sudo access\n"
            f"4. Check if pg_basebackup exists: find /usr -name pg_basebackup 2>/dev/null"
        )
        raise RuntimeError(error_msg)


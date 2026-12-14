import os
import subprocess
import sys
import shutil
import tempfile
import json
import re
import logging
import shlex
from typing import List, Dict, Any
import time

# Setup logger for this module
logger = logging.getLogger(__name__)


def _sanitize_dict_for_logging(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Sanitize dictionary by masking sensitive fields (passwords, keys, tokens).
    
    Returns a copy of the dictionary with sensitive values masked.
    """
    sensitive_keys = [
        'password', 'passwd', 'pwd', 'secret', 'token', 'key', 'credential',
        'postgres_password', 'replication_password', 'db_password',
        'redis_password', 'backup_aws_secret_key', 'backup_gcs_key',
        'encryption_passphrase', 'sudo_password', 'ssh_password',
        'aws_secret_key', 'gcs_key', 'secret_key', 'access_key',
        'mysql_root_password', 'mysql_replication_password', 'mysql_monitoring_password',
        'mysql_exporter_password', 'mysql_password', 'mysql_backup_password'
    ]
    
    sanitized = {}
    for key, value in data.items():
        key_lower = key.lower()
        # Check if key contains any sensitive keyword
        is_sensitive = any(sensitive in key_lower for sensitive in sensitive_keys)
        
        if is_sensitive:
            # Mask the value
            if isinstance(value, str) and value:
                sanitized[key] = "***" if value != "None" else value
            elif value is None:
                sanitized[key] = None
            else:
                sanitized[key] = "***"
        elif isinstance(value, dict):
            # Recursively sanitize nested dictionaries
            sanitized[key] = _sanitize_dict_for_logging(value)
        elif isinstance(value, list):
            # Sanitize list items
            sanitized[key] = [
                _sanitize_dict_for_logging(item) if isinstance(item, dict) else item
                for item in value
            ]
        else:
            sanitized[key] = value
    
    return sanitized


def _sanitize_yaml_for_logging(content: str) -> str:
    """
    Sanitize YAML/string content by masking password values.
    
    Handles various formats:
    - postgres_password: "password123"
    - postgres_password: password123
    - postgres_exporter_data_source: "postgresql://user:password@host/db"
    """
    if not content:
        return content
    
    # Comprehensive list of password-related keys
    password_keys = [
        'password', 'passwd', 'pwd', 'secret', 'token', 'key', 'credential',
        'postgres_password', 'replication_password', 'db_password',
        'redis_password', 'backup_aws_secret_key', 'backup_gcs_key',
        'encryption_passphrase', 'sudo_password', 'ssh_password',
        'aws_secret_key', 'gcs_key', 'secret_key', 'access_key',
        'mysql_root_password', 'mysql_replication_password', 'mysql_monitoring_password',
        'mysql_exporter_password', 'mysql_password', 'mysql_backup_password'
    ]
    
    # Build regex pattern for all password keys
    password_keys_pattern = '|'.join(password_keys)
    
    patterns = [
        # YAML key-value pairs with quotes (e.g., mysql_root_password: "example_password")
        (rf'(\s+)({password_keys_pattern})(\s*:\s*)"([^"]*)"', r'\1\2\3"***"'),
        # YAML key-value pairs without quotes (e.g., mysql_root_password: example_password)
        (rf'(\s+)({password_keys_pattern})(\s*:\s*)([^\s,}}\n]+)', r'\1\2\3***'),
        # JSON format (e.g., "mysql_root_password": "example_password")
        (rf'("({password_keys_pattern})"\s*:\s*)"([^"]*)"', r'\1"***"'),
        # JSON format without quotes in value (e.g., "mysql_root_password": example_password)
        (rf'("({password_keys_pattern})"\s*:\s*)([^\s,}}\n]+)', r'\1***'),
        # Connection strings with passwords (postgresql://user:password@host)
        (r'(postgresql://[^:]+:)([^@]+)(@)', r'\1***\3'),
        (r'(mysql://[^:]+:)([^@]+)(@)', r'\1***\3'),
        (r'(redis://[^:]*:)([^@]+)(@)', r'\1***\3'),
        # Environment variables
        (r'(PGPASSWORD|MYSQL_PASSWORD|REDIS_PASSWORD|AWS_SECRET_KEY|GCS_KEY)=([^\s,}\n]+)', r'\1=***'),
        # Generic password patterns (catch-all)
        (r'(["\']?password["\']?\s*[:=]\s*["\']?)([^"\'\s,}\n]+)(["\']?)', r'\1***\3'),
    ]
    
    sanitized = content
    for pattern, replacement in patterns:
        sanitized = re.sub(pattern, replacement, sanitized, flags=re.IGNORECASE | re.MULTILINE)
    
    return sanitized


class AnsibleRunner:
    """Run Ansible playbooks against target hosts"""
    
    def __init__(self, inventory: List[str]):
        """
        Initialize AnsibleRunner with a list of target hosts
        
        Args:
            inventory: List of host IP addresses or hostnames
        """
        # Validate and filter inventory - remove localhost and invalid IPs
        import re
        validated_inventory = []
        for host in inventory:
            if host and host.strip():
                host_clean = host.strip()
                # Filter out localhost
                if host_clean not in ["127.0.0.1", "localhost", "::1", "0.0.0.0"]:
                    # Basic validation - allow IPs and hostnames
                    if re.match(r'^\d+\.\d+\.\d+\.\d+$', host_clean) or re.match(r'^[a-zA-Z0-9.-]+$', host_clean):
                        validated_inventory.append(host_clean)
        
        if not validated_inventory:
            raise ValueError("No valid hosts in inventory. All hosts were filtered out (localhost/invalid IPs).")
        
        self.inventory = validated_inventory
        
        # Resolve project structure
        current_file = os.path.abspath(__file__)  # Full path to ansible_runner.py
        services_dir = os.path.dirname(current_file)  # control-plane/app/services
        app_dir = os.path.dirname(services_dir)  # control-plane/app
        control_plane_dir = os.path.dirname(app_dir)  # control-plane
        project_root = os.path.dirname(control_plane_dir)  # project root
        self.config_ansible_dir = os.path.join(project_root, "config-ansible")
        self.roles_path = os.path.join(self.config_ansible_dir, "roles")
        self.control_plane_dir = control_plane_dir
        self.project_root = project_root
        
        # Attempt to locate ansible-playbook binary
        candidate_paths = []
        # 1. PATH lookup
        detected_playbook = shutil.which("ansible-playbook")
        if detected_playbook:
            candidate_paths.append(detected_playbook)
        # 2. Same directory as the running Python interpreter (virtualenv bin)
        python_dir = os.path.dirname(sys.executable)
        candidate_paths.append(os.path.join(python_dir, "ansible-playbook"))
        # 3. Common project virtualenv location
        candidate_paths.append(os.path.join(control_plane_dir, "venv", "bin", "ansible-playbook"))
        
        self.ansible_playbook = next(
            (
                path for path in candidate_paths
                if path and os.path.exists(path) and os.access(path, os.X_OK)
            ),
            None
        )
        
        if not self.ansible_playbook:
            raise RuntimeError("ansible-playbook not found. Please install Ansible.")
        
        if not os.path.exists(self.roles_path):
            raise RuntimeError(f"Ansible roles directory not found: {self.roles_path}")
    
    def _write_inventory(self, host_vars: Dict[str, Dict[str, Any]] = None) -> str:
        """Write temporary inventory file with optional host_vars
        
        Args:
            host_vars: Dictionary mapping host -> variables dict
        """
        # Ensure we never use localhost - only remote hosts
        remote_hosts = [h for h in self.inventory if h and h.strip() and h.strip() not in ["127.0.0.1", "localhost", "::1", "0.0.0.0"]]
        
        if not remote_hosts:
            raise ValueError("No valid remote hosts in inventory. Cannot deploy to localhost.")
        
        inventory_content = "[all]\n"
        for host in remote_hosts:
            if host_vars and host in host_vars:
                # Add host vars inline
                vars_dict = host_vars[host]
                vars_str = " ".join([f"{k}={json.dumps(v)}" for k, v in vars_dict.items()])
                inventory_content += f"{host} {vars_str}\n"
            else:
                inventory_content += f"{host}\n"
        
        # Add inventory settings to prevent localhost fallback
        inventory_content += "\n[all:vars]\n"
        inventory_content += "ansible_connection=ssh\n"
        inventory_content += "# Prevent Ansible from using localhost if remote connection fails\n"
        inventory_content += "ansible_host_key_checking=False\n"
        
        # CRITICAL: Use NamedTemporaryFile with delete=False to prevent file deletion
        # before ansible finishes reading it. This prevents Errno 9 Bad file descriptor.
        # File will be manually deleted in finally block after process completes.
        with tempfile.NamedTemporaryFile(mode='w', suffix='.ini', delete=False) as f:
            f.write(inventory_content)
            path = f.name
        # Debug: print inventory content
        print(f"\n📋 Ansible Inventory:\n{inventory_content}")
        sys.stdout.flush()
        return path
    
    def _write_playbook(self, roles: List[str], vars: Dict[str, Any], gather_facts: bool = True) -> str:
        """Write temporary playbook file"""
        # Force gather_facts to False for cleanup roles (double protection)
        is_cleanup_role = any('cleanup' in role.lower() for role in roles)
        if is_cleanup_role:
            gather_facts = False
            print(f"⚠️  _write_playbook: Cleanup role detected, forcing gather_facts=False")
            sys.stdout.flush()
        
        # CRITICAL: Use extra-vars JSON file instead of injecting secrets into YAML
        # This is cleaner, more secure, and avoids YAML syntax issues
        # Playbook file contains NO vars section - all vars passed via -e @vars.json
        playbook_content = f"""---
- hosts: all
  gather_facts: {'yes' if gather_facts else 'no'}
  # CRITICAL: Force remote connection, never use localhost
  connection: ssh
  # Disable ACL to avoid chmod ACL errors when using become_user
  # Use -H -S -n flags: -H (set HOME), -S (read password from stdin), -n (non-interactive)
  become_flags: "-H -S -n"
  # NOTE: Variables are passed via extra-vars JSON file (not in playbook)
  roles:
"""
        for role in roles:
            playbook_content += f"    - {role}\n"
        
        # CRITICAL: Final safety check - ensure cleanup roles never have gather_facts: yes
        if is_cleanup_role and 'gather_facts: yes' in playbook_content:
            print(f"⚠️  _write_playbook: Final safety check - replacing gather_facts: yes with no")
            sys.stdout.flush()
            playbook_content = playbook_content.replace('gather_facts: yes', 'gather_facts: no')
        
        # CRITICAL: Sanity check - playbook must NOT contain secrets/vars
        # This guard ensures we never accidentally inject vars into playbook
        forbidden_tokens = [
            "mysql_root_password", "mysql_replication_password", "mysql_monitoring_password",
            "mysql_exporter_password", "postgres_password", "replication_password",
            "redis_password", "vars:", "vars:\n", "  vars:", "  vars:\n"
        ]
        for bad_token in forbidden_tokens:
            if bad_token in playbook_content:
                raise RuntimeError(f"SECURITY/BUG: playbook_content unexpectedly contains forbidden token: {bad_token}")
        
        # CRITICAL: Use NamedTemporaryFile with delete=False to prevent file deletion
        # before ansible finishes reading it. This prevents Errno 9 Bad file descriptor.
        # File will be manually deleted in finally block after process completes.
        with tempfile.NamedTemporaryFile(mode='w', suffix='.yml', delete=False) as f:
            f.write(playbook_content)
            path = f.name
        
        # CRITICAL: Verify playbook content after writing (hard-proof logging)
        with open(path, "r") as verify_f:
            playbook_verify = verify_f.read()
        logger.info("PLAYBOOK_CONTENT_BEGIN")
        logger.info(playbook_verify)
        logger.info("PLAYBOOK_CONTENT_END")
        
        # Log playbook content (no secrets in playbook, so safe to log)
        logger.info(f"\n📋 Ansible Playbook (no secrets - vars passed via JSON):\n{playbook_content}")
        return path
    
    def _write_extra_vars(self, vars: Dict[str, Any]) -> str:
        """
        Write extra-vars JSON file with all variables (including secrets).
        This file is passed to ansible-playbook via -e @vars.json
        
        Returns:
            Path to the temporary JSON file
        """
        # Write vars to JSON file (real values, no masking)
        # This file will be deleted after execution
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            json.dump(vars, f, indent=2)
            vars_path = f.name
        
        # Log vars content (sanitized for display)
        sanitized_vars = _sanitize_dict_for_logging(vars)
        sanitized_json = json.dumps(sanitized_vars, indent=2)
        logger.info(f"\n📋 Ansible Extra Vars (passwords masked in log):\n{sanitized_json}")
        return vars_path
    
    def configure(self, roles: List[str], vars: Dict[str, Any], host_vars: Dict[str, Dict[str, Any]] = None, gather_facts: bool = True) -> Dict[str, Any]:
        """
        Run Ansible playbook with specified roles and variables
        
        Args:
            roles: List of Ansible role names to run
            vars: Dictionary of variables to pass to Ansible (global vars)
            host_vars: Dictionary mapping host -> variables dict (per-host vars)
            gather_facts: Whether to gather facts (set to False if server has OOM issues)
        
        Returns:
            Dictionary with 'configured' (bool) and optionally 'error' (str)
        """
        if not roles:
            return {"configured": False, "error": "No roles specified"}
        
        # Auto-disable gather_facts for cleanup roles to prevent OOM
        is_cleanup_role = any('cleanup' in role.lower() for role in roles)
        if is_cleanup_role:
            gather_facts = False
            print(f"\n⚠️  Cleanup role detected: automatically disabling gather_facts to prevent OOM")
            print(f"   Roles: {roles}")
            print(f"   gather_facts will be set to: False")
            sys.stdout.flush()
        
        inventory_path = None
        playbook_path = None
        extra_vars_path = None
        
        
        # Log AnsibleRunner source file for debugging
        logger.info(f"AnsibleRunner loaded from: {__file__}")
        
        try:
            inventory_path = self._write_inventory(host_vars=host_vars)
            playbook_path = self._write_playbook(roles, vars, gather_facts=gather_facts)
            extra_vars_path = self._write_extra_vars(vars)
            
            # CRITICAL: Hard-proof logging of all file paths
            logger.info(f"Inventory path: {inventory_path}")
            logger.info(f"Playbook path: {playbook_path}")
            logger.info(f"Extra vars path: {extra_vars_path}")
            
            # Verify playbook has correct gather_facts setting for cleanup roles
            if is_cleanup_role:
                with open(playbook_path, 'r') as f:
                    playbook_content = f.read()
                    if 'gather_facts: yes' in playbook_content or 'gather_facts: "yes"' in playbook_content:
                        print(f"\n❌ CRITICAL ERROR: Playbook still has gather_facts: yes despite cleanup role!")
                        print(f"   This will cause OOM. Attempting to fix playbook automatically...")
                        sys.stdout.flush()
                        # Fix the playbook by replacing gather_facts
                        fixed_content = playbook_content.replace('gather_facts: yes', 'gather_facts: no')
                        fixed_content = fixed_content.replace('gather_facts: "yes"', 'gather_facts: no')
                        fixed_content = fixed_content.replace("gather_facts: 'yes'", 'gather_facts: no')
                        with open(playbook_path, 'w') as f:
                            f.write(fixed_content)
                        print(f"   ✅ Fixed playbook: replaced gather_facts: yes with gather_facts: no")
                        sys.stdout.flush()
                    elif 'gather_facts: no' in playbook_content or 'gather_facts: "no"' in playbook_content:
                        print(f"✅ Verified: Playbook correctly has gather_facts: no")
                        sys.stdout.flush()
                    else:
                        # Try to add gather_facts: no if not present
                        print(f"⚠️  WARNING: gather_facts not found in playbook, adding gather_facts: no")
                        sys.stdout.flush()
                        # Find the line with "hosts: all" and add gather_facts: no after it
                        lines = playbook_content.split('\n')
                        fixed_lines = []
                        for i, line in enumerate(lines):
                            fixed_lines.append(line)
                            if 'hosts: all' in line and i + 1 < len(lines) and 'gather_facts' not in lines[i+1]:
                                fixed_lines.append('  gather_facts: no')
                        fixed_content = '\n'.join(fixed_lines)
                        with open(playbook_path, 'w') as f:
                            f.write(fixed_content)
                        print(f"   ✅ Added gather_facts: no to playbook")
                        sys.stdout.flush()
            
            # Build ansible-playbook command
            cmd = [
                self.ansible_playbook,
                "-i", inventory_path,
                playbook_path,
                "-vv",  # More verbose output (level 2) for better progress visibility
                # CRITICAL: Pass all variables via extra-vars JSON file (cleaner, more secure)
                "-e", f"@{extra_vars_path}",
                # CRITICAL: Fix for ACL error - enable pipelining and allow world-readable tmpfiles
                "-e", "pipelining=True",
                "-e", "allow_world_readable_tmpfiles=True",
            ]
            
            # CRITICAL: For cleanup roles, explicitly skip gathering facts to prevent OOM
            # This is a double protection in case playbook still has gather_facts: yes
            if is_cleanup_role:
                print(f"⚠️  Adding --skip-gathering-facts flag to ansible-playbook command for cleanup role")
                sys.stdout.flush()
                # Note: --skip-gathering-facts is not a standard ansible-playbook flag
                # We rely on gather_facts: no in playbook, but we can force it via connection plugin
                # Actually, ansible-playbook doesn't have --skip-gathering-facts flag
                # We need to ensure playbook has gather_facts: no
                # But we can add this as a comment/documentation
            
            # CRITICAL: Ensure Ansible targets remote hosts only (inventory is already validated)
            # Explicitly limit to specific remote hosts to prevent localhost fallback
            # This ensures Ansible will fail if it cannot connect to remote hosts, rather than using localhost
            cmd.extend(["--limit", ",".join(self.inventory)])  # Explicitly list all remote hosts
            
            # Add SSH user from vars if available
            ssh_config = vars.get("ssh_config", {})
            if ssh_config.get("user"):
                cmd.extend(["-u", ssh_config["user"]])
            
            # Add SSH key if available
            if ssh_config.get("key_path"):
                key_path = os.path.expanduser(ssh_config["key_path"])
                if os.path.exists(key_path):
                    cmd.extend(["--private-key", key_path])
            
            # Add SSH port only if valid and not default (1-65534; 65535 often means "unset" or wrong value)
            _raw_port = ssh_config.get("port")
            try:
                _port = int(_raw_port) if _raw_port not in (None, "") else 22
            except (TypeError, ValueError):
                _port = 22
            if _port <= 0 or _port > 65534:
                _port = 22
            if _port != 22:
                cmd.extend(["-e", f"ansible_ssh_port={_port}", "-e", f"ansible_port={_port}"])
            
            # SSH common args: keepalive + optional ProxyJump/ProxyCommand for jumphost (bastion)
            ssh_common_parts = [
                "-o ServerAliveInterval=60",
                "-o ServerAliveCountMax=3",
                "-o TCPKeepAlive=yes",
            ]
            jumphost_host = ssh_config.get("jumphost_host") or ssh_config.get("bastion_host")
            if jumphost_host:
                jumphost_user = ssh_config.get("jumphost_user") or ssh_config.get("user", "root")
                jumphost_port = int(ssh_config.get("jumphost_port") or ssh_config.get("jumphost_port") or 22)
                jumphost_key_path = ssh_config.get("jumphost_key_path")
                if jumphost_key_path:
                    jump_key = os.path.expanduser(jumphost_key_path)
                    if os.path.exists(jump_key):
                        # ProxyCommand so jumphost uses its own key; target still uses --private-key
                        proxy_cmd = (
                            f"ssh -i {shlex.quote(jump_key)} -o StrictHostKeyChecking=no "
                            f"-o UserKnownHostsFile=/dev/null -W %h:%p -p {jumphost_port} "
                            f"{shlex.quote(jumphost_user + '@' + jumphost_host)}"
                        )
                        ssh_common_parts.append(f'-o ProxyCommand={shlex.quote(proxy_cmd)}')
                        logger.info(f"Using SSH jumphost (bastion) with key: {jumphost_key_path}")
                    else:
                        logger.warning(f"Jumphost key not found at {jump_key}, falling back to ProxyJump")
                        proxy_spec = f"{jumphost_user}@{jumphost_host}" if jumphost_port == 22 else f"{jumphost_user}@{jumphost_host}:{jumphost_port}"
                        ssh_common_parts.append(f"-o ProxyJump={proxy_spec}")
                else:
                    # ProxyJump: same key for jumphost and target (from --private-key)
                    if jumphost_port == 22:
                        proxy_spec = f"{jumphost_user}@{jumphost_host}"
                    else:
                        proxy_spec = f"{jumphost_user}@{jumphost_host}:{jumphost_port}"
                    ssh_common_parts.append(f"-o ProxyJump={proxy_spec}")
                    logger.info(f"Using SSH jumphost (bastion): {proxy_spec}")
            ssh_common_args_value = " ".join(ssh_common_parts)
            # Escape single quotes for shell: replace ' by '\''
            ssh_common_args_escaped = ssh_common_args_value.replace("'", "'\"'\"'")
            cmd.extend(["-e", f"ansible_ssh_common_args='{ssh_common_args_escaped}'"])
            
            # CRITICAL: Force SSH connection, never use local connection
            # Ensure Ansible always uses SSH to connect to remote hosts
            cmd.extend(["-e", "ansible_connection=ssh"])
            # Fail if connection fails - don't fallback to localhost
            cmd.extend(["-e", "ansible_host_key_checking=False"])
            
            # Set environment variables
            env = os.environ.copy()
            # CRITICAL: Set ANSIBLE_ROLES_PATH to point to our roles directory
            env["ANSIBLE_ROLES_PATH"] = self.roles_path
            print(f"\n📁 Ansible Roles Path: {self.roles_path}")
            engine = (vars.get("engine") or "").strip().lower()
            if engine in ("mysql", "mariadb", "percona"):
                print(f"   Verifying mysql_replication role exists...")
                mysql_replication_role_path = os.path.join(self.roles_path, "mysql_replication")
                if os.path.exists(mysql_replication_role_path):
                    print(f"   ✅ mysql_replication role found at: {mysql_replication_role_path}")
                else:
                    print(f"   ❌ mysql_replication role NOT found at: {mysql_replication_role_path}")
            else:
                print(f"   Using roles for engine: {engine or 'unknown'}")
            sys.stdout.flush()
            # CRITICAL: Fix for ACL error when becoming unprivileged user
            # This is the definitive fix for "chmod: invalid mode: 'A+user:pgedge:rx:allow'"
            # Option 1: Enable pipelining to avoid temp file permission issues entirely
            env["ANSIBLE_PIPELINING"] = "True"
            # Option 2: Allow world-readable temp files (fallback if pipelining doesn't work)
            env["ANSIBLE_ALLOW_WORLD_READABLE_TMPFILES"] = "True"
            # Per-user temp under the SSH login home. A shared /tmp/.ansible created by
            # a become:root task is mode 0700 and then blocks later tasks as ubuntu.
            env["ANSIBLE_REMOTE_TMP"] = "~/.ansible/tmp"
            # Prefer a workspace-safe local tmp (macOS sandbox cannot write ~/.ansible/tmp).
            local_tmp = os.environ.get("ANSIBLE_LOCAL_TEMP") or "/tmp/ansible-dbone"
            try:
                os.makedirs(local_tmp, exist_ok=True)
            except Exception:
                local_tmp = "/tmp/ansible-dbone"
                os.makedirs(local_tmp, exist_ok=True)
            env["ANSIBLE_LOCAL_TEMP"] = local_tmp
            env["DEFAULT_LOCAL_TMP"] = local_tmp
            # Option 4: Disable ACL usage
            env["ANSIBLE_BECOME_ALLOW_SAME_USER"] = "True"
            # Set become flags
            env["ANSIBLE_BECOME_FLAGS"] = "-H"
            playbook_dir = os.path.dirname(self.ansible_playbook)
            
            # Ensure PATH includes common locations for ssh and other binaries
            current_path = env.get('PATH', '')
            common_paths = [
                "/usr/bin",
                "/usr/sbin",
                "/bin",
                "/sbin",
                "/usr/local/bin",
                "/usr/local/sbin",
            ]
            # Add playbook directory first (for ansible-playbook)
            path_parts = [playbook_dir]
            # Add common paths if not already in PATH
            for path in common_paths:
                if path not in current_path.split(os.pathsep):
                    path_parts.append(path)
            # Add existing PATH
            if current_path:
                path_parts.append(current_path)
            env["PATH"] = os.pathsep.join(path_parts)
            
            # Handle sudo password
            sudo_password = ssh_config.get("sudo_password")
            if not sudo_password and ssh_config.get("password"):
                sudo_password = ssh_config.get("password")
            
            if sudo_password:
                env["ANSIBLE_BECOME_PASS"] = sudo_password
            
            # Use Popen for real-time output streaming
            # CRITICAL: Use a simpler, more reliable approach to avoid Bad file descriptor errors
            # Strategy: Use communicate() with threading for real-time output, or use a simpler approach
            use_stdin = ssh_config.get("password") and not shutil.which("sshpass")
            
            # Prepare stdin input if needed
            stdin_input = None
            if use_stdin:
                stdin_input = ssh_config.get("password", "") + "\n"
                if sudo_password and not env.get("ANSIBLE_BECOME_PASS"):
                    stdin_input += sudo_password + "\n"
            
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,  # Combine stderr into stdout
                stdin=subprocess.PIPE if use_stdin else subprocess.DEVNULL,
                text=True,
                bufsize=1,  # Line buffered for better reliability
                env=env,
                universal_newlines=True
            )
            
            # Send input if needed (for passwords)
            # CRITICAL: Pass stdin_input directly to communicate() instead of writing manually
            # This avoids Bad file descriptor errors
            stdin_for_communicate = stdin_input if use_stdin and stdin_input else None
            
            # Stream output in real-time
            stdout_lines = []
            
            # Print initial message to indicate Ansible is starting
            print("\n" + "=" * 80)
            print("🔧 ANSIBLE EXECUTION STARTED")
            print("=" * 80)
            sys.stdout.flush()
            
            # Filter out sensitive information (passwords) from output
            def sanitize_output(line: str) -> str:
                """Remove sensitive information from output lines"""
                # Comprehensive list of password-related keys
                password_keys = [
                    'password', 'passwd', 'pwd', 'secret', 'token', 'key', 'credential',
                    'postgres_password', 'replication_password', 'db_password',
                    'redis_password', 'backup_aws_secret_key', 'backup_gcs_key',
                    'encryption_passphrase', 'sudo_password', 'ssh_password',
                    'aws_secret_key', 'gcs_key', 'secret_key', 'access_key',
                    'mysql_root_password', 'mysql_replication_password', 'mysql_monitoring_password',
                    'mysql_exporter_password', 'mysql_password', 'mysql_backup_password'
                ]
                
                # Build regex pattern for all password keys
                password_keys_pattern = '|'.join(password_keys)
                
                # Pattern to match password-like values in various formats
                patterns = [
                    # JSON/YAML key-value pairs with quotes
                    (rf'("({password_keys_pattern})"\s*:\s*)"[^"]*"', r'\1"***"'),
                    # YAML key-value pairs without quotes
                    (rf'((?:{password_keys_pattern})\s*:\s*)([^\s,}}\n]+)', r'\1***'),
                    # Environment variables
                    (r'(PGPASSWORD|MYSQL_PASSWORD|REDIS_PASSWORD|AWS_SECRET_KEY|GCS_KEY)=([^\s,}\n]+)', r'\1=***'),
                    # Generic password patterns
                    (r'password[=:]\s*([^\s,}]+)', 'password=***'),
                    (r'Password[=:]\s*([^\s,}]+)', 'Password=***'),
                    # MySQL command line password patterns (most common)
                    (r"-p'([^']+)'", "-p'***'"),
                    (r'-p"([^"]+)"', '-p"***"'),
                    (r'-p\s+([^\s,}\n]+)', '-p ***'),
                    (r"mysql\s+-u\s+\w+\s+-p'([^']+)'", "mysql -u *** -p'***'"),
                    (r'mysql\s+-u\s+\w+\s+-p"([^"]+)"', 'mysql -u *** -p"***"'),
                    (r'mysql\s+-u\s+\w+\s+-p\s+([^\s,}\n]+)', 'mysql -u *** -p ***'),
                    # SQL password patterns
                    (r"BY\s+'([^']+)'", "BY '***'"),
                    (r'BY\s+"([^"]+)"', 'BY "***"'),
                    (r"(IDENTIFIED\s+WITH\s+\w+\s+BY\s+)([^\s,}]+)", r'\1***'),
                    (r"(IDENTIFIED\s+BY\s+)([^\s,}]+)", r'\1***'),
                    # Connection strings
                    (r'(postgresql://[^:]+:)([^@]+)(@)', r'\1***\3'),
                    (r'(mysql://[^:]+:)([^@]+)(@)', r'\1***\3'),
                    (r'(redis://[^:]*:)([^@]+)(@)', r'\1***\3'),
                    # Any line containing password followed by value
                    (r'([Pp]assword[:\s=]+)([^\s,}\n]+)', r'\1***'),
                ]
                sanitized = line
                for pattern, replacement in patterns:
                    sanitized = re.sub(pattern, replacement, sanitized, flags=re.IGNORECASE)
                return sanitized
            
            # CRITICAL: Use communicate() ONLY - this is the safest approach
            # Do NOT mix readline() and communicate() - it causes Bad file descriptor errors
            # communicate() will handle all file descriptor cleanup automatically
            # CRITICAL: Pass stdin_input to communicate() instead of writing manually
            try:
                # Use communicate() to get all output and wait for process
                # Pass stdin_input directly to communicate() - it handles stdin automatically
                # This is the safest way - no file descriptor conflicts
                remaining_stdout, remaining_stderr = process.communicate(input=stdin_for_communicate, timeout=None)
                
                # Process output line by line
                if remaining_stdout:
                    for line in remaining_stdout.rstrip().split('\n'):
                        if line:
                            stdout_lines.append(line)
                            # Sanitize output before printing to hide passwords
                            sanitized_output = sanitize_output(line)
                            print(sanitized_output)
                            sys.stdout.flush()
                
                # Get return code (communicate() already waited for process)
                return_code = process.returncode
                if return_code is None:
                    # Should not happen, but just in case
                    return_code = process.poll()
                    if return_code is None:
                        return_code = 0  # Assume success if we can't determine
                        
            except (OSError, ValueError, AttributeError) as comm_error:
                # communicate() failed - try to get return code anyway
                try:
                    return_code = process.poll()
                    if return_code is None:
                        # Process still running, wait for it
                        try:
                            return_code = process.wait(timeout=30)
                        except subprocess.TimeoutExpired:
                            # Process is hanging, kill it
                            try:
                                process.kill()
                                return_code = process.wait()
                            except Exception:
                                return_code = -1
                except Exception:
                    return_code = -1
            
            stdout = '\n'.join(stdout_lines)
            
            # Print completion message
            print("\n" + "=" * 80)
            if return_code == 0:
                print("✅ ANSIBLE EXECUTION COMPLETED SUCCESSFULLY")
            else:
                print(f"❌ ANSIBLE EXECUTION FAILED (return code: {return_code})")
            print("=" * 80)
            sys.stdout.flush()
            
            if return_code != 0:
                error_msg = f"Ansible execution failed with return code {return_code}"
                if stdout:
                    stdout_lower = stdout.lower()
                    
                    # Parse PLAY RECAP to identify which hosts failed or unreachable
                    play_recap_lines = []
                    failed_hosts = []
                    unreachable_hosts = []
                    successful_hosts = []
                    in_play_recap = False
                    for line in stdout.split('\n'):
                        if 'PLAY RECAP' in line:
                            in_play_recap = True
                            play_recap_lines.append(line)
                        elif in_play_recap and line.strip():
                            play_recap_lines.append(line)
                            # Parse host status: "10.10.0.210 : ok=44 changed=5 unreachable=0 failed=0"
                            host_match = line.split(':')[0].strip() if ':' in line else None
                            if host_match:
                                # Check for failed hosts
                                if 'failed=' in line and 'failed=0' not in line:
                                    failed_hosts.append(host_match)
                                # Check for unreachable hosts
                                elif 'unreachable=' in line and 'unreachable=0' not in line:
                                    unreachable_hosts.append(host_match)
                                # Check for successful hosts (ok > 0, failed=0, unreachable=0)
                                elif 'ok=' in line and 'failed=0' in line and 'unreachable=0' in line:
                                    successful_hosts.append(host_match)
                    
                    # Check if Ansible executed on localhost instead of remote hosts
                    localhost_executed = any(indicator in stdout_lower for indicator in [
                        "localhost", "127.0.0.1", "skipping: no hosts matched", "all hosts have already failed"
                    ]) and any("localhost" in host.lower() or "127.0.0.1" in host for host in failed_hosts)
                    
                    if localhost_executed:
                        error_msg = f"Ansible execution failed: Task was executed on localhost instead of remote nodes ({', '.join(self.inventory)}). "
                        error_msg += "This indicates SSH connection to remote hosts failed or inventory was incorrect."
                        error_msg += f"\nTarget hosts should be: {', '.join(self.inventory)}"
                        error_lines = stdout.split('\n')[-50:]  # Last 50 lines for connection errors
                        error_msg += f"\nLast output:\n" + "\n".join(error_lines)
                    # Check for OOM - but only if we see explicit OOM indicators in error messages
                    elif any(indicator in stdout_lower for indicator in [
                        "cannot allocate memory", "[errno 12]", "errno: 12", "\"rc\": 12",
                        "memory allocation failed", "out of memory", "killed process"
                    ]) and ("errno 12" in stdout_lower or "cannot allocate memory" in stdout_lower):
                        # OOM detected - include more context
                        error_lines = stdout.split('\n')[-100:]  # Last 100 lines for OOM
                        error_msg = f"Ansible execution failed with return code {return_code} (OOM - Out of Memory detected)"
                        if failed_hosts:
                            error_msg += f"\nFailed hosts: {', '.join(failed_hosts)}"
                        error_msg += f"\nLast output:\n" + "\n".join(error_lines)
                    else:
                        # Normal error - check for partial failure or unreachable hosts
                        # If we have successful hosts and only unreachable (no failed), consider it partial success
                        if unreachable_hosts and not failed_hosts and successful_hosts:
                            # Partial success: some hosts unreachable but others succeeded
                            error_msg = f"Ansible execution completed with warnings: {len(successful_hosts)} host(s) succeeded, {len(unreachable_hosts)} host(s) unreachable"
                            error_msg += f"\nSuccessful hosts: {', '.join(successful_hosts)}"
                            error_msg += f"\nUnreachable hosts: {', '.join(unreachable_hosts)}"
                            if play_recap_lines:
                                error_msg += f"\nPlay recap:\n" + "\n".join(play_recap_lines[-10:])
                            # Return partial success info
                            return {
                                "configured": True,  # Consider it successful if no failures
                                "partial": True,
                                "successful_hosts": successful_hosts,
                                "unreachable_hosts": unreachable_hosts,
                                "warning": error_msg
                            }
                        elif failed_hosts:
                            error_msg = f"Ansible execution failed on host(s): {', '.join(failed_hosts)}"
                            if unreachable_hosts:
                                error_msg += f"\nUnreachable host(s): {', '.join(unreachable_hosts)}"
                            # Prefer the LAST fatal failure (actual failure), not the first (may be ignore_errors)
                            out_lines = stdout.split('\n')
                            last_fatal_idx = None
                            for i, line in enumerate(out_lines):
                                if any(fh in line for fh in failed_hosts) and 'fatal:' in line.lower() and 'failed!' in line.lower():
                                    # Skip if this failure was ignored (next non-empty line is "...ignoring")
                                    j = i + 1
                                    while j < len(out_lines) and not out_lines[j].strip():
                                        j += 1
                                    if j >= len(out_lines) or 'ignoring' not in out_lines[j].lower():
                                        last_fatal_idx = i
                            if last_fatal_idx is not None:
                                # Include TASK line before this fatal (search backwards)
                                task_idx = last_fatal_idx
                                for k in range(last_fatal_idx - 1, max(-1, last_fatal_idx - 15), -1):
                                    if 'TASK [' in out_lines[k] or 'task path:' in out_lines[k]:
                                        task_idx = k
                                        break
                                error_lines = out_lines[task_idx:last_fatal_idx + 31][:35]
                                error_msg += f"\nError details:\n" + "\n".join(error_lines)
                            else:
                                # All fatals were ignored (e.g. postgresql-17); show tail of log so user sees what ran after
                                error_msg += "\nError details (failures above were ignored; showing end of log):\n"
                                error_lines = out_lines[-45:]
                                error_msg += "\n".join(error_lines)
                                if play_recap_lines:
                                    error_msg += "\n\nPlay recap:\n" + "\n".join(play_recap_lines[-12:])
                        elif unreachable_hosts and not successful_hosts:
                            # All hosts unreachable
                            error_msg = f"Ansible execution failed: All hosts unreachable: {', '.join(unreachable_hosts)}"
                            error_lines = stdout.split('\n')[-30:]
                            error_msg += f"\nLast output:\n" + "\n".join(error_lines)
                        else:
                            # Generic error without specific host info
                            error_lines = stdout.split('\n')[-30:]
                            error_msg += f"\nLast output:\n" + "\n".join(error_lines)
                return {"configured": False, "error": error_msg}
            
            return {"configured": True}
            
        except subprocess.TimeoutExpired:
            return {"configured": False, "error": "Ansible execution timed out after 1 hour"}
        except Exception as e:
            error_msg = f"Ansible execution failed: {str(e)}"
            print(f"❌ {error_msg}")
            return {"configured": False, "error": error_msg}
        finally:
            # CRITICAL: Cleanup temporary files ONLY after process.communicate() completes
            # Do NOT delete files before communicate() finishes - this causes Errno 9
            # Files are created with delete=False, so they persist until we delete them here
            if inventory_path and os.path.exists(inventory_path):
                try:
                    os.unlink(inventory_path)
                except Exception:
                    pass
            if playbook_path and os.path.exists(playbook_path):
                try:
                    os.unlink(playbook_path)
                except Exception:
                    pass
            if extra_vars_path and os.path.exists(extra_vars_path):
                try:
                    os.unlink(extra_vars_path)
                except Exception:
                    pass
                    pass

"""
AI Data Sanitizer

This module provides functions to sanitize data before sending to external AI services.
It removes or masks sensitive information such as:
- IP addresses
- Hostnames
- Cluster IDs
- Credentials
- Connection strings
- Internal paths

IMPORTANT: All data sent to external AI services MUST be sanitized using these functions.
"""

import re
from typing import Any, Dict, List, Optional, Union
import json
import logging

logger = logging.getLogger(__name__)


def sanitize_ip_address(ip: str) -> str:
    """
    Replace IP address with a generic node identifier.
    
    Example: "10.10.0.16" -> "node-1"
    """
    if not ip:
        return "unknown-node"
    return "database-node"


def sanitize_hostname(hostname: str) -> str:
    """
    Replace hostname with a generic identifier.
    
    Example: "db-primary.internal.corp" -> "primary-node"
    """
    if not hostname:
        return "unknown-host"
    
    # Try to preserve role information
    hostname_lower = hostname.lower()
    if any(x in hostname_lower for x in ['primary', 'master', 'leader']):
        return "primary-node"
    elif any(x in hostname_lower for x in ['replica', 'slave', 'standby', 'secondary']):
        return "replica-node"
    elif 'pgbouncer' in hostname_lower or 'bouncer' in hostname_lower:
        return "pgbouncer-node"
    elif 'haproxy' in hostname_lower or 'proxy' in hostname_lower:
        return "proxy-node"
    elif 'sentinel' in hostname_lower:
        return "sentinel-node"
    
    return "database-node"


def sanitize_cluster_id(cluster_id: str) -> str:
    """
    Replace cluster ID with a generic identifier.
    
    Example: "7a3f9e82-fd91-49f2-be80-7a2e519400cc" -> "target-cluster"
    """
    return "target-cluster"


def sanitize_cluster_name(name: str) -> str:
    """
    Sanitize cluster name - keep generic names, mask specific ones.
    
    Example: "prod-db-customer-data" -> "production-cluster"
    """
    if not name:
        return "database-cluster"
    
    name_lower = name.lower()
    
    # Preserve environment hints
    if any(x in name_lower for x in ['prod', 'production']):
        return "production-cluster"
    elif any(x in name_lower for x in ['staging', 'stage']):
        return "staging-cluster"
    elif any(x in name_lower for x in ['dev', 'development']):
        return "development-cluster"
    elif any(x in name_lower for x in ['test', 'testing']):
        return "test-cluster"
    
    return "database-cluster"


def sanitize_connection_string(conn_str: str) -> str:
    """
    Remove sensitive parts from connection strings.
    
    Example: "postgresql://user:pass@10.10.0.16:5432/mydb" -> "[connection-string-redacted]"
    """
    if not conn_str:
        return ""
    return "[connection-string-redacted]"


def sanitize_text(text: str) -> str:
    """
    Sanitize free-form text by removing/masking sensitive patterns.
    """
    if not text:
        return text
    
    result = text
    
    # Mask IP addresses
    ip_pattern = r'\b(?:\d{1,3}\.){3}\d{1,3}\b'
    result = re.sub(ip_pattern, 'x.x.x.x', result)
    
    # Mask hostnames with common internal TLDs
    hostname_pattern = r'\b[a-zA-Z][a-zA-Z0-9-]*\.(internal|local|lan|corp|private|cluster\.local)\b'
    result = re.sub(hostname_pattern, 'internal-host', result, flags=re.IGNORECASE)
    
    # Mask UUIDs (cluster IDs, etc.)
    uuid_pattern = r'\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b'
    result = re.sub(uuid_pattern, '[uuid-redacted]', result, flags=re.IGNORECASE)
    
    # Mask potential passwords in key=value patterns
    password_pattern = r'(password|passwd|pwd|secret|token|api_key|apikey|auth)\s*[=:]\s*[^\s,;]+' 
    result = re.sub(password_pattern, r'\1=[REDACTED]', result, flags=re.IGNORECASE)
    
    # Mask connection strings
    conn_pattern = r'(postgresql|mysql|redis|mongodb)://[^\s]+'
    result = re.sub(conn_pattern, r'\1://[connection-redacted]', result, flags=re.IGNORECASE)
    
    return result


def sanitize_dict_for_ai(data: Dict[str, Any], depth: int = 0) -> Dict[str, Any]:
    """
    Recursively sanitize a dictionary before sending to AI.
    
    This function:
    - Removes sensitive keys entirely
    - Masks IP addresses and hostnames
    - Sanitizes nested structures
    """
    if depth > 10:  # Prevent infinite recursion
        return {"[nested-data]": "truncated"}
    
    # Keys that should be completely removed
    sensitive_keys = {
        'password', 'passwd', 'pwd', 'secret', 'token', 'api_key', 'apikey',
        'auth', 'credential', 'credentials', 'private_key', 'ssl_key',
        'ssl_cert', 'certificate', 'key_file', 'cert_file', 'ca_file',
        'connection_string', 'conn_str', 'dsn', 'uri',
    }
    
    # Keys whose values should be masked
    mask_keys = {
        'ip', 'ip_address', 'host', 'hostname', 'node_ip', 'server',
        'cluster_id', 'id', 'instance_id',
    }
    
    result = {}
    
    for key, value in data.items():
        key_lower = key.lower()
        
        # Skip sensitive keys entirely
        if key_lower in sensitive_keys:
            continue
        
        # Mask specific keys
        if key_lower in mask_keys:
            if key_lower in ('ip', 'ip_address', 'node_ip', 'host', 'server'):
                result[key] = sanitize_ip_address(str(value) if value else '')
            elif key_lower == 'hostname':
                result[key] = sanitize_hostname(str(value) if value else '')
            elif key_lower in ('cluster_id', 'id', 'instance_id'):
                result[key] = sanitize_cluster_id(str(value) if value else '')
            else:
                result[key] = '[redacted]'
            continue
        
        # Handle nested structures
        if isinstance(value, dict):
            result[key] = sanitize_dict_for_ai(value, depth + 1)
        elif isinstance(value, list):
            result[key] = [
                sanitize_dict_for_ai(item, depth + 1) if isinstance(item, dict)
                else sanitize_text(str(item)) if isinstance(item, str)
                else item
                for item in value
            ]
        elif isinstance(value, str):
            result[key] = sanitize_text(value)
        else:
            result[key] = value
    
    return result


def sanitize_node_info_for_ai(nodes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Sanitize node information list for AI.
    
    Replaces IPs with generic identifiers while preserving structure.
    """
    result = []
    for i, node in enumerate(nodes):
        sanitized = {
            'node': f'node-{i+1}',
            'role': node.get('role', 'unknown'),
        }
        
        # Preserve non-sensitive metrics
        for key in ['port', 'status', 'state', 'lag', 'connections', 
                    'cpu_usage', 'memory_usage', 'disk_usage']:
            if key in node:
                sanitized[key] = node[key]
        
        result.append(sanitized)
    
    return result


def create_safe_context_for_ai(
    cluster_name: Optional[str] = None,
    engine: Optional[str] = None,
    version: Optional[str] = None,
    context_data: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Create a safe context string for AI prompts.
    
    This is the main function to use when building AI prompts.
    It ensures no sensitive data is included.
    """
    safe_context = {
        'cluster': sanitize_cluster_name(cluster_name) if cluster_name else 'database-cluster',
        'engine': engine or 'unknown',
        'version': version or 'unknown',
    }
    
    if context_data:
        safe_context['metrics'] = sanitize_dict_for_ai(context_data)
    
    return json.dumps(safe_context, indent=2, default=str)


# Log a warning if this module is imported, reminding developers about data sanitization
logger.info(
    "AI Sanitizer loaded. REMINDER: All data sent to external AI services "
    "must be sanitized to remove sensitive information (IPs, credentials, etc.)"
)

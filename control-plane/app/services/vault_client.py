"""
HashiCorp Vault integration for secrets management (URL dari .env VAULT_* via config).
"""
import os
import hvac
from typing import Optional, Dict
import logging

from app.config import VAULT_URL, VAULT_ROLE_ID, VAULT_SECRET_ID, VAULT_TOKEN

logger = logging.getLogger(__name__)


class VaultClient:
    """Vault client for secrets management"""
    
    def __init__(self):
        self.url = VAULT_URL
        self.role_id = VAULT_ROLE_ID
        self.secret_id = VAULT_SECRET_ID
        # Short timeouts so a slow/unreachable Vault cannot freeze API workers.
        timeout = float(os.getenv("VAULT_HTTP_TIMEOUT", "3"))
        self.client = hvac.Client(url=self.url, timeout=timeout)
        self._authenticated = False
        self._kv_mount = "kv"

    def _normalize_path(self, path: str) -> str:
        """Ensure the secret path does not contain the mount point prefix.
        For kv-v2, hvac expects `mount_point` separately and `path` as the relative path.
        """
        if not path:
            return path
        # strip leading slashes
        p = path.lstrip("/")
        # remove duplicated mount prefix like "kv/" if present
        if p.startswith(f"{self._kv_mount}/"):
            p = p[len(self._kv_mount)+1:]
        return p

    def authenticate(self) -> bool:
        """
        Authenticate to Vault.
        
        Preference order:
        1. VAULT_TOKEN (direct token auth) - simplest for dev/single-node deployments.
        2. AppRole (VAULT_ROLE_ID + VAULT_SECRET_ID) - recommended for production.
        """
        # 1. Token-based auth (e.g., dev server with root token)
        # Prefer live env so oddly-quoted lab tokens (e.g. root"]) are not lost.
        token = (os.getenv("VAULT_TOKEN") or VAULT_TOKEN or "").strip() or VAULT_TOKEN
        if token:
            try:
                self.client.token = token
                # Must actually be valid — is_authenticated() returns False without raising.
                if self.client.is_authenticated():
                    self._authenticated = True
                    logger.info("Vault authentication via token successful")
                    return True
                logger.error("Vault token is set but not authenticated (invalid/expired token)")
            except Exception as e:
                logger.error(f"Vault token authentication failed: {e}")
                # Fall through to AppRole
        
        # 2. AppRole auth
        if not self.role_id or not self.secret_id:
            logger.warning("Vault credentials not configured (no VAULT_TOKEN or AppRole credentials)")
            return False
        
        try:
            self.client.auth.approle.login(
                role_id=self.role_id,
                secret_id=self.secret_id
            )
            self._authenticated = True
            logger.info("Vault authentication via AppRole successful")
            return True
        except Exception as e:
            logger.error(f"Vault AppRole authentication failed: {e}")
            return False

    def get_secret(self, path: str) -> Optional[Dict]:
        """Get secret from Vault"""
        if not self._authenticated:
            if not self.authenticate():
                return None
        
        try:
            response = self.client.secrets.kv.v2.read_secret_version(
                path=self._normalize_path(path),
                mount_point=self._kv_mount,
            )
            return response.get('data', {}).get('data', {})
        except Exception as e:
            logger.error(f"Failed to read secret from {path}: {e}")
            return None

    def put_secret(self, path: str, data: Dict) -> bool:
        """Store secret in Vault"""
        if not self._authenticated:
            if not self.authenticate():
                return False
        
        try:
            self.client.secrets.kv.v2.create_or_update_secret(
                path=self._normalize_path(path),
                secret=data,
                mount_point=self._kv_mount,
            )
            logger.info(f"Secret stored at {path}")
            return True
        except Exception as e:
            logger.error(f"Failed to store secret at {path}: {e}")
            return False

    def delete_secret(self, path: str) -> bool:
        """Delete secret from Vault"""
        if not self._authenticated:
            if not self.authenticate():
                return False
        
        try:
            self.client.secrets.kv.v2.delete_metadata_and_all_versions(
                path=self._normalize_path(path),
                mount_point=self._kv_mount,
            )
            logger.info(f"Secret deleted from {path}")
            return True
        except Exception as e:
            logger.error(f"Failed to delete secret from {path}: {e}")
            return False

    def generate_db_credentials(self, cluster_id: str, username: str) -> Optional[Dict]:
        """Generate database credentials using Vault's database secret engine"""
        if not self._authenticated:
            if not self.authenticate():
                return None
        
        try:
            # Ensure database secret engine is enabled
            # This is a placeholder - actual implementation depends on Vault setup
            path = f"database/creds/{cluster_id}"
            response = self.client.read(path)
            return response.get('data', {})
        except Exception as e:
            logger.error(f"Failed to generate DB credentials: {e}")
            return None

    def encrypt_data(self, plaintext: str) -> Optional[str]:
        """Encrypt data using Vault's transit engine"""
        if not self._authenticated:
            if not self.authenticate():
                return None
        
        try:
            key_name = os.getenv("VAULT_TRANSIT_KEY", "dbaas")
            response = self.client.secrets.transit.encrypt_data(
                name=key_name,
                plaintext=plaintext
            )
            return response.get('data', {}).get('ciphertext')
        except Exception as e:
            logger.error(f"Failed to encrypt data: {e}")
            return None

    def decrypt_data(self, ciphertext: str) -> Optional[str]:
        """Decrypt data using Vault's transit engine"""
        if not self._authenticated:
            if not self.authenticate():
                return None
        
        try:
            key_name = os.getenv("VAULT_TRANSIT_KEY", "dbaas")
            response = self.client.secrets.transit.decrypt_data(
                name=key_name,
                ciphertext=ciphertext
            )
            return response.get('data', {}).get('plaintext')
        except Exception as e:
            logger.error(f"Failed to decrypt data: {e}")
            return None


# Singleton instance
_vault_client = None

def get_vault_client() -> VaultClient:
    """Get or create Vault client instance"""
    global _vault_client
    if _vault_client is None:
        _vault_client = VaultClient()
    return _vault_client



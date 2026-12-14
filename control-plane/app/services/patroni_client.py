"""Client untuk mengambil informasi dari Patroni REST API"""
import httpx
from typing import Dict, List, Any, Optional
from datetime import datetime


class PatroniClient:
    """Client untuk berinteraksi dengan Patroni REST API"""
    
    def __init__(self, base_url: str, timeout: int = 5):
        """
        Args:
            base_url: Base URL untuk Patroni REST API (e.g., "http://10.10.0.210:8008")
            timeout: Timeout dalam detik untuk request
        """
        self.base_url = base_url.rstrip('/')
        self.timeout = timeout
        self.client = httpx.AsyncClient(timeout=timeout)
    
    async def get_cluster_info(self) -> Optional[Dict[str, Any]]:
        """Mendapatkan informasi cluster dari Patroni"""
        try:
            response = await self.client.get(f"{self.base_url}/cluster")
            if response.status_code == 200:
                return response.json()
            return None
        except Exception as e:
            print(f"Error fetching cluster info from {self.base_url}: {e}")
            return None
    
    async def get_members(self) -> List[Dict[str, Any]]:
        """Mendapatkan daftar members dari cluster"""
        cluster_info = await self.get_cluster_info()
        if cluster_info and 'members' in cluster_info:
            return cluster_info['members']
        return []
    
    async def get_leader(self) -> Optional[Dict[str, Any]]:
        """Mendapatkan leader node"""
        cluster_info = await self.get_cluster_info()
        if cluster_info and 'leader' in cluster_info:
            return cluster_info['leader']
        return None
    
    async def get_node_info(self, member_name: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Mendapatkan informasi node spesifik"""
        try:
            endpoint = f"{self.base_url}/patroni" if member_name else f"{self.base_url}/patroni"
            response = await self.client.get(endpoint)
            if response.status_code == 200:
                return response.json()
            return None
        except Exception as e:
            print(f"Error fetching node info from {self.base_url}: {e}")
            return None
    
    async def get_health(self) -> bool:
        """Check apakah Patroni API healthy"""
        try:
            response = await self.client.get(f"{self.base_url}/health", timeout=2)
            return response.status_code == 200
        except:
            return False
    
    async def close(self):
        """Close HTTP client"""
        await self.client.aclose()

























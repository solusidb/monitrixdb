"""
Redis Client Service
Provides Redis connection and command execution for Redis clusters.
Supports: Redis Replica, Redis Sentinel, Redis Cluster
"""
import logging
import redis
from typing import Dict, Any, Optional, List, Tuple
from redis.exceptions import (
    RedisError,
    ConnectionError,
    TimeoutError,
    ResponseError,
    AuthenticationError
)

logger = logging.getLogger(__name__)


class RedisClientService:
    """Service for Redis operations."""
    
    def __init__(
        self,
        host: str,
        port: int = 6379,
        password: Optional[str] = None,
        db: int = 0,
        socket_timeout: int = 5,
        socket_connect_timeout: int = 5,
        decode_responses: bool = True
    ):
        """
        Initialize Redis client.
        
        Args:
            host: Redis host
            port: Redis port
            password: Redis password (optional)
            db: Database number (0-15)
            socket_timeout: Socket timeout in seconds
            socket_connect_timeout: Connection timeout in seconds
            decode_responses: Whether to decode responses as strings
        """
        self.host = host
        self.port = port
        self.password = password
        self.db = db
        self.client: Optional[redis.Redis] = None
        self.socket_timeout = socket_timeout
        self.socket_connect_timeout = socket_connect_timeout
        self.decode_responses = decode_responses
    
    def connect(self) -> bool:
        """Establish connection to Redis."""
        try:
            self.client = redis.Redis(
                host=self.host,
                port=self.port,
                password=self.password,
                db=self.db,
                socket_timeout=self.socket_timeout,
                socket_connect_timeout=self.socket_connect_timeout,
                decode_responses=self.decode_responses,
                health_check_interval=30
            )
            # Test connection
            self.client.ping()
            logger.info(f"Connected to Redis at {self.host}:{self.port}")
            return True
        except (ConnectionError, TimeoutError) as e:
            logger.error(f"Failed to connect to Redis {self.host}:{self.port}: {e}")
            return False
        except AuthenticationError as e:
            logger.error(f"Redis authentication failed: {e}")
            return False
        except Exception as e:
            logger.error(f"Unexpected error connecting to Redis: {e}")
            return False
    
    def disconnect(self):
        """Close Redis connection."""
        if self.client:
            try:
                self.client.close()
                logger.info(f"Disconnected from Redis {self.host}:{self.port}")
            except Exception as e:
                logger.warning(f"Error closing Redis connection: {e}")
            finally:
                self.client = None
    
    def execute_command(self, command: str, *args) -> Dict[str, Any]:
        """
        Execute a Redis command.
        
        Args:
            command: Redis command name (e.g., 'GET', 'SET', 'DEL')
            *args: Command arguments
        
        Returns:
            Dict with 'success', 'result', and optional 'error'
        """
        if not self.client:
            if not self.connect():
                return {
                    "success": False,
                    "error": "Failed to connect to Redis"
                }
        
        try:
            result = self.client.execute_command(command, *args)
            return {
                "success": True,
                "result": result
            }
        except ResponseError as e:
            logger.warning(f"Redis command error: {e}")
            return {
                "success": False,
                "error": str(e)
            }
        except (ConnectionError, TimeoutError) as e:
            logger.error(f"Redis connection error: {e}")
            return {
                "success": False,
                "error": f"Connection error: {str(e)}"
            }
        except Exception as e:
            logger.error(f"Unexpected error executing Redis command: {e}")
            return {
                "success": False,
                "error": str(e)
            }
    
    def get(self, key: str) -> Dict[str, Any]:
        """Get value for a key."""
        return self.execute_command("GET", key)
    
    def set(self, key: str, value: Any, ex: Optional[int] = None, px: Optional[int] = None) -> Dict[str, Any]:
        """
        Set value for a key.
        
        Args:
            key: Key name
            value: Value to set
            ex: Expiration time in seconds
            px: Expiration time in milliseconds
        """
        args = [key, value]
        if ex is not None:
            args.extend(["EX", ex])
        elif px is not None:
            args.extend(["PX", px])
        return self.execute_command("SET", *args)
    
    def delete(self, *keys: str) -> Dict[str, Any]:
        """Delete one or more keys."""
        return self.execute_command("DEL", *keys)
    
    def exists(self, *keys: str) -> Dict[str, Any]:
        """Check if key(s) exist."""
        return self.execute_command("EXISTS", *keys)
    
    def type(self, key: str) -> Dict[str, Any]:
        """Get type of a key."""
        return self.execute_command("TYPE", key)
    
    def ttl(self, key: str) -> Dict[str, Any]:
        """Get TTL (time to live) of a key in seconds."""
        return self.execute_command("TTL", key)
    
    def pttl(self, key: str) -> Dict[str, Any]:
        """Get TTL of a key in milliseconds."""
        return self.execute_command("PTTL", key)
    
    def keys(self, pattern: str = "*") -> Dict[str, Any]:
        """
        Get keys matching pattern.
        WARNING: Use SCAN for production instead of KEYS.
        """
        return self.execute_command("KEYS", pattern)
    
    def scan(
        self,
        cursor: int = 0,
        match: Optional[str] = None,
        count: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Scan keys with pattern matching.
        
        Args:
            cursor: Cursor for pagination (0 to start)
            match: Pattern to match (e.g., "user:*")
            count: Approximate number of keys to return per iteration
        
        Returns:
            Dict with 'cursor', 'keys', and 'success'
        """
        if not self.client:
            if not self.connect():
                return {
                    "success": False,
                    "error": "Failed to connect to Redis"
                }
        
        try:
            scan_args = [cursor]
            if match:
                scan_args.extend(["MATCH", match])
            if count:
                scan_args.extend(["COUNT", count])
            
            result = self.client.execute_command("SCAN", *scan_args)
            next_cursor = result[0]
            keys = result[1]
            
            return {
                "success": True,
                "cursor": int(next_cursor),
                "keys": keys,
                "has_more": int(next_cursor) != 0
            }
        except Exception as e:
            logger.error(f"Error scanning keys: {e}")
            return {
                "success": False,
                "error": str(e)
            }
    
    def mget(self, *keys: str) -> Dict[str, Any]:
        """Get multiple keys at once."""
        return self.execute_command("MGET", *keys)
    
    def mset(self, mapping: Dict[str, Any]) -> Dict[str, Any]:
        """Set multiple keys at once."""
        args = []
        for key, value in mapping.items():
            args.extend([key, value])
        return self.execute_command("MSET", *args)
    
    def inspect_key(self, key: str) -> Dict[str, Any]:
        """
        Get comprehensive information about a key.
        
        Returns:
            Dict with key type, TTL, size, value preview, etc.
        """
        if not self.client:
            if not self.connect():
                return {
                    "success": False,
                    "error": "Failed to connect to Redis"
                }
        
        try:
            # Check if key exists
            exists_result = self.exists(key)
            if not exists_result.get("success") or not exists_result.get("result"):
                return {
                    "success": False,
                    "error": "Key does not exist"
                }
            
            # Get key type
            type_result = self.type(key)
            key_type = type_result.get("result", "unknown") if type_result.get("success") else "unknown"
            
            # Get TTL
            ttl_result = self.ttl(key)
            ttl = ttl_result.get("result", -1) if ttl_result.get("success") else -1
            
            # Get value (with size limit for preview)
            value_preview = None
            value_size = 0
            
            if key_type == "string":
                get_result = self.get(key)
                if get_result.get("success"):
                    value = get_result.get("result")
                    if value:
                        value_size = len(str(value))
                        # Preview first 500 characters
                        value_preview = str(value)[:500]
                        if len(str(value)) > 500:
                            value_preview += "..."
            elif key_type == "list":
                llen_result = self.execute_command("LLEN", key)
                if llen_result.get("success"):
                    value_size = llen_result.get("result", 0)
                    # Get first few items
                    lrange_result = self.execute_command("LRANGE", key, 0, 4)
                    if lrange_result.get("success"):
                        value_preview = lrange_result.get("result", [])
            elif key_type == "set":
                scard_result = self.execute_command("SCARD", key)
                if scard_result.get("success"):
                    value_size = scard_result.get("result", 0)
                    # Get first few members
                    smembers_result = self.execute_command("SMEMBERS", key)
                    if smembers_result.get("success"):
                        members = smembers_result.get("result", [])
                        value_preview = members[:5] if isinstance(members, list) else []
            elif key_type == "hash":
                hlen_result = self.execute_command("HLEN", key)
                if hlen_result.get("success"):
                    value_size = hlen_result.get("result", 0)
                    # Get first few fields
                    hgetall_result = self.execute_command("HGETALL", key)
                    if hgetall_result.get("success"):
                        hash_data = hgetall_result.get("result", {})
                        if isinstance(hash_data, dict):
                            value_preview = dict(list(hash_data.items())[:5])
            elif key_type == "zset":
                zcard_result = self.execute_command("ZCARD", key)
                if zcard_result.get("success"):
                    value_size = zcard_result.get("result", 0)
                    # Get first few members with scores
                    zrange_result = self.execute_command("ZRANGE", key, 0, 4, "WITHSCORES")
                    if zrange_result.get("success"):
                        value_preview = zrange_result.get("result", [])
            
            return {
                "success": True,
                "key": key,
                "type": key_type,
                "ttl": ttl,
                "ttl_human": self._format_ttl(ttl),
                "size": value_size,
                "value_preview": value_preview,
                "exists": True
            }
        except Exception as e:
            logger.error(f"Error inspecting key {key}: {e}")
            return {
                "success": False,
                "error": str(e)
            }
    
    def _format_ttl(self, ttl: int) -> str:
        """Format TTL in human-readable format."""
        if ttl == -1:
            return "No expiration"
        elif ttl == -2:
            return "Key does not exist"
        elif ttl < 0:
            return "Unknown"
        else:
            if ttl < 60:
                return f"{ttl} seconds"
            elif ttl < 3600:
                return f"{ttl // 60} minutes"
            elif ttl < 86400:
                return f"{ttl // 3600} hours"
            else:
                return f"{ttl // 86400} days"
    
    def __enter__(self):
        """Context manager entry."""
        self.connect()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        self.disconnect()
    
    def config_get(self, pattern: str = "*") -> Dict[str, Any]:
        """
        Get Redis configuration parameters.
        
        Args:
            pattern: Pattern to match (e.g., '*maxmemory*', 'save')
        
        Returns:
            Dict with configuration parameters
        """
        return self.execute_command("CONFIG", "GET", pattern)
    
    def config_set(self, parameter: str, value: str) -> Dict[str, Any]:
        """
        Set Redis configuration parameter.
        
        Args:
            parameter: Configuration parameter name
            value: Parameter value
        
        Returns:
            Dict with success status
        """
        return self.execute_command("CONFIG", "SET", parameter, value)
    
    def config_rewrite(self) -> Dict[str, Any]:
        """
        Rewrite configuration file with current runtime configuration.
        
        Returns:
            Dict with success status
        """
        return self.execute_command("CONFIG", "REWRITE")
    
    def config_resetstat(self) -> Dict[str, Any]:
        """
        Reset statistics.
        
        Returns:
            Dict with success status
        """
        return self.execute_command("CONFIG", "RESETSTAT")

    def info_memory(self) -> Dict[str, Any]:
        """
        Get memory information from INFO memory command.
        
        Returns:
            Dict with memory statistics
        """
        result = self.execute_command("INFO", "memory")
        # Ensure result is a string if successful
        if result.get("success") and result.get("result"):
            result_data = result.get("result")
            # Convert bytes to string if needed
            if isinstance(result_data, bytes):
                result["result"] = result_data.decode('utf-8')
            elif isinstance(result_data, dict):
                # If redis-py returns a dict (unlikely but possible), convert to INFO format string
                # This shouldn't happen with INFO command, but handle it just in case
                lines = []
                for key, value in result_data.items():
                    lines.append(f"{key}:{value}")
                result["result"] = "\n".join(lines)
            elif not isinstance(result_data, str):
                result["result"] = str(result_data)
        return result
    
    def info_stats(self) -> Dict[str, Any]:
        """
        Get statistics from INFO stats command.
        
        Returns:
            Dict with statistics including evictions
        """
        result = self.execute_command("INFO", "stats")
        # Ensure result is a string if successful
        if result.get("success") and result.get("result"):
            result_data = result.get("result")
            # Convert bytes to string if needed
            if isinstance(result_data, bytes):
                result["result"] = result_data.decode('utf-8')
            elif not isinstance(result_data, str):
                result["result"] = str(result_data)
        return result
    
    def info_keyspace(self) -> Dict[str, Any]:
        """
        Get keyspace information from INFO keyspace command.
        
        Returns:
            Dict with keyspace statistics per database
        """
        result = self.execute_command("INFO", "keyspace")
        # Ensure result is a string if successful
        if result.get("success") and result.get("result"):
            result_data = result.get("result")
            # Convert bytes to string if needed
            if isinstance(result_data, bytes):
                result["result"] = result_data.decode('utf-8')
            elif not isinstance(result_data, str):
                result["result"] = str(result_data)
        return result
    
    def memory_stats(self) -> Dict[str, Any]:
        """
        Get detailed memory statistics (Redis 4.0+).
        
        Returns:
            Dict with detailed memory statistics
        """
        return self.execute_command("MEMORY", "STATS")
    
    def memory_usage(self, key: str, samples: Optional[int] = None) -> Dict[str, Any]:
        """
        Get memory usage of a key (Redis 4.0+).
        
        Args:
            key: Key name
            samples: Number of samples for nested structures (optional)
        
        Returns:
            Dict with memory usage in bytes
        """
        args = [key]
        if samples is not None:
            args.append("SAMPLES")
            args.append(str(samples))
        return self.execute_command("MEMORY", "USAGE", *args)
    
    def memory_doctor(self) -> Dict[str, Any]:
        """
        Get memory optimization recommendations (Redis 4.0+).
        
        Returns:
            Dict with memory doctor output
        """
        return self.execute_command("MEMORY", "DOCTOR")
    
    def memory_malloc_stats(self) -> Dict[str, Any]:
        """
        Get malloc statistics (Redis 4.0+).
        
        Returns:
            Dict with malloc statistics
        """
        return self.execute_command("MEMORY", "MALLOC-STATS")
    
    def client_list(self) -> Dict[str, Any]:
        """
        Get list of active client connections (CLIENT LIST).
        
        Returns:
            Dict with list of client connections
        """
        result = self.execute_command("CLIENT", "LIST")
        if result.get("success") and result.get("result"):
            # Parse CLIENT LIST output (space-separated key=value pairs per line)
            clients = []
            result_data = result.get("result")
            if isinstance(result_data, bytes):
                result_data = result_data.decode('utf-8')
            elif not isinstance(result_data, str):
                result_data = str(result_data)
            
            for line in result_data.strip().split('\n'):
                if not line.strip():
                    continue
                client_info = {}
                for pair in line.split(' '):
                    if '=' in pair:
                        key, value = pair.split('=', 1)
                        client_info[key] = value
                if client_info:
                    clients.append(client_info)
            result["clients"] = clients
        return result
    
    def client_info(self, client_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Get information about a specific client connection.
        
        Args:
            client_id: Client ID (if None, returns current client info)
        
        Returns:
            Dict with client information
        """
        if client_id:
            return self.execute_command("CLIENT", "INFO", client_id)
        else:
            return self.execute_command("CLIENT", "INFO")
    
    def client_kill(self, client_id: Optional[str] = None, ip_port: Optional[str] = None, 
                    client_type: Optional[str] = None, skip_me: bool = False) -> Dict[str, Any]:
        """
        Kill client connection(s).
        
        Args:
            client_id: Client ID to kill
            ip_port: IP:port to kill (e.g., "127.0.0.1:6379")
            client_type: Client type filter (normal, master, replica, pubsub)
            skip_me: If True, don't kill the current connection
        
        Returns:
            Dict with kill result
        """
        args = []
        if client_id:
            args.extend(["ID", client_id])
        elif ip_port:
            args.extend(["ADDR", ip_port])
        elif client_type:
            args.extend(["TYPE", client_type])
        
        if skip_me:
            args.append("SKIPME")
            args.append("yes")
        
        return self.execute_command("CLIENT", "KILL", *args)
    
    def client_setname(self, name: str) -> Dict[str, Any]:
        """
        Set name for current client connection.
        
        Args:
            name: Client name
        
        Returns:
            Dict with result
        """
        return self.execute_command("CLIENT", "SETNAME", name)
    
    def client_getname(self) -> Dict[str, Any]:
        """
        Get name of current client connection.
        
        Returns:
            Dict with client name
        """
        return self.execute_command("CLIENT", "GETNAME")
    
    def client_pause(self, timeout: int) -> Dict[str, Any]:
        """
        Pause all clients for specified timeout (milliseconds).
        
        Args:
            timeout: Timeout in milliseconds
        
        Returns:
            Dict with result
        """
        return self.execute_command("CLIENT", "PAUSE", str(timeout))
    
    def client_unpause(self) -> Dict[str, Any]:
        """
        Unpause all clients.
        
        Returns:
            Dict with result
        """
        return self.execute_command("CLIENT", "UNPAUSE")
    
    def info_clients(self) -> Dict[str, Any]:
        """
        Get client connection statistics from INFO clients command.
        
        Returns:
            Dict with client statistics
        """
        result = self.execute_command("INFO", "clients")
        if result.get("success") and result.get("result"):
            result_data = result.get("result")
            if isinstance(result_data, bytes):
                result["result"] = result_data.decode('utf-8')
            elif not isinstance(result_data, str):
                result["result"] = str(result_data)
        return result



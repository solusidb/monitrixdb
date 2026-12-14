import asyncio
import httpx
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta, timezone

from app.config import get_prometheus_url

DEFAULT_POSTGRES_EXPORTER_PORTS = (9187, 9188)


class PrometheusClient:
    """Client untuk query metrics dari Prometheus (URL dari env PROMETHEUS_URL via config)."""
    
    def __init__(self, base_url: Optional[str] = None):
        self.base_url = base_url or get_prometheus_url()
        self.timeout = 10.0
        if not base_url:
            print(f"   [DEBUG] PrometheusClient: using {self.base_url} (set PROMETHEUS_URL in .env if Prometheus runs elsewhere)")
        else:
            print(f"   [DEBUG] PrometheusClient: Using base_url: {self.base_url}")
    
    async def query(self, query: str, time: Optional[datetime] = None) -> Dict[str, Any]:
        """Query Prometheus dengan PromQL"""
        url = f"{self.base_url}/api/v1/query"
        params = {"query": query}
        
        if time:
            params["time"] = time.timestamp()
        
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                response = await client.get(url, params=params)
                response.raise_for_status()
                result = response.json()
                # Log if query returns empty result (but don't treat it as error)
                if result.get("status") == "success":
                    data = result.get("data", {})
                    results = data.get("result", [])
                    if not results:
                        # Only log as debug, not as error - empty results are normal for some metrics
                        # (e.g., pg_stat_statements if extension not enabled, replication_lag for primary nodes)
                        print(f"   [DEBUG] Prometheus query returned empty result: {query}")
                return result
            except httpx.RequestError as e:
                print(f"   [DEBUG] Prometheus request error: {e}")
                hint = ""
                if "9090" in self.base_url and ("connection" in str(e).lower() or "refused" in str(e).lower() or "failed" in str(e).lower()):
                    if "127.0.0.1" not in self.base_url and "localhost" not in self.base_url:
                        hint = " If Prometheus runs on the same host, set PROMETHEUS_URL=http://127.0.0.1:9090 in .env (see docs/PROMETHEUS_CONNECTION.md)."
                raise Exception(f"Failed to connect to Prometheus: {e}{hint}")
            except httpx.HTTPStatusError as e:
                print(f"   [DEBUG] Prometheus HTTP error: {e.response.status_code} - {e.response.text}")
                raise Exception(f"Prometheus API error: {e.response.status_code} - {e.response.text}")
    
    async def query_range(
        self, 
        query: str, 
        start: datetime, 
        end: datetime, 
        step: str = "15s"
    ) -> Dict[str, Any]:
        """Query Prometheus dengan range"""
        url = f"{self.base_url}/api/v1/query_range"
        params = {
            "query": query,
            "start": start.timestamp(),
            "end": end.timestamp(),
            "step": step
        }
        
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                # Ensure query is properly formatted
                if not query or not isinstance(query, str):
                    raise ValueError(f"Invalid query: {query}")
                
                # Log query for debugging
                print(f"[DEBUG] Prometheus query_range - query: {query[:200]}...")
                
                response = await client.get(url, params=params)
                response.raise_for_status()
                
                # Try to parse JSON response
                try:
                    result = response.json()
                    # Check if Prometheus returned an error
                    if result.get("status") == "error":
                        error_msg = result.get("error", "Unknown error")
                        error_type = result.get("errorType", "Unknown")
                        print(f"[ERROR] Prometheus query error: {error_type} - {error_msg}")
                        raise Exception(f"Prometheus query error: {error_type} - {error_msg}")
                    return result
                except ValueError as json_err:
                    # If response is not valid JSON, log the raw response
                    print(f"[ERROR] Invalid JSON response from Prometheus: {response.text[:500]}")
                    raise Exception(f"Invalid JSON response from Prometheus: {str(json_err)}")
            except httpx.RequestError as e:
                raise Exception(f"Failed to connect to Prometheus: {e}")
            except httpx.HTTPStatusError as e:
                error_text = e.response.text[:500] if e.response.text else "No error message"
                raise Exception(f"Prometheus API error: {e.response.status_code} - {error_text}")
    
    def _extract_value(self, result: Dict[str, Any]) -> Optional[float]:
        """Extract nilai dari hasil query Prometheus"""
        if result.get("status") != "success":
            return None
        
        data = result.get("data", {})
        if data.get("resultType") == "vector":
            results = data.get("result", [])
            if results:
                return float(results[0].get("value", [None, None])[1])
        elif data.get("resultType") == "scalar":
            return float(data.get("result", [None, None])[1])
        
        return None
    
    def _extract_value_from_result(self, result_item: Dict[str, Any]) -> Optional[float]:
        """Extract value from a single result item (for vector results)"""
        if isinstance(result_item, dict):
            value = result_item.get("value")
            if isinstance(value, list) and len(value) >= 2:
                try:
                    return float(value[1])
                except (ValueError, TypeError):
                    return None
        return None
    
    def _extract_series(self, result: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Extract series dari hasil query"""
        if result.get("status") != "success":
            return []
        
        data = result.get("data", {})
        results = data.get("result", [])
        
        series = []
        for item in results:
            metric = item.get("metric", {})
            values = item.get("values", [])
            if values:
                # Ambil value terakhir
                latest_value = values[-1]
                series.append({
                    "labels": metric,
                    "value": float(latest_value[1]),
                    "timestamp": latest_value[0]
                })
        return series
    
    def _extract_timeseries(self, result: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Extract full timeseries values from a Prometheus range query"""
        if result.get("status") != "success":
            return []

        data = result.get("data", {})
        results = data.get("result", [])

        timeseries = []
        for item in results:
            metric = item.get("metric", {})
            values = item.get("values", [])
            datapoints = []
            for entry in values:
                try:
                    timestamp = float(entry[0])
                    value = float(entry[1])
                    datapoints.append({
                        "timestamp": timestamp,
                        "value": value,
                    })
                except (ValueError, TypeError):
                    continue

            timeseries.append({
                "labels": metric,
                "datapoints": datapoints,
            })

        return timeseries
    
    async def get_cluster_load_metrics(self, cluster_id: str, node_ips: List[str] = None) -> Dict[str, Any]:
        """Get cluster load metrics (node exporter)"""
        metrics = {}
        
        try:
            # Try multiple filter strategies for better compatibility
            # Strategy 1: Use cluster_id label (most reliable if labels are set correctly)
            cluster_id_filter = f'{{cluster_id="{cluster_id}"}}'
            
            # Strategy 2: Use instance regex from node IPs (RE2: escape dot as [.])
            instance_filter = ""
            if node_ips and len(node_ips) > 0:
                ip_re_escaped = [ip.replace(".", "[.]") for ip in node_ips]
                instance_pattern = "|".join([f"{ip}:9100" for ip in ip_re_escaped])
                instance_filter = f'{{instance=~"{instance_pattern}"}}'
            
            # Try cluster_id filter first (more reliable)
            load1m = await self.query(f'avg(node_load1{cluster_id_filter})')
            load1m_value = self._extract_value(load1m)
            
            # Fallback to instance filter if cluster_id filter doesn't work
            if load1m_value is None and instance_filter:
                load1m = await self.query(f'avg(node_load1{instance_filter})')
                load1m_value = self._extract_value(load1m)
                # Use instance filter for remaining queries if it worked
                if load1m_value is not None:
                    cluster_id_filter = instance_filter
            
            # Use the working filter for all metrics
            working_filter = cluster_id_filter if load1m_value is not None else (instance_filter if instance_filter else cluster_id_filter)
            
            # Load average - aggregate across all nodes
            if load1m_value is None:
                load1m = await self.query(f'avg(node_load1{working_filter})')
            load5m = await self.query(f'avg(node_load5{working_filter})')
            load15m = await self.query(f'avg(node_load15{working_filter})')
            
            metrics["loadAverage1m"] = self._extract_value(load1m)
            metrics["loadAverage5m"] = self._extract_value(load5m)
            metrics["loadAverage15m"] = self._extract_value(load15m)
            
            # Memory available (GB) - aggregate across all nodes
            mem_available = await self.query(
                f'avg(node_memory_MemAvailable_bytes{working_filter}) / 1024 / 1024 / 1024'
            )
            metrics["memoryAvailable"] = self._extract_value(mem_available)
            
            # Network TX/RX (Mbps) - sum across all nodes
            network_tx_rate = await self.query(
                f'sum(rate(node_network_transmit_bytes_total{working_filter}[5m])) * 8 / 1000000'
            )
            network_rx_rate = await self.query(
                f'sum(rate(node_network_receive_bytes_total{working_filter}[5m])) * 8 / 1000000'
            )
            
            metrics["networkTX"] = self._extract_value(network_tx_rate)
            metrics["networkRX"] = self._extract_value(network_rx_rate)
            
            # Disk IOPS - sum across all nodes
            disk_read_iops = await self.query(
                f'sum(rate(node_disk_reads_completed_total{working_filter}[5m]))'
            )
            disk_write_iops = await self.query(
                f'sum(rate(node_disk_writes_completed_total{working_filter}[5m]))'
            )
            
            metrics["diskReadIOPS"] = self._extract_value(disk_read_iops)
            metrics["diskWriteIOPS"] = self._extract_value(disk_write_iops)
            
            if metrics["diskReadIOPS"] is not None and metrics["diskWriteIOPS"] is not None:
                metrics["diskTotalIOPS"] = metrics["diskReadIOPS"] + metrics["diskWriteIOPS"]
            else:
                metrics["diskTotalIOPS"] = None
            
        except Exception as e:
            # Return empty metrics jika error
            print(f"Error fetching cluster load metrics: {e}")
        
        return metrics
    
    async def get_systemd_unit_states(
        self,
        node_ips: List[str],
        unit_names: List[str],
    ) -> Dict[str, Dict[str, str]]:
        """Fetch systemd unit states for the given nodes and unit names using node_exporter"""
        if not node_ips or not unit_names:
            return {}

        jobs = ['node_exporter', 'prometheus-node-exporter']
        instance_values = [f"{ip}:9100" for ip in node_ips]
        instance_regex = "|".join(instance_values)
        job_regex = "|".join(jobs)

        # Build unit name regex; Prometheus/RE2 does not support \., use [.] for literal dot
        escaped_units = [name.replace(".", "[.]") for name in unit_names]
        unit_regex = "(" + "|".join(escaped_units) + ")"

        query = (
            f'node_systemd_unit_state{{job=~"{job_regex}",instance=~"{instance_regex}",name=~"{unit_regex}"}}'
        )

        try:
            response = await self.query(query)
        except Exception:
            return {}

        if response.get("status") != "success":
            return {}

        unit_states: Dict[str, Dict[str, str]] = {}
        results = response.get("data", {}).get("result", [])

        for item in results:
            metric = item.get("metric", {})
            value = item.get("value", [])
            if len(value) < 2:
                continue

            try:
                numeric_value = float(value[1])
            except (ValueError, TypeError):
                continue

            # The state label indicates the unit state (active, inactive, failed, etc.)
            if numeric_value != 1:
                continue

            instance = metric.get("instance")
            name = metric.get("name")
            state = metric.get("state")
            job_name = metric.get("job")

            if not instance or not name or not state:
                continue

            host = instance.split(":")[0]
            if not host:
                continue

            if host not in unit_states:
                unit_states[host] = {}

            unit_states[host][name] = {
                "state": state,
                "job": job_name,
            }

        return unit_states

    async def list_alerts(
        self,
        state: Optional[str] = "firing",
        include_silenced: bool = False,
    ) -> List[Dict[str, Any]]:
        """Return active Prometheus alerts, optionally filtered by state."""
        url = f"{self.base_url}/api/v1/alerts"
        params: Dict[str, Any] = {}

        if include_silenced:
            params["silenced"] = "true"

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                response = await client.get(url, params=params)
                response.raise_for_status()
                payload = response.json()
            except httpx.RequestError as exc:
                raise Exception(f"Failed to connect to Prometheus: {exc}") from exc
            except httpx.HTTPStatusError as exc:
                raise Exception(
                    f"Prometheus API error: {exc.response.status_code} - {exc.response.text}"
                ) from exc

        alerts = payload.get("data", {}).get("alerts", []) or []
        desired_state = (state or "").lower().strip()
        now = datetime.now(timezone.utc)

        sanitized: List[Dict[str, Any]] = []

        def _parse_datetime(value: Optional[str]) -> Optional[datetime]:
            if not value or not isinstance(value, str):
                return None
            try:
                normalized = value.replace("Z", "+00:00")
                dt = datetime.fromisoformat(normalized)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc)
            except Exception:
                return None

        for alert in alerts:
            alert_state = (alert.get("state") or "").lower()
            if desired_state and alert_state != desired_state:
                continue

            starts_at = _parse_datetime(alert.get("startsAt"))
            ends_at = _parse_datetime(alert.get("endsAt"))
            updated_at = _parse_datetime(alert.get("updatedAt"))

            annotations = alert.get("annotations") or {}
            if not isinstance(annotations, dict):
                annotations = {}
            labels = alert.get("labels") or {}
            if not isinstance(labels, dict):
                labels = {}

            sanitized.append(
                {
                    "fingerprint": str(alert.get("fingerprint") or ""),
                    "state": alert_state or "unknown",
                    "startsAt": starts_at.isoformat() if starts_at else None,
                    "endsAt": ends_at.isoformat() if ends_at else None,
                    "updatedAt": updated_at.isoformat() if updated_at else None,
                    "generatorURL": alert.get("generatorURL"),
                    "silenceURL": alert.get("silenceURL"),
                    "labels": {str(k): str(v) for k, v in labels.items()},
                    "annotations": {str(k): str(v) for k, v in annotations.items()},
                    "activeForSeconds": (
                        max(0, int((now - starts_at).total_seconds())) if starts_at else None
                    ),
                }
            )

        return sanitized
    
    async def get_postgresql_metrics(self, cluster_id: str, node_info_list: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Get PostgreSQL metrics untuk setiap instance
        
        Args:
            cluster_id: Cluster ID
            node_info_list: List of dicts with 'ip', 'port', and 'instance' keys
                Example: [{"ip": "10.10.0.210", "port": 5432, "instance": "10.10.0.210:5432"}]
        """
        instances = []
        
        for node_info in node_info_list:
            if isinstance(node_info, str):
                node_ip = node_info
                pg_port = 5432
                instance_display = node_ip
            else:
                node_ip = node_info.get("ip", "")
                pg_port_raw = node_info.get("port", 5432)
                # Ensure pg_port is an integer
                try:
                    pg_port = int(pg_port_raw) if pg_port_raw else 5432
                except (TypeError, ValueError):
                    pg_port = 5432
                instance_display = node_info.get("instance", f"{node_ip}:{pg_port}")

            instance_metrics = {
                "instance": instance_display,
                "status": "stopped",
                "tps": 0,
                "selectPerSec": 0,
                "insertPerSec": 0,
                "updatePerSec": 0,
                "deletePerSec": 0,
                "slowQueriesPerSec": 0,
                "connections": 0,
                "activeConnections": 0,
                "maxConnections": 100,  # Default, will be updated from pg_settings if available
                # None = unknown / not scraped. Never default to 0 — advisors treat 0 as critical.
                "cacheHitRatio": None,
                "uptime": 0,
                "replicationLag": 0,
            }
            
            instance_labels_to_try = (
                [
                    f'instance="{node_ip}:{port}"'
                    for port in DEFAULT_POSTGRES_EXPORTER_PORTS
                ]
                + [
                    f'instance="{node_ip}:{pg_port}"',
                    f'cluster_id="{cluster_id}",instance=~"{node_ip}:[0-9]+"',
                    f'cluster_id="{cluster_id}",port="{pg_port}"',
                ]
            )

            custom_exporter_ports: List[int] = []
            if isinstance(node_info, dict):
                raw_ports = node_info.get("exporter_ports")
                if isinstance(raw_ports, list):
                    for port in raw_ports:
                        try:
                            custom_exporter_ports.append(int(port))
                        except (TypeError, ValueError):
                            continue
            for custom_port in custom_exporter_ports:
                candidate_label = f'instance="{node_ip}:{custom_port}"'
                if candidate_label not in instance_labels_to_try:
                    instance_labels_to_try.insert(0, candidate_label)

            working_instance_label = None
            pg_up_value = 0
            print(f"   [DEBUG] Trying to find PostgreSQL metrics for {instance_display}")
            print(f"   [DEBUG] Instance labels to try: {instance_labels_to_try[:3]}... (showing first 3)")
            for instance_label in instance_labels_to_try:
                try:
                    pg_up = await self.query(f'pg_up{{{instance_label}}}')
                    pg_up_value = self._extract_value(pg_up)
                    print(f"   [DEBUG] Query pg_up{{{instance_label}}} = {pg_up_value}")
                    
                    if pg_up_value == 1:
                        working_instance_label = instance_label
                        print(f"   [DEBUG] ✅ Found working instance label: {instance_label}")
                        break
                except Exception as query_err:
                    print(f"   [DEBUG] Query failed for {instance_label}: {query_err}")
                    # Try next format
                    continue
            
            # If we found a working instance label, use it for all queries
            if working_instance_label:
                instance_label = working_instance_label
                print(f"   [DEBUG] ✅ Using working instance label: {instance_label}")
            else:
                # Fallback to standard format
                instance_label = instance_labels_to_try[0]
                print(f"   [DEBUG] ⚠️  No working instance label found, using fallback: {instance_label}")
                
                # If still no data, try a broader query to find any exporter for this IP
                try:
                    # Query all pg_up metrics for this IP to find which exporter port is active
                    print(f"   [DEBUG] Trying broader query to find any exporter for {node_ip}")
                    all_pg_up = await self.query(f'pg_up{{instance=~"{node_ip}:[0-9]+"}}')
                    if all_pg_up.get("status") == "success":
                        results = all_pg_up.get("data", {}).get("result", [])
                        if results:
                            # Use the first working instance
                            working_metric = results[0].get("metric", {})
                            working_instance = working_metric.get("instance", "")
                            if working_instance:
                                instance_label = f'instance="{working_instance}"'
                                pg_up_value = 1
                                print(f"   [DEBUG] ✅ Found exporter via broader query: {instance_label}")
                        else:
                            print(f"   [DEBUG] ⚠️  No pg_up metrics found for {node_ip} in Prometheus. "
                                  f"Postgres exporter may not be running or not scraped by Prometheus.")
                except Exception as e:
                    print(f"   [DEBUG] ⚠️  Broader query failed: {e}")
            
            try:
                # Re-check PostgreSQL status with the working instance label
                if pg_up_value != 1:
                    pg_up = await self.query(f'pg_up{{{instance_label}}}')
                    pg_up_value = self._extract_value(pg_up)
                
                # If still no data from Prometheus, try port check as fallback
                if pg_up_value != 1:
                    # Ensure pg_port is integer
                    try:
                        pg_port_int = int(pg_port) if pg_port else 5432
                    except (TypeError, ValueError):
                        pg_port_int = 5432
                    
                    print(f"   [DEBUG] pg_up_value is 0, attempting port check for {node_ip}:{pg_port_int}")
                    try:
                        import socket
                        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                        sock.settimeout(2)
                        result = sock.connect_ex((node_ip, pg_port_int))
                        sock.close()
                        print(f"   [DEBUG] Port check result for {node_ip}:{pg_port_int} = {result} (0=open, non-zero=closed/error)")
                        if result == 0:
                            # Port is open, PostgreSQL is likely running
                            pg_up_value = 1
                            print(f"   ✅ PostgreSQL port {pg_port_int} is open on {node_ip}, marking as running (Prometheus unavailable)")
                        else:
                            print(f"   ⚠️  PostgreSQL port {pg_port_int} is closed on {node_ip} (connect_ex returned {result})")
                    except Exception as port_check_error:
                        print(f"   ⚠️  Could not check PostgreSQL port {node_ip}:{pg_port_int}: {port_check_error}")
                        import traceback
                        traceback.print_exc()
                
                if pg_up_value == 1:
                    instance_metrics["status"] = "running"
                    from app.services.recording_queries import pg_instance_label_queries
                    rq = pg_instance_label_queries(instance_label)

                    # TPS (Transactions per second) — prefer dbone:pg:qps recording rule
                    tps = await self.query(rq["tps"])
                    instance_metrics["tps"] = round(self._extract_value(tps) or 0, 2)
                    
                    # SELECT/s
                    select_rate = await self.query(
                        f'sum(rate(pg_stat_database_tup_fetched{{{instance_label}}}[5m]))'
                    )
                    instance_metrics["selectPerSec"] = round(self._extract_value(select_rate) or 0, 2)
                    
                    # INSERT/s
                    insert_rate = await self.query(
                        f'sum(rate(pg_stat_database_tup_inserted{{{instance_label}}}[5m]))'
                    )
                    instance_metrics["insertPerSec"] = round(self._extract_value(insert_rate) or 0, 2)
                    
                    # UPDATE/s
                    update_rate = await self.query(
                        f'sum(rate(pg_stat_database_tup_updated{{{instance_label}}}[5m]))'
                    )
                    instance_metrics["updatePerSec"] = round(self._extract_value(update_rate) or 0, 2)
                    
                    # DELETE/s
                    delete_rate = await self.query(
                        f'sum(rate(pg_stat_database_tup_deleted{{{instance_label}}}[5m]))'
                    )
                    instance_metrics["deletePerSec"] = round(self._extract_value(delete_rate) or 0, 2)
                    
                    # Slow queries (queries > 1s)
                    # Note: This metric requires pg_stat_statements extension to be enabled
                    try:
                        slow_queries = await self.query(
                            f'sum(rate(pg_stat_statements_mean_exec_time{{{instance_label}}}[5m])) > 1'
                        )
                        instance_metrics["slowQueriesPerSec"] = round(self._extract_value(slow_queries) or 0, 2)
                    except Exception:
                        # pg_stat_statements may not be enabled, use default
                        instance_metrics["slowQueriesPerSec"] = 0
                    
                    # Connections — prefer dbone:pg:connections
                    connections = await self.query(rq["connections"])
                    instance_metrics["connections"] = int(self._extract_value(connections) or 0)
                    
                    # Active connections
                    active_connections = await self.query(rq["active_connections"])
                    instance_metrics["activeConnections"] = int(self._extract_value(active_connections) or 0)
                    
                    # Max connections (from pg_settings)
                    # postgres_exporter uses: pg_settings{setting="max_connections",instance="..."}
                    instance_label_clean = instance_label.replace("{", "").replace("}", "")
                    max_connections = await self.query(
                        f'pg_settings{{setting="max_connections",{instance_label_clean}}}'
                    )
                    max_conn_value = self._extract_value(max_connections)
                    if not max_conn_value:
                        # Try alternative metric name (some exporters use this)
                        max_connections_alt = await self.query(
                            f'pg_settings_max_connections{{{instance_label}}}'
                        )
                        max_conn_value = self._extract_value(max_connections_alt)
                    if max_conn_value:
                        instance_metrics["maxConnections"] = int(max_conn_value)
                    
                    # Cache hit ratio (0–1) — prefer dbone:pg:cache_hit_ratio
                    # Do not coerce missing scrapes to 0 (that creates false "0% cache hit" advisors).
                    cache_hit = await self.query(rq["cache_hit_ratio"])
                    cache_hit_value = self._extract_value(cache_hit)
                    if cache_hit_value is not None:
                        try:
                            cache_hit_value = float(cache_hit_value)
                            if cache_hit_value > 1.5:  # percent scale from some recording rules
                                cache_hit_value = cache_hit_value / 100.0
                            instance_metrics["cacheHitRatio"] = round(min(max(cache_hit_value, 0.0), 1.0), 4)
                        except (TypeError, ValueError):
                            instance_metrics["cacheHitRatio"] = None
                    else:
                        instance_metrics["cacheHitRatio"] = None
                    
                    # Uptime (seconds)
                    # Note: pg_postmaster_start_time may not be available in all exporters
                    try:
                        uptime = await self.query(f'pg_postmaster_start_time{{{instance_label}}}')
                        uptime_value = self._extract_value(uptime)
                        if uptime_value:
                            # Calculate uptime from start time
                            import time
                            current_time = time.time()
                            instance_metrics["uptime"] = int(current_time - uptime_value) if uptime_value else 0
                        else:
                            instance_metrics["uptime"] = 0
                    except Exception:
                        # Metric not available, use default
                        instance_metrics["uptime"] = 0
                    
                    # Replication lag — prefer dbone:pg:replication_lag_seconds
                    try:
                        replication_lag = await self.query(rq["replication_lag"])
                        instance_metrics["replicationLag"] = round(self._extract_value(replication_lag) or 0, 2)
                    except Exception:
                        instance_metrics["replicationLag"] = 0
                    
                    # Check for warning conditions: instance is running but has problematic metrics
                    # 1. Cache hit ratio = 0% is suspicious (should be > 0% for a running instance with activity)
                    # 2. All activity metrics are 0 AND connections = 0 AND uptime > 5 minutes (could indicate metrics collection issue)
                    # Note: For newly started instances or replicas in recovery, it's normal to have 0 activity initially
                    cache_hit_ratio = instance_metrics.get("cacheHitRatio")
                    connections = instance_metrics.get("connections", 0)
                    tps = instance_metrics.get("tps", 0)
                    select_per_sec = instance_metrics.get("selectPerSec", 0)
                    uptime = instance_metrics.get("uptime", 0)
                    has_no_activity = (tps == 0 and select_per_sec == 0 and connections == 0)
                    
                    # Only mark as warning if:
                    # - Cache hit ratio is explicitly 0 AND instance has activity (real issue)
                    # - OR all metrics are 0 AND uptime > 5 minutes (metrics collection problem)
                    # Missing cacheHitRatio (None) must not be treated as 0%.
                    if uptime > 300:  # 5 minutes
                        if (
                            cache_hit_ratio is not None
                            and float(cache_hit_ratio) == 0
                            and (tps > 0 or select_per_sec > 0 or connections > 0)
                        ):
                            instance_metrics["status"] = "warning"
                        elif has_no_activity and connections == 0:
                            instance_metrics["status"] = "warning"
                else:
                    # pg_up_value is 0, but try port check as final fallback
                    # Ensure pg_port is integer
                    try:
                        pg_port_int = int(pg_port) if pg_port else 5432
                    except (TypeError, ValueError):
                        pg_port_int = 5432
                    
                    try:
                        import socket
                        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                        sock.settimeout(2)
                        result = sock.connect_ex((node_ip, pg_port_int))
                        sock.close()
                        if result == 0:
                            # Port is open, PostgreSQL is likely running even though Prometheus has no data
                            instance_metrics["status"] = "running"
                            print(f"   ✅ PostgreSQL port {pg_port_int} is open on {node_ip}, marking as running (no Prometheus data)")
                        else:
                            instance_metrics["status"] = "stopped"
                            print(f"   ⚠️  PostgreSQL port {pg_port_int} is closed on {node_ip} (connect_ex returned {result})")
                    except Exception as port_err:
                        print(f"   ⚠️  Port check failed for {node_ip}:{pg_port_int}: {port_err}")
                        instance_metrics["status"] = "stopped"
                    
            except Exception as e:
                error_msg = str(e).lower()
                # Ensure pg_port is integer before port check
                try:
                    pg_port_int = int(pg_port) if pg_port else 5432
                except (TypeError, ValueError):
                    pg_port_int = 5432
                
                # If Prometheus is not available, try to determine status by checking PostgreSQL port
                if "connection" in error_msg or "refused" in error_msg or "timeout" in error_msg:
                    print(f"⚠️  Prometheus not available for {instance_display}: {e}")
                    print(f"   Trying to determine status by checking PostgreSQL port...")
                    # Try to connect to PostgreSQL port to verify if it's running
                    try:
                        import socket
                        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                        sock.settimeout(2)
                        result = sock.connect_ex((node_ip, pg_port_int))
                        sock.close()
                        if result == 0:
                            # Port is open, PostgreSQL is likely running
                            instance_metrics["status"] = "running"
                            print(f"   ✅ PostgreSQL port {pg_port_int} is open on {node_ip}, marking as running")
                        else:
                            # Port is closed, PostgreSQL is likely stopped
                            instance_metrics["status"] = "stopped"
                            print(f"   ❌ PostgreSQL port {pg_port_int} is closed on {node_ip}, marking as stopped")
                    except Exception as port_check_error:
                        print(f"   ⚠️  Could not check PostgreSQL port {node_ip}:{pg_port_int}: {port_check_error}")
                        import traceback
                        traceback.print_exc()
                        instance_metrics["status"] = "stopped"
                else:
                    print(f"Error fetching PostgreSQL metrics for {instance_display}: {e}")
                    # Try to check PostgreSQL port as fallback
                    try:
                        import socket
                        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                        sock.settimeout(2)
                        result = sock.connect_ex((node_ip, pg_port_int))
                        sock.close()
                        if result == 0:
                            instance_metrics["status"] = "running"
                        else:
                            instance_metrics["status"] = "stopped"
                    except Exception as port_err:
                        print(f"   ⚠️  Port check fallback failed for {node_ip}:{pg_port_int}: {port_err}")
                        instance_metrics["status"] = "stopped"
            
            instances.append(instance_metrics)
        
        return instances
    
    def _instance_matches_node(self, instance: str, node_ip: str) -> bool:
        """True if Prometheus instance label refers to this node (by IP)."""
        if not instance or not node_ip:
            return False
        if instance == node_ip or instance.startswith(node_ip + ":"):
            return True
        if ":" in instance and instance.split(":")[0] == node_ip:
            return True
        return False

    async def _discover_mysql_instances(self, cluster_id: str) -> Dict[str, str]:
        """Discover actual mysql_up instance labels from Prometheus (so we use real port, not stale labels)."""
        out: Dict[str, str] = {}
        for query in (
            f'mysql_up{{cluster_id="{cluster_id}"}}' if cluster_id else None,
            "mysql_up",
        ):
            if not query:
                continue
            try:
                r = await self.query(query)
                if r.get("status") != "success":
                    continue
                for item in (r.get("data") or {}).get("result") or []:
                    inst = (item.get("metric") or {}).get("instance", "")
                    if not inst:
                        continue
                    node_ip = inst.split(":")[0] if ":" in inst else inst
                    if self._extract_value(item) == 1 and node_ip not in out:
                        out[node_ip] = f'instance="{inst}"'
            except Exception:
                continue
        return out

    async def get_mysql_metrics(self, cluster_id: str, node_info_list: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Get MySQL metrics for each instance (nodes + Prom queries in parallel)."""
        DEFAULT_MYSQL_EXPORTER_PORTS = (9104, 9105)
        discovered = await self._discover_mysql_instances(cluster_id)
        if not node_info_list:
            return []
        return list(
            await asyncio.gather(
                *[
                    self._get_mysql_metrics_for_node(
                        cluster_id, node_info, discovered, DEFAULT_MYSQL_EXPORTER_PORTS
                    )
                    for node_info in node_info_list
                ]
            )
        )

    async def _get_mysql_metrics_for_node(
        self,
        cluster_id: str,
        node_info,
        discovered: Dict[str, str],
        exporter_ports: tuple,
    ) -> Dict[str, Any]:
        if isinstance(node_info, str):
            node_ip = node_info
            mysql_port = 3306
            instance_display = node_ip
        else:
            node_ip = node_info.get("ip", "")
            mysql_port_raw = node_info.get("port", 3306)
            try:
                mysql_port = int(mysql_port_raw) if mysql_port_raw else 3306
            except (TypeError, ValueError):
                mysql_port = 3306
            instance_display = node_info.get("instance", f"{node_ip}:{mysql_port}")

        instance_metrics: Dict[str, Any] = {
            "instance": instance_display,
            "status": "stopped",
            "tps": 0,
            "selectPerSec": 0,
            "insertPerSec": 0,
            "updatePerSec": 0,
            "deletePerSec": 0,
            "slowQueriesPerSec": 0,
            "connections": 0,
            "activeConnections": 0,
            "maxConnections": 100,
            # None = unknown / not scraped. Never default to 0 — advisors treat 0 as critical.
            "cacheHitRatio": None,
            "uptime": 0,
            "replicationLag": 0,
        }

        ip_re = node_ip.replace(".", "[.]")
        instance_labels_to_try: List[str] = []
        if discovered.get(node_ip):
            instance_labels_to_try.append(discovered[node_ip])
        instance_labels_to_try.extend([
            f'instance="{node_ip}:9104"',
            f'instance=~"{ip_re}:[0-9]+"',
            f'cluster_id="{cluster_id}",instance=~"{ip_re}:[0-9]+"',
        ])
        for port in exporter_ports:
            if port != 9104:
                instance_labels_to_try.append(f'instance="{node_ip}:{port}"')

        if isinstance(node_info, dict):
            raw_ports = node_info.get("exporter_ports")
            if isinstance(raw_ports, list):
                for port in raw_ports:
                    try:
                        candidate_label = f'instance="{node_ip}:{int(port)}"'
                    except (TypeError, ValueError):
                        continue
                    if candidate_label not in instance_labels_to_try:
                        instance_labels_to_try.append(candidate_label)

        working_instance_label = None
        for instance_label in instance_labels_to_try:
            try:
                mysql_up = await self.query(f'mysql_up{{{instance_label}}}')
                if self._extract_value(mysql_up) == 1:
                    working_instance_label = instance_label
                    break
            except Exception:
                continue

        if working_instance_label:
            instance_label = working_instance_label
            instance_metrics["status"] = "running"
            try:
                metric_specs = [
                    ("tps", f'sum(rate(mysql_global_status_commands_total{{command=~"commit|rollback",{instance_label}}}[5m]))'),
                    ("selectPerSec", f'rate(mysql_global_status_commands_total{{command="select",{instance_label}}}[5m])'),
                    ("insertPerSec", f'rate(mysql_global_status_commands_total{{command="insert",{instance_label}}}[5m])'),
                    ("updatePerSec", f'rate(mysql_global_status_commands_total{{command="update",{instance_label}}}[5m])'),
                    ("deletePerSec", f'rate(mysql_global_status_commands_total{{command="delete",{instance_label}}}[5m])'),
                    ("slowQueriesPerSec", f'rate(mysql_global_status_slow_queries{{{instance_label}}}[5m])'),
                    ("connections", f'mysql_global_status_threads_connected{{{instance_label}}}'),
                    ("activeConnections", f'mysql_global_status_threads_running{{{instance_label}}}'),
                    ("maxConnections", f'mysql_global_variables_max_connections{{{instance_label}}}'),
                    ("buffer_pool_reads", f'mysql_global_status_innodb_buffer_pool_reads{{{instance_label}}}'),
                    ("buffer_pool_read_requests", f'mysql_global_status_innodb_buffer_pool_read_requests{{{instance_label}}}'),
                    ("uptime", f'mysql_global_status_uptime{{{instance_label}}}'),
                    ("replicationLag", f'mysql_slave_status_seconds_behind_master{{{instance_label}}}'),
                ]

                async def _safe_query(key: str, promql: str):
                    try:
                        return key, self._extract_value(await self.query(promql))
                    except Exception:
                        return key, None

                results = await asyncio.gather(*[_safe_query(k, q) for k, q in metric_specs])
                values = {k: v for k, v in results}

                for key in ("tps", "selectPerSec", "insertPerSec", "updatePerSec", "deletePerSec", "slowQueriesPerSec"):
                    instance_metrics[key] = round(values.get(key) or 0, 2)

                instance_metrics["connections"] = int(values.get("connections") or 0)
                instance_metrics["activeConnections"] = int(values.get("activeConnections") or 0)
                if values.get("maxConnections"):
                    instance_metrics["maxConnections"] = int(values["maxConnections"])

                reads = values.get("buffer_pool_reads") or 0
                read_requests = values.get("buffer_pool_read_requests") or 0
                if read_requests > 0:
                    instance_metrics["cacheHitRatio"] = round((1 - (reads / read_requests)) * 100, 2)
                else:
                    instance_metrics["cacheHitRatio"] = None

                if values.get("uptime"):
                    instance_metrics["uptime"] = int(values["uptime"])
                if values.get("replicationLag") is not None:
                    instance_metrics["replicationLag"] = round(values["replicationLag"], 2)
            except Exception as e:
                print(f"Error fetching MySQL metrics for {instance_display}: {e}")
        else:
            try:
                mysql_port_int = int(mysql_port) if mysql_port else 3306
            except (TypeError, ValueError):
                mysql_port_int = 3306

            def _port_open() -> bool:
                try:
                    import socket
                    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    sock.settimeout(2)
                    result = sock.connect_ex((node_ip, mysql_port_int))
                    sock.close()
                    return result == 0
                except Exception:
                    return False

            instance_metrics["status"] = "running" if await asyncio.to_thread(_port_open) else "stopped"

        return instance_metrics

    # ------------------------------------------------------------------
    # Synchronous helpers for use from blocking contexts (e.g. AI routes)
    # ------------------------------------------------------------------

    def get_cluster_load_metrics_sync(
        self, cluster_id: str, node_ips: List[str] | None = None
    ) -> Dict[str, Any]:
        """
        Synchronous wrapper around get_cluster_load_metrics.

        Safe to call from standard (blocking) FastAPI endpoints which run in
        a threadpool and do not have an active asyncio event loop.
        """
        import asyncio

        return asyncio.run(self.get_cluster_load_metrics(cluster_id, node_ips or []))

    def get_postgresql_metrics_sync(
        self, cluster_id: str, node_info_list: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        Synchronous wrapper around get_postgresql_metrics.

        Used by components that run in a blocking context (e.g. advisor/AI
        helpers) to avoid having to manage an event loop directly.
        """
        import asyncio

        return asyncio.run(self.get_postgresql_metrics(cluster_id, node_info_list))
    
    def query_sync(self, query: str, time: Optional[datetime] = None) -> Dict[str, Any]:
        """
        Synchronous wrapper around query().
        
        Safe to call from both async and sync contexts.
        If called from an async context (event loop running), runs in a separate thread.
        If called from a sync context, creates a new event loop.
        """
        import asyncio
        import concurrent.futures
        
        try:
            # Try to get the current event loop
            loop = asyncio.get_event_loop()
            if loop.is_running():
                # We're in an async context with a running loop
                # Run the async query in a separate thread with its own event loop
                def run_in_thread():
                    return asyncio.run(self.query(query, time))
                
                with concurrent.futures.ThreadPoolExecutor() as executor:
                    future = executor.submit(run_in_thread)
                    return future.result(timeout=30)  # 30 second timeout
            else:
                # Event loop exists but not running, we can use run_until_complete
                return loop.run_until_complete(self.query(query, time))
        except RuntimeError:
            # No event loop exists, safe to use asyncio.run
            return asyncio.run(self.query(query, time))
    
    async def _discover_node_exporter_instance(self, node_ip: str) -> Optional[str]:
        """Discover actual node_exporter instance label from Prometheus (e.g. ip:9100 or hostname:9100)."""
        try:
            r = await self.query(f'up{{job=~"node_exporter|prometheus-node-exporter"}}')
            if r.get("status") != "success":
                return None
            for item in (r.get("data") or {}).get("result") or []:
                inst = (item.get("metric") or {}).get("instance", "")
                if not inst or self._extract_value(item) != 1:
                    continue
                if inst == node_ip or inst.startswith(node_ip + ":") or (":" in inst and inst.split(":")[0] == node_ip):
                    return f'instance="{inst}"'
        except Exception:
            pass
        return None

    async def get_node_metrics(
        self,
        node_ip: str,
        engine: Optional[str] = None,
        db_port: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get node-level metrics (CPU, memory, disk) for a specific node.
        engine/db_port are used for port-check fallback when Prometheus is unreachable (e.g. ClickHouse=8123, MySQL=3306, PostgreSQL=5432).
        """
        # Prefer instance discovered from Prometheus; then exact ip:9100, then regex (RE2: [.] for dot)
        discovered_label = await self._discover_node_exporter_instance(node_ip)
        instance_exact = discovered_label or f'instance="{node_ip}:9100"'
        ip_re = node_ip.replace(".", "[.]")
        instance_regex = f'instance=~"{ip_re}:9100"'
        metrics: Dict[str, Any] = {
            "cpuUsage": None,
            "memoryUsage": None,
            "diskUsage": None,
            "memoryTotal": None,
            "memoryUsed": None,
            "diskTotal": None,
            "diskUsed": None,
            "cpuCores": None,
            "cpuModel": None,
            "osPrettyName": None,
            "kernelRelease": None,
            "loadAverage": None,
            "uptime": None,
            # Network metrics
            "networkRxBytes": None,
            "networkTxBytes": None,
            "networkRxPackets": None,
            "networkTxPackets": None,
            "networkRxErrors": None,
            "networkTxErrors": None,
            "networkRxDrops": None,
            "networkTxDrops": None,
            # Disk I/O metrics
            "diskReadBytes": None,
            "diskWriteBytes": None,
            "diskReadIOPS": None,
            "diskWriteIOPS": None,
            "diskReadTime": None,
            "diskWriteTime": None,
            # Swap metrics
            "swapTotal": None,
            "swapUsed": None,
            "swapFree": None,
            "swapUsage": None,
            # File descriptors
            "fileDescriptorsOpen": None,
            "fileDescriptorsMax": None,
            "fileDescriptorsUsage": None,
            "hasData": False,
            "status": "unknown",
        }
        
        try:
            data_collected = False
            
            # CPU usage (1 - idle) - try exact match first, then regex
            cpu_idle = await self.query(f'avg(rate(node_cpu_seconds_total{{mode="idle",{instance_exact}}}[5m]))')
            cpu_idle_value = self._extract_value(cpu_idle)
            if cpu_idle_value is None:
                # Fallback to regex match
                cpu_idle = await self.query(f'avg(rate(node_cpu_seconds_total{{mode="idle",{instance_regex}}}[5m]))')
                cpu_idle_value = self._extract_value(cpu_idle)
            
            if cpu_idle_value is not None:
                metrics["cpuUsage"] = round(max(0.0, min(1.0, 1 - cpu_idle_value)) * 100, 1)
                data_collected = True
            
            # CPU cores count
            cpu_count = await self.query(f'count(node_cpu_seconds_total{{mode="idle",{instance_exact}}})')
            cpu_count_value = self._extract_value(cpu_count)
            if cpu_count_value is None:
                cpu_count = await self.query(f'count(node_cpu_seconds_total{{mode="idle",{instance_regex}}})')
                cpu_count_value = self._extract_value(cpu_count)
            if cpu_count_value is not None:
                metrics["cpuCores"] = int(cpu_count_value)
            
            # CPU model/info
            cpu_info = await self.query(f'node_cpu_info{{{instance_exact}}}')
            if not cpu_info or not isinstance(cpu_info, dict) or "data" not in cpu_info:
                cpu_info = await self.query(f'node_cpu_info{{{instance_regex}}}')
            if cpu_info and isinstance(cpu_info, dict) and "data" in cpu_info:
                result = cpu_info["data"].get("result", [])
                if result and len(result) > 0:
                    # Get CPU model from first result
                    model = result[0].get("metric", {}).get("model_name", "")
                    if model:
                        metrics["cpuModel"] = model

            # OS from node_exporter: /etc/os-release via node_os_info; fallback node_uname_info (kernel)
            os_info = await self.query(f"node_os_info{{{instance_exact}}}")
            if not os_info or not isinstance(os_info, dict) or not (os_info.get("data") or {}).get("result"):
                os_info = await self.query(f"node_os_info{{{instance_regex}}}")
            if os_info and isinstance(os_info, dict):
                os_results = (os_info.get("data") or {}).get("result") or []
                if os_results:
                    om = os_results[0].get("metric") or {}
                    pretty = (om.get("pretty_name") or "").strip()
                    name = (om.get("name") or "").strip()
                    version_id = (om.get("version_id") or "").strip()
                    version = (om.get("version") or "").strip()
                    if pretty:
                        metrics["osPrettyName"] = pretty
                    elif name:
                        if version_id:
                            metrics["osPrettyName"] = f"{name} {version_id}".strip()
                        elif version:
                            metrics["osPrettyName"] = f"{name} ({version})".strip()
                        else:
                            metrics["osPrettyName"] = name
            if not metrics.get("osPrettyName"):
                uname = await self.query(f"node_uname_info{{{instance_exact}}}")
                if not uname or not isinstance(uname, dict) or not (uname.get("data") or {}).get("result"):
                    uname = await self.query(f"node_uname_info{{{instance_regex}}}")
                if uname and isinstance(uname, dict):
                    ur = (uname.get("data") or {}).get("result") or []
                    if ur:
                        um = ur[0].get("metric") or {}
                        sysname = (um.get("sysname") or "Linux").strip()
                        release = (um.get("release") or "").strip()
                        if release:
                            metrics["kernelRelease"] = release
                            metrics["osPrettyName"] = f"{sysname} (kernel {release})"
                        else:
                            metrics["osPrettyName"] = sysname
            
            # Memory usage percentage - try exact match first, then regex
            mem_total = await self.query(f'node_memory_MemTotal_bytes{{{instance_exact}}}')
            mem_total_value = self._extract_value(mem_total)
            if mem_total_value is None:
                mem_total = await self.query(f'node_memory_MemTotal_bytes{{{instance_regex}}}')
                mem_total_value = self._extract_value(mem_total)
            
            mem_available = await self.query(f'node_memory_MemAvailable_bytes{{{instance_exact}}}')
            mem_available_value = self._extract_value(mem_available)
            if mem_available_value is None:
                mem_available = await self.query(f'node_memory_MemAvailable_bytes{{{instance_regex}}}')
                mem_available_value = self._extract_value(mem_available)
            
            if mem_total_value and mem_total_value > 0:
                metrics["memoryTotal"] = int(mem_total_value)
                if mem_available_value is not None:
                    memory_used = mem_total_value - mem_available_value
                    metrics["memoryUsed"] = int(memory_used)
                    memory_usage = (memory_used / mem_total_value) * 100
                    metrics["memoryUsage"] = round(max(0.0, min(memory_usage, 100.0)), 1)
                    data_collected = True
            
            # Disk usage percentage (for root filesystem) - try exact match first, then regex
            disk_total = await self.query(
                f'sum(node_filesystem_size_bytes{{mountpoint="/",fstype!="rootfs",{instance_exact}}})'
            )
            disk_total_value = self._extract_value(disk_total)
            if disk_total_value is None:
                disk_total = await self.query(
                    f'sum(node_filesystem_size_bytes{{mountpoint="/",fstype!="rootfs",{instance_regex}}})'
                )
                disk_total_value = self._extract_value(disk_total)
            
            disk_free = await self.query(
                f'sum(node_filesystem_free_bytes{{mountpoint="/",fstype!="rootfs",{instance_exact}}})'
            )
            disk_free_value = self._extract_value(disk_free)
            if disk_free_value is None:
                disk_free = await self.query(
                    f'sum(node_filesystem_free_bytes{{mountpoint="/",fstype!="rootfs",{instance_regex}}})'
                )
                disk_free_value = self._extract_value(disk_free)
            
            if disk_total_value and disk_total_value > 0:
                metrics["diskTotal"] = int(disk_total_value)
                if disk_free_value is not None:
                    disk_used = disk_total_value - disk_free_value
                    metrics["diskUsed"] = int(disk_used)
                    disk_usage = (disk_used / disk_total_value) * 100
                    metrics["diskUsage"] = round(max(0.0, min(disk_usage, 100.0)), 1)
                    data_collected = True
            
            # Load average (1m, 5m, 15m)
            load1 = await self.query(f'node_load1{{{instance_exact}}}')
            load1_value = self._extract_value(load1)
            if load1_value is None:
                load1 = await self.query(f'node_load1{{{instance_regex}}}')
                load1_value = self._extract_value(load1)
            
            load5 = await self.query(f'node_load5{{{instance_exact}}}')
            load5_value = self._extract_value(load5)
            if load5_value is None:
                load5 = await self.query(f'node_load5{{{instance_regex}}}')
                load5_value = self._extract_value(load5)
            
            load15 = await self.query(f'node_load15{{{instance_exact}}}')
            load15_value = self._extract_value(load15)
            if load15_value is None:
                load15 = await self.query(f'node_load15{{{instance_regex}}}')
                load15_value = self._extract_value(load15)
            
            if load1_value is not None or load5_value is not None or load15_value is not None:
                metrics["loadAverage"] = [
                    round(load1_value, 2) if load1_value is not None else None,
                    round(load5_value, 2) if load5_value is not None else None,
                    round(load15_value, 2) if load15_value is not None else None,
                ]
            
            # Uptime (from boot time)
            boot_time = await self.query(f'node_boot_time_seconds{{{instance_exact}}}')
            boot_time_value = self._extract_value(boot_time)
            if boot_time_value is None:
                boot_time = await self.query(f'node_boot_time_seconds{{{instance_regex}}}')
                boot_time_value = self._extract_value(boot_time)
            
            if boot_time_value is not None:
                import time
                current_time = time.time()
                uptime_seconds = int(current_time - boot_time_value)
                metrics["uptime"] = uptime_seconds
            
            # Network I/O metrics (bytes per second)
            network_rx_bytes = await self.query(f'sum(rate(node_network_receive_bytes_total{{{instance_exact}}}[5m]))')
            network_rx_bytes_value = self._extract_value(network_rx_bytes)
            if network_rx_bytes_value is None:
                network_rx_bytes = await self.query(f'sum(rate(node_network_receive_bytes_total{{{instance_regex}}}[5m]))')
                network_rx_bytes_value = self._extract_value(network_rx_bytes)
            if network_rx_bytes_value is not None:
                metrics["networkRxBytes"] = int(network_rx_bytes_value)
            
            network_tx_bytes = await self.query(f'sum(rate(node_network_transmit_bytes_total{{{instance_exact}}}[5m]))')
            network_tx_bytes_value = self._extract_value(network_tx_bytes)
            if network_tx_bytes_value is None:
                network_tx_bytes = await self.query(f'sum(rate(node_network_transmit_bytes_total{{{instance_regex}}}[5m]))')
                network_tx_bytes_value = self._extract_value(network_tx_bytes)
            if network_tx_bytes_value is not None:
                metrics["networkTxBytes"] = int(network_tx_bytes_value)
            
            # Network packets
            network_rx_packets = await self.query(f'sum(rate(node_network_receive_packets_total{{{instance_exact}}}[5m]))')
            network_rx_packets_value = self._extract_value(network_rx_packets)
            if network_rx_packets_value is None:
                network_rx_packets = await self.query(f'sum(rate(node_network_receive_packets_total{{{instance_regex}}}[5m]))')
                network_rx_packets_value = self._extract_value(network_rx_packets)
            if network_rx_packets_value is not None:
                metrics["networkRxPackets"] = int(network_rx_packets_value)
            
            network_tx_packets = await self.query(f'sum(rate(node_network_transmit_packets_total{{{instance_exact}}}[5m]))')
            network_tx_packets_value = self._extract_value(network_tx_packets)
            if network_tx_packets_value is None:
                network_tx_packets = await self.query(f'sum(rate(node_network_transmit_packets_total{{{instance_regex}}}[5m]))')
                network_tx_packets_value = self._extract_value(network_tx_packets)
            if network_tx_packets_value is not None:
                metrics["networkTxPackets"] = int(network_tx_packets_value)
            
            # Network errors and drops
            network_rx_errors = await self.query(f'sum(rate(node_network_receive_errs_total{{{instance_exact}}}[5m]))')
            network_rx_errors_value = self._extract_value(network_rx_errors)
            if network_rx_errors_value is None:
                network_rx_errors = await self.query(f'sum(rate(node_network_receive_errs_total{{{instance_regex}}}[5m]))')
                network_rx_errors_value = self._extract_value(network_rx_errors)
            if network_rx_errors_value is not None:
                metrics["networkRxErrors"] = round(network_rx_errors_value, 2)
            
            network_tx_errors = await self.query(f'sum(rate(node_network_transmit_errs_total{{{instance_exact}}}[5m]))')
            network_tx_errors_value = self._extract_value(network_tx_errors)
            if network_tx_errors_value is None:
                network_tx_errors = await self.query(f'sum(rate(node_network_transmit_errs_total{{{instance_regex}}}[5m]))')
                network_tx_errors_value = self._extract_value(network_tx_errors)
            if network_tx_errors_value is not None:
                metrics["networkTxErrors"] = round(network_tx_errors_value, 2)
            
            network_rx_drops = await self.query(f'sum(rate(node_network_receive_drop_total{{{instance_exact}}}[5m]))')
            network_rx_drops_value = self._extract_value(network_rx_drops)
            if network_rx_drops_value is None:
                network_rx_drops = await self.query(f'sum(rate(node_network_receive_drop_total{{{instance_regex}}}[5m]))')
                network_rx_drops_value = self._extract_value(network_rx_drops)
            if network_rx_drops_value is not None:
                metrics["networkRxDrops"] = round(network_rx_drops_value, 2)
            
            network_tx_drops = await self.query(f'sum(rate(node_network_transmit_drop_total{{{instance_exact}}}[5m]))')
            network_tx_drops_value = self._extract_value(network_tx_drops)
            if network_tx_drops_value is None:
                network_tx_drops = await self.query(f'sum(rate(node_network_transmit_drop_total{{{instance_regex}}}[5m]))')
                network_tx_drops_value = self._extract_value(network_tx_drops)
            if network_tx_drops_value is not None:
                metrics["networkTxDrops"] = round(network_tx_drops_value, 2)
            
            # Disk I/O metrics
            disk_read_bytes = await self.query(f'sum(rate(node_disk_read_bytes_total{{{instance_exact}}}[5m]))')
            disk_read_bytes_value = self._extract_value(disk_read_bytes)
            if disk_read_bytes_value is None:
                disk_read_bytes = await self.query(f'sum(rate(node_disk_read_bytes_total{{{instance_regex}}}[5m]))')
                disk_read_bytes_value = self._extract_value(disk_read_bytes)
            if disk_read_bytes_value is not None:
                metrics["diskReadBytes"] = int(disk_read_bytes_value)
            
            disk_write_bytes = await self.query(f'sum(rate(node_disk_written_bytes_total{{{instance_exact}}}[5m]))')
            disk_write_bytes_value = self._extract_value(disk_write_bytes)
            if disk_write_bytes_value is None:
                disk_write_bytes = await self.query(f'sum(rate(node_disk_written_bytes_total{{{instance_regex}}}[5m]))')
                disk_write_bytes_value = self._extract_value(disk_write_bytes)
            if disk_write_bytes_value is not None:
                metrics["diskWriteBytes"] = int(disk_write_bytes_value)
            
            # Disk IOPS
            disk_read_iops = await self.query(f'sum(rate(node_disk_reads_completed_total{{{instance_exact}}}[5m]))')
            disk_read_iops_value = self._extract_value(disk_read_iops)
            if disk_read_iops_value is None:
                disk_read_iops = await self.query(f'sum(rate(node_disk_reads_completed_total{{{instance_regex}}}[5m]))')
                disk_read_iops_value = self._extract_value(disk_read_iops)
            if disk_read_iops_value is not None:
                metrics["diskReadIOPS"] = round(disk_read_iops_value, 2)
            
            disk_write_iops = await self.query(f'sum(rate(node_disk_writes_completed_total{{{instance_exact}}}[5m]))')
            disk_write_iops_value = self._extract_value(disk_write_iops)
            if disk_write_iops_value is None:
                disk_write_iops = await self.query(f'sum(rate(node_disk_writes_completed_total{{{instance_regex}}}[5m]))')
                disk_write_iops_value = self._extract_value(disk_write_iops)
            if disk_write_iops_value is not None:
                metrics["diskWriteIOPS"] = round(disk_write_iops_value, 2)
            
            # Disk read/write time (ms)
            disk_read_time = await self.query(f'avg(rate(node_disk_read_time_seconds_total{{{instance_exact}}}[5m])) * 1000')
            disk_read_time_value = self._extract_value(disk_read_time)
            if disk_read_time_value is None:
                disk_read_time = await self.query(f'avg(rate(node_disk_read_time_seconds_total{{{instance_regex}}}[5m])) * 1000')
                disk_read_time_value = self._extract_value(disk_read_time)
            if disk_read_time_value is not None:
                metrics["diskReadTime"] = round(disk_read_time_value, 2)
            
            disk_write_time = await self.query(f'avg(rate(node_disk_write_time_seconds_total{{{instance_exact}}}[5m])) * 1000')
            disk_write_time_value = self._extract_value(disk_write_time)
            if disk_write_time_value is None:
                disk_write_time = await self.query(f'avg(rate(node_disk_write_time_seconds_total{{{instance_regex}}}[5m])) * 1000')
                disk_write_time_value = self._extract_value(disk_write_time)
            if disk_write_time_value is not None:
                metrics["diskWriteTime"] = round(disk_write_time_value, 2)
            
            # Swap metrics
            swap_total = await self.query(f'node_memory_SwapTotal_bytes{{{instance_exact}}}')
            swap_total_value = self._extract_value(swap_total)
            if swap_total_value is None:
                swap_total = await self.query(f'node_memory_SwapTotal_bytes{{{instance_regex}}}')
                swap_total_value = self._extract_value(swap_total)
            
            swap_free = await self.query(f'node_memory_SwapFree_bytes{{{instance_exact}}}')
            swap_free_value = self._extract_value(swap_free)
            if swap_free_value is None:
                swap_free = await self.query(f'node_memory_SwapFree_bytes{{{instance_regex}}}')
                swap_free_value = self._extract_value(swap_free)
            
            if swap_total_value and swap_total_value > 0:
                metrics["swapTotal"] = int(swap_total_value)
                if swap_free_value is not None:
                    swap_used = swap_total_value - swap_free_value
                    metrics["swapUsed"] = int(swap_used)
                    metrics["swapFree"] = int(swap_free_value)
                    swap_usage = (swap_used / swap_total_value) * 100
                    metrics["swapUsage"] = round(max(0.0, min(swap_usage, 100.0)), 1)
            
            # File descriptors
            fd_open = await self.query(f'node_filefd_allocated{{{instance_exact}}}')
            fd_open_value = self._extract_value(fd_open)
            if fd_open_value is None:
                fd_open = await self.query(f'node_filefd_allocated{{{instance_regex}}}')
                fd_open_value = self._extract_value(fd_open)
            if fd_open_value is not None:
                metrics["fileDescriptorsOpen"] = int(fd_open_value)
            
            fd_max = await self.query(f'node_filefd_maximum{{{instance_exact}}}')
            fd_max_value = self._extract_value(fd_max)
            if fd_max_value is None:
                fd_max = await self.query(f'node_filefd_maximum{{{instance_regex}}}')
                fd_max_value = self._extract_value(fd_max)
            if fd_max_value is not None:
                metrics["fileDescriptorsMax"] = int(fd_max_value)
                if fd_open_value is not None and fd_max_value > 0:
                    fd_usage = (fd_open_value / fd_max_value) * 100
                    metrics["fileDescriptorsUsage"] = round(max(0.0, min(fd_usage, 100.0)), 1)
            
            metrics["hasData"] = data_collected
            if data_collected:
                metrics["status"] = "online"
            else:
                # No data collected - could be because:
                # 1. Prometheus doesn't have this target in service discovery
                # 2. node_exporter is not running on the node
                # 3. Prometheus hasn't scraped this target yet
                metrics["status"] = "offline"
                # Try port check as fallback to determine if node is actually online
                try:
                    import socket
                    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    sock.settimeout(2)
                    result = sock.connect_ex((node_ip, 9100))
                    sock.close()
                    
                    if result == 0:
                        # Port is open but no metrics - likely service discovery issue
                        metrics["status"] = "unknown"  # Node is online but telemetry unavailable
                        print(f"   ⚠️  Node {node_ip}:9100 is accessible but no metrics found. Check Prometheus service discovery.")
                except Exception:
                    pass  # Port check failed, keep status as offline
        except Exception as e:
            error_msg = str(e).lower()
            print(f"Error fetching node metrics for {node_ip}: {e}")
            
            # If Prometheus is not available, try to determine status by checking ports
            # Check node exporter (9100) and engine-specific DB port (ClickHouse=8123, MySQL=3306, PostgreSQL=5432)
            if "connection" in error_msg or "refused" in error_msg or "timeout" in error_msg:
                print(f"   Prometheus not available, trying port check fallback for {node_ip}...")
                try:
                    import socket
                    # Resolve DB port by engine (for fallback only)
                    if db_port is not None:
                        fallback_db_port = db_port
                        fallback_label = f"DB port {fallback_db_port}"
                    elif engine and engine.lower() == "clickhouse":
                        fallback_db_port = 8123
                        fallback_label = "ClickHouse HTTP (8123)"
                    elif engine and engine.lower() in ("mysql", "mariadb", "percona"):
                        fallback_db_port = 3306
                        fallback_label = "MySQL (3306)"
                    else:
                        fallback_db_port = 5432
                        fallback_label = "PostgreSQL (5432)"
                    # Try node exporter port first (9100)
                    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    sock.settimeout(2)
                    result = sock.connect_ex((node_ip, 9100))
                    sock.close()
                    
                    if result == 0:
                        metrics["status"] = "online"
                        print(f"   ✅ Node exporter port 9100 is open on {node_ip}, marking as online")
                    else:
                        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                        sock.settimeout(2)
                        result = sock.connect_ex((node_ip, fallback_db_port))
                        sock.close()
                        if result == 0:
                            metrics["status"] = "online"
                            print(f"   ✅ {fallback_label} port is open on {node_ip}, marking as online")
                        else:
                            metrics["status"] = "offline"
                            print(f"   ⚠️  Both node exporter (9100) and {fallback_label} are closed on {node_ip}, marking as offline")
                except Exception as port_check_error:
                    print(f"   ⚠️  Could not check ports for {node_ip}: {port_check_error}")
                    import traceback
                    traceback.print_exc()
                    # If we can't check ports, assume offline
                    metrics["status"] = "offline"
            else:
                # Other error, assume offline
                metrics["status"] = "offline"
            
            metrics["hasData"] = False
        
        return metrics

    async def _try_redis_query(self, metric_name: str, node_ip: str) -> Optional[float]:
        """Try querying Redis metric with multiple instance formats"""
        instance_formats = [
            f'instance="{node_ip}:9121"',
            f'instance=~"{node_ip}:9121"',
            f'instance="{node_ip}"',
            f'instance=~"{node_ip}"',
            '',  # No instance filter as last resort
        ]
        
        for instance_filter in instance_formats:
            try:
                if instance_filter:
                    query = f'{metric_name}{{{instance_filter}}}'
                else:
                    query = metric_name
                
                result = await self.query(query)
                value = self._extract_value(result)
                if value is not None:
                    print(f"✅ Found {metric_name} for {node_ip} using filter: {instance_filter or 'none'}")
                    return value
            except Exception as e:
                continue
        
        # Try querying all instances to see if metric exists at all
        try:
            all_instances_query = f'{metric_name}'
            result = await self.query(all_instances_query)
            if result and isinstance(result, dict) and "data" in result:
                data = result["data"]
                if "result" in data and data["result"]:
                    print(f"⚠️  {metric_name} exists but not for {node_ip}. Available instances: {[r.get('metric', {}).get('instance', 'unknown') for r in data['result'][:5]]}")
        except Exception:
            pass
        
        return None
    
    async def get_redis_metrics(self, node_ip: str, redis_port: int = 6379) -> Dict[str, Any]:
        """Get Redis-specific metrics from redis_exporter"""
        # Redis exporter typically runs on port 9121
        # Try multiple instance formats for better compatibility
        instance_exact = f'instance="{node_ip}:9121"'
        instance_regex = f'instance=~"{node_ip}:9121"'
        # Also try without port (some Prometheus configs might not include port)
        instance_exact_no_port = f'instance="{node_ip}"'
        instance_regex_no_port = f'instance=~"{node_ip}"'
        
        metrics: Dict[str, Any] = {
            # Keys metrics
            "totalKeys": None,
            "keysPerDatabase": {},
            "keyExpirationRate": None,
            # Commands metrics
            "commandsPerSecond": None,
            "topCommands": [],
            "commandLatency": {},
            # Cache hit rate
            "cacheHits": None,
            "cacheMisses": None,
            "hitRate": None,
            "evictions": None,
            # Memory breakdown
            "memoryUsed": None,
            "memoryPeak": None,
            "memoryFragmentation": None,
            "memoryMax": None,
            # Client connections
            "connectedClients": None,
            "blockedClients": None,
            "clientList": [],
            # Replication
            "replicationLag": None,
            "replicationStatus": None,
            "replicationOffset": None,
            "replicaHealth": {},
            # Sentinel
            "sentinelQuorum": None,
            "sentinelMasterDetected": None,
            "hasData": False,
        }
        
        try:
            data_collected = False
            debug_messages = []
            
            # Total keys - try multiple metric names
            total_keys_value = None
            for metric_name in ['redis_db_keys', 'redis_keys_total', 'redis_db_keys_total']:
                total_keys = await self.query(f'{metric_name}{{{instance_exact}}}')
                total_keys_value = self._extract_value(total_keys)
                if total_keys_value is not None:
                    break
                # Try regex
                total_keys = await self.query(f'{metric_name}{{{instance_regex}}}')
                total_keys_value = self._extract_value(total_keys)
                if total_keys_value is not None:
                    break
                # Try without port
                total_keys = await self.query(f'{metric_name}{{{instance_exact_no_port}}}')
                total_keys_value = self._extract_value(total_keys)
                if total_keys_value is not None:
                    break
            
            if total_keys_value is not None:
                metrics["totalKeys"] = int(total_keys_value)
                data_collected = True
            
            # Keys per database (db0, db1, etc.) - try multiple metric names
            for metric_name in ['redis_db_keys', 'redis_keys_total', 'redis_db_keys_total']:
                keys_by_db = await self.query(f'{metric_name}{{{instance_exact}}}')
                if not keys_by_db or not isinstance(keys_by_db, dict) or "data" not in keys_by_db:
                    keys_by_db = await self.query(f'{metric_name}{{{instance_regex}}}')
                if not keys_by_db or not isinstance(keys_by_db, dict) or "data" not in keys_by_db:
                    keys_by_db = await self.query(f'{metric_name}{{{instance_exact_no_port}}}')
                
                if keys_by_db and isinstance(keys_by_db, dict) and "data" in keys_by_db:
                    result = keys_by_db["data"].get("result", [])
                    for item in result:
                        db = item.get("metric", {}).get("db", "db0")
                        value = self._extract_value_from_result(item)
                        if value is not None:
                            metrics["keysPerDatabase"][db] = int(value)
                    if metrics["keysPerDatabase"]:
                        break
            
            # Key expiration rate
            expired_keys = await self.query(f'rate(redis_keyspace_keys_expired_total{{{instance_exact}}}[5m])')
            expired_keys_value = self._extract_value(expired_keys)
            if expired_keys_value is None:
                expired_keys = await self.query(f'rate(redis_keyspace_keys_expired_total{{{instance_regex}}}[5m])')
                expired_keys_value = self._extract_value(expired_keys)
            if expired_keys_value is not None:
                metrics["keyExpirationRate"] = round(expired_keys_value, 2)
            
            # Commands per second - try multiple formats
            commands_total_value = None
            for query_template in [
                f'rate(redis_commands_total{{{instance_exact}}}[5m])',
                f'rate(redis_commands_total{{{instance_regex}}}[5m])',
                f'rate(redis_commands_total{{{instance_exact_no_port}}}[5m])',
                f'sum(rate(redis_commands_total{{{instance_exact}}}[5m]))',
                f'sum(rate(redis_commands_total{{{instance_regex}}}[5m]))',
            ]:
                commands_total = await self.query(query_template)
                commands_total_value = self._extract_value(commands_total)
                if commands_total_value is not None:
                    break
            
            if commands_total_value is not None:
                metrics["commandsPerSecond"] = round(commands_total_value, 2)
                data_collected = True
            
            # Top commands (by command type) - try multiple formats
            for query_template in [
                f'rate(redis_commands_total{{{instance_exact}}}[5m])',
                f'rate(redis_commands_total{{{instance_regex}}}[5m])',
                f'rate(redis_commands_total{{{instance_exact_no_port}}}[5m])',
            ]:
                commands_by_type = await self.query(query_template)
                if commands_by_type and isinstance(commands_by_type, dict) and "data" in commands_by_type:
                    result = commands_by_type["data"].get("result", [])
                    top_commands = []
                    for item in result:
                        cmd = item.get("metric", {}).get("cmd", "unknown")
                        value = self._extract_value_from_result(item)
                        if value is not None and value > 0:
                            top_commands.append({"command": cmd, "rate": round(value, 2)})
                    # Sort by rate descending and take top 10
                    if top_commands:
                        top_commands.sort(key=lambda x: x["rate"], reverse=True)
                        metrics["topCommands"] = top_commands[:10]
                        break
            
            # Command latency (p50, p95, p99)
            latency_p50 = await self.query(f'histogram_quantile(0.50, rate(redis_command_duration_seconds_bucket{{{instance_exact}}}[5m]))')
            latency_p95 = await self.query(f'histogram_quantile(0.95, rate(redis_command_duration_seconds_bucket{{{instance_exact}}}[5m]))')
            latency_p99 = await self.query(f'histogram_quantile(0.99, rate(redis_command_duration_seconds_bucket{{{instance_exact}}}[5m]))')
            
            if latency_p50 is None:
                latency_p50 = await self.query(f'histogram_quantile(0.50, rate(redis_command_duration_seconds_bucket{{{instance_regex}}}[5m]))')
            if latency_p95 is None:
                latency_p95 = await self.query(f'histogram_quantile(0.95, rate(redis_command_duration_seconds_bucket{{{instance_regex}}}[5m]))')
            if latency_p99 is None:
                latency_p99 = await self.query(f'histogram_quantile(0.99, rate(redis_command_duration_seconds_bucket{{{instance_regex}}}[5m]))')
            
            p50_value = self._extract_value(latency_p50)
            p95_value = self._extract_value(latency_p95)
            p99_value = self._extract_value(latency_p99)
            
            if p50_value is not None or p95_value is not None or p99_value is not None:
                metrics["commandLatency"] = {
                    "p50": round(p50_value * 1000, 2) if p50_value is not None else None,  # Convert to ms
                    "p95": round(p95_value * 1000, 2) if p95_value is not None else None,
                    "p99": round(p99_value * 1000, 2) if p99_value is not None else None,
                }
            
            # Cache hits and misses - try multiple formats
            cache_hits_value = None
            for query_template in [
                f'rate(redis_keyspace_hits_total{{{instance_exact}}}[5m])',
                f'rate(redis_keyspace_hits_total{{{instance_regex}}}[5m])',
                f'rate(redis_keyspace_hits_total{{{instance_exact_no_port}}}[5m])',
                f'redis_keyspace_hits_total{{{instance_exact}}}',
                f'redis_keyspace_hits_total{{{instance_regex}}}',
            ]:
                cache_hits = await self.query(query_template)
                cache_hits_value = self._extract_value(cache_hits)
                if cache_hits_value is not None:
                    break
            if cache_hits_value is not None:
                metrics["cacheHits"] = round(cache_hits_value, 2)
            
            cache_misses_value = None
            for query_template in [
                f'rate(redis_keyspace_misses_total{{{instance_exact}}}[5m])',
                f'rate(redis_keyspace_misses_total{{{instance_regex}}}[5m])',
                f'rate(redis_keyspace_misses_total{{{instance_exact_no_port}}}[5m])',
                f'redis_keyspace_misses_total{{{instance_exact}}}',
                f'redis_keyspace_misses_total{{{instance_regex}}}',
            ]:
                cache_misses = await self.query(query_template)
                cache_misses_value = self._extract_value(cache_misses)
                if cache_misses_value is not None:
                    break
            if cache_misses_value is not None:
                metrics["cacheMisses"] = round(cache_misses_value, 2)
            
            # Calculate hit rate
            if cache_hits_value is not None and cache_misses_value is not None:
                total = cache_hits_value + cache_misses_value
                if total > 0:
                    metrics["hitRate"] = round((cache_hits_value / total) * 100, 2)
            
            # Evictions
            evictions = await self.query(f'rate(redis_evicted_keys_total{{{instance_exact}}}[5m])')
            evictions_value = self._extract_value(evictions)
            if evictions_value is None:
                evictions = await self.query(f'rate(redis_evicted_keys_total{{{instance_regex}}}[5m])')
                evictions_value = self._extract_value(evictions)
            if evictions_value is not None:
                metrics["evictions"] = round(evictions_value, 2)
            
            # Memory metrics - try multiple formats and use helper
            memory_used_value = await self._try_redis_query('redis_memory_used_bytes', node_ip)
            if memory_used_value is None:
                # Try alternative metric names
                for alt_name in ['redis_memory_used', 'redis_memory_bytes']:
                    memory_used_value = await self._try_redis_query(alt_name, node_ip)
                    if memory_used_value is not None:
                        break
            if memory_used_value is not None:
                metrics["memoryUsed"] = int(memory_used_value)
                data_collected = True
            
            memory_peak = await self.query(f'redis_memory_peak_bytes{{{instance_exact}}}')
            memory_peak_value = self._extract_value(memory_peak)
            if memory_peak_value is None:
                memory_peak = await self.query(f'redis_memory_peak_bytes{{{instance_regex}}}')
                memory_peak_value = self._extract_value(memory_peak)
            if memory_peak_value is not None:
                metrics["memoryPeak"] = int(memory_peak_value)
            
            memory_max = await self.query(f'redis_memory_max_bytes{{{instance_exact}}}')
            memory_max_value = self._extract_value(memory_max)
            if memory_max_value is None:
                memory_max = await self.query(f'redis_memory_max_bytes{{{instance_regex}}}')
                memory_max_value = self._extract_value(memory_max)
            if memory_max_value is not None:
                metrics["memoryMax"] = int(memory_max_value)
            
            # Memory fragmentation ratio
            memory_frag = await self.query(f'redis_memory_fragmentation_ratio{{{instance_exact}}}')
            memory_frag_value = self._extract_value(memory_frag)
            if memory_frag_value is None:
                memory_frag = await self.query(f'redis_memory_fragmentation_ratio{{{instance_regex}}}')
                memory_frag_value = self._extract_value(memory_frag)
            if memory_frag_value is not None:
                metrics["memoryFragmentation"] = round(memory_frag_value, 2)
            
            # Client connections - try multiple formats and use helper
            connected_clients_value = await self._try_redis_query('redis_connected_clients', node_ip)
            if connected_clients_value is None:
                # Try alternative metric names
                for alt_name in ['redis_clients_connected', 'redis_clients']:
                    connected_clients_value = await self._try_redis_query(alt_name, node_ip)
                    if connected_clients_value is not None:
                        break
            if connected_clients_value is not None:
                metrics["connectedClients"] = int(connected_clients_value)
                data_collected = True
            
            blocked_clients = await self.query(f'redis_blocked_clients{{{instance_exact}}}')
            blocked_clients_value = self._extract_value(blocked_clients)
            if blocked_clients_value is None:
                blocked_clients = await self.query(f'redis_blocked_clients{{{instance_regex}}}')
                blocked_clients_value = self._extract_value(blocked_clients)
            if blocked_clients_value is not None:
                metrics["blockedClients"] = int(blocked_clients_value)
            
            # Replication lag (seconds behind master)
            replication_lag = await self.query(f'redis_replication_lag{{{instance_exact}}}')
            replication_lag_value = self._extract_value(replication_lag)
            if replication_lag_value is None:
                replication_lag = await self.query(f'redis_replication_lag{{{instance_regex}}}')
                replication_lag_value = self._extract_value(replication_lag)
            if replication_lag_value is not None:
                metrics["replicationLag"] = int(replication_lag_value)
            
            # Replication status
            replication_role = await self.query(f'redis_replication_role{{{instance_exact}}}')
            if replication_role and isinstance(replication_role, dict) and "data" in replication_role:
                result = replication_role["data"].get("result", [])
                if result and len(result) > 0:
                    role = result[0].get("metric", {}).get("role", "unknown")
                    metrics["replicationStatus"] = role
            
            # Replication offset
            replication_offset = await self.query(f'redis_replication_master_repl_offset{{{instance_exact}}}')
            replication_offset_value = self._extract_value(replication_offset)
            if replication_offset_value is None:
                replication_offset = await self.query(f'redis_replication_master_repl_offset{{{instance_regex}}}')
                replication_offset_value = self._extract_value(replication_offset)
            if replication_offset_value is not None:
                metrics["replicationOffset"] = int(replication_offset_value)
            
            # Sentinel quorum
            sentinel_quorum = await self.query(f'redis_sentinel_quorum{{{instance_exact}}}')
            sentinel_quorum_value = self._extract_value(sentinel_quorum)
            if sentinel_quorum_value is None:
                sentinel_quorum = await self.query(f'redis_sentinel_quorum{{{instance_regex}}}')
                sentinel_quorum_value = self._extract_value(sentinel_quorum)
            if sentinel_quorum_value is not None:
                metrics["sentinelQuorum"] = int(sentinel_quorum_value)
            
            # Sentinel master detected
            sentinel_master = await self.query(f'redis_sentinel_masters{{{instance_exact}}}')
            sentinel_master_value = self._extract_value(sentinel_master)
            if sentinel_master_value is None:
                sentinel_master = await self.query(f'redis_sentinel_masters{{{instance_regex}}}')
                sentinel_master_value = self._extract_value(sentinel_master)
            if sentinel_master_value is not None:
                metrics["sentinelMasterDetected"] = int(sentinel_master_value) > 0
            
            # Check redis_up metric first to see if redis_exporter can connect to Redis
            redis_up_value = None
            try:
                redis_up = await self.query(f'redis_up{{{instance_exact}}}')
                redis_up_value = self._extract_value(redis_up)
                if redis_up_value is None:
                    redis_up = await self.query(f'redis_up{{{instance_regex}}}')
                    redis_up_value = self._extract_value(redis_up)
            except Exception:
                pass
            
            metrics["hasData"] = data_collected
            
            # Add debug info if no data collected
            if not data_collected:
                # Check redis_up first - this tells us if redis_exporter can connect to Redis
                if redis_up_value == 0:
                    # redis_exporter is running but cannot connect to Redis
                    error_msg = f"redis_exporter cannot connect to Redis on {node_ip}:6379. Check Redis connection configuration."
                    metrics["error"] = error_msg
                    debug_messages.append(error_msg)
                    # Try to get more details from redis_exporter_last_scrape_error
                    try:
                        scrape_error = await self.query(f'redis_exporter_last_scrape_error{{{instance_exact}}}')
                        if scrape_error and isinstance(scrape_error, dict) and "data" in scrape_error:
                            data = scrape_error["data"]
                            if "result" in data and data["result"]:
                                for item in data["result"]:
                                    err_label = item.get("metric", {}).get("err", "")
                                    if err_label:
                                        debug_messages.append(f"Error: {err_label}")
                    except Exception:
                        pass
                else:
                    # Try to query all redis metrics to see what's available
                    try:
                        all_redis_metrics = await self.query('{__name__=~"redis_.*"}')
                        if all_redis_metrics and isinstance(all_redis_metrics, dict) and "data" in all_redis_metrics:
                            data = all_redis_metrics["data"]
                            if "result" in data and data["result"]:
                                # Get unique instance values
                                instances = set()
                                for r in data["result"][:20]:  # Check first 20 results
                                    inst = r.get("metric", {}).get("instance", "")
                                    if inst:
                                        instances.add(inst)
                                if instances:
                                    debug_messages.append(f"Available instances in Prometheus: {', '.join(list(instances)[:5])}")
                                else:
                                    debug_messages.append("No instance labels found in Redis metrics")
                            else:
                                debug_messages.append("No Redis metrics found in Prometheus. Check if redis_exporter is running and Prometheus is scraping it.")
                    except Exception as e:
                        debug_messages.append(f"Could not query available metrics: {str(e)}")
                    
                    # Check if redis_exporter targets are configured
                    try:
                        # Query Prometheus targets API to see if redis_exporter is configured
                        targets_url = f"{self.base_url}/api/v1/targets"
                        async with httpx.AsyncClient(timeout=5.0) as client:
                            targets_response = await client.get(targets_url)
                            if targets_response.status_code == 200:
                                targets_data = targets_response.json()
                                if "data" in targets_data and "activeTargets" in targets_data["data"]:
                                    redis_targets = [
                                        t for t in targets_data["data"]["activeTargets"]
                                        if "redis" in (t.get("labels", {}).get("job", "") or "").lower() or
                                           "9121" in str(t.get("scrapeUrl", ""))
                                    ]
                                    if not redis_targets:
                                        debug_messages.append("No redis_exporter targets found in Prometheus. Please configure Prometheus to scrape redis_exporter on port 9121.")
                                    else:
                                        debug_messages.append(f"Found {len(redis_targets)} redis_exporter target(s) in Prometheus")
                    except Exception as e:
                        debug_messages.append(f"Could not check Prometheus targets: {str(e)}")
                    
                    debug_messages.append(f"No metrics collected for {node_ip}:9121")
                
                metrics["debug"] = debug_messages
                print(f"⚠️  No Redis metrics collected for {node_ip}. Tried instance formats: {instance_exact}, {instance_regex}, {instance_exact_no_port}")
                if redis_up_value == 0:
                    print(f"    ❌ redis_exporter cannot connect to Redis (redis_up=0)")
                print(f"    Debug: {', '.join(debug_messages)}")
            
        except Exception as e:
            print(f"❌ Error fetching Redis metrics for {node_ip}: {e}")
            import traceback
            traceback.print_exc()
            metrics["hasData"] = False
            metrics["error"] = str(e)
        
        return metrics

    async def get_node_timeseries(
        self,
        node_ip: str,
        metric_type: str,
        duration: timedelta = timedelta(hours=1),
        step: str = "1m",
        cluster_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Get time series data for a specific node metric"""
        # Node exporter instance (port 9100)
        instance_exact = f'instance="{node_ip}:9100"'
        instance_regex = f'instance=~"{node_ip}:9100"'
        
        # PostgreSQL exporter instance - try multiple patterns
        # Standard postgres_exporter port is 9187, but may vary
        pg_instance_9187 = f'instance="{node_ip}:9187"'
        pg_instance_regex = f'instance=~"{node_ip}:(9187|9188|5432)"'
        pg_instance_any = f'instance=~"{node_ip}:.*"'
        
        # PgBouncer exporter (port 9127)
        pgbouncer_instance = f'instance=~"{node_ip}:(9127|6432)"'
        
        # MySQL exporter instance - try multiple patterns
        # Standard mysqld_exporter port is 9104, but may vary (could be 32865, 9105, etc.)
        # Try with cluster_id label first (from service discovery), then fallback to instance only
        # Note: If service discovery has wrong port, we still try to match by cluster_id
        if cluster_id:
            # Use cluster_id label if available (from service discovery)
            # This will match any instance with cluster_id label, regardless of port
            # But we also need to handle case where service discovery has wrong port
            # So we try both: with cluster_id (for correct targets) and without (for actual running port)
            mysql_instance_any = f'cluster_id="{cluster_id}",instance=~"{node_ip}:.*"'
            # Also try without cluster_id to catch if exporter is running on different port
            # Include common ports: 9104, 32865, 9105, and random ports (37859, etc.)
            mysql_instance_any_fallback = f'instance=~"{node_ip}:(9104|9105|46487|32865|37859|[0-9]{5})"'
        else:
            # Fallback to instance-only pattern - match any port for this IP
            mysql_instance_any = f'instance=~"{node_ip}:.*"'
            mysql_instance_any_fallback = None
        
        # These are kept for backward compatibility
        mysql_instance_9104 = f'instance="{node_ip}:9104"'
        mysql_instance_regex = f'instance=~"{node_ip}:(9104|9105|46487|32865|3306)"'
        
        # Map metric types to Prometheus queries
        query_map = {
            # Node Exporter metrics (all nodes have these)
            "cpu": f'100 - (avg by (instance) (rate(node_cpu_seconds_total{{mode="idle",{instance_exact}}}[5m])) * 100)',
            "memory": f'(1 - (node_memory_MemAvailable_bytes{{{instance_exact}}} / node_memory_MemTotal_bytes{{{instance_exact}}})) * 100',
            "disk": f'(1 - (sum(node_filesystem_free_bytes{{mountpoint="/",fstype!="rootfs",{instance_exact}}}) / sum(node_filesystem_size_bytes{{mountpoint="/",fstype!="rootfs",{instance_exact}}}))) * 100',
            "network_rx": f'sum(rate(node_network_receive_bytes_total{{{instance_exact}}}[5m]))',
            "network_tx": f'sum(rate(node_network_transmit_bytes_total{{{instance_exact}}}[5m]))',
            "disk_read": f'sum(rate(node_disk_read_bytes_total{{{instance_exact}}}[5m]))',
            "disk_write": f'sum(rate(node_disk_written_bytes_total{{{instance_exact}}}[5m]))',
            "load": f'node_load1{{{instance_exact}}}',
            "disk_util": f'rate(node_disk_io_time_seconds_total{{{instance_exact}}}[5m]) * 100',
            "disk_usage": f'(1 - (node_filesystem_avail_bytes{{{instance_exact},mountpoint="/"}} / node_filesystem_size_bytes{{{instance_exact},mountpoint="/"}})) * 100',
            "disk_read_latency": f'rate(node_disk_read_time_seconds_total{{{instance_exact}}}[5m]) / rate(node_disk_reads_completed_total{{{instance_exact}}}[5m]) * 1000',
            "disk_write_latency": f'rate(node_disk_write_time_seconds_total{{{instance_exact}}}[5m]) / rate(node_disk_writes_completed_total{{{instance_exact}}}[5m]) * 1000',
            
            # PostgreSQL Exporter metrics - Cache (use regex to match any postgres exporter)
            "pg_cache_hit": f'sum(rate(pg_stat_database_blks_hit{{{pg_instance_any}}}[5m])) or sum(rate(pg_stat_database_blks_hit{{{pg_instance_9187}}}[5m]))',
            "pg_cache_hit_ratio": f'sum(pg_stat_database_blks_hit{{{pg_instance_any}}}) / (sum(pg_stat_database_blks_hit{{{pg_instance_any}}}) + sum(pg_stat_database_blks_read{{{pg_instance_any}}}) + 0.0001)',
            
            # PostgreSQL Exporter metrics - Tuples
            "pg_tup_fetched": f'sum(rate(pg_stat_database_tup_fetched{{{pg_instance_any}}}[5m]))',
            "pg_tup_inserted": f'sum(rate(pg_stat_database_tup_inserted{{{pg_instance_any}}}[5m]))',
            "pg_tup_updated": f'sum(rate(pg_stat_database_tup_updated{{{pg_instance_any}}}[5m]))',
            "pg_tup_deleted": f'sum(rate(pg_stat_database_tup_deleted{{{pg_instance_any}}}[5m]))',
            "pg_tup_returned": f'sum(rate(pg_stat_database_tup_returned{{{pg_instance_any}}}[5m]))',
            
            # PostgreSQL Exporter metrics - Sessions/Activity
            "pg_stat_activity_active": f'sum(pg_stat_activity_count{{{pg_instance_any},state="active"}})',
            "pg_stat_activity_idle": f'sum(pg_stat_activity_count{{{pg_instance_any},state="idle"}})',
            "pg_stat_activity_idle_in_transaction": f'sum(pg_stat_activity_count{{{pg_instance_any},state="idle in transaction"}})',
            
            # PostgreSQL Exporter metrics - Checkpoints (only on primary, but query anyway)
            "pg_checkpoints_req": f'rate(pg_stat_bgwriter_checkpoints_req{{{pg_instance_any}}}[5m])',
            "pg_checkpoints_timed": f'rate(pg_stat_bgwriter_checkpoints_timed{{{pg_instance_any}}}[5m])',
            "pg_checkpoint_sync_time": f'rate(pg_stat_bgwriter_checkpoint_sync_time{{{pg_instance_any}}}[5m])',
            "pg_checkpoint_write_time": f'rate(pg_stat_bgwriter_checkpoint_write_time{{{pg_instance_any}}}[5m])',
            
            # PostgreSQL Exporter metrics - Locks
            "pg_locks": f'sum(pg_locks_count{{{pg_instance_any}}})',
            
            # PgBouncer specific metrics
            "pgbouncer_active_clients": f'sum(pgbouncer_pools_client_active_connections{{{pgbouncer_instance}}})',
            "pgbouncer_waiting_clients": f'sum(pgbouncer_pools_client_waiting_connections{{{pgbouncer_instance}}})',
            "pgbouncer_active_servers": f'sum(pgbouncer_pools_server_active_connections{{{pgbouncer_instance}}})',
            "pgbouncer_idle_servers": f'sum(pgbouncer_pools_server_idle_connections{{{pgbouncer_instance}}})',
            
            # MySQL Exporter metrics - TPS (Transactions Per Second)
            "mysql_tps": f'sum(rate(mysql_global_status_commands_total{{{mysql_instance_any},command=~"commit|rollback"}}[5m]))',
            
            # MySQL Exporter metrics - Query Operations
            "mysql_select_per_sec": f'sum(rate(mysql_global_status_commands_total{{{mysql_instance_any},command="select"}}[5m]))',
            "mysql_insert_per_sec": f'sum(rate(mysql_global_status_commands_total{{{mysql_instance_any},command="insert"}}[5m]))',
            "mysql_update_per_sec": f'sum(rate(mysql_global_status_commands_total{{{mysql_instance_any},command="update"}}[5m]))',
            "mysql_delete_per_sec": f'sum(rate(mysql_global_status_commands_total{{{mysql_instance_any},command="delete"}}[5m]))',
            
            # MySQL Exporter metrics - Connections
            "mysql_connections": f'sum(mysql_global_status_threads_connected{{{mysql_instance_any}}})',
            "mysql_active_connections": f'sum(mysql_global_status_threads_running{{{mysql_instance_any}}})',
            
            # MySQL Exporter metrics - Cache Hit Ratio (InnoDB Buffer Pool Hit Ratio)
            # Use instant query for current value, then calculate ratio over time
            "mysql_cache_hit_ratio": f'(1 - (sum(mysql_global_status_innodb_buffer_pool_reads{{{mysql_instance_any}}}) / (sum(mysql_global_status_innodb_buffer_pool_read_requests{{{mysql_instance_any}}}) + 0.0001))) * 100',
            
            # MySQL Exporter metrics - Slow Queries
            "mysql_slow_queries": f'sum(rate(mysql_global_status_slow_queries{{{mysql_instance_any}}}[5m]))',
            
            # MySQL Exporter metrics - Replication Lag (for replica nodes)
            "mysql_replication_lag": f'mysql_slave_status_seconds_behind_master{{{mysql_instance_any}}}',

            # Galera / wsrep (mysqld_exporter)
            "wsrep_cluster_size": f'mysql_global_status_wsrep_cluster_size{{{mysql_instance_any}}}',
            "wsrep_flow_control_paused": f'mysql_global_status_wsrep_flow_control_paused{{{mysql_instance_any}}}',
            "wsrep_flow_control_recv": f'rate(mysql_global_status_wsrep_flow_control_recv{{{mysql_instance_any}}}[5m])',
            "wsrep_flow_control_sent": f'rate(mysql_global_status_wsrep_flow_control_sent{{{mysql_instance_any}}}[5m])',
            "wsrep_apply_window": f'mysql_global_status_wsrep_apply_window{{{mysql_instance_any}}}',
            "wsrep_commit_window": f'mysql_global_status_wsrep_commit_window{{{mysql_instance_any}}}',
            "wsrep_local_recv_queue": f'mysql_global_status_wsrep_local_recv_queue{{{mysql_instance_any}}}',
            "wsrep_local_send_queue": f'mysql_global_status_wsrep_local_send_queue{{{mysql_instance_any}}}',
            "wsrep_cert_deps_distance": f'mysql_global_status_wsrep_cert_deps_distance{{{mysql_instance_any}}}',
        }
        
        query = query_map.get(metric_type)
        if not query:
            return {"error": f"Unknown metric type: {metric_type}"}
        
        try:
            end = datetime.now(timezone.utc)
            start = end - duration
            
            # For MySQL metrics that use absolute values (cache_hit_ratio, replication_lag),
            # we need to use instant query and repeat the value for the time range
            is_instant_query = metric_type in [
                "mysql_cache_hit_ratio",
                "mysql_replication_lag",
                "wsrep_cluster_size",
                "wsrep_flow_control_paused",
                "wsrep_apply_window",
                "wsrep_commit_window",
                "wsrep_local_recv_queue",
                "wsrep_local_send_queue",
                "wsrep_cert_deps_distance",
            ]
            
            if is_instant_query:
                # Use instant query for current value
                instant_result = await self.query(query)
                if instant_result and instant_result.get("status") == "success":
                    results = instant_result.get("data", {}).get("result", [])
                    if results and len(results) > 0:
                        current_value = results[0].get("value", [])
                        if len(current_value) >= 2:
                            try:
                                value = float(current_value[1])
                                # Generate time series with constant value
                                values = []
                                current = start
                                step_seconds = 60  # Default 1 minute step
                                if step.endswith('m'):
                                    step_seconds = int(step[:-1]) * 60
                                elif step.endswith('s'):
                                    step_seconds = int(step[:-1])
                                
                                while current <= end:
                                    values.append([int(current.timestamp()), str(value)])
                                    current += timedelta(seconds=step_seconds)
                                
                                return {
                                    "metric_type": metric_type,
                                    "node_ip": node_ip,
                                    "data": {
                                        "status": "success",
                                        "data": {
                                            "resultType": "matrix",
                                            "result": [{
                                                "metric": {},
                                                "values": values
                                            }]
                                        }
                                    },
                                    "start": start.isoformat(),
                                    "end": end.isoformat(),
                                }
                            except (ValueError, TypeError):
                                pass  # Fall through to query_range
            
            # Try exact match first
            result = await self.query_range(
                query=query,
                start=start,
                end=end,
                step=step,
            )
            
            # For MySQL metrics, if result is empty, try fallback patterns
            if metric_type.startswith("mysql_"):
                # Check if result is empty
                is_empty = False
                if not result:
                    is_empty = True
                elif isinstance(result, dict):
                    result_data = result.get("data", {})
                    if not result_data or not result_data.get("result", []):
                        is_empty = True
                
                if is_empty:
                    # Try fallback pattern (without cluster_id, with specific ports including 32865)
                    if mysql_instance_any_fallback:
                        query_fallback = query.replace(mysql_instance_any, mysql_instance_any_fallback)
                        result_fallback = await self.query_range(
                            query=query_fallback,
                            start=start,
                            end=end,
                            step=step,
                        )
                        if result_fallback and isinstance(result_fallback, dict) and result_fallback.get("data", {}).get("result", []):
                            result = result_fallback
                            is_empty = False
                    
                    # If still empty, try without any instance filter (match all MySQL exporters)
                    if is_empty:
                        # Remove instance filter completely - this will match any MySQL exporter
                        query_no_filter = query.replace(f'{{{mysql_instance_any}}}', '')
                        query_no_filter = query_no_filter.replace(f'{{{mysql_instance_any},', '{')
                        query_no_filter = query_no_filter.replace(f',{mysql_instance_any}}}', '}')
                        # Only try if query actually changed
                        if query_no_filter != query:
                            result_no_filter = await self.query_range(
                                query=query_no_filter,
                                start=start,
                                end=end,
                                step=step,
                            )
                            if result_no_filter and isinstance(result_no_filter, dict) and result_no_filter.get("data", {}).get("result", []):
                                # Filter results to only include our node_ip
                                filtered_results = []
                                for item in result_no_filter.get("data", {}).get("result", []):
                                    instance = item.get("metric", {}).get("instance", "")
                                    if node_ip in instance:
                                        filtered_results.append(item)
                                if filtered_results:
                                    result = {
                                        "status": "success",
                                        "data": {
                                            "resultType": "matrix",
                                            "result": filtered_results
                                        }
                                    }
            
            # If exact match fails, try regex
            if not result or (isinstance(result, dict) and result.get("status") == "error"):
                # Replace instance_exact with instance_regex in query
                query_regex = query.replace(instance_exact, instance_regex)
                result = await self.query_range(
                    query=query_regex,
                    start=start,
                    end=end,
                    step=step,
                )
            
            return {
                "metric_type": metric_type,
                "node_ip": node_ip,
                "data": result,
                "start": start.isoformat(),
                "end": end.isoformat(),
            }
        except Exception as e:
            print(f"Error fetching time series for {metric_type} on {node_ip}: {e}")
            return {
                "metric_type": metric_type,
                "node_ip": node_ip,
                "error": str(e),
                "data": None,
            }

    async def get_database_growth_metrics(
        self,
        database_regex: str = ".*",
        duration: timedelta = timedelta(hours=24),
        step: str = "15m",
    ) -> Dict[str, Any]:
        """Return database size timeseries for the requested time window."""

        end = datetime.now(timezone.utc)
        start = end - duration

        # Note: postgres_exporter custom queries append the column name to the query name
        # Query name: pg_database_size_bytes, Column name: size_bytes -> Metric: pg_database_size_bytes_size_bytes
        # After fix: Query name: pg_database_size_bytes, Column name: bytes -> Metric: pg_database_size_bytes_bytes
        metric_candidates = [
            f'pg_database_size_bytes_bytes{{datname=~"{database_regex}"}}',  # Fixed format (after template update)
            f'pg_database_size_bytes_size_bytes{{datname=~"{database_regex}"}}',  # Legacy format (current deployed)
            f'pg_database_size_bytes{{datname=~"{database_regex}"}}',  # Direct format (if available)
        ]

        try:
            series: List[Dict[str, Any]] = []
            last_result: Optional[Dict[str, Any]] = None

            for query in metric_candidates:
                result = await self.query_range(query, start, end, step)
                last_result = result
                series = self._extract_timeseries(result)
                if series:
                    break

            if not series and last_result is not None:
                # include empty series but still return times
                series = self._extract_timeseries(last_result)

            return {
                "series": series,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "step": step,
            }
        except Exception as e:
            raise Exception(f"Failed to query database growth metrics: {e}")


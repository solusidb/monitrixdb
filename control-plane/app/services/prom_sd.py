import glob
import os
import yaml
from typing import List, Dict, Optional, Any  # noqa: F401 - Any used in write_targets


def default_prom_sd_dir() -> str:
    """
    Directory shared with Prometheus file_sd scrape.

    Docker compose mounts the `prometheus_sd` volume at /prometheus_sd for both
    control-plane (api/celery) and Prometheus. Prefer that path when present so
    sync/delete never write to a different tree than Prometheus reads.
    """
    env = (os.getenv("PROM_SD_DIR") or "").strip()
    if env:
        return env
    if os.path.isdir("/prometheus_sd"):
        return "/prometheus_sd"
    return "/tmp/prometheus_sd"


class PromSDSync:
    def __init__(self, base_dir: Optional[str] = None):
        # Use a writable directory in development instead of /etc/prometheus
        if base_dir is None:
            base_dir = default_prom_sd_dir()
        self.base_dir = base_dir if not base_dir.startswith('/etc/') else f"/tmp{base_dir}"
        os.makedirs(self.base_dir, exist_ok=True)

    @staticmethod
    def _labels_to_strings(labels: Dict[str, Any]) -> Dict[str, str]:
        """Prometheus file_sd requires all label values to be strings."""
        return {k: str(v) if v is not None else "" for k, v in labels.items()}

    def write_targets(
        self,
        job_name: str,
        targets: List[str],
        labels: Optional[Dict[str, Any]] = None,
        target_labels: Optional[Dict[str, Dict[str, Any]]] = None,
    ):
        path = os.path.join(self.base_dir, f"{job_name}_targets.yml")
        base_labels = self._labels_to_strings(dict(labels or {}))

        data = []
        for target in targets:
            entry_labels = dict(base_labels)
            if target_labels and target in target_labels:
                entry_labels.update(self._labels_to_strings(target_labels[target]))
            data.append(
                {
                    "targets": [target],
                    "labels": entry_labels,
                }
            )

        with open(path, "w") as fh:
            yaml.safe_dump(data, fh, default_flow_style=False, allow_unicode=True)
    
    def remove_targets(self, job_name: str) -> bool:
        """Remove a single Prometheus file_sd job file: {job_name}_targets.yml"""
        path = os.path.join(self.base_dir, f"{job_name}_targets.yml")
        if os.path.exists(path):
            try:
                os.remove(path)
                return True
            except Exception as e:
                print(f"Failed to remove Prometheus targets file {path}: {e}")
                return False
        return True  # File doesn't exist, consider it success

    def remove_cluster_targets(self, cluster_id: Any) -> int:
        """
        Remove ALL file_sd files belonging to a cluster.

        Writers use suffixes: cluster_{id}_postgres_targets.yml,
        cluster_{id}_node_exporter_targets.yml, etc. Legacy callers only
        deleted cluster_{id}_targets.yml which left orphans (duplicate scrapes).
        """
        cid = str(cluster_id)
        patterns = [
            os.path.join(self.base_dir, f"cluster_{cid}_*_targets.yml"),
            os.path.join(self.base_dir, f"cluster_{cid}_targets.yml"),
        ]
        removed = 0
        seen = set()
        for pattern in patterns:
            for path in glob.glob(pattern):
                if path in seen:
                    continue
                seen.add(path)
                try:
                    os.remove(path)
                    removed += 1
                    print(f"   [PromSD] removed {os.path.basename(path)}")
                except Exception as e:
                    print(f"Failed to remove Prometheus targets file {path}: {e}")
        return removed
    
    def sync_cluster(self, cluster: Any, db: Any) -> None:
        """
        Sync Prometheus service discovery targets for a cluster.
        
        This method writes service discovery files for:
        - postgres_exporter targets (port 9187)
        - node_exporter targets (port 9100)
        - redis_exporter targets (port 9121) for Redis clusters
        
        Args:
            cluster: Cluster model instance
            db: Database session
        """
        from ..scripts.refresh_prom_sd import refresh_cluster_targets
        
        # Use the same base_dir as this instance
        result = refresh_cluster_targets(db, cluster, self.base_dir)
        
        if not result.get("updated"):
            raise ValueError(f"Failed to sync Prometheus targets: {result.get('reason', 'Unknown error')}")

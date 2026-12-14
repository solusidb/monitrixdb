/**
 * Cluster topology helpers — keep in sync with control-plane/app/services/topology.py
 */

export type ClusterLike = {
  engine?: string | null;
  topology?: string | null;
  labels?: Record<string, unknown> | null;
};

function normalizeTopology(topology?: string | null): string {
  return String(topology || '').trim().toLowerCase().replace(/_/g, '-');
}

function engineLower(engine?: string | null): string {
  return String(engine || '').trim().toLowerCase();
}

export function isPostgresEngine(engine?: string | null): boolean {
  const e = engineLower(engine);
  return e.startsWith('postgres') || e === 'timescaledb' || e === 'timescale' || e === 'pgedge';
}

export function isPgPgedge(cluster: ClusterLike): boolean {
  const labels = (cluster.labels || {}) as Record<string, unknown>;
  if (String(labels.ansible_role || '').toLowerCase() === 'postgresql_pgedge') return true;
  const ha = String(labels.ha_mode || '').toLowerCase();
  if (ha === 'pgedge' || ha === 'master-master' || ha === 'multi-master') return true;
  if (engineLower(cluster.engine) === 'pgedge') return true;
  const topo = normalizeTopology(cluster.topology);
  return isPostgresEngine(cluster.engine) && ['master-master', 'pgedge', 'multi-master'].includes(topo);
}

export function isPgStandalone(cluster: ClusterLike): boolean {
  const labels = (cluster.labels || {}) as Record<string, unknown>;
  const ha = String(labels.ha_mode || '').toLowerCase();
  const role = String(labels.ansible_role || '').toLowerCase();
  const dbType = String(labels.database_type || '').toLowerCase();

  if (ha === 'standalone' || role === 'postgresql_standalone' || dbType === 'postgresql-standalone') {
    return true;
  }
  if (ha === 'patroni' || ha === 'ha' || role === 'postgresql_patroni' || labels.patroni) {
    return false;
  }
  if (isPgPgedge(cluster)) return false;
  if (cluster.engine != null && !isPostgresEngine(cluster.engine)) return false;

  const topo = normalizeTopology(cluster.topology);
  return topo === 'single' || topo === 'standalone';
}

export function isPgPatroni(cluster: ClusterLike): boolean {
  if (!isPostgresEngine(cluster.engine)) return false;
  if (isPgStandalone(cluster) || isPgPgedge(cluster)) return false;
  const labels = (cluster.labels || {}) as Record<string, unknown>;
  const ha = String(labels.ha_mode || '').toLowerCase();
  const role = String(labels.ansible_role || '').toLowerCase();
  if (ha === 'patroni' || ha === 'ha' || role === 'postgresql_patroni' || labels.patroni) return true;
  const topo = normalizeTopology(cluster.topology);
  return ['ha', 'patroni', 'primary-replica', 'replication'].includes(topo);
}

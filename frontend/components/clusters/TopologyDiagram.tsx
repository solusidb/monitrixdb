"use client";
import React, { useMemo } from 'react';
import { 
  Database, Network, Activity, 
  CheckCircle2, XCircle, AlertCircle, Layers, Server, ArrowDown, ArrowRight, Info
} from 'lucide-react';

interface TopologyNode {
  id: string;
  ip: string;
  hostname?: string;
  role?: string;
  status?: string;
  state?: string;
  /** Live Patroni member state from /services when available */
  patroni_state?: string;
  /** Derived in cluster page nodesData — same source as Node list chips */
  statusCategory?: string;
  port?: string | number;
  version?: string;
}

function findTopologyNodeByIp(
  nodes: TopologyNode[],
  ip: string | null | undefined
): TopologyNode | undefined {
  if (!ip || typeof ip !== 'string') return undefined;
  const target = ip.split(':')[0].trim().toLowerCase();
  return nodes.find((n) => {
    const nip = (n.ip || '').toLowerCase();
    const nh = (n.hostname || '').toLowerCase();
    return nip === target || nh === target;
  });
}

/** Aligns topology StatusDot with Node list (statusCategory + Patroni > state > status). */
function nodeStatusForTopologyDot(node: TopologyNode): string {
  const cat = (node as TopologyNode).statusCategory;
  if (cat === 'operational') return 'running';
  if (cat === 'offline') return 'offline';
  if (cat === 'failed') return 'failed';
  if (cat === 'recovering') return 'starting';
  if (cat === 'shutdown') return 'shutdown';
  if (cat === 'unknown') return 'unknown';
  const raw =
    ((node as TopologyNode).patroni_state && String((node as TopologyNode).patroni_state).trim()) ||
    (node.state && String(node.state).trim()) ||
    (node.status && String(node.status).trim()) ||
    'unknown';
  return raw;
}

interface TopologyService {
  type?: string;
  name?: string;
  node?: string;
  port?: number | string;
  status?: string;
  role?: string;
  version?: string;
}

interface TopologyDiagramProps {
  cluster: {
    name: string;
    engine?: string;
    version?: string;
    topology?: string;
    endpoints?: Record<string, string>;
    labels?: Record<string, any>;
    nodes: TopologyNode[];
  };
  services?: TopologyService[];
}

const StatusDot = ({ status }: { status: string }) => {
  const s = status?.toLowerCase() || '';
  const isOnline =
    [
      'ready',
      'online',
      'running',
      'healthy',
      'operational',
      'streaming',
      'replicating',
      'sync',
      'standby',
      'standby_leader',
      'leader',
      'master',
      'active',
      'up',
    ].includes(s) ||
    ['stream', 'replicat', 'sync', 'leader', 'standby'].some((k) => s.includes(k));
  const isWarning = ['warning', 'degraded', 'starting', 'unknown'].includes(s);
  
  if (isOnline) {
    return <span className="relative flex h-3 w-3">
      <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-green-400 opacity-75"></span>
      <span className="relative inline-flex rounded-full h-3 w-3 bg-green-500"></span>
    </span>;
  }
  if (isWarning) {
    return <span className="relative flex h-3 w-3">
      <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-amber-400 opacity-75"></span>
      <span className="relative inline-flex rounded-full h-3 w-3 bg-amber-500"></span>
    </span>;
  }
  return <span className="relative flex h-3 w-3">
    <span className="relative inline-flex rounded-full h-3 w-3 bg-red-500"></span>
  </span>;
};

// SVG Arrow Component
const ConnectionArrow = ({ 
  direction = 'down',
  label,
  color = 'gray'
}: { 
  direction?: 'down' | 'right';
  label?: string;
  color?: 'gray' | 'purple' | 'blue' | 'orange' | 'indigo';
}) => {
  const colors = {
    gray: { line: '#9CA3AF', arrow: '#6B7280' },
    purple: { line: '#A855F7', arrow: '#9333EA' },
    blue: { line: '#3B82F6', arrow: '#2563EB' },
    orange: { line: '#F97316', arrow: '#EA580C' },
    indigo: { line: '#6366F1', arrow: '#4F46E5' },
  };
  
  const c = colors[color];
  
  if (direction === 'down') {
    return (
      <div className="flex flex-col items-center py-2">
        <svg width="40" height="40" viewBox="0 0 40 40" className="overflow-visible">
          <circle r="3" fill={c.line} opacity="0.6">
            <animate attributeName="cy" values="0;35" dur="1.5s" repeatCount="indefinite" />
            <animate attributeName="opacity" values="0;1;1;0" dur="1.5s" repeatCount="indefinite" />
          </circle>
          <circle r="3" fill={c.line} opacity="0.6">
            <animate attributeName="cy" values="0;35" dur="1.5s" repeatCount="indefinite" begin="0.5s" />
            <animate attributeName="opacity" values="0;1;1;0" dur="1.5s" repeatCount="indefinite" begin="0.5s" />
          </circle>
          <line x1="20" y1="0" x2="20" y2="32" stroke={c.line} strokeWidth="2" strokeDasharray="4,2" />
          <polygon points="20,40 14,32 26,32" fill={c.arrow} />
        </svg>
        {label && <span className="text-xs text-gray-500 dark:text-neutral-400 mt-1">{label}</span>}
      </div>
    );
  }
  
  return (
    <div className="flex items-center">
      <svg width="50" height="24" viewBox="0 0 50 24" className="overflow-visible">
        <circle r="2.5" cy="12" fill={c.line} opacity="0.6">
          <animate attributeName="cx" values="0;45" dur="1.5s" repeatCount="indefinite" />
          <animate attributeName="opacity" values="0;1;1;0" dur="1.5s" repeatCount="indefinite" />
        </circle>
        <line x1="0" y1="12" x2="42" y2="12" stroke={c.line} strokeWidth="2" strokeDasharray="4,2" />
        <polygon points="50,12 42,7 42,17" fill={c.arrow} />
      </svg>
    </div>
  );
};

export function TopologyDiagram({ cluster, services = [] }: TopologyDiagramProps) {
  // Detect engine type
  const engineLower = (cluster.engine || '').toLowerCase();
  const isRedis = engineLower.startsWith('redis') || engineLower === 'valkey';
  const isPostgres = engineLower.includes('postgres') || engineLower.includes('timescale');
  const isMySQL = engineLower.includes('mysql') || engineLower.includes('mariadb') || engineLower.includes('percona');
  
  // Get engine display name
  const getEngineDisplayName = () => {
    if (isRedis) return 'Redis';
    if (isMySQL) {
      if (engineLower.includes('mariadb')) return 'MariaDB';
      if (engineLower.includes('percona')) return 'Percona Server';
      return 'MySQL';
    }
    if (isPostgres) {
      if (engineLower.includes('timescale')) return 'TimescaleDB';
      return 'PostgreSQL';
    }
    return cluster.engine || 'Database';
  };
  
  // Get default port based on engine
  const getDefaultPort = () => {
    if (isMySQL) return 3306;
    if (isPostgres) return 5432;
    if (isRedis) return 6379;
    return 5432; // Default fallback
  };
  
  const topologyLower = (cluster.topology || '').toLowerCase();
  const isRedisSentinel = isRedis && topologyLower.includes('sentinel');
  const isRedisCluster = isRedis && topologyLower.includes('cluster') && !topologyLower.includes('sentinel');
  
  // Parse nodes by role
  const { primaryNodes, replicaNodes, pgbouncerNodes, haproxyNodes, clusterNodes, sentinelNodes } = useMemo(() => {
    const primary: TopologyNode[] = [];
    const replica: TopologyNode[] = [];
    const pgbouncer: TopologyNode[] = [];
    const haproxy: TopologyNode[] = [];
    const clusterN: TopologyNode[] = [];
    const sentinel: TopologyNode[] = [];
    
    cluster.nodes.forEach(node => {
      const role = node.role?.toLowerCase() || 'primary';
      if (role === 'primary' || role === 'leader' || role === 'master') {
        primary.push(node);
      } else if (role === 'replica' || role === 'standby') {
        replica.push(node);
      } else if (role === 'pgbouncer') {
        pgbouncer.push(node);
      } else if (role === 'haproxy' || role === 'load_balancer') {
        haproxy.push(node);
      } else if (role === 'cluster_node' || role === 'cluster') {
        clusterN.push(node);
      } else if (role === 'sentinel') {
        sentinel.push(node);
      }
    });
    
    return { 
      primaryNodes: primary, 
      replicaNodes: replica, 
      pgbouncerNodes: pgbouncer, 
      haproxyNodes: haproxy,
      clusterNodes: clusterN,
      sentinelNodes: sentinel
    };
  }, [cluster.nodes]);
  
  // Parse services to find HAProxy and PgBouncer
  const { haproxyService, pgbouncerService } = useMemo(() => {
    let haproxy: TopologyService | null = null;
    let pgbouncer: TopologyService | null = null;
    
    services.forEach(service => {
      const type = (service.type || service.name || '').toLowerCase();
      if (type === 'haproxy' || type.includes('haproxy')) {
        haproxy = service;
      }
      if (type === 'pgbouncer' || type.includes('pgbouncer')) {
        pgbouncer = service;
      }
    });
    
    return { haproxyService: haproxy, pgbouncerService: pgbouncer };
  }, [services]);
  
  // Determine what components exist
  const hasPgBouncer = pgbouncerNodes.length > 0 || cluster.labels?.pgbouncer || pgbouncerService;
  const hasHAProxy = haproxyNodes.length > 0 || cluster.labels?.haproxy || cluster.labels?.load_balancer || haproxyService;
  const hasReplicas = replicaNodes.length > 0;
  const hasMiddleLayer = hasPgBouncer || hasHAProxy;
  
  // Get component info
  const pgbouncerInfo = useMemo(() => {
    if (pgbouncerService) {
      return {
        ip: pgbouncerService.node,
        port: pgbouncerService.port || 6432,
        status: pgbouncerService.status || 'running',
        pool_mode: cluster.labels?.pgbouncer?.pool_mode || 'transaction'
      };
    }
    if (cluster.labels?.pgbouncer) {
      const ip = cluster.labels.pgbouncer.node_ip;
      const matched = findTopologyNodeByIp(cluster.nodes, ip);
      return {
        ip,
        port: cluster.labels.pgbouncer.port || 6432,
        status: matched ? nodeStatusForTopologyDot(matched) : 'unknown',
        pool_mode: cluster.labels.pgbouncer.pool_mode || 'transaction'
      };
    }
    if (pgbouncerNodes[0]) {
      return {
        ip: pgbouncerNodes[0].ip,
        port: pgbouncerNodes[0].port || 6432,
        status: nodeStatusForTopologyDot(pgbouncerNodes[0]),
        pool_mode: 'transaction'
      };
    }
    return null;
  }, [pgbouncerService, cluster.labels?.pgbouncer, pgbouncerNodes, cluster.nodes]);
  
  const haproxyInfo = useMemo(() => {
    if (haproxyService) {
      return {
        ip: haproxyService.node,
        port: haproxyService.port || 5432,
        status: haproxyService.status || 'running'
      };
    }
    // Check both "haproxy" and "load_balancer" keys for compatibility
    const haproxyLabel = cluster.labels?.haproxy || cluster.labels?.load_balancer;
    if (haproxyLabel) {
      // Extract port from endpoint if port is not directly available
      let port = haproxyLabel.port || 5432;
      if (haproxyLabel.endpoint && typeof haproxyLabel.endpoint === 'string') {
        const endpointParts = haproxyLabel.endpoint.split(':');
        if (endpointParts.length > 1) {
          const parsedPort = parseInt(endpointParts[1], 10);
          if (!isNaN(parsedPort)) {
            port = parsedPort;
          }
        }
      }
      const ip =
        haproxyLabel.node_ip ||
        haproxyLabel.ip ||
        (haproxyLabel.endpoint ? haproxyLabel.endpoint.split(':')[0] : null);
      const matched = findTopologyNodeByIp(cluster.nodes, ip);
      return {
        ip,
        port: port,
        status: matched ? nodeStatusForTopologyDot(matched) : 'unknown'
      };
    }
    if (haproxyNodes[0]) {
      return {
        ip: haproxyNodes[0].ip,
        port: haproxyNodes[0].port || 5432,
        status: nodeStatusForTopologyDot(haproxyNodes[0])
      };
    }
    return null;
  }, [haproxyService, cluster.labels?.haproxy, cluster.labels?.load_balancer, haproxyNodes, cluster.nodes]);

  // Galera: all nodes accept read and write (multi-master)
  const isGalera = isMySQL && (topologyLower.includes('galera') || topologyLower.includes('multi-master') || topologyLower.includes('wsrep') || (primaryNodes.length > 1 && replicaNodes.length === 0));

  // Connection flow
  const connectionFlow = isRedis 
    ? (isRedisCluster ? 'Redis Cluster (Sharded)' : 
       isRedisSentinel ? 'Sentinel → Redis Master/Replica' : 
       'Master → Replica Replication')
    : isGalera
      ? 'Multi-master: all nodes accept read and write (Galera)'
      : (cluster.labels?.pgbouncer?.connection_flow || 
         (hasHAProxy && hasPgBouncer ? 'HAProxy → PgBouncer → Database' :
          hasPgBouncer ? 'PgBouncer → Database' :
          hasHAProxy ? 'HAProxy → Database' : 'Direct Connection'));

  // Empty state
  const hasNodes = isRedis 
    ? (primaryNodes.length > 0 || replicaNodes.length > 0 || clusterNodes.length > 0)
    : (primaryNodes.length > 0 || replicaNodes.length > 0 || hasPgBouncer || hasHAProxy);
    
  if (!hasNodes) {
    return (
      <div className="flex flex-col items-center justify-center py-16">
        <Database className="h-16 w-16 text-gray-300 dark:text-neutral-600 mb-4" />
        <p className="text-lg font-medium text-gray-500 dark:text-neutral-400">No cluster components detected</p>
        <p className="text-sm text-gray-400 dark:text-neutral-500 mt-1">Components will appear here once the cluster is provisioned</p>
      </div>
    );
  }

  // Redis Topology Rendering
  if (isRedis) {
    return (
      <div className="w-full py-6">
        {/* Legend */}
        <div className="flex flex-wrap justify-center gap-3 mb-6 px-4">
          {isRedisCluster ? (
            <div className="flex items-center gap-2 px-3 py-1.5 rounded-full bg-red-50 dark:bg-red-950/30 border border-red-200 dark:border-red-800">
              <div className="w-3 h-3 rounded bg-red-500"></div>
              <span className="text-xs font-medium text-red-700 dark:text-red-300">Cluster Node</span>
            </div>
          ) : (
            <>
              <div className="flex items-center gap-2 px-3 py-1.5 rounded-full bg-red-50 dark:bg-red-950/30 border border-red-200 dark:border-red-800">
                <div className="w-3 h-3 rounded bg-red-500"></div>
                <span className="text-xs font-medium text-red-700 dark:text-red-300">Master</span>
              </div>
              {replicaNodes.length > 0 && (
                <div className="flex items-center gap-2 px-3 py-1.5 rounded-full bg-orange-50 dark:bg-orange-950/30 border border-orange-200 dark:border-orange-800">
                  <div className="w-3 h-3 rounded bg-orange-500"></div>
                  <span className="text-xs font-medium text-orange-700 dark:text-orange-300">Replica</span>
                </div>
              )}
              {isRedisSentinel && (
                <div className="flex items-center gap-2 px-3 py-1.5 rounded-full bg-purple-50 dark:bg-purple-950/30 border border-purple-200 dark:border-purple-800">
                  <div className="w-3 h-3 rounded bg-purple-500"></div>
                  <span className="text-xs font-medium text-purple-700 dark:text-purple-300">Sentinel</span>
                </div>
              )}
            </>
          )}
        </div>

        {/* Connection Flow Banner */}
        <div className="flex justify-center mb-6 px-4">
          <div className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-gradient-to-r from-red-50 to-orange-50 dark:from-red-950/30 dark:to-orange-950/30 border border-red-200 dark:border-red-800 shadow-sm">
            <Info className="h-4 w-4 text-red-500" />
            <span className="text-sm text-gray-700 dark:text-neutral-300">
              <strong className="text-red-900 dark:text-red-100">Topology:</strong> {connectionFlow}
            </span>
          </div>
        </div>

        {/* Redis Topology Diagram */}
        <div className="flex flex-col items-center px-4">
          
          {/* Sentinel Layer (if Sentinel topology) */}
          {isRedisSentinel && (
            <>
              <div className="flex flex-wrap justify-center gap-4 mb-4">
                {[...primaryNodes, ...replicaNodes].map((node, idx) => (
                  <div key={`sentinel-${node.id || idx}`} className="w-48 rounded-xl border-2 border-purple-300 bg-gradient-to-br from-purple-50 via-white to-purple-50 p-3 shadow-md dark:border-purple-600 dark:from-purple-950/50 dark:via-neutral-900 dark:to-purple-950/50">
                    <div className="flex items-center justify-between mb-2">
                      <div className="flex items-center gap-2">
                        <div className="p-1.5 rounded-lg bg-purple-100 dark:bg-purple-900/50">
                          <Activity className="h-4 w-4 text-purple-600 dark:text-purple-400" />
                        </div>
                        <span className="font-bold text-sm text-purple-900 dark:text-purple-100">Sentinel</span>
                      </div>
                      <StatusDot status="running" />
                    </div>
                    <div className="text-xs bg-purple-50/50 dark:bg-purple-950/30 rounded-lg p-2 border border-purple-100 dark:border-purple-800">
                      <div className="flex justify-between">
                        <span className="text-purple-600 dark:text-purple-400">IP</span>
                        <span className="font-mono font-semibold text-purple-900 dark:text-purple-100">{node.ip}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-purple-600 dark:text-purple-400">Port</span>
                        <span className="font-mono font-semibold text-purple-900 dark:text-purple-100">26379</span>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
              <ConnectionArrow direction="down" label="Monitors & Failover" color="purple" />
            </>
          )}

          {/* Redis Cluster Nodes (if Cluster topology) */}
          {isRedisCluster ? (
            <div className="flex flex-wrap justify-center gap-4">
              {clusterNodes.length > 0 ? clusterNodes.map((node, idx) => (
                <div key={`cluster-${node.id || idx}`} className="relative">
                  <div className="w-64 rounded-2xl border-2 border-red-300 bg-gradient-to-br from-red-50 via-white to-red-50 p-4 shadow-lg hover:shadow-xl transition-shadow dark:border-red-600 dark:from-red-950/50 dark:via-neutral-900 dark:to-red-950/50">
                    <div className="absolute -top-3 left-1/2 -translate-x-1/2">
                      <span className="inline-flex items-center gap-1.5 rounded-full bg-gradient-to-r from-red-500 to-red-600 px-3 py-1 text-xs font-bold text-white shadow-md">
                        <Database className="h-3 w-3" />
                        SHARD {idx + 1}
                      </span>
                    </div>
                    <div className="flex items-center justify-between mb-3 mt-2">
                      <div className="flex items-center gap-2">
                        <div className="p-2 rounded-xl bg-red-100 dark:bg-red-900/50">
                          <Database className="h-5 w-5 text-red-600 dark:text-red-400" />
                        </div>
                        <div>
                          <p className="font-bold text-red-900 dark:text-red-100">Redis</p>
                          <p className="text-xs text-red-500 dark:text-red-400">v{cluster.version || '7.2'}</p>
                        </div>
                      </div>
                      <StatusDot status={nodeStatusForTopologyDot(node)} />
                    </div>
                    <div className="space-y-1.5 text-sm bg-red-50/50 dark:bg-red-950/30 rounded-xl p-2.5 border border-red-100 dark:border-red-800">
                      <div className="flex justify-between">
                        <span className="text-red-600 dark:text-red-400">IP</span>
                        <span className="font-mono font-semibold text-red-900 dark:text-red-100">{node.ip}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-red-600 dark:text-red-400">Port</span>
                        <span className="font-mono font-semibold text-red-900 dark:text-red-100">{node.port || 6379}</span>
                      </div>
                    </div>
                  </div>
                </div>
              )) : [...primaryNodes, ...replicaNodes].map((node, idx) => (
                <div key={`cluster-${node.id || idx}`} className="relative">
                  <div className="w-64 rounded-2xl border-2 border-red-300 bg-gradient-to-br from-red-50 via-white to-red-50 p-4 shadow-lg hover:shadow-xl transition-shadow dark:border-red-600 dark:from-red-950/50 dark:via-neutral-900 dark:to-red-950/50">
                    <div className="absolute -top-3 left-1/2 -translate-x-1/2">
                      <span className="inline-flex items-center gap-1.5 rounded-full bg-gradient-to-r from-red-500 to-red-600 px-3 py-1 text-xs font-bold text-white shadow-md">
                        <Database className="h-3 w-3" />
                        NODE {idx + 1}
                      </span>
                    </div>
                    <div className="flex items-center justify-between mb-3 mt-2">
                      <div className="flex items-center gap-2">
                        <div className="p-2 rounded-xl bg-red-100 dark:bg-red-900/50">
                          <Database className="h-5 w-5 text-red-600 dark:text-red-400" />
                        </div>
                        <div>
                          <p className="font-bold text-red-900 dark:text-red-100">Redis</p>
                          <p className="text-xs text-red-500 dark:text-red-400">v{cluster.version || '7.2'}</p>
                        </div>
                      </div>
                      <StatusDot status={nodeStatusForTopologyDot(node)} />
                    </div>
                    <div className="space-y-1.5 text-sm bg-red-50/50 dark:bg-red-950/30 rounded-xl p-2.5 border border-red-100 dark:border-red-800">
                      <div className="flex justify-between">
                        <span className="text-red-600 dark:text-red-400">IP</span>
                        <span className="font-mono font-semibold text-red-900 dark:text-red-100">{node.ip}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-red-600 dark:text-red-400">Port</span>
                        <span className="font-mono font-semibold text-red-900 dark:text-red-100">{node.port || 6379}</span>
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            /* Master-Replica Topology */
            <div className="flex flex-wrap justify-center items-center gap-4">
              {/* Master Nodes */}
              {primaryNodes.map((node, idx) => (
                <div key={`master-${node.id || idx}`} className="relative flex items-center">
                  <div className="w-64 rounded-2xl border-2 border-red-300 bg-gradient-to-br from-red-50 via-white to-red-50 p-4 shadow-lg hover:shadow-xl transition-shadow dark:border-red-600 dark:from-red-950/50 dark:via-neutral-900 dark:to-red-950/50">
                    <div className="absolute -top-3 left-1/2 -translate-x-1/2">
                      <span className="inline-flex items-center gap-1.5 rounded-full bg-gradient-to-r from-red-500 to-red-600 px-3 py-1 text-xs font-bold text-white shadow-md">
                        <Activity className="h-3 w-3" />
                        MASTER
                      </span>
                    </div>
                    <div className="flex items-center justify-between mb-3 mt-2">
                      <div className="flex items-center gap-2">
                        <div className="p-2 rounded-xl bg-red-100 dark:bg-red-900/50">
                          <Database className="h-5 w-5 text-red-600 dark:text-red-400" />
                        </div>
                        <div>
                          <p className="font-bold text-red-900 dark:text-red-100">Redis</p>
                          <p className="text-xs text-red-500 dark:text-red-400">v{cluster.version || '7.2'}</p>
                        </div>
                      </div>
                      <StatusDot status={nodeStatusForTopologyDot(node)} />
                    </div>
                    <div className="space-y-1.5 text-sm bg-red-50/50 dark:bg-red-950/30 rounded-xl p-2.5 border border-red-100 dark:border-red-800">
                      <div className="flex justify-between">
                        <span className="text-red-600 dark:text-red-400">IP</span>
                        <span className="font-mono font-semibold text-red-900 dark:text-red-100">{node.ip}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-red-600 dark:text-red-400">Port</span>
                        <span className="font-mono font-semibold text-red-900 dark:text-red-100">{node.port || 6379}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-red-600 dark:text-red-400">Mode</span>
                        <span className="font-bold text-red-700 dark:text-red-200">Read/Write</span>
                      </div>
                    </div>
                  </div>
                  
                  {/* Replication Arrow */}
                  {replicaNodes.length > 0 && idx === primaryNodes.length - 1 && (
                    <div className="relative hidden lg:flex flex-col items-center mx-2">
                      <ConnectionArrow direction="right" color="orange" />
                      <span className="text-[10px] text-orange-600 dark:text-orange-400 whitespace-nowrap font-medium bg-orange-50 dark:bg-orange-950/50 px-2 py-0.5 rounded mt-1">
                        Replication
                      </span>
                    </div>
                  )}
                </div>
              ))}
              
              {/* Replica Nodes */}
              {replicaNodes.map((node, idx) => (
                <div key={`replica-${node.id || idx}`} className="relative">
                  <div className="w-64 rounded-2xl border-2 border-orange-300 bg-gradient-to-br from-orange-50 via-white to-orange-50 p-4 shadow-lg hover:shadow-xl transition-shadow dark:border-orange-600 dark:from-orange-950/50 dark:via-neutral-900 dark:to-orange-950/50">
                    <div className="absolute -top-3 left-1/2 -translate-x-1/2">
                      <span className="inline-flex items-center gap-1.5 rounded-full bg-gradient-to-r from-orange-500 to-orange-600 px-3 py-1 text-xs font-bold text-white shadow-md">
                        <Server className="h-3 w-3" />
                        REPLICA
                      </span>
                    </div>
                    <div className="flex items-center justify-between mb-3 mt-2">
                      <div className="flex items-center gap-2">
                        <div className="p-2 rounded-xl bg-orange-100 dark:bg-orange-900/50">
                          <Database className="h-5 w-5 text-orange-600 dark:text-orange-400" />
                        </div>
                        <div>
                          <p className="font-bold text-orange-900 dark:text-orange-100">Redis</p>
                          <p className="text-xs text-orange-500 dark:text-orange-400">v{cluster.version || '7.2'}</p>
                        </div>
                      </div>
                      <StatusDot status={nodeStatusForTopologyDot(node)} />
                    </div>
                    <div className="space-y-1.5 text-sm bg-orange-50/50 dark:bg-orange-950/30 rounded-xl p-2.5 border border-orange-100 dark:border-orange-800">
                      <div className="flex justify-between">
                        <span className="text-orange-600 dark:text-orange-400">IP</span>
                        <span className="font-mono font-semibold text-orange-900 dark:text-orange-100">{node.ip}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-orange-600 dark:text-orange-400">Port</span>
                        <span className="font-mono font-semibold text-orange-900 dark:text-orange-100">{node.port || 6379}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-orange-600 dark:text-orange-400">Mode</span>
                        <span className="font-bold text-orange-700 dark:text-orange-200">Read Only</span>
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Replication Info (Mobile) */}
          {!isRedisCluster && replicaNodes.length > 0 && (
            <div className="lg:hidden flex items-center gap-2 text-xs text-orange-600 dark:text-orange-400 bg-orange-50 dark:bg-orange-950/30 px-4 py-2 rounded-full mt-4 border border-orange-200 dark:border-orange-800">
              <ArrowRight className="h-4 w-4" />
              <span className="font-medium">Async Replication: Master → Replica</span>
            </div>
          )}
        </div>

        {/* Connection Endpoints */}
        {cluster.endpoints && Object.keys(cluster.endpoints).length > 0 && (
          <div className="mt-8 max-w-3xl mx-auto px-4">
            <div className="rounded-2xl border border-red-200 bg-white dark:border-red-800 dark:bg-neutral-900 overflow-hidden shadow-sm">
              <div className="px-5 py-4 bg-gradient-to-r from-red-50 to-white dark:from-red-950/30 dark:to-neutral-900 border-b border-red-200 dark:border-red-800">
                <h4 className="font-bold text-red-900 dark:text-red-100 flex items-center gap-2">
                  <Network className="h-5 w-5 text-red-500" />
                  Connection Endpoints
                </h4>
              </div>
              <div className="p-5">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  {Object.entries(cluster.endpoints).map(([key, value]) => (
                    <div key={key} className="group flex items-center justify-between p-4 rounded-xl bg-red-50 dark:bg-red-950/20 border border-red-100 dark:border-red-900 hover:border-red-300 dark:hover:border-red-600 transition-all hover:shadow-md">
                      <span className="text-sm text-red-600 dark:text-red-400 capitalize font-medium">{key.replace(/_/g, ' ')}</span>
                      <code className="text-sm font-mono text-red-900 dark:text-red-100 bg-white dark:bg-neutral-900 px-3 py-1.5 rounded-lg border border-red-200 dark:border-red-800">{value}</code>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Data Flow Summary */}
        <div className="mt-4 max-w-3xl mx-auto px-4">
          <div className="rounded-2xl border border-red-200 bg-white dark:border-red-800 dark:bg-neutral-900 overflow-hidden shadow-sm">
            <div className="px-5 py-4 bg-gradient-to-r from-red-50 to-white dark:from-red-950/30 dark:to-neutral-900 border-b border-red-200 dark:border-red-800">
              <h4 className="font-bold text-red-900 dark:text-red-100 flex items-center gap-2">
                <Activity className="h-5 w-5 text-red-500" />
                Data Flow
              </h4>
            </div>
            <div className="p-5 space-y-3">
              {isRedisCluster ? (
                <>
                  <div className="flex items-start gap-3 p-3 rounded-xl bg-red-50 dark:bg-red-950/20 border border-red-100 dark:border-red-900/30">
                    <span className="mt-1 w-2.5 h-2.5 rounded-full bg-red-500 flex-shrink-0"></span>
                    <div>
                      <p className="font-semibold text-red-900 dark:text-red-100">Sharded Cluster</p>
                      <p className="text-sm text-red-700 dark:text-red-300">
                        Data automatically distributed across {clusterNodes.length || (primaryNodes.length + replicaNodes.length)} nodes using hash slots
                      </p>
                    </div>
                  </div>
                  <div className="flex items-start gap-3 p-3 rounded-xl bg-orange-50 dark:bg-orange-950/20 border border-orange-100 dark:border-orange-900/30">
                    <span className="mt-1 w-2.5 h-2.5 rounded-full bg-orange-500 flex-shrink-0"></span>
                    <div>
                      <p className="font-semibold text-orange-900 dark:text-orange-100">Automatic Failover</p>
                      <p className="text-sm text-orange-700 dark:text-orange-300">
                        Cluster manages failover automatically when nodes become unavailable
                      </p>
                    </div>
                  </div>
                </>
              ) : (
                <>
                  {isRedisSentinel && (
                    <div className="flex items-start gap-3 p-3 rounded-xl bg-purple-50 dark:bg-purple-950/20 border border-purple-100 dark:border-purple-900/30">
                      <span className="mt-1 w-2.5 h-2.5 rounded-full bg-purple-500 flex-shrink-0"></span>
                      <div>
                        <p className="font-semibold text-purple-900 dark:text-purple-100">Sentinel Monitoring</p>
                        <p className="text-sm text-purple-700 dark:text-purple-300">
                          Sentinel monitors master/replica health and handles automatic failover
                        </p>
                      </div>
                    </div>
                  )}
                  <div className="flex items-start gap-3 p-3 rounded-xl bg-red-50 dark:bg-red-950/20 border border-red-100 dark:border-red-900/30">
                    <span className="mt-1 w-2.5 h-2.5 rounded-full bg-red-500 flex-shrink-0"></span>
                    <div>
                      <p className="font-semibold text-red-900 dark:text-red-100">Write Operations</p>
                      <p className="text-sm text-red-700 dark:text-red-300">
                        SET/HSET/LPUSH routed to Master ({primaryNodes[0]?.ip}:{primaryNodes[0]?.port || 6379})
                      </p>
                    </div>
                  </div>
                  {replicaNodes.length > 0 && (
                    <>
                      <div className="flex items-start gap-3 p-3 rounded-xl bg-orange-50 dark:bg-orange-950/20 border border-orange-100 dark:border-orange-900/30">
                        <span className="mt-1 w-2.5 h-2.5 rounded-full bg-orange-500 flex-shrink-0"></span>
                        <div>
                          <p className="font-semibold text-orange-900 dark:text-orange-100">Read Operations</p>
                          <p className="text-sm text-orange-700 dark:text-orange-300">
                            GET/HGET/LRANGE can be distributed to {replicaNodes.length} replica(s)
                          </p>
                        </div>
                      </div>
                      <div className="flex items-start gap-3 p-3 rounded-xl bg-amber-50 dark:bg-amber-950/20 border border-amber-100 dark:border-amber-900/30">
                        <span className="mt-1 w-2.5 h-2.5 rounded-full bg-amber-500 flex-shrink-0"></span>
                        <div>
                          <p className="font-semibold text-amber-900 dark:text-amber-100">Async Replication</p>
                          <p className="text-sm text-amber-700 dark:text-amber-300">
                            Data replicated asynchronously from Master to Replica(s)
                          </p>
                        </div>
                      </div>
                    </>
                  )}
                </>
              )}
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="w-full py-6">
      {/* Legend */}
      <div className="flex flex-wrap justify-center gap-3 mb-6 px-4">
        {hasHAProxy && (
          <div className="flex items-center gap-2 px-3 py-1.5 rounded-full bg-indigo-50 dark:bg-indigo-950/30 border border-indigo-200 dark:border-indigo-800">
            <div className="w-3 h-3 rounded bg-indigo-500"></div>
            <span className="text-xs font-medium text-indigo-700 dark:text-indigo-300">HAProxy</span>
          </div>
        )}
        {hasPgBouncer && (
          <div className="flex items-center gap-2 px-3 py-1.5 rounded-full bg-orange-50 dark:bg-orange-950/30 border border-orange-200 dark:border-orange-800">
            <div className="w-3 h-3 rounded bg-orange-500"></div>
            <span className="text-xs font-medium text-orange-700 dark:text-orange-300">PgBouncer</span>
          </div>
        )}
        <div className="flex items-center gap-2 px-3 py-1.5 rounded-full bg-blue-50 dark:bg-blue-950/30 border border-blue-200 dark:border-blue-800">
          <div className="w-3 h-3 rounded bg-blue-500"></div>
          <span className="text-xs font-medium text-blue-700 dark:text-blue-300">Primary</span>
        </div>
        {hasReplicas && (
          <div className="flex items-center gap-2 px-3 py-1.5 rounded-full bg-green-50 dark:bg-green-950/30 border border-green-200 dark:border-green-800">
            <div className="w-3 h-3 rounded bg-green-500"></div>
            <span className="text-xs font-medium text-green-700 dark:text-green-300">Replica</span>
          </div>
        )}
      </div>

      {/* Connection Flow Banner */}
      <div className="flex justify-center mb-6 px-4">
        <div className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-gradient-to-r from-gray-50 to-gray-100 dark:from-neutral-800 dark:to-neutral-900 border border-gray-200 dark:border-neutral-700 shadow-sm">
          <Info className="h-4 w-4 text-blue-500" />
          <span className="text-sm text-gray-700 dark:text-neutral-300">
            <strong className="text-gray-900 dark:text-white">Connection Flow:</strong> {connectionFlow}
          </span>
        </div>
      </div>

      {/* Topology Diagram */}
      <div className="flex flex-col items-center px-4">
        
        {/* Layer 1: Load Balancer / Connection Pooler */}
        {hasMiddleLayer && (
          <>
            <div className="flex flex-wrap justify-center gap-6">
              {/* HAProxy Card */}
              {hasHAProxy && haproxyInfo && (
                <div className="w-72 rounded-2xl border-2 border-indigo-300 bg-gradient-to-br from-indigo-50 via-white to-indigo-50 p-5 shadow-lg hover:shadow-xl transition-shadow dark:border-indigo-600 dark:from-indigo-950/50 dark:via-neutral-900 dark:to-indigo-950/50">
                  <div className="flex items-center justify-between mb-4">
                    <div className="flex items-center gap-3">
                      <div className="p-2.5 rounded-xl bg-indigo-100 dark:bg-indigo-900/50 shadow-sm">
                        <Network className="h-6 w-6 text-indigo-600 dark:text-indigo-400" />
                      </div>
                      <div>
                        <p className="font-bold text-lg text-indigo-900 dark:text-indigo-100">HAProxy</p>
                        <p className="text-xs text-indigo-500 dark:text-indigo-400">Load Balancer</p>
                      </div>
                    </div>
                    <StatusDot status={haproxyInfo.status} />
                  </div>
                  <div className="space-y-2 text-sm bg-indigo-50/50 dark:bg-indigo-950/30 rounded-xl p-3 border border-indigo-100 dark:border-indigo-800">
                    <div className="flex justify-between">
                      <span className="text-indigo-600 dark:text-indigo-400">IP Address</span>
                      <span className="font-mono font-semibold text-indigo-900 dark:text-indigo-100">{haproxyInfo.ip}</span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-indigo-600 dark:text-indigo-400">Port</span>
                      <span className="font-mono font-semibold text-indigo-900 dark:text-indigo-100">{haproxyInfo.port}</span>
                    </div>
                  </div>
                </div>
              )}
              
              {/* PgBouncer Card */}
              {hasPgBouncer && pgbouncerInfo && (
                <div className="w-72 rounded-2xl border-2 border-orange-300 bg-gradient-to-br from-orange-50 via-white to-orange-50 p-5 shadow-lg hover:shadow-xl transition-shadow dark:border-orange-600 dark:from-orange-950/50 dark:via-neutral-900 dark:to-orange-950/50">
                  <div className="flex items-center justify-between mb-4">
                    <div className="flex items-center gap-3">
                      <div className="p-2.5 rounded-xl bg-orange-100 dark:bg-orange-900/50 shadow-sm">
                        <Layers className="h-6 w-6 text-orange-600 dark:text-orange-400" />
                      </div>
                      <div>
                        <p className="font-bold text-lg text-orange-900 dark:text-orange-100">PgBouncer</p>
                        <p className="text-xs text-orange-500 dark:text-orange-400">Connection Pooler</p>
                      </div>
                    </div>
                    <StatusDot status={pgbouncerInfo.status} />
                  </div>
                  <div className="space-y-2 text-sm bg-orange-50/50 dark:bg-orange-950/30 rounded-xl p-3 border border-orange-100 dark:border-orange-800">
                    <div className="flex justify-between">
                      <span className="text-orange-600 dark:text-orange-400">IP Address</span>
                      <span className="font-mono font-semibold text-orange-900 dark:text-orange-100">{pgbouncerInfo.ip}</span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-orange-600 dark:text-orange-400">Port</span>
                      <span className="font-mono font-semibold text-orange-900 dark:text-orange-100">{pgbouncerInfo.port}</span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-orange-600 dark:text-orange-400">Pool Mode</span>
                      <span className="font-semibold text-orange-900 dark:text-orange-100 capitalize">{pgbouncerInfo.pool_mode}</span>
                    </div>
                  </div>
                </div>
              )}
            </div>
            
            {/* Flow Arrow Down */}
            <ConnectionArrow direction="down" label="Database Traffic" color="gray" />
          </>
        )}

        {/* Layer 2: Database Nodes */}
        <div className="flex flex-wrap justify-center items-center gap-4">
          {/* Primary Nodes */}
          {primaryNodes.map((node, idx) => (
            <div key={`primary-${node.id || idx}`} className="relative flex items-center">
              <div className="w-72 rounded-2xl border-2 border-blue-300 bg-gradient-to-br from-blue-50 via-white to-blue-50 p-5 shadow-lg hover:shadow-xl transition-shadow dark:border-blue-600 dark:from-blue-950/50 dark:via-neutral-900 dark:to-blue-950/50">
                {/* Role Badge */}
                <div className="absolute -top-3 left-1/2 -translate-x-1/2">
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-gradient-to-r from-blue-500 to-blue-600 px-4 py-1.5 text-xs font-bold text-white shadow-md">
                    <Activity className="h-3.5 w-3.5" />
                    PRIMARY
                  </span>
                </div>
                
                <div className="flex items-center justify-between mb-4 mt-3">
                  <div className="flex items-center gap-3">
                    <div className="p-2.5 rounded-xl bg-blue-100 dark:bg-blue-900/50 shadow-sm">
                      <Database className="h-6 w-6 text-blue-600 dark:text-blue-400" />
                    </div>
                    <div>
                      <p className="font-bold text-lg text-blue-900 dark:text-blue-100">{getEngineDisplayName()}</p>
                      <p className="text-xs text-blue-500 dark:text-blue-400">v{cluster.version || (isMySQL ? '8.0' : isPostgres ? '17' : '7.2')}</p>
                    </div>
                  </div>
                  <StatusDot status={nodeStatusForTopologyDot(node)} />
                </div>
                
                <div className="space-y-2 text-sm bg-blue-50/50 dark:bg-blue-950/30 rounded-xl p-3 border border-blue-100 dark:border-blue-800">
                  <div className="flex justify-between">
                    <span className="text-blue-600 dark:text-blue-400">IP Address</span>
                    <span className="font-mono font-semibold text-blue-900 dark:text-blue-100">{node.ip}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-blue-600 dark:text-blue-400">Port</span>
                    <span className="font-mono font-semibold text-blue-900 dark:text-blue-100">{node.port || getDefaultPort()}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-blue-600 dark:text-blue-400">Mode</span>
                    <span className="font-bold text-blue-700 dark:text-blue-200">Read/Write</span>
                  </div>
                </div>
              </div>
              
              {/* Replication Arrow */}
              {hasReplicas && idx === primaryNodes.length - 1 && (
                <div className="relative hidden lg:flex flex-col items-center mx-2">
                  <ConnectionArrow direction="right" color="purple" />
                  <span className="text-[10px] text-purple-600 dark:text-purple-400 whitespace-nowrap font-medium bg-purple-50 dark:bg-purple-950/50 px-2 py-0.5 rounded mt-1">
                    Replication
                  </span>
                </div>
              )}
            </div>
          ))}
          
          {/* Replica Nodes */}
          {replicaNodes.map((node, idx) => (
            <div key={`replica-${node.id || idx}`} className="relative">
              <div className="w-72 rounded-2xl border-2 border-green-300 bg-gradient-to-br from-green-50 via-white to-green-50 p-5 shadow-lg hover:shadow-xl transition-shadow dark:border-green-600 dark:from-green-950/50 dark:via-neutral-900 dark:to-green-950/50">
                {/* Role Badge */}
                <div className="absolute -top-3 left-1/2 -translate-x-1/2">
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-gradient-to-r from-green-500 to-green-600 px-4 py-1.5 text-xs font-bold text-white shadow-md">
                    <Server className="h-3.5 w-3.5" />
                    REPLICA
                  </span>
                </div>
                
                <div className="flex items-center justify-between mb-4 mt-3">
                  <div className="flex items-center gap-3">
                    <div className="p-2.5 rounded-xl bg-green-100 dark:bg-green-900/50 shadow-sm">
                      <Database className="h-6 w-6 text-green-600 dark:text-green-400" />
                    </div>
                    <div>
                      <p className="font-bold text-lg text-green-900 dark:text-green-100">{getEngineDisplayName()}</p>
                      <p className="text-xs text-green-500 dark:text-green-400">v{cluster.version || (isMySQL ? '8.0' : isPostgres ? '17' : '7.2')}</p>
                    </div>
                  </div>
                  <StatusDot status={nodeStatusForTopologyDot(node)} />
                </div>
                
                <div className="space-y-2 text-sm bg-green-50/50 dark:bg-green-950/30 rounded-xl p-3 border border-green-100 dark:border-green-800">
                  <div className="flex justify-between">
                    <span className="text-green-600 dark:text-green-400">IP Address</span>
                    <span className="font-mono font-semibold text-green-900 dark:text-green-100">{node.ip}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-green-600 dark:text-green-400">Port</span>
                    <span className="font-mono font-semibold text-green-900 dark:text-green-100">{node.port || getDefaultPort()}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-green-600 dark:text-green-400">Mode</span>
                    <span className="font-bold text-green-700 dark:text-green-200">Read Only</span>
                  </div>
                </div>
              </div>
            </div>
          ))}
        </div>

        {/* Replication Info (Mobile) */}
        {hasReplicas && (
          <div className="lg:hidden flex items-center gap-2 text-xs text-purple-600 dark:text-purple-400 bg-purple-50 dark:bg-purple-950/30 px-4 py-2 rounded-full mt-4 border border-purple-200 dark:border-purple-800">
            <ArrowRight className="h-4 w-4" />
            <span className="font-medium">Streaming Replication: Primary → Replica</span>
          </div>
        )}
      </div>

      {/* Connection Endpoints */}
      {cluster.endpoints && Object.keys(cluster.endpoints).length > 0 && (
        <div className="mt-8 max-w-3xl mx-auto px-4">
          <div className="rounded-2xl border border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-900 overflow-hidden shadow-sm">
            <div className="px-5 py-4 bg-gradient-to-r from-gray-50 to-white dark:from-neutral-800 dark:to-neutral-900 border-b border-gray-200 dark:border-neutral-700">
              <h4 className="font-bold text-gray-900 dark:text-white flex items-center gap-2">
                <Network className="h-5 w-5 text-blue-500" />
                Connection Endpoints
              </h4>
            </div>
            <div className="p-5">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                {Object.entries(cluster.endpoints).map(([key, value]) => (
                  <div key={key} className="group flex items-center justify-between p-4 rounded-xl bg-gray-50 dark:bg-neutral-800 border border-gray-100 dark:border-neutral-700 hover:border-blue-300 dark:hover:border-blue-600 transition-all hover:shadow-md">
                    <span className="text-sm text-gray-600 dark:text-neutral-400 capitalize font-medium">{key.replace(/_/g, ' ')}</span>
                    <code className="text-sm font-mono text-gray-900 dark:text-white bg-white dark:bg-neutral-900 px-3 py-1.5 rounded-lg border border-gray-200 dark:border-neutral-700">{value}</code>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Data Flow Summary */}
      <div className="mt-4 max-w-3xl mx-auto px-4">
        <div className="rounded-2xl border border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-900 overflow-hidden shadow-sm">
          <div className="px-5 py-4 bg-gradient-to-r from-gray-50 to-white dark:from-neutral-800 dark:to-neutral-900 border-b border-gray-200 dark:border-neutral-700">
            <h4 className="font-bold text-gray-900 dark:text-white flex items-center gap-2">
              <Activity className="h-5 w-5 text-purple-500" />
              Data Flow
            </h4>
          </div>
          <div className="p-5 space-y-3">
            {hasHAProxy && (
              <div className="flex items-start gap-3 p-3 rounded-xl bg-indigo-50 dark:bg-indigo-950/20 border border-indigo-100 dark:border-indigo-900/30">
                <span className="mt-1 w-2.5 h-2.5 rounded-full bg-indigo-500 flex-shrink-0"></span>
                <div>
                  <p className="font-semibold text-indigo-900 dark:text-indigo-100">HAProxy Load Balancing</p>
                  <p className="text-sm text-indigo-700 dark:text-indigo-300">
                    Distributes incoming connections to database nodes ({haproxyInfo?.ip}:{haproxyInfo?.port})
                  </p>
                </div>
              </div>
            )}
            {hasPgBouncer && (
              <div className="flex items-start gap-3 p-3 rounded-xl bg-orange-50 dark:bg-orange-950/20 border border-orange-100 dark:border-orange-900/30">
                <span className="mt-1 w-2.5 h-2.5 rounded-full bg-orange-500 flex-shrink-0"></span>
                <div>
                  <p className="font-semibold text-orange-900 dark:text-orange-100">PgBouncer Connection Pooling</p>
                  <p className="text-sm text-orange-700 dark:text-orange-300">
                    Manages connections in <strong>{pgbouncerInfo?.pool_mode}</strong> mode ({pgbouncerInfo?.ip}:{pgbouncerInfo?.port})
                  </p>
                </div>
              </div>
            )}
            {isGalera ? (
              <div className="flex items-start gap-3 p-3 rounded-xl bg-blue-50 dark:bg-blue-950/20 border border-blue-100 dark:border-blue-900/30">
                <span className="mt-1 w-2.5 h-2.5 rounded-full bg-blue-500 flex-shrink-0"></span>
                <div>
                  <p className="font-semibold text-blue-900 dark:text-blue-100">Read and Write (Multi-master)</p>
                  <p className="text-sm text-blue-700 dark:text-blue-300">
                    All {primaryNodes.length} node(s) accept both read and write. Connect to any endpoint for load distribution.
                  </p>
                </div>
              </div>
            ) : (
              <>
                <div className="flex items-start gap-3 p-3 rounded-xl bg-blue-50 dark:bg-blue-950/20 border border-blue-100 dark:border-blue-900/30">
                  <span className="mt-1 w-2.5 h-2.5 rounded-full bg-blue-500 flex-shrink-0"></span>
                  <div>
                    <p className="font-semibold text-blue-900 dark:text-blue-100">Write Operations</p>
                    <p className="text-sm text-blue-700 dark:text-blue-300">
                      INSERT/UPDATE/DELETE routed to Primary ({primaryNodes[0]?.ip}:{primaryNodes[0]?.port || 5432})
                    </p>
                  </div>
                </div>
                {hasReplicas && (
                  <>
                    <div className="flex items-start gap-3 p-3 rounded-xl bg-green-50 dark:bg-green-950/20 border border-green-100 dark:border-green-900/30">
                      <span className="mt-1 w-2.5 h-2.5 rounded-full bg-green-500 flex-shrink-0"></span>
                      <div>
                        <p className="font-semibold text-green-900 dark:text-green-100">Read Operations</p>
                        <p className="text-sm text-green-700 dark:text-green-300">
                          SELECT queries distributed to {replicaNodes.length} replica(s)
                        </p>
                      </div>
                    </div>
                    <div className="flex items-start gap-3 p-3 rounded-xl bg-purple-50 dark:bg-purple-950/20 border border-purple-100 dark:border-purple-900/30">
                      <span className="mt-1 w-2.5 h-2.5 rounded-full bg-purple-500 flex-shrink-0"></span>
                      <div>
                        <p className="font-semibold text-purple-900 dark:text-purple-100">Streaming Replication</p>
                        <p className="text-sm text-purple-700 dark:text-purple-300">
                          Asynchronous replication from Primary to Replica(s)
                        </p>
                      </div>
                    </div>
                  </>
                )}
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

export default TopologyDiagram;

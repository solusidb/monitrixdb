"use client";
import { useState, useEffect, useRef } from 'react';
import { useRouter } from 'next/navigation';
import { ChevronLeft, ChevronRight, Check, Database, Info, Loader2, CheckCircle2, XCircle } from 'lucide-react';
import { api } from '@/lib/api';
import { toast } from 'react-toastify';
import { ClusterProvisioningProgress } from './ClusterProvisioningProgress';
import { useRBAC } from '@/hooks/useRBAC';
import { useCompanyProfile } from '@/components/company/CompanyProfileProvider';

// Database types — offline fallback; SSOT is version_matrix.yml via API
const DEFAULT_DATABASE_TYPES = {
  'mysql-galera': {
    label: 'MySQL Galera Cluster',
    vendors: ['mariadb', 'percona'],
    topology: 'ha',
    info: {
      year: '1995',
      description: 'MySQL is one of the most popular open-source relational database management systems',
      capabilities: [
        'Synchronous multi-master replication',
        'High availability and automatic failover',
        'Real-time consistency across all nodes',
        'No master-slave limitations',
        'Active-active architecture'
      ],
      useCases: ['High-traffic web applications', 'E-commerce platforms', 'Content management systems', 'Real-time analytics']
    }
  },
  'mysql-replication': {
    label: 'MySQL Replication',
    vendors: ['mysql', 'mariadb', 'percona'],
    topology: 'primary-replica',
    info: {
      year: '1995',
      description: 'Asynchronous replication for MySQL with read scaling capabilities',
      capabilities: [
        'Primary-replica architecture',
        'Read scaling across replicas',
        'Binary log replication',
        'Automated failover support',
        'Backup and disaster recovery'
      ],
      useCases: ['Read-heavy applications', 'Reporting and analytics', 'Disaster recovery', 'Geographic distribution']
    }
  },
  'mysql-orchestrator-proxysql': {
    label: 'MySQL + Orchestrator + ProxySQL',
    vendors: ['mysql', 'mariadb', 'percona'],
    topology: 'orchestrator-proxysql',
    info: {
      year: '2015',
      description: 'Primary-replica MySQL with Orchestrator failover and ProxySQL routing',
      capabilities: [
        'Automated topology discovery and failover (Orchestrator)',
        'Connection pooling and query routing (ProxySQL)',
        'Read/write split at the proxy layer',
        'Prometheus metrics via ProxySQL REST',
      ],
      useCases: ['Production MySQL HA', 'Connection-heavy apps', 'Safe planned failovers'],
    },
  },
  'postgresql': {
    label: 'PostgreSQL HA (Patroni)',
    vendors: ['postgresql'],
    topology: 'ha',
    info: {
      year: '1996',
      description: 'PostgreSQL with Patroni + etcd for automatic failover (HA)',
      capabilities: [
        'Automatic failover via Patroni',
        'etcd DCS for consensus',
        'ACID compliant transactions',
        'JSON and JSONB support',
        'Advanced indexing (GIN, GiST, BRIN)',
        'Full-text search',
        'PostGIS for geospatial data',
        'Extensible with custom functions'
      ],
      useCases: ['Enterprise HA applications', 'Geospatial systems', 'Data warehousing', 'Complex queries and analytics']
    }
  },
  'postgresql-standalone': {
    label: 'PostgreSQL Standalone',
    vendors: ['postgresql'],
    topology: 'single',
    info: {
      year: '1996',
      description: 'Single-node PostgreSQL (systemd) without Patroni or etcd',
      capabilities: [
        'Simple single-instance deployment',
        'No etcd / Patroni overhead',
        'ACID compliant transactions',
        'JSON and JSONB support',
        'Full-text search',
        'Ideal for lab, demo, and non-HA workloads'
      ],
      useCases: ['Development single node', 'Small apps without HA', 'Evaluation']
    }
  },
  'postgresql-master-master': {
    label: 'PostgreSQL Master-Master (pgedge)',
    vendors: ['postgresql'],
    topology: 'master-master',
    version_filter: ['17', '16', '15'],
    info: {
      year: '1996',
      description: 'PostgreSQL with master-master replication using pgedge for active-active multi-master setup',
      capabilities: [
        'Multi-master replication',
        'Active-active architecture',
        'Bidirectional replication',
        'High availability across all nodes',
        'Write scaling capabilities',
        'Automatic conflict resolution',
        'Logical replication support'
      ],
      useCases: ['Multi-region deployments', 'Active-active applications', 'Write scaling', 'Geographic distribution', 'High availability requirements']
    }
  },
  'timescaledb': {
    label: 'TimeScaleDB',
    vendors: ['timescaledb'],
    topology: 'ha',
    info: {
      year: '2017',
      description: 'PostgreSQL extension optimized for time-series data and IoT applications',
      capabilities: [
        'Automatic partitioning by time',
        'Continuous aggregates for fast queries',
        'Compression for storage efficiency',
        'Real-time and historical analytics',
        'SQL interface with time-series functions'
      ],
      useCases: ['IoT and sensor data', 'Monitoring and metrics', 'Financial data analysis', 'DevOps telemetry']
    }
  },
  'mongodb-replicaset': {
    label: 'MongoDB Replicaset',
    vendors: ['mongodb', 'percona-mongodb'],
    topology: 'ha',
    info: {
      year: '2009',
      description: 'NoSQL document database with automatic replication and failover',
      capabilities: [
        'Document-based storage (BSON)',
        'Automatic replica set failover',
        'Horizontal scaling with sharding',
        'Rich query language',
        'Indexing and aggregation pipelines'
      ],
      useCases: ['Content management', 'Real-time analytics', 'Mobile applications', 'Catalogs and product data']
    }
  },
  'mongodb-shard': {
    label: 'MongoDB Shard',
    vendors: ['mongodb', 'percona-mongodb'],
    topology: 'ha',
    info: {
      year: '2009',
      description: 'Sharded MongoDB cluster for horizontal scaling across multiple nodes',
      capabilities: [
        'Horizontal scaling across shards',
        'Automatic data distribution',
        'Balanced load across nodes',
        'Shard key optimization',
        'Config servers for metadata'
      ],
      useCases: ['Large-scale applications', 'Big data workloads', 'High-volume write operations', 'Distributed data storage']
    }
  },
  'elasticsearch': {
    label: 'Elasticsearch',
    vendors: ['elasticsearch'],
    topology: 'single',
    info: {
      year: '2010',
      description: 'Distributed search and analytics engine',
      capabilities: [
        'Full-text search',
        'Near real-time indexing',
        'Horizontal scaling',
        'Aggregations and analytics',
      ],
      useCases: ['Log analytics', 'Site search', 'Observability', 'Security analytics'],
    },
  },
  'redis-cluster': {
    label: 'Redis Cluster',
    vendors: ['redis', 'valkey'],
    topology: 'redis-cluster',
    info: {
      year: '2009',
      description: 'In-memory data structure store with distributed clustering',
      capabilities: [
        'In-memory data storage',
        'Automatic sharding across nodes',
        'High performance (< 1ms latency)',
        'Data structures (strings, hashes, lists, sets)',
        'Pub/Sub messaging',
        'Lua scripting support'
      ],
      useCases: ['Caching and session storage', 'Real-time analytics', 'Message queues', 'Leaderboards and counters']
    }
  },
  'redis-sentinel': {
    label: 'Redis Sentinel',
    vendors: ['redis', 'valkey'],
    topology: 'redis-sentinel',
    info: {
      year: '2009',
      description: 'High availability solution for Redis with automatic failover',
      capabilities: [
        'Automatic failover detection',
        'Master-replica architecture',
        'Configuration management',
        'Notification system',
        'Monitoring and health checks'
      ],
      useCases: ['High availability caching', 'Session management', 'Real-time data', 'Application caching']
    }
  },
  'redis-replica': {
    label: 'Redis Replica',
    vendors: ['redis', 'valkey'],
    topology: 'redis-replica',
    info: {
      year: '2009',
      description: 'Simple master-slave replication for Redis with read scaling',
      capabilities: [
        'Master-replica architecture',
        'Read scaling via replicas',
        'Simple configuration',
        'Data persistence options',
        'Low latency operations'
      ],
      useCases: ['Read-heavy workloads', 'Caching', 'Session storage', 'Simple HA setup']
    }
  },
  'clickhouse': {
    label: 'ClickHouse',
    vendors: ['clickhouse'],
    topology: 'single',
    info: {
      year: '2016',
      description: 'Columnar OLAP database for real-time analytics and big data',
      capabilities: [
        'Columnar storage and compression',
        'SQL with extensions for analytics',
        'Real-time ingestion and queries',
        'Horizontal scaling and replication',
        'MergeTree and other table engines'
      ],
      useCases: ['Analytics and BI', 'Time-series and logs', 'Real-time dashboards', 'Data warehousing']
    }
  },
  'mssql': {
    label: 'SQL Server',
    vendors: ['mssql'],
    topology: 'single',
    info: {
      year: '2017',
      description: 'Microsoft SQL Server on Linux VM (standalone create & import)',
      capabilities: [
        'T-SQL relational engine on Ubuntu/RHEL',
        'Standalone VM provisioning',
        'Import existing MSSQL instances via SSH',
        'TCP 1433 connectivity'
      ],
      useCases: ['Lift-and-shift to Linux VMs', 'Windows-compatible OLTP apps', 'Mixed database estates']
    }
  }
};

/** Step 1: pick technology family first, then deployment/topology detail */
const TECHNOLOGY_GROUPS: { id: string; label: string; description: string; types: string[] }[] = [
  {
    id: 'postgresql',
    label: 'PostgreSQL',
    description: 'Standalone, HA (Patroni), master-master, and time-series',
    types: ['postgresql-standalone', 'postgresql', 'postgresql-master-master', 'timescaledb'],
  },
  {
    id: 'mysql',
    label: 'MySQL',
    description: 'Galera multi-master, primary-replica, and Orchestrator + ProxySQL',
    types: ['mysql-galera', 'mysql-replication', 'mysql-orchestrator-proxysql'],
  },
  {
    id: 'mongodb',
    label: 'MongoDB',
    description: 'Replica set and sharded clusters',
    types: ['mongodb-replicaset', 'mongodb-shard'],
  },
  {
    id: 'redis',
    label: 'Redis',
    description: 'Cluster, Sentinel, and replica topologies',
    types: ['redis-cluster', 'redis-sentinel', 'redis-replica'],
  },
  {
    id: 'clickhouse',
    label: 'ClickHouse',
    description: 'Columnar OLAP analytics',
    types: ['clickhouse'],
  },
  {
    id: 'mssql',
    label: 'SQL Server',
    description: 'Microsoft SQL Server on Linux',
    types: ['mssql'],
  },
  {
    id: 'elasticsearch',
    label: 'Elasticsearch',
    description: 'Search and analytics engine (single or multi-node)',
    types: ['elasticsearch'],
  },
];

function technologyGroupForType(databaseType: string): string {
  return TECHNOLOGY_GROUPS.find((g) => g.types.includes(databaseType))?.id || '';
}

// Vendor versions mapping
const DEFAULT_VENDOR_VERSIONS: Record<string, string[]> = {
  mariadb: ['11.0', '10.11', '10.10', '10.9', '10.8'],
  percona: ['8.0', '5.7'],
  mysql: ['8.0', '5.7'],
  postgresql: ['18', '17', '16', '15', '14', '13', '12'],
  timescaledb: ['2.30', '2.29', '2.13'],
  mongodb: ['8.0', '7.0', '6.0'],
  'percona-mongodb': ['8.0', '7.0', '6.0'],
  elasticsearch: ['8.15.0', '8.14.0', '7.17.23'],
  redis: ['7.2', '7.0', '6.2'],
  valkey: ['7.0', '6.2'],
  clickhouse: ['26.8', '26.3', '26.9', '24.8', '24.3', '23.8', '23.3'],
  mssql: ['2022', '2019'],
};

// OS Compatibility Matrix - Maps vendor/version to supported OS versions
const DEFAULT_OS_COMPATIBILITY: Record<string, Record<string, {
  supported: string[];
  recommended: string[];
  notes?: string;
  warning?: string;
}>> = {
  postgresql: {
    '18': {
      supported: ['Ubuntu 22.04 LTS', 'Ubuntu 24.04 LTS', 'Debian 11', 'Debian 12', 'RHEL 8/9', 'Rocky 8/9', 'AlmaLinux 8/9'],
      recommended: ['Ubuntu 22.04 LTS', 'Ubuntu 24.04 LTS'],
      notes: 'PostgreSQL 18 is the latest version. Use PGDG repository for best support.',
      warning: 'Ubuntu 25.04+ requires native packages (PG 17). PGDG packages have dependency issues.'
    },
    '17': {
      supported: ['Ubuntu 20.04 LTS', 'Ubuntu 22.04 LTS', 'Ubuntu 24.04 LTS', 'Ubuntu 25.04', 'Debian 10', 'Debian 11', 'Debian 12', 'RHEL 8/9', 'Rocky 8/9', 'AlmaLinux 8/9'],
      recommended: ['Ubuntu 22.04 LTS', 'Ubuntu 24.04 LTS', 'Debian 12'],
      notes: 'PostgreSQL 17 is recommended for new deployments. Wide OS support including Ubuntu 25.04 native.'
    },
    '16': {
      supported: ['Ubuntu 20.04 LTS', 'Ubuntu 22.04 LTS', 'Ubuntu 24.04 LTS', 'Ubuntu 25.04', 'Debian 10', 'Debian 11', 'Debian 12', 'RHEL 7/8/9'],
      recommended: ['Ubuntu 22.04 LTS', 'Debian 11/12'],
      notes: 'PostgreSQL 16 has excellent stability and mature ecosystem.'
    },
    '15': {
      supported: ['Ubuntu 20.04 LTS', 'Ubuntu 22.04 LTS', 'Ubuntu 24.04 LTS', 'Debian 10', 'Debian 11', 'Debian 12', 'RHEL 7/8/9'],
      recommended: ['Ubuntu 20.04 LTS', 'Ubuntu 22.04 LTS'],
      notes: 'LTS recommended version with proven stability.'
    },
    '14': {
      supported: ['Ubuntu 18.04 LTS', 'Ubuntu 20.04 LTS', 'Ubuntu 22.04 LTS', 'Debian 10', 'Debian 11', 'RHEL 7/8'],
      recommended: ['Ubuntu 20.04 LTS'],
      notes: 'Mature and stable. Consider upgrading for new deployments.'
    },
    '13': {
      supported: ['Ubuntu 18.04 LTS', 'Ubuntu 20.04 LTS', 'Ubuntu 22.04 LTS', 'Debian 9', 'Debian 10', 'Debian 11', 'RHEL 7/8'],
      recommended: ['Ubuntu 20.04 LTS'],
      notes: 'PostgreSQL 13 - still supported but consider upgrading to newer versions.'
    },
    '12': {
      supported: ['Ubuntu 18.04 LTS', 'Ubuntu 20.04 LTS', 'Debian 9', 'Debian 10', 'RHEL 7/8'],
      recommended: ['Ubuntu 18.04 LTS', 'Ubuntu 20.04 LTS'],
      notes: 'Legacy version. Security support until Nov 2024. Strongly recommend upgrading.',
      warning: 'PostgreSQL 12 is approaching end-of-life. Plan migration to PG 15+ soon.'
    }
  },
  mariadb: {
    '11.0': {
      supported: ['Ubuntu 22.04 LTS', 'Ubuntu 24.04 LTS', 'Debian 11', 'Debian 12', 'RHEL 8/9'],
      recommended: ['Ubuntu 22.04 LTS', 'Ubuntu 24.04 LTS'],
      notes: 'MariaDB 11.x requires specific OS versions. Use repository version 11.4 for best compatibility.',
      warning: 'Ubuntu 25.04+ may have repository issues. Fallback to native packages recommended.'
    },
    '10.11': {
      supported: ['Ubuntu 20.04 LTS', 'Ubuntu 22.04 LTS', 'Ubuntu 24.04 LTS', 'Debian 10', 'Debian 11', 'Debian 12', 'RHEL 7/8/9'],
      recommended: ['Ubuntu 22.04 LTS', 'Debian 12'],
      notes: 'MariaDB 10.11 LTS - recommended for production with long-term support.'
    },
    '10.10': {
      supported: ['Ubuntu 20.04 LTS', 'Ubuntu 22.04 LTS', 'Debian 10', 'Debian 11', 'RHEL 7/8'],
      recommended: ['Ubuntu 20.04 LTS', 'Ubuntu 22.04 LTS'],
      notes: 'Stable release, consider 10.11 LTS for new deployments.'
    },
    '10.9': {
      supported: ['Ubuntu 20.04 LTS', 'Ubuntu 22.04 LTS', 'Debian 10', 'Debian 11', 'RHEL 7/8'],
      recommended: ['Ubuntu 20.04 LTS'],
      notes: 'Older stable release. Upgrade to 10.11 LTS recommended.'
    },
    '10.8': {
      supported: ['Ubuntu 18.04 LTS', 'Ubuntu 20.04 LTS', 'Debian 9', 'Debian 10', 'RHEL 7/8'],
      recommended: ['Ubuntu 20.04 LTS'],
      notes: 'Legacy version. Consider upgrading to 10.11 LTS.',
      warning: 'MariaDB 10.8 support may be limited on newer OS versions.'
    }
  },
  percona: {
    '8.0': {
      supported: ['Ubuntu 22.04 LTS', 'Debian 11 (Bullseye)', 'Debian 12 (Bookworm)', 'Rocky Linux 8.x', 'Rocky Linux 9.x', 'AlmaLinux 8.x', 'AlmaLinux 9.x', 'RHEL 8.x', 'RHEL 9.x'],
      recommended: ['Ubuntu 22.04 LTS', 'Debian 12 (Bookworm)', 'Rocky Linux 8/9', 'AlmaLinux 8/9', 'RHEL 8/9'],
      notes: 'Percona XtraDB Cluster 8.0 – use recommended OS for production. Rocky/Alma/RHEL 8–9 are best for enterprise.',
      warning: 'Ubuntu 24.04 LTS: not yet fully supported; wait 6+ months. CentOS 7 is EOL (avoid). CentOS Stream works but is not recommended.'
    },
    '5.7': {
      supported: ['Ubuntu 18.04 LTS', 'Ubuntu 20.04 LTS', 'Debian 9', 'Debian 10', 'RHEL 7/8'],
      recommended: ['Ubuntu 20.04 LTS'],
      notes: 'Legacy version. Upgrade to 8.0 recommended.',
      warning: 'MySQL 5.7 reaches end-of-life soon. Plan migration to 8.0.'
    }
  },
  mysql: {
    '8.0': {
      supported: ['Ubuntu 20.04 LTS', 'Ubuntu 22.04 LTS', 'Ubuntu 24.04 LTS', 'Debian 10', 'Debian 11', 'Debian 12', 'RHEL 7/8/9'],
      recommended: ['Ubuntu 22.04 LTS', 'Debian 11/12'],
      notes: 'Official MySQL 8.0 from Oracle. Full feature support.'
    },
    '5.7': {
      supported: ['Ubuntu 18.04 LTS', 'Ubuntu 20.04 LTS', 'Debian 9', 'Debian 10', 'RHEL 7/8'],
      recommended: ['Ubuntu 20.04 LTS'],
      warning: 'MySQL 5.7 has reached end-of-life. Strongly recommend upgrading to 8.0.'
    }
  },
  redis: {
    '7.2': {
      supported: ['Ubuntu 20.04 LTS', 'Ubuntu 22.04 LTS', 'Ubuntu 24.04 LTS', 'Ubuntu 25.04', 'Debian 10', 'Debian 11', 'Debian 12', 'RHEL 8/9'],
      recommended: ['Ubuntu 22.04 LTS', 'Ubuntu 24.04 LTS'],
      notes: 'Redis 7.2 - latest stable with Redis Functions and enhanced performance.'
    },
    '7.0': {
      supported: ['Ubuntu 20.04 LTS', 'Ubuntu 22.04 LTS', 'Ubuntu 24.04 LTS', 'Debian 10', 'Debian 11', 'Debian 12', 'RHEL 7/8/9'],
      recommended: ['Ubuntu 22.04 LTS'],
      notes: 'Redis 7.0 - stable with Redis Functions support.'
    },
    '6.2': {
      supported: ['Ubuntu 18.04 LTS', 'Ubuntu 20.04 LTS', 'Ubuntu 22.04 LTS', 'Debian 9', 'Debian 10', 'Debian 11', 'RHEL 7/8'],
      recommended: ['Ubuntu 20.04 LTS'],
      notes: 'Redis 6.2 LTS - mature and widely deployed. Good for stability.'
    }
  },
  valkey: {
    '7.0': {
      supported: ['Ubuntu 22.04 LTS', 'Ubuntu 24.04 LTS', 'Ubuntu 25.04', 'Debian 11', 'Debian 12', 'RHEL 8/9'],
      recommended: ['Ubuntu 22.04 LTS', 'Ubuntu 24.04 LTS'],
      notes: 'Valkey 7.0 - Redis fork by Linux Foundation. Fully open-source.'
    },
    '6.2': {
      supported: ['Ubuntu 20.04 LTS', 'Ubuntu 22.04 LTS', 'Debian 10', 'Debian 11', 'RHEL 8'],
      recommended: ['Ubuntu 22.04 LTS'],
      notes: 'Valkey 6.2 - stable release compatible with Redis 6.2 clients.'
    }
  },
  timescaledb: {
    '2.30': {
      supported: ['Ubuntu 22.04 LTS', 'Ubuntu 24.04 LTS', 'Debian 12', 'Debian 13'],
      recommended: ['Ubuntu 24.04 LTS', 'Debian 12'],
      notes: 'Current TimescaleDB line (2.30.2, September 2026).'
    },
    '2.29': {
      supported: ['Ubuntu 22.04 LTS', 'Ubuntu 24.04 LTS', 'Debian 12'],
      recommended: ['Ubuntu 22.04 LTS', 'Debian 12'],
      notes: 'Previous TimescaleDB stable line.'
    },
    '2.13': {
      supported: ['Ubuntu 20.04 LTS', 'Ubuntu 22.04 LTS', 'Ubuntu 24.04 LTS', 'Debian 11', 'Debian 12'],
      recommended: ['Ubuntu 22.04 LTS'],
      notes: 'Old TimescaleDB release from 2023. Use 2.30.'
    }
  }
};

// Percona XtraDB Cluster 8.0 – OS vs Percona compatibility (for provisioning form)
const PERCONA_OS_COMPATIBILITY_MATRIX: { os: string; version: string; pxc8: string; eol: string; recommendation: string; status: 'ok' | 'warn' | 'avoid' }[] = [
  { os: 'Ubuntu', version: '22.04 LTS', pxc8: '✅ Full', eol: '2027', recommendation: '⭐⭐⭐⭐⭐ BEST', status: 'ok' },
  { os: 'Ubuntu', version: '24.04 LTS', pxc8: '❌ Not yet', eol: '2029', recommendation: '❌ Wait 6+ months', status: 'avoid' },
  { os: 'Debian', version: '11 (Bullseye)', pxc8: '✅ Full', eol: '2026', recommendation: '⭐⭐⭐⭐ Good', status: 'ok' },
  { os: 'Debian', version: '12 (Bookworm)', pxc8: '✅ Full', eol: '2028', recommendation: '⭐⭐⭐⭐⭐ Excellent', status: 'ok' },
  { os: 'Rocky Linux', version: '8.x', pxc8: '✅ Full', eol: '2029', recommendation: '⭐⭐⭐⭐⭐ BEST', status: 'ok' },
  { os: 'Rocky Linux', version: '9.x', pxc8: '✅ Full', eol: '2032', recommendation: '⭐⭐⭐⭐⭐ Future-proof', status: 'ok' },
  { os: 'AlmaLinux', version: '8.x', pxc8: '✅ Full', eol: '2029', recommendation: '⭐⭐⭐⭐⭐ BEST', status: 'ok' },
  { os: 'AlmaLinux', version: '9.x', pxc8: '✅ Full', eol: '2032', recommendation: '⭐⭐⭐⭐⭐ Future-proof', status: 'ok' },
  { os: 'RHEL', version: '8.x', pxc8: '✅ Full', eol: '2029', recommendation: '⭐⭐⭐⭐⭐ Enterprise', status: 'ok' },
  { os: 'RHEL', version: '9.x', pxc8: '✅ Full', eol: '2032', recommendation: '⭐⭐⭐⭐⭐ Enterprise', status: 'ok' },
  { os: 'CentOS', version: '7.x', pxc8: '❌ EOL', eol: '2024', recommendation: '❌ Dead', status: 'avoid' },
  { os: 'CentOS Stream', version: '8/9', pxc8: '⚠️ Works', eol: 'Rolling', recommendation: '⚠️ Not recommended', status: 'warn' }
];

// Version-specific features and information
const VERSION_INFO: Record<string, Record<string, {
  releaseDate?: string;
  description: string;
  newFeatures: string[];
  improvements: string[];
  deprecations?: string[];
  securityUpdates?: string[];
}>> = {
  mariadb: {
    '11.0': {
      releaseDate: '2023',
      description: 'Latest stable release with enhanced performance and new features',
      newFeatures: [
        'Improved query optimizer',
        'Better JSON support',
        'Enhanced security features',
        'Performance improvements for large datasets',
        'New window functions'
      ],
      improvements: [
        'Faster index creation',
        'Better memory management',
        'Improved replication performance',
        'Enhanced backup tools'
      ]
    },
    '10.11': {
      releaseDate: '2022',
      description: 'LTS (Long Term Support) release with stability and security focus',
      newFeatures: [
        'LTS release with 5-year support',
        'Improved Galera cluster support',
        'Better compression',
        'Enhanced monitoring capabilities'
      ],
      improvements: [
        'Stability improvements',
        'Security enhancements',
        'Performance optimizations',
        'Bug fixes'
      ]
    },
    '10.10': {
      releaseDate: '2021',
      description: 'Stable release with good performance and feature set. Excellent for replication with improved binary logging.',
      newFeatures: [
        'Improved InnoDB performance',
        'Better query cache',
        'Enhanced security',
        'New storage engines',
        'Improved replication performance',
        'Better GTID support'
      ],
      improvements: [
        'Performance tuning',
        'Memory optimization',
        'Better error handling',
        'Enhanced replication monitoring'
      ]
    },
    '10.9': {
      releaseDate: '2020',
      description: 'Stable release with good replication capabilities and performance optimizations',
      newFeatures: [
        'Enhanced replication',
        'Better performance',
        'Improved security',
        'New features'
      ],
      improvements: [
        'Stability improvements',
        'Performance optimizations',
        'Security updates'
      ]
    },
    '10.8': {
      releaseDate: '2019',
      description: 'Stable release suitable for production replication environments',
      newFeatures: [
        'Improved replication',
        'Better performance',
        'Enhanced features'
      ],
      improvements: [
        'Stability',
        'Performance',
        'Security'
      ]
    }
  },
  postgresql: {
    '18': {
      releaseDate: '2025',
      description: 'Latest stable PostgreSQL release focusing on performance, manageability, and security improvements.',
      newFeatures: [
        'Incremental base backups and faster restore workflow',
        'Conflict-handling policies for logical replication',
        'Expanded SQL/JSON capabilities and aggregate functions',
        'Adaptive autovacuum behavior with workload feedback',
        'GIN and GiST index build enhancements'
      ],
      improvements: [
        'Higher OLTP throughput on parallel workloads',
        'More efficient planner memory usage',
        'Improved foreign key statistics awareness',
        'Stronger SCRAM authentication and FIPS integration',
        'Extended monitoring with pg_stat_io and WAL insights'
      ]
    },
    '17': {
      releaseDate: '2024',
      description: 'Major release with key advancements in logical replication, query parallelism, and observability.',
      newFeatures: [
        'Logical replication without superuser privilege requirements',
        'Sequence changes replicated through logical decoding',
        'Parallel VACUUM index cleanup',
        'Wider parallel query support (bitmap heap scan, incremental sort)',
        'New pg_stat_io view for detailed IO metrics'
      ],
      improvements: [
        'Autovacuum scheduling enhancements for large tables',
        'Better WAL recycling and per-slot retention controls',
        'Smarter partition pruning and query planning',
        'Improved EXPLAIN output and statistics presentation',
        'More efficient TOAST/WAL compression'
      ]
    },
    '16': {
      releaseDate: '2023',
      description: 'Latest PostgreSQL release with significant performance improvements',
      newFeatures: [
        'Improved query parallelism',
        'Better logical replication',
        'Enhanced JSON support',
        'New SQL/JSON functions',
        'Improved VACUUM performance'
      ],
      improvements: [
        'Up to 25% faster queries',
        'Better memory management',
        'Improved index performance',
        'Enhanced backup performance'
      ]
    },
    '15': {
      releaseDate: '2022',
      description: 'Major release with performance and feature enhancements',
      newFeatures: [
        'MERGE SQL command',
        'Improved regex functions',
        'Better compression',
        'Enhanced monitoring'
      ],
      improvements: [
        'Better query planning',
        'Improved sorting algorithms',
        'Enhanced security features'
      ]
    },
    '14': {
      releaseDate: '2021',
      description: 'LTS release with long-term support and stability',
      newFeatures: [
        'LTS with extended support',
        'Improved partitioning',
        'Better connection pooling',
        'Enhanced replication'
      ],
      improvements: [
        'Stability improvements',
        'Performance optimizations',
        'Security updates'
      ]
    }
  },
  mysql: {
    '8.0': {
      releaseDate: '2018',
      description: 'Major MySQL release with modern features and improved performance. Ideal for replication with enhanced binary logging and GTID support.',
      newFeatures: [
        'Window functions',
        'Common Table Expressions (CTE)',
        'JSON improvements',
        'Invisible indexes',
        'Instant DDL operations',
        'Enhanced GTID replication',
        'Improved binary log performance'
      ],
      improvements: [
        'Better query optimizer',
        'Improved performance',
        'Enhanced security',
        'Better replication performance',
        'Faster failover capabilities'
      ]
    },
    '5.7': {
      releaseDate: '2015',
      description: 'Stable and widely-used LTS release with proven replication capabilities. Excellent for production environments requiring stability.',
      newFeatures: [
        'JSON data type',
        'Generated columns',
        'Improved replication',
        'Better optimizer',
        'GTID support',
        'Multi-source replication'
      ],
      improvements: [
        'Stability and reliability',
        'Performance improvements',
        'Security enhancements',
        'Better replication monitoring'
      ]
    }
  },
  percona: {
    '8.0': {
      releaseDate: '2018',
      description: 'Percona Server for MySQL 8.0 with enterprise features and performance optimizations. Enhanced replication with XtraBackup integration.',
      newFeatures: [
        'All MySQL 8.0 features',
        'Enhanced InnoDB performance',
        'Improved query optimizer',
        'Better replication monitoring',
        'XtraBackup integration',
        'Advanced diagnostics'
      ],
      improvements: [
        'Up to 30% better performance',
        'Enhanced backup capabilities',
        'Better replication lag monitoring',
        'Improved failover support',
        'Enterprise-grade reliability'
      ]
    },
    '5.7': {
      releaseDate: '2015',
      description: 'Percona Server for MySQL 5.7 LTS with enterprise features. Proven stability with enhanced replication tools.',
      newFeatures: [
        'All MySQL 5.7 features',
        'Enhanced InnoDB',
        'Better query optimizer',
        'XtraBackup support',
        'Improved replication tools'
      ],
      improvements: [
        'Production-tested stability',
        'Better performance tuning',
        'Enhanced monitoring',
        'Improved backup/restore',
        'Enterprise support available'
      ]
    }
  },
  redis: {
    '7.2': {
      releaseDate: '2023',
      description: 'Latest Redis release with new features and improvements',
      newFeatures: [
        'New commands and data structures',
        'Better memory management',
        'Enhanced clustering',
        'Improved performance'
      ],
      improvements: [
        'Faster operations',
        'Better memory efficiency',
        'Enhanced security',
        'Improved replication'
      ]
    },
    '7.0': {
      releaseDate: '2022',
      description: 'Major release with significant new capabilities',
      newFeatures: [
        'Redis Functions (server-side scripting)',
        'ACL improvements',
        'Better clustering',
        'Enhanced modules'
      ],
      improvements: [
        'Performance improvements',
        'Better memory management',
        'Security enhancements'
      ]
    },
    '6.2': {
      releaseDate: '2021',
      description: 'Stable release with good feature set',
      newFeatures: [
        'ACL improvements',
        'Better replication',
        'Enhanced modules'
      ],
      improvements: [
        'Stability improvements',
        'Performance optimizations',
        'Security updates'
      ]
    }
  }
};

// Vendor information
const DEFAULT_VENDOR_INFO: Record<string, {
  name: string;
  fullName: string;
  year: string;
  description: string;
  features: string[];
  advantages: string[];
  website?: string;
}> = {
  mariadb: {
    name: 'MariaDB',
    fullName: 'MariaDB Server',
    year: '2009',
    description: 'Community-developed fork of MySQL with enhanced features and performance improvements',
    features: [
      'Fully compatible with MySQL',
      'Advanced storage engines (Aria, ColumnStore, MyRocks)',
      'Better performance than MySQL in many scenarios',
      'Open-source and community-driven',
      'Active development and security updates'
    ],
    advantages: [
      'No licensing fees',
      'Active community support',
      'Better query optimizer',
      'Enhanced security features',
      'Compatible with MySQL applications'
    ],
    website: 'https://mariadb.org'
  },
  percona: {
    name: 'Percona',
    fullName: 'Percona Server for MySQL',
    year: '2006',
    description: 'Enhanced MySQL fork with enterprise features and performance optimizations',
    features: [
      'MySQL-compatible with additional features',
      'Advanced query optimizer',
      'Improved InnoDB performance',
      'Enhanced monitoring and diagnostics',
      'Enterprise-grade support available'
    ],
    advantages: [
      'Better performance tuning',
      'Advanced backup tools (XtraBackup)',
      'Enterprise support options',
      'Production-ready optimizations',
      'Professional services available'
    ],
    website: 'https://www.percona.com'
  },
  mysql: {
    name: 'MySQL',
    fullName: 'MySQL Community Edition',
    year: '1995',
    description: 'The world\'s most popular open-source relational database management system',
    features: [
      'Widely used and well-documented',
      'Strong ecosystem and tools',
      'Enterprise edition available',
      'Large community support',
      'Compatible with many applications'
    ],
    advantages: [
      'Extensive documentation',
      'Large developer community',
      'Many third-party tools',
      'Oracle-backed development',
      'Industry standard'
    ],
    website: 'https://www.mysql.com'
  },
  postgresql: {
    name: 'PostgreSQL',
    fullName: 'PostgreSQL',
    year: '1996',
    description: 'Advanced open-source object-relational database with strong ACID compliance',
    features: [
      'Full ACID compliance',
      'Advanced data types (JSON, arrays, hstore)',
      'Extensible with custom functions',
      'Strong consistency guarantees',
      'Excellent performance for complex queries'
    ],
    advantages: [
      'No licensing costs',
      'Advanced SQL features',
      'Strong community',
      'Excellent documentation',
      'Production-proven reliability'
    ],
    website: 'https://www.postgresql.org'
  },
  timescaledb: {
    name: 'TimeScaleDB',
    fullName: 'TimeScaleDB',
    year: '2017',
    description: 'PostgreSQL extension optimized for time-series data and IoT applications',
    features: [
      'Automatic time-based partitioning',
      'Continuous aggregates',
      'Data compression',
      'Real-time analytics',
      'SQL interface with time-series functions'
    ],
    advantages: [
      'Optimized for time-series',
      'PostgreSQL compatibility',
      'Automatic scaling',
      'Efficient storage',
      'Real-time query performance'
    ],
    website: 'https://www.timescale.com'
  },
  mongodb: {
    name: 'MongoDB',
    fullName: 'MongoDB Community Edition',
    year: '2009',
    description: 'Popular NoSQL document database with flexible schema and horizontal scaling',
    features: [
      'Document-based storage (BSON)',
      'Horizontal scaling with sharding',
      'Rich query language',
      'Automatic failover',
      'Flexible schema design'
    ],
    advantages: [
      'Schema flexibility',
      'Horizontal scaling',
      'JSON-like documents',
      'Rich aggregation framework',
      'Large ecosystem'
    ],
    website: 'https://www.mongodb.com'
  },
  'percona-mongodb': {
    name: 'Percona MongoDB',
    fullName: 'Percona Server for MongoDB',
    year: '2015',
    description: 'Enhanced MongoDB distribution with additional features and enterprise support',
    features: [
      'MongoDB-compatible',
      'Enhanced security features',
      'Better performance monitoring',
      'Enterprise support available',
      'Additional tools and utilities'
    ],
    advantages: [
      'Enterprise-grade support',
      'Enhanced monitoring',
      'Better security features',
      'Professional services',
      'Production optimizations'
    ],
    website: 'https://www.percona.com'
  },
  redis: {
    name: 'Redis',
    fullName: 'Redis',
    year: '2009',
    description: 'High-performance in-memory data structure store used as database, cache, and message broker',
    features: [
      'In-memory storage (< 1ms latency)',
      'Multiple data structures',
      'Pub/Sub messaging',
      'Lua scripting',
      'Persistence options (RDB, AOF)'
    ],
    advantages: [
      'Ultra-fast performance',
      'Versatile data structures',
      'Pub/Sub capabilities',
      'Wide language support',
      'Active open-source community'
    ],
    website: 'https://redis.io'
  },
  valkey: {
    name: 'Valkey',
    fullName: 'Valkey',
    year: '2024',
    description: 'Open-source fork of Redis with community-driven development',
    features: [
      'Redis-compatible',
      'Community-driven development',
      'Open-source license',
      'Active development',
      'Redis protocol compatible'
    ],
    advantages: [
      'Community ownership',
      'Open development model',
      'Redis compatibility',
      'No licensing concerns',
      'Active development'
    ],
    website: 'https://valkey.io'
  }
};

// PostgreSQL Extensions with version compatibility
const POSTGRESQL_EXTENSIONS: Record<string, {
  name: string;
  description: string;
  minVersion: number;
  maxVersion?: number;
  category: 'core' | 'geo' | 'search' | 'analytics' | 'security' | 'data_types' | 'admin' | 'new';
  recommended?: boolean;
  notes?: string;
}> = {
  // Core extensions (available in all versions)
  'pg_stat_statements': {
    name: 'pg_stat_statements',
    description: 'Track execution statistics of all SQL statements',
    minVersion: 9,
    category: 'analytics',
    recommended: true,
    notes: 'Highly recommended for performance monitoring'
  },
  'pgcrypto': {
    name: 'pgcrypto',
    description: 'Cryptographic functions (encryption, hashing)',
    minVersion: 9,
    category: 'security',
    recommended: true
  },
  'uuid-ossp': {
    name: 'uuid-ossp',
    description: 'Generate universally unique identifiers (UUIDs)',
    minVersion: 9,
    category: 'data_types',
    recommended: true
  },
  'hstore': {
    name: 'hstore',
    description: 'Store key-value pairs within a single value',
    minVersion: 9,
    category: 'data_types'
  },
  'ltree': {
    name: 'ltree',
    description: 'Hierarchical tree-like data structures',
    minVersion: 9,
    category: 'data_types'
  },
  'citext': {
    name: 'citext',
    description: 'Case-insensitive character string type',
    minVersion: 9,
    category: 'data_types'
  },
  
  // Text search extensions
  'pg_trgm': {
    name: 'pg_trgm',
    description: 'Trigram matching for similarity searches and fuzzy text search',
    minVersion: 9,
    category: 'search',
    recommended: true
  },
  'unaccent': {
    name: 'unaccent',
    description: 'Remove accents from text (useful for search)',
    minVersion: 9,
    category: 'search'
  },
  'fuzzystrmatch': {
    name: 'fuzzystrmatch',
    description: 'Fuzzy string matching (soundex, metaphone, levenshtein)',
    minVersion: 9,
    category: 'search'
  },
  
  // Geo/Spatial extensions
  'postgis': {
    name: 'PostGIS',
    description: 'Spatial and geographic objects support (GIS)',
    minVersion: 9,
    category: 'geo',
    notes: 'Requires additional packages to be installed'
  },
  'postgis_topology': {
    name: 'PostGIS Topology',
    description: 'Topological data types and functions',
    minVersion: 9,
    category: 'geo',
    notes: 'Requires PostGIS'
  },
  'postgis_raster': {
    name: 'PostGIS Raster',
    description: 'Raster data types and functions',
    minVersion: 9,
    category: 'geo',
    notes: 'Requires PostGIS'
  },
  
  // Admin/Monitoring extensions
  'pg_buffercache': {
    name: 'pg_buffercache',
    description: 'Inspect the shared buffer cache contents',
    minVersion: 9,
    category: 'admin'
  },
  'pg_freespacemap': {
    name: 'pg_freespacemap',
    description: 'Examine the free space map (FSM)',
    minVersion: 9,
    category: 'admin'
  },
  'pgrowlocks': {
    name: 'pgrowlocks',
    description: 'Show row locking information',
    minVersion: 9,
    category: 'admin'
  },
  'pgstattuple': {
    name: 'pgstattuple',
    description: 'Show tuple-level statistics',
    minVersion: 9,
    category: 'admin'
  },
  'pg_visibility': {
    name: 'pg_visibility',
    description: 'Examine visibility map and page-level visibility',
    minVersion: 9,
    category: 'admin'
  },
  'pageinspect': {
    name: 'pageinspect',
    description: 'Low-level page inspection functions',
    minVersion: 9,
    category: 'admin'
  },
  
  // PostgreSQL 12+ extensions
  'pg_stat_kcache': {
    name: 'pg_stat_kcache',
    description: 'Kernel statistics per SQL statement',
    minVersion: 12,
    category: 'analytics',
    notes: 'Requires pg_stat_statements'
  },
  
  // PostgreSQL 13+ extensions
  'pg_stat_monitor': {
    name: 'pg_stat_monitor',
    description: 'Advanced query performance monitoring (Percona)',
    minVersion: 13,
    category: 'analytics',
    notes: 'Alternative to pg_stat_statements with more features'
  },
  
  // PostgreSQL 14+ extensions
  'pg_walinspect': {
    name: 'pg_walinspect',
    description: 'Inspect WAL (Write-Ahead Log) contents',
    minVersion: 14,
    category: 'admin',
    notes: 'New in PostgreSQL 14'
  },
  
  // PostgreSQL 15+ extensions
  'pg_surgery': {
    name: 'pg_surgery',
    description: 'Low-level tuple manipulation (for recovery)',
    minVersion: 15,
    category: 'admin',
    notes: 'New in PostgreSQL 15 - Use with caution!'
  },
  
  // PostgreSQL 16+ extensions
  'pg_stat_io': {
    name: 'pg_stat_io',
    description: 'Detailed I/O statistics view',
    minVersion: 16,
    category: 'analytics',
    notes: 'New in PostgreSQL 16'
  },
  
  // PostgreSQL 17+ extensions
  'pg_incremental': {
    name: 'pg_incremental',
    description: 'Support for incremental backups',
    minVersion: 17,
    category: 'admin',
    notes: 'New in PostgreSQL 17'
  },
  
  // Third-party popular extensions (available for most versions)
  'timescaledb': {
    name: 'TimescaleDB',
    description: 'Time-series database extension',
    minVersion: 12,
    category: 'analytics',
    notes: 'Requires separate installation'
  },
  'citus': {
    name: 'Citus',
    description: 'Distributed PostgreSQL (sharding)',
    minVersion: 14,
    category: 'analytics',
    notes: 'Requires separate installation'
  },
  'pg_partman': {
    name: 'pg_partman',
    description: 'Automatic partition management',
    minVersion: 11,
    category: 'admin',
    recommended: true
  },
  'pg_repack': {
    name: 'pg_repack',
    description: 'Online table reorganization without locks',
    minVersion: 9,
    category: 'admin'
  },
  'pgaudit': {
    name: 'pgAudit',
    description: 'Session and object audit logging',
    minVersion: 9,
    category: 'security',
    notes: 'Recommended for compliance requirements'
  },
  'pg_hint_plan': {
    name: 'pg_hint_plan',
    description: 'Control query execution plans with hints',
    minVersion: 9,
    category: 'admin'
  }
};

// Extension categories for display
const EXTENSION_CATEGORIES: Record<string, { label: string; icon: string; color: string }> = {
  'core': { label: 'Core', icon: '⚙️', color: 'blue' },
  'analytics': { label: 'Analytics & Monitoring', icon: '📊', color: 'purple' },
  'security': { label: 'Security', icon: '🔒', color: 'red' },
  'data_types': { label: 'Data Types', icon: '📦', color: 'green' },
  'search': { label: 'Text Search', icon: '🔍', color: 'yellow' },
  'geo': { label: 'Geo/Spatial', icon: '🌍', color: 'teal' },
  'admin': { label: 'Administration', icon: '🛠️', color: 'gray' },
  'new': { label: 'New Features', icon: '✨', color: 'pink' }
};

interface FormData {
  // Step 1: Database Selection
  databaseType: string;
  vendor: string;
  version: string;
  
  // Step 2: Cluster Info
  name: string;
  tags: string[];
  tagInput: string;
  
  // Step 3: SSH & Options
  sshUser: string;
  sshKeyPath: string;
  sshPort: string;
  sshPassword: string;
  sshSudoPassword: string;
  jumphostHost: string;
  jumphostPort: string;
  jumphostUser: string;
  jumphostKeyPath: string;
  installSoftware: boolean;
  disableFirewall: boolean;
  disableSelinux: boolean;
  
  // Step 4: Node Configuration
  serverPort: string;
  dataDirectory: string;
  postgresMajor: string;
  dbUser: string;
  dbPassword: string;
  postgresExporterPort: string;
  sentinelPort: string;
  sentinelQuorum: string;
  useVendorRepos: boolean;
  enableSsl: boolean;
  primaryNodes: string[];
  replicaNodes: string[];
  nodeReplaceConfirmations: Record<string, boolean>;
  
  // Step 5: Extensions
  extensions: string[];
  
  // Step 6: Infrastructure
  profileId: string;
  projectId: string;
  
  // Additional Services
  installHaproxy: boolean;
  installPgbouncer: boolean;
  haproxyNodeIp: string;
  pgbouncerNodeIp: string;
  
  // pgedge-specific fields
  pgedgeHome: string;
  pgedgeVersion: string;
  replicationUser: string;

  // MySQL: backend IP(s) for monitoring/management user grants (control-plane connects from these IPs)
  backendServerIps: string;
}

interface PreflightCheckItem {
  ok: boolean;
  detail: string;
  mode?: string;
  version?: string | null;
  free_gb?: number;
  total_mb?: number;
  cores?: number;
}

interface PreflightResult {
  passed: boolean;
  os: {
    id: string;
    version: string;
    pretty: string;
    kernel: string;
    arch: string;
  };
  checks: {
    ssh: PreflightCheckItem;
    sudo: PreflightCheckItem;
    python3: PreflightCheckItem;
    systemd: PreflightCheckItem;
    disk: PreflightCheckItem;
    memory: PreflightCheckItem;
    cpu: PreflightCheckItem;
  };
  warnings: string[];
  errors: string[];
}

interface NodeStatus {
  ip: string;
  status: 'idle' | 'checking' | 'success' | 'error' | 'needs_confirmation';
  message?: string;
  preflight?: PreflightResult;
  serviceCheck?: {
    service_exists: boolean;
    service_running: boolean;
    service_version?: string;
    port_in_use: boolean;
    port_process?: string;
    needs_confirmation: boolean;
  };
}

export function CreateClusterForm() {
  const router = useRouter();
  const { canWrite, canCap } = useRBAC();
  const canCreateCluster = canWrite && canCap('cluster.create');
  const { company } = useCompanyProfile();
  const allowedTechnologies = company.allowed_technologies;
  const [step, setStep] = useState(1);
  const [loading, setLoading] = useState(false);
  const [profiles, setProfiles] = useState<any[]>([]);
  const [primaryNodeStatus, setPrimaryNodeStatus] = useState<Record<number, NodeStatus>>({});
  const [replicaNodeStatus, setReplicaNodeStatus] = useState<Record<number, NodeStatus>>({});
  const [haproxyNodeStatus, setHaproxyNodeStatus] = useState<NodeStatus | null>(null);
  const [pgbouncerNodeStatus, setPgbouncerNodeStatus] = useState<NodeStatus | null>(null);
  const [preflightHost, setPreflightHost] = useState('');
  const [preflightRunning, setPreflightRunning] = useState(false);
  const [preflightResult, setPreflightResult] = useState<{
    host: string;
    ok: boolean;
    message?: string;
    error?: string;
    preflight?: PreflightResult;
  } | null>(null);
  const [showProvisioningProgress, setShowProvisioningProgress] = useState(false);
  const [provisioningClusterId, setProvisioningClusterId] = useState<string | null>(null);
  const [provisioningJobId, setProvisioningJobId] = useState<string | null>(null);
  const [vendorVersions, setVendorVersions] = useState<Record<string, string[]>>(DEFAULT_VENDOR_VERSIONS);
  const [osCompatibility, setOsCompatibility] = useState(DEFAULT_OS_COMPATIBILITY);
  const [vendorCatalog, setVendorCatalog] = useState(DEFAULT_VENDOR_INFO);
  const [technologyGroup, setTechnologyGroup] = useState('');
  const [databaseTypes, setDatabaseTypes] = useState(DEFAULT_DATABASE_TYPES);
  const [form, setForm] = useState<FormData>({
    databaseType: '',
    vendor: '',
    version: '',
    name: '',
    tags: [],
    tagInput: '',
    sshUser: 'root',
    sshKeyPath: '',
    sshPort: '22',
    sshPassword: '',
    sshSudoPassword: '',
    jumphostHost: '',
    jumphostPort: '22',
    jumphostUser: '',
    jumphostKeyPath: '',
    installSoftware: true,
    disableFirewall: false,
    disableSelinux: false,
    serverPort: '5432',
    dataDirectory: '/var/lib/postgresql/data',
    postgresMajor: '16',
    dbUser: 'postgres',
    dbPassword: '',
    postgresExporterPort: '9187',
    sentinelPort: '26379',
    sentinelQuorum: '2',
    useVendorRepos: true,
    enableSsl: false,
    primaryNodes: [],
    replicaNodes: [],
    extensions: [],
    profileId: '',
    nodeReplaceConfirmations: {},
    projectId: '',
    installHaproxy: false,
    installPgbouncer: false,
    haproxyNodeIp: '',
    pgbouncerNodeIp: '',
    pgedgeHome: '/opt/pgedge',
    pgedgeVersion: 'latest',
    replicationUser: 'replicator',
    backendServerIps: ''
  });

  useEffect(() => {
    let cancelled = false;
    const loadVersionMatrix = async () => {
      try {
        const res = await fetch('/api/meta/version-matrix');
        if (!res.ok) return;
        const data = await res.json();
        if (cancelled) return;
        if (data?.vendor_versions && typeof data.vendor_versions === 'object') {
          // API (version_matrix.yml) is SSOT — replace defaults
          setVendorVersions((prev) => ({
            ...prev,
            ...data.vendor_versions,
          }));
        }
        if (data?.os_compatibility && typeof data.os_compatibility === 'object') {
          setOsCompatibility((prev) => ({
            ...prev,
            ...data.os_compatibility,
          }));
        }
        if (data?.vendors && typeof data.vendors === 'object') {
          setVendorCatalog((prev) => {
            const next = { ...prev };
            for (const [id, meta] of Object.entries(data.vendors as Record<string, any>)) {
              const existing = next[id] || {
                name: id,
                fullName: id,
                year: '',
                description: '',
                features: [] as string[],
                advantages: [] as string[],
              };
              next[id] = {
                ...existing,
                name: meta.name || existing.name,
                fullName: meta.full_name || meta.fullName || existing.fullName,
                website: meta.website || existing.website,
              };
            }
            return next;
          });
        }
        if (data?.database_types && typeof data.database_types === 'object') {
          setDatabaseTypes((prev) => {
            const next: typeof prev = { ...prev };
            for (const [id, meta] of Object.entries(data.database_types as Record<string, any>)) {
              const existing = (next as any)[id] || {};
              const info = {
                ...(existing.info || {}),
                ...(meta.info || {}),
              };
              if (info.use_cases && !info.useCases) {
                info.useCases = info.use_cases;
              }
              (next as any)[id] = {
                ...existing,
                ...meta,
                label: meta.label || existing.label || id,
                vendors: meta.vendors || existing.vendors || [],
                topology: meta.topology || existing.topology || '',
                version_filter: meta.version_filter || existing.version_filter,
                info,
              };
            }
            return next;
          });
        }
      } catch (error) {
        console.error('Failed to fetch version matrix:', error);
      }
    };
    loadVersionMatrix();
    return () => {
      cancelled = true;
    };
  }, []);

  // Fetch project and profiles (must use api client so Bearer token is sent)
  useEffect(() => {
    const fetchData = async () => {
      try {
        const { data } = await api.get('/projects');
        // Handle both array and object responses
        const projectId = Array.isArray(data) ? (data[0]?.id || data[0]?.project_id) : (data?.id || data?.project_id);
        if (projectId) {
          setForm(prev => ({ ...prev, projectId }));

          try {
            const profilesRes = await api.get('/profiles', { params: { project_id: projectId } });
            const profilesData = profilesRes.data || [];
            setProfiles(profilesData);
            const defaultProfile = profilesData?.find((p: any) => p.is_default);
            if (defaultProfile) {
              setForm(prev => ({ ...prev, profileId: defaultProfile.id }));
            }
          } catch (profilesErr) {
            console.error('Failed to fetch profiles:', profilesErr);
          }
        } else {
          console.error('No project ID found in response:', data);
          toast.error('Failed to load project. Please refresh the page.');
        }
      } catch (error) {
        console.error('Failed to fetch data:', error);
        toast.error('Failed to load project. Please refresh the page.');
      }
    };
    fetchData();
  }, []);

  const selectedDbType = form.databaseType
    ? databaseTypes[form.databaseType as keyof typeof DEFAULT_DATABASE_TYPES]
    : undefined;
  const availableVendors = selectedDbType?.vendors || [];
  const selectedTechGroup = TECHNOLOGY_GROUPS.find((g) => g.id === technologyGroup);
  const availableDeploymentTypes = (selectedTechGroup?.types || []).filter(
    (key) => key in databaseTypes
  );

  // Prefer version_filter from version_matrix.yml (e.g. pgedge majors)
  const versionFilter = (selectedDbType as { version_filter?: string[] } | undefined)?.version_filter;
  const availableVersions = form.vendor
    ? (
        versionFilter?.length
          ? (vendorVersions[form.vendor] || []).filter((v) => versionFilter.includes(v))
          : vendorVersions[form.vendor] || []
      )
    : [];

  useEffect(() => {
    if (!form.vendor) {
      return;
    }
    const dbType = form.databaseType
      ? databaseTypes[form.databaseType as keyof typeof DEFAULT_DATABASE_TYPES]
      : undefined;
    const filter = (dbType as { version_filter?: string[] } | undefined)?.version_filter;
    const all = vendorVersions[form.vendor] || [];
    const versions = filter?.length ? all.filter((v) => filter.includes(v)) : all;

    if (versions.length === 0) {
      if (form.version) {
        setForm(prev => ({ ...prev, version: '' }));
      }
      return;
    }
    if (!versions.includes(form.version)) {
      setForm(prev => ({ ...prev, version: versions[0] }));
    }
  }, [form.vendor, form.databaseType, vendorVersions, form.version, databaseTypes]);

  // Set default values based on database type
  useEffect(() => {
    const isRedisType = form.databaseType?.startsWith('redis-') || form.vendor === 'valkey';
    const isPgedgeType = form.databaseType === 'postgresql-master-master';
    const isMySQLReplicationType = form.databaseType === 'mysql-replication';
    const isMySQLGaleraType = form.databaseType === 'mysql-galera';
    const isMySQLOrchestratorType = form.databaseType === 'mysql-orchestrator-proxysql';
    
    if (isRedisType) {
      setForm(prev => ({
        ...prev,
        serverPort: prev.serverPort === '5432' || prev.serverPort === '3306' ? '6379' : prev.serverPort,
        dataDirectory: prev.dataDirectory === '/var/lib/postgresql/data' || prev.dataDirectory === '/var/lib/mysql' ? '2gb' : prev.dataDirectory,
        dbUser: prev.dbUser === 'postgres' || prev.dbUser === 'root' ? '1' : prev.dbUser, // For redis-cluster: replicas per master
        postgresExporterPort: prev.postgresExporterPort === '9187' || prev.postgresExporterPort === '9104' ? '9121' : prev.postgresExporterPort,
      }));
    } else if (isMySQLReplicationType || isMySQLGaleraType || isMySQLOrchestratorType) {
      setForm(prev => ({
        ...prev,
        serverPort: prev.serverPort === '5432' || prev.serverPort === '6379' ? '3306' : prev.serverPort,
        dataDirectory: prev.dataDirectory === '/var/lib/postgresql/data' || ['512mb', '1gb', '2gb', '4gb', '8gb', '16gb', '32gb'].includes(prev.dataDirectory) 
          ? '/var/lib/mysql' 
          : prev.dataDirectory,
        dbUser: prev.dbUser === 'postgres' || ['1', '2', '3', '26379'].includes(prev.dbUser) ? 'root' : prev.dbUser,
        postgresExporterPort: prev.postgresExporterPort === '9121' || prev.postgresExporterPort === '9187' ? '9104' : prev.postgresExporterPort,
        replicationUser: prev.replicationUser || 'replicator',
      }));
    } else if (form.databaseType === 'timescaledb') {
      const major = form.postgresMajor || '16';
      setForm(prev => ({
        ...prev,
        serverPort: ['3306', '6379', '27017', '8123'].includes(prev.serverPort) ? '5432' : prev.serverPort,
        postgresMajor: major,
        dataDirectory: prev.dataDirectory === '/var/lib/postgresql/data' || prev.dataDirectory === '/var/lib/mysql' || prev.dataDirectory === '/var/lib/mongodb' || prev.dataDirectory === '/var/lib/clickhouse' || ['512mb', '1gb', '2gb', '4gb', '8gb', '16gb', '32gb'].includes(prev.dataDirectory)
          ? `/var/lib/postgresql/${major}/main`
          : prev.dataDirectory,
        dbUser: prev.dbUser === 'root' || prev.dbUser === 'admin' || prev.dbUser === 'default' ? 'postgres' : prev.dbUser,
        postgresExporterPort: ['9104', '9121', '9216', '9363'].includes(prev.postgresExporterPort) ? '9187' : prev.postgresExporterPort,
        extensions: prev.extensions.includes('timescaledb') ? prev.extensions : [...prev.extensions, 'timescaledb'],
      }));
    } else if (
      form.databaseType === 'postgresql'
      || form.databaseType === 'postgresql-standalone'
      || isPgedgeType
    ) {
      const isStandaloneType = form.databaseType === 'postgresql-standalone';
      const pgMajor =
        String(form.postgresMajor || form.version || '16').split('.')[0] || '16';
      const defaultDataDir =
        isPgedgeType || isStandaloneType
          ? `/var/lib/postgresql/${isStandaloneType ? pgMajor : form.version || pgMajor}/main`
          : '/var/lib/postgresql/data';

      setForm((prev) => {
        const isGenericDir =
          prev.dataDirectory === '/var/lib/postgresql/data' ||
          prev.dataDirectory === '/var/lib/mysql' ||
          ['512mb', '1gb', '2gb', '4gb', '8gb', '16gb', '32gb'].includes(prev.dataDirectory);
        const needsStandaloneDir =
          (isPgedgeType || isStandaloneType) &&
          (isGenericDir ||
            !prev.dataDirectory.includes('/var/lib/postgresql/') ||
            prev.dataDirectory === '/var/lib/postgresql/data');
        return {
          ...prev,
          serverPort: prev.serverPort === '6379' || prev.serverPort === '3306' ? '5432' : prev.serverPort,
          dataDirectory: needsStandaloneDir ? defaultDataDir : prev.dataDirectory,
          dbUser: ['1', '2', '3', '26379'].includes(prev.dbUser) || prev.dbUser === 'root' ? 'postgres' : prev.dbUser,
          postgresExporterPort: prev.postgresExporterPort === '9121' || prev.postgresExporterPort === '9104' ? '9187' : prev.postgresExporterPort,
          // Reset replica nodes for pgedge / standalone
          replicaNodes: isPgedgeType || isStandaloneType ? [] : prev.replicaNodes,
          installHaproxy: isStandaloneType ? false : prev.installHaproxy,
          installPgbouncer: isStandaloneType ? false : prev.installPgbouncer,
        };
      });
    } else if (form.databaseType === 'mongodb-replicaset' || form.databaseType === 'mongodb-shard') {
      setForm(prev => ({
        ...prev,
        serverPort: prev.serverPort === '5432' || prev.serverPort === '3306' || prev.serverPort === '6379' || prev.serverPort === '9200' || prev.serverPort === '8123' || prev.serverPort === '1433' ? '27017' : prev.serverPort,
        dataDirectory: prev.dataDirectory === '/var/lib/postgresql/data' || prev.dataDirectory === '/var/lib/mysql' || prev.dataDirectory === '/var/lib/elasticsearch' ? '/var/lib/mongodb' : prev.dataDirectory,
        dbUser: prev.dbUser === 'postgres' || prev.dbUser === 'root' ? 'admin' : prev.dbUser,
      }));
    } else if (form.databaseType === 'elasticsearch') {
      setForm(prev => ({
        ...prev,
        serverPort: ['5432', '3306', '6379', '27017', '8123', '1433'].includes(prev.serverPort) ? '9200' : prev.serverPort,
        dataDirectory: ['/var/lib/postgresql/data', '/var/lib/mysql', '/var/lib/mongodb', '/var/lib/clickhouse', '/var/opt/mssql'].includes(prev.dataDirectory) ? '/var/lib/elasticsearch' : prev.dataDirectory,
        dbUser: prev.dbUser === 'postgres' || prev.dbUser === 'root' || prev.dbUser === 'admin' ? 'elastic' : prev.dbUser,
      }));
    } else if (form.databaseType === 'clickhouse') {
      setForm(prev => ({
        ...prev,
        serverPort: prev.serverPort === '5432' || prev.serverPort === '3306' || prev.serverPort === '6379' || prev.serverPort === '27017' || prev.serverPort === '1433' ? '8123' : prev.serverPort,
        dataDirectory: prev.dataDirectory === '/var/lib/postgresql/data' || prev.dataDirectory === '/var/lib/mysql' || prev.dataDirectory === '/var/lib/mongodb' || prev.dataDirectory === '/var/opt/mssql' ? '/var/lib/clickhouse' : prev.dataDirectory,
        dbUser: prev.dbUser === 'postgres' || prev.dbUser === 'root' || prev.dbUser === 'admin' || prev.dbUser === 'sa' ? 'default' : prev.dbUser,
      }));
    } else if (form.databaseType === 'mssql') {
      setForm(prev => ({
        ...prev,
        serverPort: prev.serverPort === '5432' || prev.serverPort === '3306' || prev.serverPort === '6379' || prev.serverPort === '27017' || prev.serverPort === '8123' ? '1433' : prev.serverPort,
        dataDirectory: prev.dataDirectory === '/var/lib/postgresql/data' || prev.dataDirectory === '/var/lib/mysql' || prev.dataDirectory === '/var/lib/mongodb' || prev.dataDirectory === '/var/lib/clickhouse' ? '/var/opt/mssql' : prev.dataDirectory,
        dbUser: 'sa',
      }));
    }
  }, [form.databaseType, form.vendor, form.version]);

  // Check if current database type is Redis
  const isRedis = form.databaseType?.startsWith('redis-') || form.vendor === 'valkey';
  
  // Check if current database type is pgedge master-master
  const isPgedge = form.databaseType === 'postgresql-master-master';
  const isPgStandalone = form.databaseType === 'postgresql-standalone';
  const isPostgresFamily =
    form.databaseType === 'postgresql'
    || form.databaseType === 'postgresql-standalone'
    || form.databaseType === 'postgresql-master-master'
    || form.databaseType === 'timescaledb';
  
  // Check if current database type is MySQL Replication
  const isMySQLReplication = form.databaseType === 'mysql-replication';
  
  // Check if current database type is MySQL Galera
  const isMySQLGalera = form.databaseType === 'mysql-galera';
  
  // Check if current database type is MongoDB Replica Set / Shard / Elasticsearch
  const isMongoDBReplicaset = form.databaseType === 'mongodb-replicaset';
  const isMongoDBShard = form.databaseType === 'mongodb-shard';
  const isMongoDB = isMongoDBReplicaset || isMongoDBShard;
  const isElasticsearch = form.databaseType === 'elasticsearch';
  const isMySQLOrchestrator = form.databaseType === 'mysql-orchestrator-proxysql';
  const isClickhouse = form.databaseType === 'clickhouse';
  const isMssql = form.databaseType === 'mssql';
  const isTimescale = form.databaseType === 'timescaledb' || form.vendor === 'timescaledb';
  const isCompactWizard =
    isRedis || isMySQLReplication || isMySQLGalera || isMySQLOrchestrator ||
    isMongoDB || isClickhouse || isMssql || isElasticsearch;
  const extensionPgVersion = isTimescale ? parseInt(form.postgresMajor || '16', 10) : (parseInt(form.version, 10) || 14);
  
  const canProceedStep1 = form.databaseType && form.vendor && form.version; // Combined step 1-3
  const canProceedStep4 = form.name.trim().length > 0;
  const canProceedStep5 = form.sshUser && form.sshPort && (form.sshKeyPath || form.sshPassword);
  // Redis, MongoDB, ClickHouse, MSSQL, ES use different validation for node config
  const canProceedStep6 = isRedis 
    ? (form.serverPort && form.dbPassword && form.dbPassword.trim().length > 0)
    : isMongoDB || isElasticsearch
    ? (form.serverPort && form.serverPort.trim().length > 0) // Mongo/ES: port required; password optional
    : isClickhouse
    ? (form.serverPort && form.serverPort.trim().length > 0) // ClickHouse: port required (default 8123)
    : isMssql
    ? (form.serverPort && form.dataDirectory && form.dbPassword && form.dbPassword.trim().length >= 8)
    : isMySQLReplication || isMySQLOrchestrator
    ? (form.serverPort && form.dataDirectory && form.dbPassword && form.dbPassword.trim().length > 0)
    : (form.serverPort && form.dataDirectory && form.dbUser && form.dbPassword && form.dbPassword.trim().length > 0 && form.postgresExporterPort) &&
      (!isPgedge || (form.pgedgeHome && form.pgedgeHome.trim().length > 0 && form.replicationUser && form.replicationUser.trim().length > 0));
  const canProceedStep7 = (isPgStandalone
      ? form.primaryNodes.filter((n) => n.trim()).length === 1
      : isPgedge
        ? form.primaryNodes.length >= 2
        : isMySQLGalera || isMongoDBShard
          ? form.primaryNodes.length >= 3
          : form.primaryNodes.length > 0) && 
    form.primaryNodes.every((node, idx) => {
      const status = primaryNodeStatus[idx];
      if (!node.trim() || !status) return false;
      // Must be success or needs_confirmation with confirmation given
      if (status.status === 'success') return true;
      if (status.status === 'needs_confirmation') {
        return form.nodeReplaceConfirmations[node] === true;
      }
      return false;
    });
  const canProceedStep8 = true; // Extensions are optional

  // Check service and port on a node
  const checkServiceAndPort = async (host: string, nodeType: 'primary' | 'replica', index: number) => {
    // Determine service name based on database type
    let serviceName = 'postgresql';
    let defaultPort = '5432';
    if (isMySQLReplication || isMySQLGalera || isMySQLOrchestrator) {
      serviceName = form.vendor === 'mariadb' ? 'mariadb' : form.vendor === 'percona' ? 'mysql' : 'mysql';
      defaultPort = '3306';
    }
    
    // For ClickHouse / MSSQL only check SSH; PostgreSQL/MySQL/MongoDB check service+port
    if (isClickhouse || isMssql) {
      if (nodeType === 'primary') {
        setPrimaryNodeStatus(prev => ({ ...prev, [index]: { ip: host, status: 'success', message: 'SSH connection successful' } }));
      } else {
        setReplicaNodeStatus(prev => ({ ...prev, [index]: { ip: host, status: 'success', message: 'SSH connection successful' } }));
      }
      return;
    }
    // MongoDB / Elasticsearch: check service + port
    if (isMongoDB) {
      serviceName = 'mongod';
      defaultPort = '27017';
    }
    if (isElasticsearch) {
      serviceName = 'elasticsearch';
      defaultPort = '9200';
    }
    if (isElasticsearch || isMongoDB || isClickhouse || isMssql) {
      // SSH-only precheck is enough for greenfield installs (service may not exist yet)
    }

    try {
      const portToCheck = parseInt(form.serverPort || defaultPort, 10);
      const response = await fetch('/api/clusters/check-service', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          host,
          ssh_user: form.sshUser,
          ssh_key_path: form.sshKeyPath || undefined,
          ssh_password: form.sshPassword || undefined,
          ssh_port: parseInt(form.sshPort, 10),
          ssh_sudo_password: form.sshSudoPassword || undefined,
          ...(form.jumphostHost?.trim() && {
            jumphost_host: form.jumphostHost.trim(),
            jumphost_port: parseInt(form.jumphostPort || '22', 10),
            jumphost_user: form.jumphostUser?.trim() || undefined,
            jumphost_key_path: form.jumphostKeyPath?.trim() || undefined
          }),
          service_name: serviceName,
          port: portToCheck,
          version: form.version,
          skip_port_check: false  // Can be set to true if server doesn't support telnet
        })
      });

      let data;
      try {
        data = await response.json();
      } catch (jsonError) {
        // If JSON parsing fails, try to get text
        const text = await response.text();
        throw new Error(text || `HTTP ${response.status}: ${response.statusText}`);
      }

      if (response.ok && data.success) {
        const serviceCheck = {
          service_exists: data.service_exists,
          service_running: data.service_running,
          service_version: data.service_version,
          port_in_use: data.port_in_use,
          port_process: data.port_process,
          needs_confirmation: data.needs_confirmation
        };

        if (data.needs_confirmation) {
          // Service or port exists - needs confirmation
          if (nodeType === 'primary') {
            setPrimaryNodeStatus(prev => ({
              ...prev,
              [index]: {
                ip: host,
                status: 'needs_confirmation',
                message: `Service or port already in use. Click to confirm replacement.`,
                serviceCheck
              }
            }));
          } else {
            setReplicaNodeStatus(prev => ({
              ...prev,
              [index]: {
                ip: host,
                status: 'needs_confirmation',
                message: `Service or port already in use. Click to confirm replacement.`,
                serviceCheck
              }
            }));
          }
        } else {
          // No conflicts - ready to proceed
          if (nodeType === 'primary') {
            setPrimaryNodeStatus(prev => ({
              ...prev,
              [index]: {
                ip: host,
                status: 'success',
                message: 'SSH connection successful. Ready to deploy.',
                serviceCheck
              }
            }));
          } else {
            setReplicaNodeStatus(prev => ({
              ...prev,
              [index]: {
                ip: host,
                status: 'success',
                message: 'SSH connection successful. Ready to deploy.',
                serviceCheck
              }
            }));
          }
        }
      } else {
        // Check if error is about hostname resolution but SSH might still work
        const errorMsg = data.detail || data.error || 'Service check failed';
        const isHostnameError = errorMsg.toLowerCase().includes('hostname resolution') || 
                                errorMsg.toLowerCase().includes('cannot resolve');
        
        if (isHostnameError) {
          // Hostname resolution failed, but SSH might still work - mark as success with warning
          if (nodeType === 'primary') {
            setPrimaryNodeStatus(prev => ({
              ...prev,
              [index]: {
                ip: host,
                status: 'success',
                message: 'SSH OK. Hostname resolution failed but SSH connection works. You can proceed.',
                serviceCheck: {
                  service_exists: false,
                  service_running: false,
                  service_version: null,
                  port_in_use: false,
                  port_process: null,
                  needs_confirmation: false
                }
              }
            }));
          } else {
            setReplicaNodeStatus(prev => ({
              ...prev,
              [index]: {
                ip: host,
                status: 'success',
                message: 'SSH OK. Hostname resolution failed but SSH connection works. You can proceed.',
                serviceCheck: {
                  service_exists: false,
                  service_running: false,
                  service_version: null,
                  port_in_use: false,
                  port_process: null,
                  needs_confirmation: false
                }
              }
            }));
          }
        } else {
          throw new Error(errorMsg);
        }
      }
    } catch (error: any) {
      // If service check fails, check if it's hostname resolution error
      const errorMsg = error?.message || error?.detail || 'Unknown error';
      const isHostnameError = errorMsg.toLowerCase().includes('hostname resolution') || 
                              errorMsg.toLowerCase().includes('cannot resolve') ||
                              errorMsg.toLowerCase().includes('getaddrinfo failed');
      
      // If hostname resolution failed but SSH works, mark as success
      // Otherwise, mark as success with warning (SSH connection is sufficient)
      if (nodeType === 'primary') {
        setPrimaryNodeStatus(prev => ({
          ...prev,
          [index]: {
            ip: host,
            status: 'success',
            message: isHostnameError 
              ? 'SSH OK. Hostname resolution failed but SSH connection works. You can proceed.'
              : `SSH OK. Service check failed: ${errorMsg.substring(0, 100)}${errorMsg.length > 100 ? '...' : ''}`
          }
        }));
      } else {
        setReplicaNodeStatus(prev => ({
          ...prev,
          [index]: {
            ip: host,
            status: 'success',
            message: isHostnameError
              ? 'SSH OK. Hostname resolution failed but SSH connection works. You can proceed.'
              : `SSH OK. Service check failed: ${errorMsg.substring(0, 100)}${errorMsg.length > 100 ? '...' : ''}`
          }
        }));
      }
    }
  };

  // Test SSH connection for HAProxy or PgBouncer node
  const testSshConnectionService = async (host: string, serviceType: 'haproxy' | 'pgbouncer') => {
    // Skip if SSH credentials not ready
    if (!form.sshUser || !form.sshPort || (!form.sshKeyPath && !form.sshPassword)) {
      return;
    }
    if (!host.trim()) {
      if (serviceType === 'haproxy') {
        setHaproxyNodeStatus(null);
      } else {
        setPgbouncerNodeStatus(null);
      }
      return;
    }

    // Set checking status
    if (serviceType === 'haproxy') {
      setHaproxyNodeStatus({ ip: host, status: 'checking' });
    } else {
      setPgbouncerNodeStatus({ ip: host, status: 'checking' });
    }

    try {
      // Call API to test SSH connection (with longer timeout - 30 seconds)
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 30000);
      
      try {
        const response = await fetch('/api/clusters/test-ssh', {
          signal: controller.signal,
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            host,
            ssh_user: form.sshUser,
            ssh_key_path: form.sshKeyPath || undefined,
            ssh_password: form.sshPassword || undefined,
            ssh_port: parseInt(form.sshPort),
            ssh_sudo_password: form.sshSudoPassword || undefined,
            ...(form.jumphostHost?.trim() && {
              jumphost_host: form.jumphostHost.trim(),
              jumphost_port: parseInt(form.jumphostPort || '22', 10),
              jumphost_user: form.jumphostUser?.trim() || undefined,
              jumphost_key_path: form.jumphostKeyPath?.trim() || undefined
            })
          })
        });

        clearTimeout(timeoutId);

        const data = await response.json();
        
        if (response.ok && data.success) {
          // SSH successful
          if (serviceType === 'haproxy') {
            setHaproxyNodeStatus({ 
              ip: host, 
              status: 'success', 
              message: 'SSH connection successful. Ready to deploy HAProxy.' 
            });
          } else {
            setPgbouncerNodeStatus({ 
              ip: host, 
              status: 'success', 
              message: 'SSH connection successful. Ready to deploy PgBouncer.' 
            });
          }
        } else {
          throw new Error(data.error || 'SSH connection failed');
        }
      } catch (fetchError: any) {
        clearTimeout(timeoutId);
        
        if (fetchError.name === 'AbortError') {
          throw new Error('SSH connection test timed out after 30 seconds. Please check:\n- Host is reachable\n- SSH port is correct (default: 22)\n- Firewall allows SSH connections\n- SSH service is running on the target host');
        }
        throw fetchError;
      }
    } catch (error: any) {
      if (serviceType === 'haproxy') {
        setHaproxyNodeStatus({ 
          ip: host, 
          status: 'error', 
          message: error?.message || 'Cannot connect via SSH' 
        });
      } else {
        setPgbouncerNodeStatus({ 
          ip: host, 
          status: 'error', 
          message: error?.message || 'Cannot connect via SSH' 
        });
      }
    }
  };

  const runSshPreflightCheck = async () => {
    const targetHost = preflightHost.trim();
    if (!targetHost) return;
    if (!form.sshUser || !form.sshPort || (!form.sshKeyPath && !form.sshPassword)) {
      setPreflightResult({
        host: targetHost,
        ok: false,
        error: 'Fill in SSH User, SSH Port, and either SSH Key Path or SSH Password first.'
      });
      return;
    }

    setPreflightRunning(true);
    setPreflightResult(null);
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 30000);
    try {
      const response = await fetch('/api/clusters/test-ssh', {
        signal: controller.signal,
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          host: targetHost,
          ssh_user: form.sshUser,
          ssh_key_path: form.sshKeyPath || undefined,
          ssh_password: form.sshPassword || undefined,
          ssh_port: parseInt(form.sshPort || '22', 10),
          ssh_sudo_password: form.sshSudoPassword || undefined,
          run_preflight: true,
          ...(form.jumphostHost?.trim() && {
            jumphost_host: form.jumphostHost.trim(),
            jumphost_port: parseInt(form.jumphostPort || '22', 10),
            jumphost_user: form.jumphostUser?.trim() || undefined,
            jumphost_key_path: form.jumphostKeyPath?.trim() || undefined
          })
        })
      });
      clearTimeout(timeoutId);
      const data = await response.json().catch(() => ({}));
      if (response.ok && data.success) {
        setPreflightResult({
          host: targetHost,
          ok: data.preflight ? data.preflight.passed : true,
          message: data.message,
          preflight: data.preflight
        });
      } else {
        setPreflightResult({
          host: targetHost,
          ok: false,
          error: data.detail || data.error || data.message || `Preflight failed (HTTP ${response.status})`
        });
      }
    } catch (err: any) {
      clearTimeout(timeoutId);
      setPreflightResult({
        host: targetHost,
        ok: false,
        error: err?.name === 'AbortError' ? 'SSH preflight timed out after 30s.' : (err?.message || 'Preflight request failed')
      });
    } finally {
      setPreflightRunning(false);
    }
  };

  // Test SSH connection to a node
  const testSshConnection = async (host: string, nodeType: 'primary' | 'replica', index: number) => {
    // Skip if SSH credentials not ready
    if (!form.sshUser || !form.sshPort || (!form.sshKeyPath && !form.sshPassword)) {
      return;
    }
    if (!host.trim()) {
      if (nodeType === 'primary') {
        setPrimaryNodeStatus(prev => ({ ...prev, [index]: { ip: host, status: 'idle' } }));
      } else {
        setReplicaNodeStatus(prev => ({ ...prev, [index]: { ip: host, status: 'idle' } }));
      }
      return;
    }

    // Set checking status
    if (nodeType === 'primary') {
      setPrimaryNodeStatus(prev => ({ ...prev, [index]: { ip: host, status: 'checking' } }));
    } else {
      setReplicaNodeStatus(prev => ({ ...prev, [index]: { ip: host, status: 'checking' } }));
    }

    try {
      // Call API to test SSH connection (with longer timeout - 30 seconds)
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 30000);
      
      try {
        const response = await fetch('/api/clusters/test-ssh', {
          signal: controller.signal,
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            host,
            ssh_user: form.sshUser,
            ssh_key_path: form.sshKeyPath || undefined,
            ssh_password: form.sshPassword || undefined,
            ssh_port: parseInt(form.sshPort),
            ssh_sudo_password: form.sshSudoPassword || undefined,
            ...(form.jumphostHost?.trim() && {
              jumphost_host: form.jumphostHost.trim(),
              jumphost_port: parseInt(form.jumphostPort || '22', 10),
              jumphost_user: form.jumphostUser?.trim() || undefined,
              jumphost_key_path: form.jumphostKeyPath?.trim() || undefined
            })
          })
        });

        clearTimeout(timeoutId);

        let data;
        try {
          data = await response.json();
        } catch (jsonError) {
          const text = await response.text();
          throw new Error(text || `HTTP ${response.status}: ${response.statusText}`);
        }
        
        if (response.ok && data.success) {
          // SSH successful, now check service and port
          await checkServiceAndPort(host, nodeType, index);
        } else {
          // Check if error is about hostname resolution
          const errorMsg = data.detail || data.error || 'SSH connection failed';
          const isHostnameError = errorMsg.toLowerCase().includes('hostname resolution') || 
                                  errorMsg.toLowerCase().includes('cannot resolve') ||
                                  errorMsg.toLowerCase().includes('getaddrinfo failed');
          
          if (isHostnameError) {
            // Hostname resolution failed, but SSH might still work - proceed anyway
            if (nodeType === 'primary') {
              setPrimaryNodeStatus(prev => ({ 
                ...prev, 
                [index]: { 
                  ip: host, 
                  status: 'success', 
                  message: 'Hostname resolution failed, but proceeding anyway. SSH connection will be tested during provisioning.' 
                } 
              }));
            } else {
              setReplicaNodeStatus(prev => ({ 
                ...prev, 
                [index]: { 
                  ip: host, 
                  status: 'success', 
                  message: 'Hostname resolution failed, but proceeding anyway. SSH connection will be tested during provisioning.' 
                } 
              }));
            }
          } else {
            throw new Error(errorMsg);
          }
        }
      } catch (fetchError: any) {
        clearTimeout(timeoutId);
        
        if (fetchError.name === 'AbortError') {
          throw new Error('SSH connection test timed out after 30 seconds. Please check:\n- Host is reachable\n- SSH port is correct (default: 22)\n- Firewall allows SSH connections\n- SSH service is running on the target host');
        }
        throw fetchError;
      }
    } catch (error: any) {
      // Parse error message to check if it's hostname resolution error
      let errorMessage = error?.message || error?.detail || 'Cannot connect via SSH';
      
      const isHostnameError = errorMessage.toLowerCase().includes('hostname resolution') || 
                              errorMessage.toLowerCase().includes('cannot resolve') ||
                              errorMessage.toLowerCase().includes('getaddrinfo failed');
      
      // If it's hostname resolution error, still try to proceed (SSH might work)
      // Otherwise, mark as error
      if (isHostnameError) {
        // Try to proceed anyway - SSH might still work
        if (nodeType === 'primary') {
          setPrimaryNodeStatus(prev => ({ 
            ...prev, 
            [index]: { 
              ip: host, 
              status: 'success', 
              message: 'Hostname resolution failed, but proceeding anyway. SSH connection will be tested during provisioning.' 
            } 
          }));
        } else {
          setReplicaNodeStatus(prev => ({ 
            ...prev, 
            [index]: { 
              ip: host, 
              status: 'success', 
              message: 'Hostname resolution failed, but proceeding anyway. SSH connection will be tested during provisioning.' 
            } 
          }));
        }
      } else {
        // Real SSH error
        if (nodeType === 'primary') {
          setPrimaryNodeStatus(prev => ({ 
            ...prev, 
            [index]: { ip: host, status: 'error', message: errorMessage.substring(0, 200) } 
          }));
        } else {
          setReplicaNodeStatus(prev => ({ 
            ...prev, 
            [index]: { ip: host, status: 'error', message: errorMessage.substring(0, 200) } 
          }));
        }
      }
    }
  };

  // Debounce timers storage
  const sshTestTimers = useRef<Record<string, NodeJS.Timeout>>({});

  // Auto-test SSH when node IP changes
  useEffect(() => {
    form.primaryNodes.forEach((node, index) => {
      if (node.trim() && form.sshUser && form.sshPort && (form.sshKeyPath || form.sshPassword)) {
        const timerKey = `primary-${index}`;
        
        // Clear existing timer
        if (sshTestTimers.current[timerKey]) {
          clearTimeout(sshTestTimers.current[timerKey]);
        }
        
        // Set new timer
        sshTestTimers.current[timerKey] = setTimeout(() => {
          testSshConnection(node, 'primary', index);
        }, 1000);
      } else {
        // Clear status if node is empty
        const timerKey = `primary-${index}`;
        if (sshTestTimers.current[timerKey]) {
          clearTimeout(sshTestTimers.current[timerKey]);
        }
        setPrimaryNodeStatus(prev => {
          const newStatus = { ...prev };
          delete newStatus[index];
          return newStatus;
        });
      }
    });

    return () => {
      Object.values(sshTestTimers.current).forEach(timer => clearTimeout(timer));
    };
  }, [form.primaryNodes, form.sshUser, form.sshKeyPath, form.sshPassword, form.sshPort, form.sshSudoPassword]);

  useEffect(() => {
    form.replicaNodes.forEach((node, index) => {
      if (node.trim() && form.sshUser && form.sshPort && (form.sshKeyPath || form.sshPassword)) {
        const timerKey = `replica-${index}`;
        
        // Clear existing timer
        if (sshTestTimers.current[timerKey]) {
          clearTimeout(sshTestTimers.current[timerKey]);
        }
        
        // Set new timer
        sshTestTimers.current[timerKey] = setTimeout(() => {
          testSshConnection(node, 'replica', index);
        }, 1000);
      } else {
        // Clear status if node is empty
        const timerKey = `replica-${index}`;
        if (sshTestTimers.current[timerKey]) {
          clearTimeout(sshTestTimers.current[timerKey]);
        }
        setReplicaNodeStatus(prev => {
          const newStatus = { ...prev };
          delete newStatus[index];
          return newStatus;
        });
      }
    });

    return () => {
      Object.values(sshTestTimers.current).forEach(timer => clearTimeout(timer));
    };
  }, [form.replicaNodes, form.sshUser, form.sshKeyPath, form.sshPassword, form.sshPort, form.sshSudoPassword]);

  // Auto-test SSH for HAProxy node
  useEffect(() => {
    if (form.haproxyNodeIp && form.sshUser && form.sshPort && (form.sshKeyPath || form.sshPassword)) {
      const timerKey = 'haproxy';
      
      // Clear existing timer
      if (sshTestTimers.current[timerKey]) {
        clearTimeout(sshTestTimers.current[timerKey]);
      }
      
      // Set new timer
      sshTestTimers.current[timerKey] = setTimeout(() => {
        testSshConnectionService(form.haproxyNodeIp, 'haproxy');
      }, 1000);
    } else {
      // Clear status if IP is empty
      const timerKey = 'haproxy';
      if (sshTestTimers.current[timerKey]) {
        clearTimeout(sshTestTimers.current[timerKey]);
      }
      setHaproxyNodeStatus(null);
    }

    return () => {
      if (sshTestTimers.current['haproxy']) {
        clearTimeout(sshTestTimers.current['haproxy']);
      }
    };
  }, [form.haproxyNodeIp, form.sshUser, form.sshKeyPath, form.sshPassword, form.sshPort, form.sshSudoPassword]);

  // Auto-test SSH for PgBouncer node
  useEffect(() => {
    if (form.pgbouncerNodeIp && form.sshUser && form.sshPort && (form.sshKeyPath || form.sshPassword)) {
      const timerKey = 'pgbouncer';
      
      // Clear existing timer
      if (sshTestTimers.current[timerKey]) {
        clearTimeout(sshTestTimers.current[timerKey]);
      }
      
      // Set new timer
      sshTestTimers.current[timerKey] = setTimeout(() => {
        testSshConnectionService(form.pgbouncerNodeIp, 'pgbouncer');
      }, 1000);
    } else {
      // Clear status if IP is empty
      const timerKey = 'pgbouncer';
      if (sshTestTimers.current[timerKey]) {
        clearTimeout(sshTestTimers.current[timerKey]);
      }
      setPgbouncerNodeStatus(null);
    }

    return () => {
      if (sshTestTimers.current['pgbouncer']) {
        clearTimeout(sshTestTimers.current['pgbouncer']);
      }
    };
  }, [form.pgbouncerNodeIp, form.sshUser, form.sshKeyPath, form.sshPassword, form.sshPort, form.sshSudoPassword]);

  const nextStep = () => {
    if (step === 1 && canProceedStep1) setStep(2); // Step 1 now includes database, vendor, and version
    else if (step === 2 && canProceedStep4) setStep(3); // Step 2 is now cluster info (was step 4)
    else if (step === 3 && canProceedStep5) setStep(4); // Step 3 is now SSH & Options (was step 5)
    else if (step === 4 && canProceedStep6) setStep(5); // Step 4 is now Node Config (was step 6)
    else if (step === 5 && canProceedStep7) {
      // Compact wizards skip Extensions and go straight to Review
      if (isCompactWizard) {
        setStep(6); // Go to Review (final step)
      } else {
        setStep(6); // Go to Extensions for PostgreSQL
      }
    }
    else if (step === 6 && canProceedStep8) {
      // For PostgreSQL only, go to Review (step 7)
      if (!isCompactWizard) {
        setStep(7);
      }
      // Compact wizards: step 6 is already Review
    }
  };

  const prevStep = () => {
    setStep(s => Math.max(1, s - 1));
  };

  const addTag = () => {
    if (form.tagInput.trim() && !form.tags.includes(form.tagInput.trim())) {
      setForm(prev => ({
        ...prev,
        tags: [...prev.tags, prev.tagInput.trim()],
        tagInput: ''
      }));
    }
  };

  const removeTag = (tag: string) => {
    setForm(prev => ({
      ...prev,
      tags: prev.tags.filter(t => t !== tag)
    }));
  };

  const submit = async () => {
    // Validate required fields before submit
    if (
      form.databaseType === 'postgresql'
      || form.databaseType === 'postgresql-standalone'
      || form.databaseType === 'timescaledb'
    ) {
      if (!form.dbPassword || !form.dbPassword.trim()) {
        toast.error('Database password is required');
        setStep(4); // Go to step 4 (Node Configuration)
        return;
      }
    }
    if (isPgStandalone && form.primaryNodes.filter((n) => n.trim()).length !== 1) {
      toast.error('PostgreSQL Standalone requires exactly one primary node');
      setStep(5);
      return;
    }
    
    // MySQL Replication and Galera validation
    if (isMySQLReplication || isMySQLGalera) {
      if (!form.dbPassword || !form.dbPassword.trim()) {
        toast.error('MySQL root password is required');
        setStep(4); // Go to step 4 (Node Configuration)
        return;
      }
      if (form.primaryNodes.filter(n => n.trim()).length === 0) {
        toast.error('At least one primary node is required');
        setStep(5); // Go to step 5 (Node Setup)
        return;
      }
      // Galera requires at least 3 nodes for quorum
      if (isMySQLGalera && form.primaryNodes.filter(n => n.trim()).length < 3) {
        toast.error('MySQL Galera Cluster requires at least 3 nodes for quorum');
        setStep(5); // Go to step 5 (Node Setup)
        return;
      }
    }
    
    // Redis validation
    if (isRedis) {
      if (!form.dbPassword || !form.dbPassword.trim()) {
        toast.error('Redis password is required');
        setStep(4); // Go to step 4 (Redis Configuration)
        return;
      }
    }
    
    // MongoDB validation
    if (isMongoDBShard && form.primaryNodes.filter(n => n.trim()).length < 3) {
      toast.error('MongoDB shard requires at least 3 nodes (config + shard replica set)');
      setStep(5);
      return;
    }
    if (isMongoDBReplicaset && form.primaryNodes.filter(n => n.trim()).length === 0) {
      toast.error('At least one primary node is required for MongoDB replica set');
      setStep(5);
      return;
    }
    
    if (!canCreateCluster) {
      toast.error('Your role cannot create clusters');
      return;
    }

    setLoading(true);
    try {
      const dbConfig = databaseTypes[form.databaseType as keyof typeof DEFAULT_DATABASE_TYPES];
      const labels = form.tags.reduce((acc, tag) => ({ ...acc, [tag]: '' }), {} as Record<string, string>);
      
      if (form.databaseType) {
        labels['database_type'] = form.databaseType;
      }
      // Set exporter port label based on database type
      if (isRedis) {
        labels['redis_exporter_port'] = form.postgresExporterPort || '9121';
      } else if (isMySQLReplication || isMySQLGalera || isMySQLOrchestrator) {
        labels['mysql_exporter_port'] = form.postgresExporterPort || '9104';
        if (isMySQLGalera) labels['ansible_role'] = 'mysql_galera';
        if (isMySQLOrchestrator) labels['ansible_role'] = 'mysql_orchestrator_proxysql';
      } else if (isElasticsearch) {
        labels['ansible_role'] = 'elasticsearch';
      } else if (isMongoDBShard) {
        labels['ansible_role'] = 'mongodb_shard';
      } else if (isMongoDBReplicaset) {
        labels['ansible_role'] = 'mongodb_replicaset';
      } else {
        labels['postgres_exporter_port'] = form.postgresExporterPort;
      }

      // Ensure topology is correctly set for pgedge and MySQL Replication
      let finalTopology = dbConfig?.topology || 'ha';
      let finalEngine = form.databaseType;
      
      if (isPgedge) {
        finalTopology = 'master-master';
        finalEngine = 'postgresql';
      } else if (isPgStandalone) {
        finalTopology = 'single';
        finalEngine = 'postgresql';
      } else if (form.databaseType === 'postgresql' || form.databaseType === 'timescaledb') {
        finalTopology = dbConfig?.topology || 'ha';
        finalEngine = form.databaseType === 'timescaledb' ? 'timescaledb' : 'postgresql';
      } else if (isMySQLReplication) {
        finalTopology = 'primary-replica';
        finalEngine = form.vendor || 'mysql'; // Use vendor (mysql, mariadb, percona) as engine
      } else if (isMySQLGalera) {
        finalTopology = 'galera';
        finalEngine = form.vendor || 'mariadb'; // Use vendor (mariadb, percona) as engine
      } else if (isMySQLOrchestrator) {
        finalTopology = 'orchestrator-proxysql';
        finalEngine = form.vendor || 'mysql';
      } else if (form.databaseType === 'mongodb-replicaset') {
        finalTopology = 'mongodb-replicaset';
        finalEngine = form.vendor || 'mongodb'; // mongodb or percona-mongodb
      } else if (form.databaseType === 'mongodb-shard') {
        finalTopology = 'mongodb-shard';
        finalEngine = form.vendor || 'mongodb';
      } else if (form.databaseType === 'elasticsearch') {
        finalTopology = (form.replicaNodes || []).filter((n) => n.trim()).length > 0 ? 'ha' : 'single';
        finalEngine = 'elasticsearch';
      } else if (isClickhouse) {
        finalTopology = 'single';
        finalEngine = 'clickhouse';
      } else if (isMssql) {
        finalTopology = 'single';
        finalEngine = 'mssql';
      }
      
      console.log('🔍 Topology Debug:', { 
        isPgedge, 
        isMySQLReplication,
        dbConfigTopology: dbConfig?.topology, 
        finalTopology,
        databaseType: form.databaseType,
        finalEngine
      });

      const payload = {
        name: form.name,
        project_id: form.projectId,
        engine: finalEngine,
        vendor: form.vendor,
        version: form.version,
        topology: finalTopology,
        environment: 'onprem',
        region: 'default',
        labels,
        ssh_config: {
          user: form.sshUser,
          key_path: form.sshKeyPath || undefined,
          password: form.sshPassword || undefined,
          port: parseInt(form.sshPort),
          sudo_password: form.sshSudoPassword || undefined,
          ...(form.jumphostHost?.trim() && {
            jumphost_host: form.jumphostHost.trim(),
            jumphost_port: parseInt(form.jumphostPort || '22', 10),
            ...(form.jumphostUser?.trim() && { jumphost_user: form.jumphostUser.trim() }),
            ...(form.jumphostKeyPath?.trim() && { jumphost_key_path: form.jumphostKeyPath.trim() })
          })
        },
        options: {
          install_software: form.installSoftware,
          disable_firewall: form.disableFirewall,
          disable_selinux: form.disableSelinux
        },
        // PostgreSQL specific configuration (including master-master)
        ...(isPostgresFamily && {
          postgres_exporter_port: parseInt(form.postgresExporterPort, 10),
          node_config: {
            server_port: parseInt(form.serverPort),
            data_directory: form.dataDirectory,
            db_user: form.dbUser,
            db_password: form.dbPassword.trim(), // Ensure trimmed password
            exporter_port: parseInt(form.postgresExporterPort, 10),
            use_vendor_repos: form.useVendorRepos,
            enable_ssl: form.enableSsl,
            ...(form.databaseType === 'timescaledb' && {
              postgresql_version: form.postgresMajor || '16',
            }),
          },
          nodes: {
            primary: form.primaryNodes.filter(n => n.trim()),
            replica: (isPgedge || isPgStandalone) ? [] : form.replicaNodes.filter(n => n.trim())
          },
          extensions: form.databaseType === 'timescaledb' && !form.extensions.includes('timescaledb')
            ? [...form.extensions, 'timescaledb']
            : form.extensions,
          install_haproxy: isPgStandalone ? false : form.installHaproxy,
          install_pgbouncer: isPgStandalone ? false : form.installPgbouncer,
          haproxy_node_ip: isPgStandalone ? undefined : (form.haproxyNodeIp || undefined),
          pgbouncer_node_ip: isPgStandalone ? undefined : (form.pgbouncerNodeIp || undefined),
          // pgedge-specific configuration
          ...(isPgedge && {
            pgedge_home: form.pgedgeHome,
            pgedge_version: form.pgedgeVersion,
            replication_user: form.replicationUser
          })
        }),
        // MySQL Replication specific configuration
        ...(isMySQLReplication && {
          mysql_exporter_port: parseInt(form.postgresExporterPort || '9104', 10),
          ...(form.backendServerIps?.trim() && {
            backend_server_ips: form.backendServerIps.split(',').map(s => s.trim()).filter(Boolean)
          }),
          node_config: {
            server_port: parseInt(form.serverPort || '3306'),
            data_directory: form.dataDirectory || '/var/lib/mysql',
            db_user: 'root',
            db_password: form.dbPassword.trim(),
            replication_user: form.replicationUser || 'replicator',
            replication_password: form.dbPassword.trim(), // Can be customized later
            use_vendor_repos: form.useVendorRepos,
            enable_ssl: form.enableSsl
          },
          nodes: {
            primary: form.primaryNodes.filter(n => n.trim()),
            replica: form.replicaNodes.filter(n => n.trim())
          }
        }),
        // MySQL Galera specific configuration
        ...(isMySQLGalera && {
          mysql_exporter_port: parseInt(form.postgresExporterPort || '9104', 10),
          ...(form.backendServerIps?.trim() && {
            backend_server_ips: form.backendServerIps.split(',').map(s => s.trim()).filter(Boolean)
          }),
          node_config: {
            server_port: parseInt(form.serverPort || '3306'),
            data_directory: form.dataDirectory || '/var/lib/mysql',
            db_user: 'root',
            db_password: form.dbPassword.trim(),
            use_vendor_repos: form.useVendorRepos,
            enable_ssl: form.enableSsl
          },
          nodes: {
            primary: form.primaryNodes.filter(n => n.trim()),
            replica: [] // Galera doesn't use replica nodes, all nodes are primary
          }
        }),
        // Redis specific configuration
        ...(isRedis && {
          // Redis config fields directly in payload (not nested)
          redis_port: parseInt(form.serverPort || '6379'),
          redis_password: form.dbPassword.trim(),
          redis_maxmemory: form.dataDirectory || '2gb',
          redis_exporter_port: parseInt(form.postgresExporterPort || '9121'),
          // Sentinel-specific
          ...(form.databaseType === 'redis-sentinel' && {
            sentinel_port: parseInt(form.sentinelPort || '26379', 10),
            sentinel_quorum: parseInt(form.sentinelQuorum || '2', 10),
            sentinel_master_name: 'mymaster',
          }),
          // Cluster-specific
          ...(form.databaseType === 'redis-cluster' && {
            cluster_replicas: parseInt(form.dbUser || '1'),
          }),
          // Nodes as flat list with IP objects
          nodes: [
            ...form.primaryNodes.filter(n => n.trim()).map(ip => ({ ip, role: 'primary' })),
            ...form.replicaNodes.filter(n => n.trim()).map(ip => ({ ip, role: 'replica' }))
          ],
        }),
        // MongoDB Replica Set specific configuration
        ...(form.databaseType === 'mongodb-replicaset' && {
          mongo_port: parseInt(form.serverPort || '27017'),
          mongo_repl_set_name: 'rs0',
          node_config: {
            server_port: parseInt(form.serverPort || '27017'),
            data_directory: form.dataDirectory || '/var/lib/mongodb',
            db_user: 'admin',
            db_password: (form.dbPassword && form.dbPassword.trim()) ? form.dbPassword.trim() : undefined,
          },
          nodes: [
            ...form.primaryNodes.filter(n => n.trim()).map(ip => ({ ip, role: 'primary' })),
            ...form.replicaNodes.filter(n => n.trim()).map(ip => ({ ip, role: 'replica' }))
          ],
        }),
        // MongoDB sharded cluster (CSRS + shard RS + mongos)
        ...(form.databaseType === 'mongodb-shard' && {
          mongo_port: parseInt(form.serverPort || '27017'),
          mongo_config_port: 27019,
          mongo_shard_port: 27018,
          node_config: {
            server_port: parseInt(form.serverPort || '27017'),
            data_directory: form.dataDirectory || '/var/lib/mongodb',
            db_user: 'admin',
            db_password: (form.dbPassword && form.dbPassword.trim()) ? form.dbPassword.trim() : undefined,
          },
          nodes: [
            ...form.primaryNodes.filter(n => n.trim()).map(ip => ({ ip, role: 'primary' })),
            ...form.replicaNodes.filter(n => n.trim()).map(ip => ({ ip, role: 'replica' })),
          ],
        }),
        // Elasticsearch single / multi-node
        ...(isElasticsearch && {
          node_config: {
            server_port: parseInt(form.serverPort || '9200'),
            data_directory: form.dataDirectory || '/var/lib/elasticsearch',
            use_vendor_repos: form.useVendorRepos,
            enable_ssl: form.enableSsl,
          },
          nodes: {
            primary: form.primaryNodes.filter(n => n.trim()),
            replica: form.replicaNodes.filter(n => n.trim()),
          },
        }),
        // MySQL Orchestrator + ProxySQL (same node shape as replication)
        ...(isMySQLOrchestrator && {
          node_config: {
            server_port: parseInt(form.serverPort || '3306'),
            data_directory: form.dataDirectory || '/var/lib/mysql',
            db_user: 'root',
            db_password: form.dbPassword.trim(),
            use_vendor_repos: form.useVendorRepos,
            enable_ssl: form.enableSsl,
            exporter_port: parseInt(form.postgresExporterPort || '9104'),
          },
          nodes: {
            primary: form.primaryNodes.filter(n => n.trim()),
            replica: form.replicaNodes.filter(n => n.trim()),
          },
        }),
        // ClickHouse specific configuration
        ...(isClickhouse && {
          node_config: {
            server_port: parseInt(form.serverPort || '8123'),
            data_directory: form.dataDirectory || '/var/lib/clickhouse',
            use_vendor_repos: form.useVendorRepos,
            enable_ssl: form.enableSsl
          },
          nodes: {
            primary: form.primaryNodes.filter(n => n.trim()),
            replica: form.replicaNodes.filter(n => n.trim())
          },
        }),
        // Microsoft SQL Server (Linux) standalone
        ...(isMssql && {
          node_config: {
            server_port: parseInt(form.serverPort || '1433'),
            data_directory: form.dataDirectory || '/var/opt/mssql',
            db_user: 'sa',
            db_password: form.dbPassword.trim(),
            mssql_pid: 'Developer',
            use_vendor_repos: form.useVendorRepos,
            enable_ssl: form.enableSsl,
          },
          nodes: {
            primary: form.primaryNodes.filter(n => n.trim()),
            replica: [],
          },
        }),
      };

      const res = await api.post('/clusters', payload);
      if (res.data?.error) {
        toast.error(res.data.error.message || 'Failed to create cluster');
        return;
      }

      // Show provisioning progress modal
      if (res.data?.cluster?.id && res.data?.job?.id) {
        setShowProvisioningProgress(true);
        setProvisioningClusterId(res.data.cluster.id);
        setProvisioningJobId(res.data.job.id);
      } else {
        toast.success('Cluster creation started. Installation will begin shortly.');
        router.push('/clusters');
      }
    } catch (error: any) {
      const detail =
        error?.response?.data?.detail ||
        error?.response?.data?.error?.message ||
        error?.message ||
        'Failed to create cluster';
      toast.error(typeof detail === 'string' ? detail : 'Failed to create cluster');
    } finally {
      setLoading(false);
    }
  };

  // Compact engines have 6 steps (no Extensions); PostgreSQL has 7
  const totalSteps = isCompactWizard ? 6 : 7;
  const progress = (step / totalSteps) * 100;

  if (!canCreateCluster) {
    return (
      <div className="mx-auto max-w-lg rounded-2xl border border-amber-200 bg-amber-50 p-8 text-center dark:border-amber-900/40 dark:bg-amber-950/30">
        <h1 className="text-lg font-semibold text-amber-900 dark:text-amber-100">No create permission</h1>
        <p className="mt-2 text-sm text-amber-800 dark:text-amber-200">
          Your role is missing the <code className="font-mono text-xs">cluster.create</code> capability.
        </p>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-4xl">
      {/* Progress Bar */}
      <div className="mb-8">
        <div className="mb-2 flex items-center justify-between text-sm">
          <span className="font-medium text-gray-700 dark:text-neutral-300">
            Step {step} of {totalSteps}
          </span>
          <span className="text-gray-500 dark:text-neutral-400">
            {Math.round(progress)}% Complete
          </span>
        </div>
        <div className="h-2 w-full overflow-hidden rounded-full bg-gray-200 dark:bg-neutral-800">
          <div 
            className="h-full rounded-full bg-gradient-to-r from-brand to-brand-dark transition-all duration-300"
            style={{ width: `${progress}%` }}
          />
        </div>
      </div>

      {/* Form Card */}
      <div className="rounded-xl border border-gray-200 bg-white shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
        <div className="p-6 md:p-8">
          {/* Step 1: Database, Vendor & Version Selection (Combined) */}
          {step === 1 && (
            <div className="space-y-6">
              <div>
                <h2 className="mb-2 text-2xl font-bold text-gray-900 dark:text-white">
                  Select Database Configuration
                </h2>
                <p className="text-sm text-gray-600 dark:text-neutral-400">
                  Choose the technology family first, then the deployment type, vendor, and version
                </p>
              </div>

              {/* Technology family (grouped) */}
              <div>
                <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                  Technology *
                </label>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  {TECHNOLOGY_GROUPS.filter((g) =>
                    g.types.some((t) => t in databaseTypes)
                    && (allowedTechnologies == null || allowedTechnologies.includes(g.id))
                  ).map((group) => {
                    const selected = technologyGroup === group.id;
                    return (
                      <button
                        key={group.id}
                        type="button"
                        onClick={() => {
                          setTechnologyGroup(group.id);
                          const onlyType = group.types.filter((t) => t in databaseTypes);
                          const autoType = onlyType.length === 1 ? onlyType[0] : '';
                          setForm((prev) => ({
                            ...prev,
                            databaseType: autoType,
                            vendor: '',
                            version: '',
                          }));
                        }}
                        className={`relative rounded-lg border-2 px-4 py-3 text-left transition ${
                          selected
                            ? 'border-brand bg-brand text-white shadow-md shadow-brand/25 ring-2 ring-brand/40 dark:bg-brand dark:text-white'
                            : 'border-gray-200 bg-white hover:border-gray-300 dark:border-neutral-700 dark:bg-neutral-800 dark:hover:border-neutral-600'
                        }`}
                      >
                        {selected && (
                          <span className="absolute right-2.5 top-2.5 flex h-5 w-5 items-center justify-center rounded-full bg-white/20">
                            <Check className="h-3 w-3 text-white" />
                          </span>
                        )}
                        <div className={`text-sm font-semibold ${selected ? 'text-white' : 'text-gray-900 dark:text-white'}`}>
                          {group.label}
                        </div>
                        <div className={`mt-0.5 pr-6 text-xs ${selected ? 'text-white/85' : 'text-gray-500 dark:text-neutral-400'}`}>
                          {group.description}
                        </div>
                      </button>
                    );
                  })}
                </div>
                {Array.isArray(allowedTechnologies) &&
                  TECHNOLOGY_GROUPS.filter(
                    (g) =>
                      g.types.some((t) => t in databaseTypes) &&
                      allowedTechnologies.includes(g.id)
                  ).length === 0 && (
                    <p className="mt-3 text-sm text-amber-700 dark:text-amber-300">
                      No database technologies are enabled for this tenant. Contact Tenant Admin.
                    </p>
                  )}
              </div>

              {/* Deployment / topology detail (after technology group) */}
              {technologyGroup && availableDeploymentTypes.length > 0 && (
                <div>
                  <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                    Deployment type *
                  </label>
                  <select
                    value={form.databaseType}
                    onChange={(e) => {
                      setForm((prev) => ({
                        ...prev,
                        databaseType: e.target.value,
                        vendor: '',
                        version: '',
                      }));
                      if (e.target.value) {
                        setTechnologyGroup(technologyGroupForType(e.target.value) || technologyGroup);
                      }
                    }}
                    className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                  >
                    {availableDeploymentTypes.length > 1 && (
                      <option value="">Select a deployment type</option>
                    )}
                    {availableDeploymentTypes.map((key) => {
                      const config = databaseTypes[key as keyof typeof DEFAULT_DATABASE_TYPES];
                      if (!config) return null;
                      return (
                        <option key={key} value={key}>
                          {config.label}
                        </option>
                      );
                    })}
                  </select>
                </div>
              )}

              {/* Vendor Selection */}
              {form.databaseType && (
                <div>
                  <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                    Vendor *
                  </label>
                  <select
                    value={form.vendor}
                    onChange={(e) => {
                      setForm(prev => ({ 
                        ...prev, 
                        vendor: e.target.value,
                        version: ''
                      }));
                    }}
                    className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                  >
                    <option value="">Select a vendor</option>
                    {availableVendors.map((vendor) => (
                      <option key={vendor} value={vendor}>
                        {vendorCatalog[vendor]?.fullName || vendor.charAt(0).toUpperCase() + vendor.slice(1).replace('-', ' ')}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {/* Version Selection */}
              {form.vendor && (
                <div>
                  <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                    Version *
                  </label>
                  <select
                    value={form.version}
                    onChange={(e) => {
                      setForm(prev => ({ ...prev, version: e.target.value }));
                    }}
                    className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                  >
                    <option value="">Select a version</option>
                    {availableVersions.map((version) => (
                      <option key={version} value={version}>
                        {version} {VERSION_INFO[form.vendor]?.[version]?.releaseDate ? `(${VERSION_INFO[form.vendor][version].releaseDate})` : ''}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {/* Combined Information Display */}
              {form.databaseType && form.vendor && form.version && (
                <div className="mt-4 rounded-lg border border-gray-200 bg-gradient-to-br from-gray-50 to-white p-6 dark:border-neutral-700 dark:from-neutral-800 dark:to-neutral-900">
                  <div className="mb-4 flex items-start gap-4">
                    <div className="flex h-12 w-12 items-center justify-center rounded-lg bg-gradient-to-br from-brand to-brand-dark shadow-md">
                      <Database className="h-6 w-6 text-white" />
                    </div>
                    <div className="flex-1">
                      <h3 className="mb-1 text-lg font-semibold text-gray-900 dark:text-white">
                        {vendorCatalog[form.vendor]?.fullName || form.vendor} {form.version}
                      </h3>
                      <div className="flex items-center gap-2 text-xs text-gray-500 dark:text-neutral-400">
                        <span>{databaseTypes[form.databaseType as keyof typeof DEFAULT_DATABASE_TYPES]?.label}</span>
                        {VERSION_INFO[form.vendor]?.[form.version]?.releaseDate && (
                          <>
                            <span>•</span>
                            <span>Released in {VERSION_INFO[form.vendor][form.version].releaseDate}</span>
                          </>
                        )}
                      </div>
                    </div>
                  </div>

                  {VERSION_INFO[form.vendor]?.[form.version] && (
                    <p className="mb-4 text-sm leading-relaxed text-gray-700 dark:text-neutral-300">
                      {VERSION_INFO[form.vendor][form.version].description}
                    </p>
                  )}

                  {/* OS Compatibility Information */}
                  {osCompatibility[form.vendor]?.[form.version] && (
                    <div className="mb-4 rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-800/50 dark:bg-blue-900/20">
                      <h4 className="mb-3 flex items-center gap-2 text-sm font-semibold text-blue-900 dark:text-blue-300">
                        <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M9 12.75L11.25 15 15 9.75m-3-7.036A11.959 11.959 0 013.598 6 11.99 11.99 0 003 9.749c0 5.592 3.824 10.29 9 11.623 5.176-1.332 9-6.03 9-11.622 0-1.31-.21-2.571-.598-3.751h-.152c-3.196 0-6.1-1.248-8.25-3.285z" />
                        </svg>
                        OS Compatibility
                      </h4>
                      
                      {/* Recommended OS */}
                      <div className="mb-3">
                        <span className="mb-1.5 block text-xs font-medium text-green-700 dark:text-green-400">✓ Recommended:</span>
                        <div className="flex flex-wrap gap-1.5">
                          {osCompatibility[form.vendor][form.version].recommended.map((os, idx) => (
                            <span key={idx} className="inline-flex items-center rounded-full bg-green-100 px-2.5 py-0.5 text-xs font-medium text-green-800 dark:bg-green-900/40 dark:text-green-300">
                              {os}
                            </span>
                          ))}
                        </div>
                      </div>
                      
                      {/* Supported OS */}
                      <div className="mb-3">
                        <span className="mb-1.5 block text-xs font-medium text-blue-700 dark:text-blue-400">⚡ All Supported:</span>
                        <div className="flex flex-wrap gap-1.5">
                          {osCompatibility[form.vendor][form.version].supported.map((os, idx) => (
                            <span key={idx} className="inline-flex items-center rounded-full bg-blue-100 px-2.5 py-0.5 text-xs font-medium text-blue-800 dark:bg-blue-900/40 dark:text-blue-300">
                              {os}
                            </span>
                          ))}
                        </div>
                      </div>
                      
                      {/* Notes */}
                      {osCompatibility[form.vendor][form.version].notes && (
                        <p className="text-xs text-blue-700 dark:text-blue-400">
                          💡 {osCompatibility[form.vendor][form.version].notes}
                        </p>
                      )}
                      
                      {/* Warning */}
                      {osCompatibility[form.vendor][form.version].warning && (
                        <div className="mt-2 flex items-start gap-2 rounded-md bg-amber-100 p-2 text-xs text-amber-800 dark:bg-amber-900/30 dark:text-amber-300">
                          <svg className="mt-0.5 h-4 w-4 flex-shrink-0" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor">
                            <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m-9.303 3.376c-.866 1.5.217 3.374 1.948 3.374h14.71c1.73 0 2.813-1.874 1.948-3.374L13.949 3.378c-.866-1.5-3.032-1.5-3.898 0L2.697 16.126zM12 15.75h.007v.008H12v-.008z" />
                          </svg>
                          <span>{osCompatibility[form.vendor][form.version].warning}</span>
                        </div>
                      )}
                    </div>
                  )}

                  {/* Percona XtraDB Cluster 8.0 – OS compatibility matrix (MySQL Galera + Percona only) */}
                  {form.databaseType === 'mysql-galera' && form.vendor === 'percona' && form.version === '8.0' && (
                    <div className="mb-4 rounded-lg border border-slate-200 bg-slate-50 p-4 dark:border-slate-700 dark:bg-slate-900/30">
                      <h4 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-900 dark:text-slate-200">
                        <Info className="h-4 w-4" />
                        Percona 8.0 vs OS compatibility
                      </h4>
                      <p className="mb-3 text-xs text-slate-600 dark:text-slate-400">
                        Use a recommended OS on your nodes for Percona XtraDB Cluster 8.0. Ubuntu 22.04, Debian 12, Rocky/Alma/RHEL 8–9 are best.
                      </p>
                      <div className="overflow-x-auto">
                        <table className="w-full min-w-[520px] border-collapse text-xs">
                          <thead>
                            <tr className="border-b border-slate-200 dark:border-slate-600">
                              <th className="py-2 pr-2 text-left font-medium text-slate-700 dark:text-slate-300">OS</th>
                              <th className="py-2 pr-2 text-left font-medium text-slate-700 dark:text-slate-300">Version</th>
                              <th className="py-2 pr-2 text-left font-medium text-slate-700 dark:text-slate-300">Percona 8.0</th>
                              <th className="py-2 pr-2 text-left font-medium text-slate-700 dark:text-slate-300">EOL</th>
                              <th className="py-2 text-left font-medium text-slate-700 dark:text-slate-300">Recommendation</th>
                            </tr>
                          </thead>
                          <tbody>
                            {PERCONA_OS_COMPATIBILITY_MATRIX.map((row, idx) => (
                              <tr
                                key={idx}
                                className={`border-b border-slate-100 dark:border-slate-700/50 ${
                                  row.status === 'ok' ? 'bg-green-50/50 dark:bg-green-900/10' : row.status === 'avoid' ? 'bg-red-50/50 dark:bg-red-900/10' : 'bg-amber-50/50 dark:bg-amber-900/10'
                                }`}
                              >
                                <td className="py-1.5 pr-2 text-slate-800 dark:text-slate-200">{row.os}</td>
                                <td className="py-1.5 pr-2 text-slate-700 dark:text-slate-300">{row.version}</td>
                                <td className="py-1.5 pr-2">{row.pxc8}</td>
                                <td className="py-1.5 pr-2 text-slate-600 dark:text-slate-400">{row.eol}</td>
                                <td className="py-1.5">{row.recommendation}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}

                  {/* Topology and Advantages for MySQL Replication */}
                  {form.databaseType === 'mysql-replication' && databaseTypes[form.databaseType as keyof typeof DEFAULT_DATABASE_TYPES]?.info && (
                    <div className="mt-4 space-y-4 border-t border-gray-200 pt-4 dark:border-neutral-700">
                      <div>
                        <h4 className="mb-2 text-sm font-semibold text-gray-900 dark:text-white">
                          Topology: Primary-Replica (MySQL Replication)
                        </h4>
                        <p className="text-sm leading-relaxed text-gray-700 dark:text-neutral-300">
                          {databaseTypes[form.databaseType as keyof typeof DEFAULT_DATABASE_TYPES].info.description}
                        </p>
                      </div>

                      {/* Vendor Information */}
                      {vendorCatalog[form.vendor] && (
                        <div>
                          <h4 className="mb-2 text-sm font-semibold text-gray-900 dark:text-white">
                            About {vendorCatalog[form.vendor].fullName}
                          </h4>
                          <p className="mb-2 text-sm leading-relaxed text-gray-700 dark:text-neutral-300">
                            {vendorCatalog[form.vendor].description}
                          </p>
                          {vendorCatalog[form.vendor].features && (
                            <div className="mt-2">
                              <p className="mb-1.5 text-xs font-medium text-gray-600 dark:text-neutral-400">Key features:</p>
                              <ul className="space-y-1">
                                {vendorCatalog[form.vendor].features.slice(0, 3).map((feature, idx) => (
                                  <li key={idx} className="flex items-start gap-2 text-xs text-gray-700 dark:text-neutral-300">
                                    <span className="mt-0.5 text-brand">•</span>
                                    <span>{feature}</span>
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}
                        </div>
                      )}

                      {/* Version-specific Features */}
                      {VERSION_INFO[form.vendor]?.[form.version] && (
                        <div>
                          <h4 className="mb-2 text-sm font-semibold text-gray-900 dark:text-white">
                            Version {form.version} features
                          </h4>
                          {VERSION_INFO[form.vendor][form.version].newFeatures && (
                            <div className="mb-3">
                              <p className="mb-1.5 text-xs font-medium text-gray-600 dark:text-neutral-400">New features:</p>
                              <ul className="space-y-1">
                                {VERSION_INFO[form.vendor][form.version].newFeatures.slice(0, 4).map((feature, idx) => (
                                  <li key={idx} className="flex items-start gap-2 text-xs text-gray-700 dark:text-neutral-300">
                                    <span className="mt-0.5 text-green-600 dark:text-green-400">✓</span>
                                    <span>{feature}</span>
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}
                          {VERSION_INFO[form.vendor][form.version].improvements && (
                            <div>
                              <p className="mb-1.5 text-xs font-medium text-gray-600 dark:text-neutral-400">Improvements:</p>
                              <ul className="space-y-1">
                                {VERSION_INFO[form.vendor][form.version].improvements.slice(0, 3).map((improvement, idx) => (
                                  <li key={idx} className="flex items-start gap-2 text-xs text-gray-700 dark:text-neutral-300">
                                    <span className="mt-0.5 text-blue-600 dark:text-blue-400">→</span>
                                    <span>{improvement}</span>
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}
                        </div>
                      )}

                      {/* Replication Capabilities */}
                      {databaseTypes[form.databaseType as keyof typeof DEFAULT_DATABASE_TYPES].info.capabilities && (
                        <div>
                          <h4 className="mb-2 text-sm font-semibold text-gray-900 dark:text-white">
                            Replication strengths & features
                          </h4>
                          <ul className="space-y-1.5">
                            {databaseTypes[form.databaseType as keyof typeof DEFAULT_DATABASE_TYPES].info.capabilities.map((capability, idx) => (
                              <li key={idx} className="flex items-start gap-2 text-sm text-gray-700 dark:text-neutral-300">
                                <span className="mt-1 text-brand">✓</span>
                                <span>{capability}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {/* Use Cases */}
                      {databaseTypes[form.databaseType as keyof typeof DEFAULT_DATABASE_TYPES].info.useCases && (
                        <div>
                          <h4 className="mb-2 text-sm font-semibold text-gray-900 dark:text-white">
                            Ideal use cases
                          </h4>
                          <div className="flex flex-wrap gap-2">
                            {databaseTypes[form.databaseType as keyof typeof DEFAULT_DATABASE_TYPES].info.useCases.map((useCase, idx) => (
                              <span
                                key={idx}
                                className="inline-flex items-center rounded-full bg-blue-100 px-3 py-1 text-xs font-medium text-blue-800 dark:bg-blue-900/30 dark:text-blue-300"
                              >
                                {useCase}
                              </span>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  {/* Topology and Advantages for pgedge master-master */}
                  {isPgedge && databaseTypes[form.databaseType as keyof typeof DEFAULT_DATABASE_TYPES]?.info && (
                    <div className="mt-4 space-y-4 border-t border-gray-200 pt-4 dark:border-neutral-700">
                      <div>
                        <h4 className="mb-2 text-sm font-semibold text-gray-900 dark:text-white">
                          Topology: Master-Master (pgedge)
                        </h4>
                        <p className="text-sm leading-relaxed text-gray-700 dark:text-neutral-300">
                          {databaseTypes[form.databaseType as keyof typeof DEFAULT_DATABASE_TYPES].info.description}
                        </p>
                      </div>

                      {databaseTypes[form.databaseType as keyof typeof DEFAULT_DATABASE_TYPES].info.capabilities && (
                        <div>
                          <h4 className="mb-2 text-sm font-semibold text-gray-900 dark:text-white">
                            Strengths & key features
                          </h4>
                          <ul className="space-y-1.5">
                            {databaseTypes[form.databaseType as keyof typeof DEFAULT_DATABASE_TYPES].info.capabilities.map((capability, idx) => (
                              <li key={idx} className="flex items-start gap-2 text-sm text-gray-700 dark:text-neutral-300">
                                <span className="mt-1 text-brand">✓</span>
                                <span>{capability}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {databaseTypes[form.databaseType as keyof typeof DEFAULT_DATABASE_TYPES].info.useCases && (
                        <div>
                          <h4 className="mb-2 text-sm font-semibold text-gray-900 dark:text-white">
                            Ideal use cases
                          </h4>
                          <div className="flex flex-wrap gap-2">
                            {databaseTypes[form.databaseType as keyof typeof DEFAULT_DATABASE_TYPES].info.useCases.map((useCase, idx) => (
                              <span
                                key={idx}
                                className="inline-flex items-center rounded-full bg-blue-100 px-3 py-1 text-xs font-medium text-blue-800 dark:bg-blue-900/30 dark:text-blue-300"
                              >
                                {useCase}
                              </span>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* Step 2: Cluster Name & Tagging */}
          {step === 2 && (
            <div className="space-y-6">
              <div>
                <h2 className="mb-2 text-2xl font-bold text-gray-900 dark:text-white">
                  Cluster Information
                </h2>
                <p className="text-sm text-gray-600 dark:text-neutral-400">
                  Provide a name and optional tags for your cluster
                </p>
              </div>

              <div>
                <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                  Cluster Name *
                </label>
                <input
                  type="text"
                  value={form.name}
                  onChange={(e) => setForm(prev => ({ ...prev, name: e.target.value }))}
                  placeholder="e.g., production-postgresql-01"
                  className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                />
                <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                  A unique identifier for your cluster
                </p>
              </div>

              <div>
                <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                  Tags
                </label>
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={form.tagInput}
                    onChange={(e) => setForm(prev => ({ ...prev, tagInput: e.target.value }))}
                    onKeyPress={(e) => e.key === 'Enter' && addTag()}
                    placeholder="Enter tag and press Enter"
                    className="flex-1 rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                  />
                  <button
                    onClick={addTag}
                    className="rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm font-medium text-gray-700 transition-colors hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300"
                  >
                    Add
                  </button>
                </div>
                {form.tags.length > 0 && (
                  <div className="mt-3 flex flex-wrap gap-2">
                    {form.tags.map((tag) => (
                      <span
                        key={tag}
                        className="inline-flex items-center gap-1.5 rounded-full bg-brand/10 px-3 py-1 text-sm font-medium text-brand"
                      >
                        {tag}
                        <button
                          onClick={() => removeTag(tag)}
                          className="text-brand hover:text-brand-dark"
                        >
                          ×
                        </button>
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Step 3: SSH Credentials & Options */}
          {step === 3 && (
            <div className="space-y-6">
              <div>
                <h2 className="mb-2 text-2xl font-bold text-gray-900 dark:text-white">
                  SSH Configuration
                </h2>
                <p className="text-sm text-gray-600 dark:text-neutral-400">
                  Configure SSH access and deployment options for your servers.
                  Mount your private key under <code>docker/ssh/</code> (see README) so Celery can reach the hosts.
                </p>
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div>
                  <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                    SSH User *
                  </label>
                  <input
                    type="text"
                    value={form.sshUser}
                    onChange={(e) => setForm(prev => ({ ...prev, sshUser: e.target.value }))}
                    placeholder="root"
                    className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                  />
                </div>

                <div>
                  <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                    SSH Port *
                  </label>
                  <input
                    type="number"
                    value={form.sshPort}
                    onChange={(e) => setForm(prev => ({ ...prev, sshPort: e.target.value }))}
                    placeholder="22"
                    className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                  />
                </div>
              </div>

              <div className="space-y-4 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                  Authentication Method *
                </h3>
                <p className="mb-4 text-xs text-gray-600 dark:text-neutral-400">
                  Choose either SSH key or password authentication
                </p>

                {/* SSH Key Authentication */}
                <div>
                  <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                    SSH Key Path (Key-based Authentication)
                  </label>
                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={form.sshKeyPath}
                      onChange={(e) => setForm(prev => ({ ...prev, sshKeyPath: e.target.value, sshPassword: '' }))}
                      placeholder="/path/to/private/key or leave empty to use password"
                      className="flex-1 rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                    />
                    <button
                      type="button"
                      onClick={() => {
                        const defaultPath = `/home/${form.sshUser}/.ssh/id_rsa`;
                        setForm(prev => ({ ...prev, sshKeyPath: defaultPath, sshPassword: '' }));
                      }}
                      className="rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-xs font-medium text-gray-700 transition-colors hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300"
                    >
                      Auto Generate
                    </button>
                  </div>
                </div>

                <div className="relative flex items-center">
                  <div className="flex-grow border-t border-gray-300 dark:border-neutral-600"></div>
                  <span className="mx-4 text-xs text-gray-500 dark:text-neutral-400">OR</span>
                  <div className="flex-grow border-t border-gray-300 dark:border-neutral-600"></div>
                </div>

                {/* Password Authentication */}
                <div>
                  <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                    SSH Password (Password-based Authentication)
                  </label>
                  <input
                    type="password"
                    value={form.sshPassword}
                    onChange={(e) => setForm(prev => ({ ...prev, sshPassword: e.target.value, sshKeyPath: '' }))}
                    placeholder="Enter SSH password"
                    className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                  />
                  <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                    Note: Password authentication requires 'sshpass' to be installed on the control plane server
                  </p>
                </div>
              </div>

              <div>
                <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                  Sudo Password (Optional)
                </label>
                <input
                  type="password"
                  value={form.sshSudoPassword}
                  onChange={(e) => setForm(prev => ({ ...prev, sshSudoPassword: e.target.value }))}
                  placeholder="Leave empty if using key-based auth"
                  className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                />
              </div>

              <div className="space-y-4 rounded-lg border border-amber-200 bg-amber-50/50 p-4 dark:border-amber-800 dark:bg-amber-950/20">
                <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                  Jumphost / Bastion (optional)
                </h3>
                <p className="text-xs text-gray-600 dark:text-neutral-400">
                  Fill in if nodes are not reachable directly; connections go through the jumphost first.
                </p>
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div>
                    <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                      Jumphost IP / Hostname
                    </label>
                    <input
                      type="text"
                      value={form.jumphostHost}
                      onChange={(e) => setForm(prev => ({ ...prev, jumphostHost: e.target.value }))}
                      placeholder="bastion.example.com or 203.0.113.10"
                      className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                    />
                  </div>
                  <div>
                    <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                      Jumphost Port
                    </label>
                    <input
                      type="number"
                      value={form.jumphostPort}
                      onChange={(e) => setForm(prev => ({ ...prev, jumphostPort: e.target.value }))}
                      placeholder="22"
                      className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                    />
                  </div>
                  <div>
                    <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                      Jumphost User (leave empty to use SSH User)
                    </label>
                    <input
                      type="text"
                      value={form.jumphostUser}
                      onChange={(e) => setForm(prev => ({ ...prev, jumphostUser: e.target.value }))}
                      placeholder={form.sshUser || 'root'}
                      className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                    />
                  </div>
                  <div>
                    <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                      Jumphost Key Path (leave empty to use SSH Key Path)
                    </label>
                    <input
                      type="text"
                      value={form.jumphostKeyPath}
                      onChange={(e) => setForm(prev => ({ ...prev, jumphostKeyPath: e.target.value }))}
                      placeholder={form.sshKeyPath || 'Same as SSH Key Path'}
                      className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                    />
                  </div>
                </div>
              </div>

              <div className="space-y-3 rounded-lg border border-emerald-200 bg-emerald-50/60 p-4 dark:border-emerald-900/40 dark:bg-emerald-950/20">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                      SSH Preflight Check
                    </h3>
                    <p className="text-xs text-gray-600 dark:text-neutral-400">
                      Verify SSH connectivity, passwordless sudo, Python 3, systemd, and host resources before provisioning.
                    </p>
                  </div>
                </div>
                <div className="flex flex-col gap-2 sm:flex-row">
                  <input
                    type="text"
                    value={preflightHost}
                    onChange={(e) => setPreflightHost(e.target.value)}
                    placeholder="Target host IP or hostname (e.g. 10.0.1.10)"
                    className="flex-1 rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                  />
                  <button
                    type="button"
                    onClick={runSshPreflightCheck}
                    disabled={preflightRunning || !preflightHost.trim()}
                    className="inline-flex items-center justify-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {preflightRunning && <Loader2 className="h-4 w-4 animate-spin" />}
                    {preflightRunning ? 'Checking host…' : 'Run Preflight Check'}
                  </button>
                </div>

                {preflightResult && (
                  <div
                    className={`rounded-lg border p-3 text-xs ${
                      preflightResult.ok
                        ? 'border-green-300 bg-green-50 text-green-900 dark:border-green-800 dark:bg-green-950/30 dark:text-green-200'
                        : 'border-red-300 bg-red-50 text-red-900 dark:border-red-800 dark:bg-red-950/30 dark:text-red-200'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2 font-semibold">
                      <span>
                        {preflightResult.ok ? '✓ Preflight passed' : '✗ Preflight failed'} — {preflightResult.host}
                      </span>
                      {preflightResult.preflight?.os?.pretty && (
                        <span className="font-normal opacity-80">
                          {preflightResult.preflight.os.pretty} ({preflightResult.preflight.os.arch})
                        </span>
                      )}
                    </div>

                    {preflightResult.error && (
                      <p className="mt-1 whitespace-pre-line">{preflightResult.error}</p>
                    )}

                    {preflightResult.preflight && (
                      <>
                        <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-3">
                          {(
                            [
                              ['SSH', preflightResult.preflight.checks.ssh],
                              ['Sudo', preflightResult.preflight.checks.sudo],
                              ['Python 3', preflightResult.preflight.checks.python3],
                              ['systemd', preflightResult.preflight.checks.systemd],
                              ['CPU / RAM', {
                                ok: preflightResult.preflight.checks.memory.ok,
                                detail: `${preflightResult.preflight.checks.cpu.detail} · ${preflightResult.preflight.checks.memory.detail}`
                              }],
                              ['Disk', preflightResult.preflight.checks.disk]
                            ] as Array<[string, PreflightCheckItem]>
                          ).map(([label, item]) => (
                            <div
                              key={label}
                              className="rounded border border-black/10 bg-white/70 px-2.5 py-1.5 dark:border-white/10 dark:bg-neutral-900/50"
                            >
                              <div className="flex items-center justify-between font-medium">
                                <span>{label}</span>
                                <span className={item.ok ? 'text-green-600 dark:text-green-400' : 'text-red-600 dark:text-red-400'}>
                                  {item.ok ? 'OK' : 'WARN'}
                                </span>
                              </div>
                              <div className="mt-0.5 truncate opacity-80" title={item.detail}>
                                {item.detail}
                              </div>
                            </div>
                          ))}
                        </div>

                        {preflightResult.preflight.errors.length > 0 && (
                          <ul className="mt-2 list-disc space-y-0.5 pl-4 text-red-700 dark:text-red-300">
                            {preflightResult.preflight.errors.map((e, i) => (
                              <li key={i}>{e}</li>
                            ))}
                          </ul>
                        )}

                        {preflightResult.preflight.warnings.length > 0 && (
                          <ul className="mt-2 list-disc space-y-0.5 pl-4 text-amber-800 dark:text-amber-300">
                            {preflightResult.preflight.warnings.map((w, i) => (
                              <li key={i}>{w}</li>
                            ))}
                          </ul>
                        )}
                      </>
                    )}
                  </div>
                )}
              </div>

              <div className="space-y-4 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                  Deployment Options
                </h3>
                
                <label className="flex items-center gap-3">
                  <input
                    type="checkbox"
                    checked={form.installSoftware}
                    onChange={(e) => setForm(prev => ({ ...prev, installSoftware: e.target.checked }))}
                    className="h-4 w-4 rounded border-gray-300 text-brand focus:ring-brand"
                  />
                  <div>
                    <span className="text-sm font-medium text-gray-900 dark:text-white">
                      Install Software
                    </span>
                    <p className="text-xs text-gray-500 dark:text-neutral-400">
                      Automatically install database software if not present on the server
                    </p>
                  </div>
                </label>

                <label className="flex items-center gap-3">
                  <input
                    type="checkbox"
                    checked={form.disableFirewall}
                    onChange={(e) => setForm(prev => ({ ...prev, disableFirewall: e.target.checked }))}
                    className="h-4 w-4 rounded border-gray-300 text-brand focus:ring-brand"
                  />
                  <div>
                    <span className="text-sm font-medium text-gray-900 dark:text-white">
                      Disable Firewall
                    </span>
                    <p className="text-xs text-gray-500 dark:text-neutral-400">
                      Automatically configure firewall rules for database ports
                    </p>
                  </div>
                </label>

                <label className="flex items-center gap-3">
                  <input
                    type="checkbox"
                    checked={form.disableSelinux}
                    onChange={(e) => setForm(prev => ({ ...prev, disableSelinux: e.target.checked }))}
                    className="h-4 w-4 rounded border-gray-300 text-brand focus:ring-brand"
                  />
                  <div>
                    <span className="text-sm font-medium text-gray-900 dark:text-white">
                      Disable SELinux/AppArmor
                    </span>
                    <p className="text-xs text-gray-500 dark:text-neutral-400">
                      Set SELinux/AppArmor to permissive mode (required for some database configurations)
                    </p>
                  </div>
                </label>
              </div>
            </div>
          )}

          {/* Step 4: Node Configuration */}
          {step === 4 && (
            <div className="space-y-6">
              <div>
                <h2 className="mb-2 text-2xl font-bold text-gray-900 dark:text-white">
                  {isRedis ? 'Redis Configuration' : (isMySQLReplication || isMySQLGalera || isMySQLOrchestrator) ? 'MySQL Configuration' : isMongoDB ? 'MongoDB Configuration' : isElasticsearch ? 'Elasticsearch Configuration' : isClickhouse ? 'ClickHouse Configuration' : isMssql ? 'SQL Server Configuration' : isTimescale ? 'TimescaleDB Configuration' : 'Node Configuration'}
                </h2>
                <p className="text-sm text-gray-600 dark:text-neutral-400">
                  {isRedis 
                    ? 'Configure Redis server settings for your cluster' 
                    : isMySQLReplication
                    ? `Configure ${vendorCatalog[form.vendor]?.fullName || form.vendor} server settings and replication options`
                    : isMySQLGalera
                    ? `Configure ${vendorCatalog[form.vendor]?.fullName || form.vendor} Galera Cluster settings`
                    : isClickhouse
                    ? 'Configure ClickHouse HTTP port and data directory. Default user is "default"; authentication is optional.'
                    : isMssql
                    ? 'Configure SQL Server TCP port, data directory, and SA password for Linux VM install.'
                    : isTimescale
                    ? 'TimescaleDB is installed on PostgreSQL. These settings are for that server, and the selected TimescaleDB version is installed into it.'
                    : 'Configure PostgreSQL server settings and repository options'}
                </p>
              </div>

              {/* MySQL Replication-specific configuration */}
              {isMySQLReplication ? (
                <>
                  <div className="mb-4 rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-800 dark:bg-blue-900/20">
                    <div className="flex items-start gap-3">
                      <Info className="h-5 w-5 text-blue-600 dark:text-blue-400 mt-0.5 flex-shrink-0" />
                      <div className="flex-1">
                        <h3 className="text-sm font-semibold text-blue-900 dark:text-blue-200">
                          {vendorCatalog[form.vendor]?.fullName || 'MySQL'} Replication Configuration
                        </h3>
                        <p className="mt-1 text-xs text-blue-800 dark:text-blue-300">
                          Primary-replica replication is configured automatically. The primary accepts all writes;
                          replica nodes receive replication from the primary.
                        </p>
                        {form.vendor && form.version && (
                          <p className="mt-2 text-xs text-blue-700 dark:text-blue-400">
                            <strong>{vendorCatalog[form.vendor]?.fullName || form.vendor} {form.version}:</strong> Binary log replication
                            is configured with GTID support for easier failover.
                            {form.vendor === 'mariadb' && ' MariaDB uses MySQL-compatible GTID.'}
                            {form.vendor === 'percona' && ' Percona Server uses MySQL-compatible GTID with additional optimizations.'}
                          </p>
                        )}
                      </div>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        {vendorCatalog[form.vendor]?.name || 'MySQL'} Port *
                      </label>
                      <input
                        type="number"
                        value={form.serverPort}
                        onChange={(e) => setForm(prev => ({ ...prev, serverPort: e.target.value }))}
                        placeholder="3306"
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Default {vendorCatalog[form.vendor]?.name || 'MySQL'}/MariaDB/Percona port is 3306
                      </p>
                    </div>

                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        Data Directory *
                      </label>
                      <input
                        type="text"
                        value={form.dataDirectory}
                        onChange={(e) => setForm(prev => ({ ...prev, dataDirectory: e.target.value }))}
                        placeholder={form.vendor === 'mariadb' ? '/var/lib/mysql' : form.vendor === 'percona' ? '/var/lib/mysql' : '/var/lib/mysql'}
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Default: /var/lib/mysql (same for all vendors: MySQL, MariaDB, Percona)
                      </p>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        Root Password * <span className="text-red-500">(Required)</span>
                      </label>
                      <input
                        type="password"
                        value={form.dbPassword}
                        onChange={(e) => setForm(prev => ({ ...prev, dbPassword: e.target.value }))}
                        placeholder={`Enter ${vendorCatalog[form.vendor]?.name || 'MySQL'} root password (required)`}
                        required
                        minLength={1}
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      {!form.dbPassword && (
                        <p className="mt-1 text-xs text-red-500">
                          {vendorCatalog[form.vendor]?.name || 'MySQL'} root password is required
                        </p>
                      )}
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Password for the {vendorCatalog[form.vendor]?.name || 'MySQL'} root user (also used for the replication user)
                      </p>
                    </div>

                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        Replication User
                      </label>
                      <input
                        type="text"
                        value={form.replicationUser || 'replicator'}
                        onChange={(e) => setForm(prev => ({ ...prev, replicationUser: e.target.value }))}
                        placeholder="replicator"
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Replication user (default: replicator)
                      </p>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        {vendorCatalog[form.vendor]?.name || 'MySQL'} Exporter Port *
                      </label>
                      <input
                        type="number"
                        value={form.postgresExporterPort || '9104'}
                        onChange={(e) => setForm(prev => ({ ...prev, postgresExporterPort: e.target.value }))}
                        placeholder="9104"
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Port for the {vendorCatalog[form.vendor]?.name || 'MySQL'} exporter (default: 9104, same for all vendors)
                      </p>
                    </div>

                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        Backend server IP(s) <span className="text-gray-500 font-normal">(optional)</span>
                      </label>
                      <input
                        type="text"
                        value={form.backendServerIps}
                        onChange={(e) => setForm(prev => ({ ...prev, backendServerIps: e.target.value }))}
                        placeholder="e.g. control-plane IP (comma-separated for multiple)"
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Control-plane/backend IPs that will connect to MySQL (monitoring, DB growth, etc.). Separate multiple IPs with commas. Leave empty if BACKEND_SERVER_IP is already set on the server.
                      </p>
                    </div>
                  </div>

                  <div className="space-y-4 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                    <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                      Repository Configuration
                    </h3>
                    
                    <label className="flex items-center gap-3">
                      <input
                        type="checkbox"
                        checked={form.useVendorRepos}
                        onChange={(e) => setForm(prev => ({ ...prev, useVendorRepos: e.target.checked }))}
                        className="h-4 w-4 rounded border-gray-300 text-brand focus:ring-brand"
                      />
                      <div>
                        <span className="text-sm font-medium text-gray-900 dark:text-white">
                          Setup and use the vendor's repositories
                        </span>
                        <p className="text-xs text-gray-500 dark:text-neutral-400">
                          Use official {vendorCatalog[form.vendor]?.fullName || form.vendor} repositories for installation and updates.{' '}
                          {vendorCatalog[form.vendor]?.website && (
                            <a 
                              href={vendorCatalog[form.vendor].website} 
                              target="_blank" 
                              rel="noopener noreferrer"
                              className="text-brand hover:underline"
                            >
                              Learn more
                            </a>
                          )}
                        </p>
                      </div>
                    </label>
                  </div>

                  <div className="space-y-4 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                    <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                      Security Configuration
                    </h3>
                    
                    <label className="flex items-center gap-3">
                      <input
                        type="checkbox"
                        checked={form.enableSsl}
                        onChange={(e) => setForm(prev => ({ ...prev, enableSsl: e.target.checked }))}
                        className="h-4 w-4 rounded border-gray-300 text-brand focus:ring-brand"
                      />
                      <div>
                        <span className="text-sm font-medium text-gray-900 dark:text-white">
                          Enable SSL encryption
                        </span>
                        <p className="text-xs text-gray-500 dark:text-neutral-400">
                          Enable SSL/TLS encryption for MySQL connections and replication
                        </p>
                      </div>
                    </label>
                  </div>
                </>
              ) : isMySQLGalera ? (
                <>
                  <div className="mb-4 rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-800 dark:bg-blue-900/20">
                    <div className="flex items-start gap-3">
                      <Info className="h-5 w-5 text-blue-600 dark:text-blue-400 mt-0.5 flex-shrink-0" />
                      <div className="flex-1">
                        <h3 className="text-sm font-semibold text-blue-900 dark:text-blue-200">
                          {vendorCatalog[form.vendor]?.fullName || 'MySQL'} Galera Cluster Configuration
                        </h3>
                        <p className="mt-1 text-xs text-blue-800 dark:text-blue-300">
                          Galera Cluster uses synchronous multi-master replication. Every node can accept writes,
                          and data stays in sync in real time across all nodes. At least 3 nodes are required for quorum.
                        </p>
                        {form.vendor && form.version && (
                          <p className="mt-2 text-xs text-blue-700 dark:text-blue-400">
                            <strong>{vendorCatalog[form.vendor]?.fullName || form.vendor} {form.version}:</strong> Galera Cluster
                            is configured with synchronous replication for real-time data consistency across all nodes.
                          </p>
                        )}
                      </div>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        {vendorCatalog[form.vendor]?.name || 'MySQL'} Port *
                      </label>
                      <input
                        type="number"
                        value={form.serverPort}
                        onChange={(e) => setForm(prev => ({ ...prev, serverPort: e.target.value }))}
                        placeholder="3306"
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Default {vendorCatalog[form.vendor]?.name || 'MySQL'}/MariaDB/Percona port is 3306
                      </p>
                    </div>

                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        Data Directory *
                      </label>
                      <input
                        type="text"
                        value={form.dataDirectory}
                        onChange={(e) => setForm(prev => ({ ...prev, dataDirectory: e.target.value }))}
                        placeholder="/var/lib/mysql"
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Default: /var/lib/mysql (same for all vendors: MySQL, MariaDB, Percona)
                      </p>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        Root Password * <span className="text-red-500">(Required)</span>
                      </label>
                      <input
                        type="password"
                        value={form.dbPassword}
                        onChange={(e) => setForm(prev => ({ ...prev, dbPassword: e.target.value }))}
                        placeholder={`Enter ${vendorCatalog[form.vendor]?.name || 'MySQL'} root password (required)`}
                        required
                        minLength={1}
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      {!form.dbPassword && (
                        <p className="mt-1 text-xs text-red-500">
                          {vendorCatalog[form.vendor]?.name || 'MySQL'} root password is required
                        </p>
                      )}
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Password for the {vendorCatalog[form.vendor]?.name || 'MySQL'} root user
                      </p>
                    </div>

                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        {vendorCatalog[form.vendor]?.name || 'MySQL'} Exporter Port *
                      </label>
                      <input
                        type="number"
                        value={form.postgresExporterPort || '9104'}
                        onChange={(e) => setForm(prev => ({ ...prev, postgresExporterPort: e.target.value }))}
                        placeholder="9104"
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Port for the {vendorCatalog[form.vendor]?.name || 'MySQL'} exporter (default: 9104)
                      </p>
                    </div>

                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        Backend server IP(s) <span className="text-gray-500 font-normal">(optional)</span>
                      </label>
                      <input
                        type="text"
                        value={form.backendServerIps}
                        onChange={(e) => setForm(prev => ({ ...prev, backendServerIps: e.target.value }))}
                        placeholder="e.g. control-plane IP (comma-separated for multiple)"
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Control-plane/backend IPs that will connect to MySQL (monitoring, DB growth, etc.). Separate multiple IPs with commas. Leave empty if BACKEND_SERVER_IP is already set on the server.
                      </p>
                    </div>
                  </div>

                  <div className="space-y-4 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                    <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                      Repository Configuration
                    </h3>
                    
                    <label className="flex items-center gap-3">
                      <input
                        type="checkbox"
                        checked={form.useVendorRepos}
                        onChange={(e) => setForm(prev => ({ ...prev, useVendorRepos: e.target.checked }))}
                        className="h-4 w-4 rounded border-gray-300 text-brand focus:ring-brand"
                      />
                      <div>
                        <span className="text-sm font-medium text-gray-900 dark:text-white">
                          Setup and use the vendor's repositories
                        </span>
                        <p className="text-xs text-gray-500 dark:text-neutral-400">
                          Use official {vendorCatalog[form.vendor]?.fullName || form.vendor} repositories for installation and updates.{' '}
                          {vendorCatalog[form.vendor]?.website && (
                            <a 
                              href={vendorCatalog[form.vendor].website} 
                              target="_blank" 
                              rel="noopener noreferrer"
                              className="text-brand hover:underline"
                            >
                              Learn more
                            </a>
                          )}
                        </p>
                      </div>
                    </label>
                  </div>

                  <div className="space-y-4 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                    <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                      Security Configuration
                    </h3>
                    
                    <label className="flex items-center gap-3">
                      <input
                        type="checkbox"
                        checked={form.enableSsl}
                        onChange={(e) => setForm(prev => ({ ...prev, enableSsl: e.target.checked }))}
                        className="h-4 w-4 rounded border-gray-300 text-brand focus:ring-brand"
                      />
                      <div>
                        <span className="text-sm font-medium text-gray-900 dark:text-white">
                          Enable SSL encryption
                        </span>
                        <p className="text-xs text-gray-500 dark:text-neutral-400">
                          Enable SSL/TLS encryption for MySQL connections and Galera replication
                        </p>
                      </div>
                    </label>
                  </div>
                </>
              ) : isRedis ? (
                <>
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        Redis Port *
                      </label>
                      <input
                        type="number"
                        value={form.serverPort}
                        onChange={(e) => setForm(prev => ({ ...prev, serverPort: e.target.value }))}
                        placeholder="6379"
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                    </div>

                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        Redis Password * <span className="text-red-500">(Required)</span>
                      </label>
                      <input
                        type="password"
                        value={form.dbPassword}
                        onChange={(e) => setForm(prev => ({ ...prev, dbPassword: e.target.value }))}
                        placeholder="Enter Redis password (required)"
                        required
                        minLength={1}
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      {!form.dbPassword && (
                        <p className="mt-1 text-xs text-red-500">
                          Redis password is required
                        </p>
                      )}
                    </div>
                  </div>

                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        Max Memory
                      </label>
                      <select
                        value={form.dataDirectory || '2gb'}
                        onChange={(e) => setForm(prev => ({ ...prev, dataDirectory: e.target.value }))}
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      >
                        <option value="512mb">512 MB</option>
                        <option value="1gb">1 GB</option>
                        <option value="2gb">2 GB</option>
                        <option value="4gb">4 GB</option>
                        <option value="8gb">8 GB</option>
                        <option value="16gb">16 GB</option>
                        <option value="32gb">32 GB</option>
                      </select>
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Maximum memory Redis will use for data storage
                      </p>
                    </div>

                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        Redis Exporter Port
                      </label>
                      <input
                        type="number"
                        value={form.postgresExporterPort || '9121'}
                        onChange={(e) => setForm(prev => ({ ...prev, postgresExporterPort: e.target.value }))}
                        placeholder="9121"
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Port for Redis Exporter (metrics collection)
                      </p>
                    </div>
                  </div>

                  {/* Sentinel-specific options */}
                  {form.databaseType === 'redis-sentinel' && (
                    <div className="space-y-4 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                      <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                        Sentinel Configuration
                      </h3>
                      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                        <div>
                          <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                            Sentinel Port
                          </label>
                          <input
                            type="number"
                            value={form.sentinelPort || '26379'}
                            onChange={(e) => setForm(prev => ({ ...prev, sentinelPort: e.target.value }))}
                            placeholder="26379"
                            className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                          />
                        </div>
                        <div>
                          <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                            Quorum
                          </label>
                          <input
                            type="number"
                            value={form.sentinelQuorum || '2'}
                            onChange={(e) => setForm(prev => ({ ...prev, sentinelQuorum: e.target.value }))}
                            placeholder="2"
                            min={1}
                            className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                          />
                          <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                            Number of Sentinels needed to agree on failover
                          </p>
                        </div>
                      </div>
                    </div>
                  )}

                  {/* Cluster-specific options */}
                  {form.databaseType === 'redis-cluster' && (
                    <div className="space-y-4 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                      <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                        Cluster Configuration
                      </h3>
                      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                        <div>
                          <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                            Cluster Replicas per Master
                          </label>
                          <input
                            type="number"
                            value={form.dbUser || '1'}
                            onChange={(e) => setForm(prev => ({ ...prev, dbUser: e.target.value }))}
                            placeholder="1"
                            min={0}
                            className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                          />
                          <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                            Number of replicas for each master node (0 = no replicas)
                          </p>
                        </div>
                      </div>
                    </div>
                  )}
                </>
              ) : isMssql ? (
                /* SQL Server on Linux: TCP port + SA password + data directory */
                <>
                  <div className="mb-4 rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-800 dark:bg-blue-900/20">
                    <div className="flex items-start gap-3">
                      <Info className="h-5 w-5 text-blue-600 dark:text-blue-400 mt-0.5 flex-shrink-0" />
                      <div className="flex-1">
                        <h3 className="text-sm font-semibold text-blue-900 dark:text-blue-200">
                          SQL Server (Linux) Configuration
                        </h3>
                        <p className="mt-1 text-xs text-blue-800 dark:text-blue-300">
                          Installs Microsoft SQL Server on an Ubuntu/RHEL VM (standalone). SA password must meet Microsoft complexity rules (8+ chars, upper/lower/number/symbol). Always On AG is not included in this version.
                        </p>
                      </div>
                    </div>
                  </div>
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        TCP Port *
                      </label>
                      <input
                        type="number"
                        value={form.serverPort}
                        onChange={(e) => setForm(prev => ({ ...prev, serverPort: e.target.value }))}
                        placeholder="1433"
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Default SQL Server port is 1433
                      </p>
                    </div>
                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        Data Directory *
                      </label>
                      <input
                        type="text"
                        value={form.dataDirectory}
                        onChange={(e) => setForm(prev => ({ ...prev, dataDirectory: e.target.value }))}
                        placeholder="/var/opt/mssql"
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Default: /var/opt/mssql
                      </p>
                    </div>
                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        SA user
                      </label>
                      <input
                        type="text"
                        value="sa"
                        disabled
                        className="w-full rounded-lg border border-gray-300 bg-gray-100 px-4 py-2.5 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-400"
                      />
                    </div>
                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        SA password *
                      </label>
                      <input
                        type="password"
                        value={form.dbPassword}
                        onChange={(e) => setForm(prev => ({ ...prev, dbPassword: e.target.value }))}
                        placeholder="Strong password"
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Required by Microsoft SQL Server setup
                      </p>
                    </div>
                  </div>
                  <div className="mt-4 space-y-4 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                    <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                      Repository Configuration
                    </h3>
                    <label className="flex items-center gap-3">
                      <input
                        type="checkbox"
                        checked={form.useVendorRepos}
                        onChange={(e) => setForm(prev => ({ ...prev, useVendorRepos: e.target.checked }))}
                        className="h-4 w-4 rounded border-gray-300 text-brand focus:ring-brand"
                      />
                      <div>
                        <span className="text-sm font-medium text-gray-900 dark:text-white">
                          Setup and use Microsoft repositories
                        </span>
                        <p className="text-xs text-gray-500 dark:text-neutral-400">
                          Install mssql-server from packages.microsoft.com
                        </p>
                      </div>
                    </label>
                  </div>
                </>
              ) : isClickhouse ? (
                /* ClickHouse-specific configuration: HTTP port + data directory only */
                <>
                  <div className="mb-4 rounded-lg border border-amber-200 bg-amber-50 p-4 dark:border-amber-800 dark:bg-amber-900/20">
                    <div className="flex items-start gap-3">
                      <Info className="h-5 w-5 text-amber-600 dark:text-amber-400 mt-0.5 flex-shrink-0" />
                      <div className="flex-1">
                        <h3 className="text-sm font-semibold text-amber-900 dark:text-amber-200">
                          ClickHouse Node Configuration
                        </h3>
                        <p className="mt-1 text-xs text-amber-800 dark:text-amber-300">
                          ClickHouse uses the default user &quot;default&quot; without password by default. The selected version is pinned when that package exists in the vendor repo. With 3 or more nodes, ClickHouse Keeper is configured on the first three.
                        </p>
                      </div>
                    </div>
                  </div>
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        HTTP Port *
                      </label>
                      <input
                        type="number"
                        value={form.serverPort}
                        onChange={(e) => setForm(prev => ({ ...prev, serverPort: e.target.value }))}
                        placeholder="8123"
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Default ClickHouse HTTP interface port is 8123
                      </p>
                    </div>
                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        Data Directory *
                      </label>
                      <input
                        type="text"
                        value={form.dataDirectory}
                        onChange={(e) => setForm(prev => ({ ...prev, dataDirectory: e.target.value }))}
                        placeholder="/var/lib/clickhouse"
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Default: /var/lib/clickhouse
                      </p>
                    </div>
                  </div>
                  <div className="space-y-4 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                    <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                      Repository Configuration
                    </h3>
                    <label className="flex items-center gap-3">
                      <input
                        type="checkbox"
                        checked={form.useVendorRepos}
                        onChange={(e) => setForm(prev => ({ ...prev, useVendorRepos: e.target.checked }))}
                        className="h-4 w-4 rounded border-gray-300 text-brand focus:ring-brand"
                      />
                      <div>
                        <span className="text-sm font-medium text-gray-900 dark:text-white">
                          Setup and use the vendor&apos;s repositories
                        </span>
                        <p className="text-xs text-gray-500 dark:text-neutral-400">
                          Use official ClickHouse repositories for installation and updates.
                        </p>
                      </div>
                    </label>
                  </div>
                  <div className="space-y-4 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                    <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                      Security Configuration
                    </h3>
                    <label className="flex items-center gap-3">
                      <input
                        type="checkbox"
                        checked={form.enableSsl}
                        onChange={(e) => setForm(prev => ({ ...prev, enableSsl: e.target.checked }))}
                        className="h-4 w-4 rounded border-gray-300 text-brand focus:ring-brand"
                      />
                      <div>
                        <span className="text-sm font-medium text-gray-900 dark:text-white">
                          Enable SSL encryption
                        </span>
                        <p className="text-xs text-gray-500 dark:text-neutral-400">
                          Enable SSL/TLS for ClickHouse connections
                        </p>
                      </div>
                    </label>
                  </div>
                </>
              ) : (
                /* PostgreSQL-specific configuration */
                <>
                  {isPgedge && (
                    <div className="mb-4 rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-800 dark:bg-blue-900/20">
                      <div className="flex items-start gap-3">
                        <Info className="h-5 w-5 text-blue-600 dark:text-blue-400 mt-0.5 flex-shrink-0" />
                        <div className="flex-1">
                          <h3 className="text-sm font-semibold text-blue-900 dark:text-blue-200">
                            pgedge Master-Master Configuration
                          </h3>
                          <p className="mt-1 text-xs text-blue-800 dark:text-blue-300">
                            All nodes will be configured as master nodes with logical replication. 
                            No Patroni or etcd required. Each node can accept writes independently.
                          </p>
                          {form.version && (
                            <p className="mt-2 text-xs text-blue-700 dark:text-blue-400">
                              <strong>PostgreSQL Version:</strong> pgedge supports PostgreSQL {form.version} and other versions (14, 15, 16, 17, 18).
                              The data directory is adjusted automatically based on the selected version.
                            </p>
                          )}
                        </div>
                      </div>
                    </div>
                  )}
                  
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    {isTimescale && (
                      <div>
                        <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                          PostgreSQL version *
                        </label>
                        <select
                          value={form.postgresMajor}
                          onChange={(e) => {
                            const major = e.target.value;
                            setForm(prev => ({
                              ...prev,
                              postgresMajor: major,
                              dataDirectory: /\/var\/lib\/postgresql\/(\d+\/main|data)$/.test(prev.dataDirectory)
                                ? `/var/lib/postgresql/${major}/main`
                                : prev.dataDirectory,
                            }));
                          }}
                          className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                        >
                          <option value="15">PostgreSQL 15</option>
                          <option value="16">PostgreSQL 16</option>
                          <option value="17">PostgreSQL 17</option>
                        </select>
                        <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                          TimescaleDB {form.version || ''} is installed on this PostgreSQL major.
                        </p>
                      </div>
                    )}
                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        Server Port *
                      </label>
                      <input
                        type="number"
                        value={form.serverPort}
                        onChange={(e) => setForm(prev => ({ ...prev, serverPort: e.target.value }))}
                        placeholder="5432"
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      {isTimescale && (
                        <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                          TimescaleDB listens on the PostgreSQL port. The default is 5432.
                        </p>
                      )}
                    </div>

                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        Server Data Directory *
                      </label>
                      <input
                        type="text"
                        value={form.dataDirectory}
                        onChange={(e) => setForm(prev => ({ ...prev, dataDirectory: e.target.value }))}
                        placeholder={
                          isTimescale || isPgStandalone
                            ? `/var/lib/postgresql/${form.postgresMajor || form.version || '16'}/main`
                            : isPgedge
                              ? `/var/lib/postgresql/${form.version || '16'}/main`
                              : '/var/lib/postgresql/data'
                        }
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      {isPgedge && (
                        <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                          pgedge default: /var/lib/postgresql/{form.version || '16'}/main (adjusted automatically for the selected version)
                        </p>
                      )}
                      {isTimescale && (
                        <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                          Data directory for PostgreSQL {form.postgresMajor || '16'}, which hosts TimescaleDB.
                        </p>
                      )}
                    </div>

                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        {isTimescale ? 'TimescaleDB Exporter Port *' : 'Postgres Exporter Port *'}
                      </label>
                      <select
                        value={form.postgresExporterPort}
                        onChange={(e) => setForm(prev => ({ ...prev, postgresExporterPort: e.target.value }))}
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      >
                        <option value="9187">9187 (default distro packages)</option>
                        <option value="9188">9188 (upstream tarball)</option>
                      </select>
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        Match the port where <code className="font-mono text-xs">postgres_exporter</code> runs. Distro packages typically use 9187. {isTimescale ? 'TimescaleDB uses the same exporter.' : ''}
                      </p>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        Database User *
                      </label>
                      <input
                        type="text"
                        value={form.dbUser}
                        onChange={(e) => setForm(prev => ({ ...prev, dbUser: e.target.value }))}
                        placeholder={isTimescale ? 'postgres' : 'postgres'}
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                    </div>

                    <div>
                      <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                        Database Password * <span className="text-red-500">(Required)</span>
                      </label>
                      <input
                        type="password"
                        value={form.dbPassword}
                        onChange={(e) => setForm(prev => ({ ...prev, dbPassword: e.target.value }))}
                        placeholder="Enter database password (required)"
                        required
                        minLength={1}
                        className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      {!form.dbPassword && (
                        <p className="mt-1 text-xs text-red-500">
                          Database password is required
                        </p>
                      )}
                    </div>
                  </div>

                  <div className="space-y-4 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                    <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                      Repository Configuration
                    </h3>
                    
                    <label className="flex items-center gap-3">
                      <input
                        type="checkbox"
                        checked={form.useVendorRepos}
                        onChange={(e) => setForm(prev => ({ ...prev, useVendorRepos: e.target.checked }))}
                        className="h-4 w-4 rounded border-gray-300 text-brand focus:ring-brand"
                      />
                      <div>
                        <span className="text-sm font-medium text-gray-900 dark:text-white">
                          Setup and use the vendor's repositories
                        </span>
                        <p className="text-xs text-gray-500 dark:text-neutral-400">
                          {isTimescale
                            ? 'Use the Timescale repository, which also installs the PostgreSQL packages TimescaleDB needs.'
                            : 'Use official PostgreSQL repositories for installation and updates.'}{' '}
                          <a 
                            href={isTimescale ? 'https://docs.timescale.com/self-hosted/latest/install/' : 'https://www.postgresql.org/download/'} 
                            target="_blank" 
                            rel="noopener noreferrer"
                            className="text-brand hover:underline"
                          >
                            Learn more about vendor repositories
                          </a>
                        </p>
                      </div>
                    </label>
                  </div>

                  <div className="space-y-4 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                    <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                      Security Configuration
                    </h3>
                    
                    <label className="flex items-center gap-3">
                      <input
                        type="checkbox"
                        checked={form.enableSsl}
                        onChange={(e) => setForm(prev => ({ ...prev, enableSsl: e.target.checked }))}
                        className="h-4 w-4 rounded border-gray-300 text-brand focus:ring-brand"
                      />
                      <div>
                        <span className="text-sm font-medium text-gray-900 dark:text-white">
                          Enable SSL encryption
                        </span>
                        <p className="text-xs text-gray-500 dark:text-neutral-400">
                          {isTimescale
                            ? 'Enable SSL/TLS for TimescaleDB connections'
                            : 'Enable SSL/TLS encryption for database connections'}
                        </p>
                      </div>
                    </label>
                  </div>
                  
                  {isPgedge && (
                    <div className="space-y-4 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                      <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                        pgedge Configuration
                      </h3>
                      
                      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                        <div>
                          <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                            pgedge Home Directory *
                          </label>
                          <input
                            type="text"
                            value={form.pgedgeHome}
                            onChange={(e) => setForm(prev => ({ ...prev, pgedgeHome: e.target.value }))}
                            placeholder="/opt/pgedge"
                            className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                          />
                          <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                            Installation directory for pgedge
                          </p>
                        </div>
                        
                        <div>
                          <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                            pgedge Version
                          </label>
                          <input
                            type="text"
                            value={form.pgedgeVersion}
                            onChange={(e) => setForm(prev => ({ ...prev, pgedgeVersion: e.target.value }))}
                            placeholder="latest"
                            className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                          />
                          <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                            pgedge version to install (default: latest)
                          </p>
                        </div>
                        
                        <div>
                          <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                            Replication User *
                          </label>
                          <input
                            type="text"
                            value={form.replicationUser}
                            onChange={(e) => setForm(prev => ({ ...prev, replicationUser: e.target.value }))}
                            placeholder="replicator"
                            className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                          />
                          <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                            PostgreSQL user for logical replication
                          </p>
                        </div>
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          )}

          {/* Step 5: Node Setup */}
          {step === 5 && (
            <div className="space-y-6">
              <div>
                <h2 className="mb-2 text-2xl font-bold text-gray-900 dark:text-white">
                  Node Setup
                </h2>
                <p className="text-sm text-gray-600 dark:text-neutral-400">
                  {isRedis 
                    ? `Configure nodes for your ${form.databaseType === 'redis-cluster' ? 'Redis Cluster' : form.databaseType === 'redis-sentinel' ? 'Redis Sentinel' : 'Redis Replica'} setup`
                    : isMySQLReplication
                    ? `Configure primary and replica nodes for your ${vendorCatalog[form.vendor]?.fullName || form.vendor} replication cluster`
                    : isMySQLGalera
                    ? `Configure Galera cluster nodes for your ${vendorCatalog[form.vendor]?.fullName || form.vendor} Galera Cluster (all nodes are primary)`
                    : isMongoDBReplicaset
                    ? `Configure primary and replica nodes for your ${vendorCatalog[form.vendor]?.fullName || 'MongoDB'} replica set`
                    : isPgStandalone
                    ? 'Configure a single primary node for PostgreSQL Standalone (no Patroni/etcd)'
                    : isPgedge
                    ? 'Configure master nodes for your pgedge master-master cluster (all nodes will be masters)'
                    : isTimescale
                    ? 'Configure primary and replica nodes for your TimescaleDB cluster'
                    : 'Configure primary and replica nodes for your PostgreSQL cluster'}
                </p>
                <div className="mt-2 rounded-md border border-gray-200 bg-gray-50 p-3 text-xs text-gray-700 dark:border-neutral-700 dark:bg-neutral-900/40 dark:text-neutral-300">
                  <strong>Node IPs:</strong> enter reachable host addresses for this cluster
                  {isPgStandalone ? ' (exactly one node for standalone).' : ' (primary plus any replicas).'}
                  {' '}Use the SSH user and key path configured in the previous step.
                </div>
                {isPgStandalone && (
                  <div className="mt-2 rounded-md bg-blue-50 p-3 text-xs text-blue-800 dark:bg-blue-900/30 dark:text-blue-400">
                    <strong>Standalone:</strong> one node only — systemd PostgreSQL, no Patroni, no etcd, no HAProxy/PgBouncer.
                  </div>
                )}
                {isMySQLReplication && (
                  <div className="mt-2 rounded-md bg-blue-50 p-3 text-xs text-blue-800 dark:bg-blue-900/30 dark:text-blue-400">
                    <strong>Note:</strong> {vendorCatalog[form.vendor]?.fullName || 'MySQL'} Replication uses a primary-replica architecture. The primary accepts all writes;
                    replica nodes receive replication from the primary. Minimum 1 primary node and 0 or more replica nodes.
                    {form.vendor === 'mariadb' && ' MariaDB uses MySQL-compatible binary log replication.'}
                    {form.vendor === 'percona' && ' Percona Server uses binary log replication with additional performance optimizations.'}
                  </div>
                )}
                {isMySQLGalera && (
                  <div className="mt-2 rounded-md bg-amber-50 p-3 text-xs text-amber-800 dark:bg-amber-900/30 dark:text-amber-400">
                    <strong>Important:</strong> {vendorCatalog[form.vendor]?.fullName || 'MySQL'} Galera Cluster uses synchronous multi-master replication.
                    <strong className="block mt-1">Minimum 3 nodes required</strong> for quorum and high availability. All nodes are primaries and can accept writes.
                    Data stays in sync in real time across all nodes. There are no replica nodes in a Galera cluster.
                    {form.vendor === 'mariadb' && ' MariaDB Galera uses the wsrep API for synchronous replication.'}
                    {form.vendor === 'percona' && ' Percona XtraDB Cluster uses Galera replication with InnoDB optimizations.'}
                  </div>
                )}
                {isPgedge && (
                  <div className="mt-2 rounded-md bg-blue-50 p-3 text-xs text-blue-800 dark:bg-blue-900/30 dark:text-blue-400">
                    <strong>Note:</strong> In pgedge master-master topology, all nodes are masters and can accept writes. 
                    Minimum 2 nodes recommended for high availability. Logical replication will be configured automatically between all nodes.
                  </div>
                )}
                {form.databaseType === 'redis-cluster' && (
                  <div className="mt-2 rounded-md bg-amber-50 p-3 text-xs text-amber-800 dark:bg-amber-900/30 dark:text-amber-400">
                    <strong>Note:</strong> Redis Cluster requires a minimum of 3 nodes for proper slot distribution.
                  </div>
                )}
                {form.databaseType === 'redis-sentinel' && (
                  <div className="mt-2 rounded-md bg-amber-50 p-3 text-xs text-amber-800 dark:bg-amber-900/30 dark:text-amber-400">
                    <strong>Note:</strong> Redis Sentinel requires 1 master node and at least 2 sentinel nodes for quorum.
                  </div>
                )}
              </div>

              <div>
                <div className="mb-2 flex items-center justify-between">
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
                    {form.databaseType === 'redis-cluster' 
                      ? 'Cluster Nodes *' 
                      : isRedis 
                        ? 'Master Node *' 
                        : isMySQLReplication
                        ? 'Primary Node *'
                        : isMySQLGalera
                        ? 'Galera Cluster Nodes * (Minimum 3 nodes required)'
                        : isPgedge
                        ? 'Master Nodes * (All nodes are masters)'
                        : 'Primary Nodes *'}
                  </label>
                  <button
                    type="button"
                    onClick={() => {
                      setForm(prev => ({
                        ...prev,
                        primaryNodes: [...prev.primaryNodes, '']
                      }));
                    }}
                    className="text-sm font-medium text-brand hover:underline"
                  >
                    + Add {form.databaseType === 'redis-cluster' ? 'Cluster Node' : isRedis ? 'Master Node' : isMySQLReplication ? 'Primary Node' : isMySQLGalera ? 'Galera Node' : isPgedge ? 'Master Node' : 'Primary Node'}
                  </button>
                </div>
                
                {form.primaryNodes.length === 0 ? (
                  <div className="rounded-lg border-2 border-dashed border-gray-300 bg-gray-50 p-8 text-center dark:border-neutral-700 dark:bg-neutral-800">
                    <p className="text-sm text-gray-500 dark:text-neutral-400">
                      No {form.databaseType === 'redis-cluster' ? 'cluster' : isRedis ? 'master' : isMySQLReplication ? 'primary' : isMySQLGalera ? 'Galera' : isPgedge ? 'master' : 'primary'} nodes added. Click the button above to add your first node.
                    </p>
                    <button
                      type="button"
                      onClick={() => {
                        setForm(prev => ({
                          ...prev,
                          primaryNodes: ['']
                        }));
                      }}
                      className="mt-4 rounded-lg bg-brand px-4 py-2 text-sm font-medium text-white hover:bg-brand-dark"
                    >
                      Add your first node
                    </button>
                  </div>
                ) : (
                  <div className="space-y-3">
                    {form.primaryNodes.map((node, index) => {
                      const nodeStatus = primaryNodeStatus[index];
                      const isConfirmed = form.nodeReplaceConfirmations[node] === true;
                      const statusColor = nodeStatus?.status === 'success' 
                        ? 'border-green-500 bg-green-50 dark:border-green-600 dark:bg-green-950/20'
                        : nodeStatus?.status === 'needs_confirmation'
                        ? 'border-orange-500 bg-orange-50 dark:border-orange-600 dark:bg-orange-950/20'
                        : nodeStatus?.status === 'error'
                        ? 'border-red-500 bg-red-50 dark:border-red-600 dark:bg-red-950/20'
                        : nodeStatus?.status === 'checking'
                        ? 'border-blue-500 bg-blue-50 dark:border-blue-600 dark:bg-blue-950/20'
                        : 'border-gray-300 dark:border-neutral-700';
                      
                      return (
                        <div key={index} className="space-y-1">
                          <div className="flex gap-2">
                            <div className="relative flex-1">
                              <input
                                type="text"
                                value={node}
                                onChange={(e) => {
                                  const newNodes = [...form.primaryNodes];
                                  newNodes[index] = e.target.value;
                                  setForm(prev => ({ ...prev, primaryNodes: newNodes }));
                                }}
                                placeholder="Node IP or hostname"
                                className={`w-full rounded-lg border-2 px-4 py-2.5 pr-10 text-sm transition-colors focus:outline-none focus:ring-2 focus:ring-brand/20 dark:bg-neutral-800 dark:text-white ${statusColor}`}
                              />
                              <div className="absolute right-3 top-1/2 -translate-y-1/2">
                                {nodeStatus?.status === 'checking' && (
                                  <Loader2 className="h-4 w-4 animate-spin text-blue-500" />
                                )}
                                {nodeStatus?.status === 'success' && (
                                  <CheckCircle2 className="h-4 w-4 text-green-500" />
                                )}
                                {nodeStatus?.status === 'needs_confirmation' && isConfirmed && (
                                  <CheckCircle2 className="h-4 w-4 text-green-500" />
                                )}
                                {nodeStatus?.status === 'needs_confirmation' && !isConfirmed && (
                                  <XCircle className="h-4 w-4 text-orange-500" />
                                )}
                                {nodeStatus?.status === 'error' && (
                                  <XCircle className="h-4 w-4 text-red-500" />
                                )}
                              </div>
                            </div>
                            {form.primaryNodes.length > 1 && (
                              <button
                                type="button"
                                onClick={() => {
                                  const newNodes = form.primaryNodes.filter((_, i) => i !== index);
                                  setForm(prev => ({ ...prev, primaryNodes: newNodes }));
                                  setPrimaryNodeStatus(prev => {
                                    const newStatus = { ...prev };
                                    delete newStatus[index];
                                    return newStatus;
                                  });
                                }}
                                className="rounded-lg border border-red-300 bg-red-50 px-4 py-2.5 text-sm font-medium text-red-700 transition-colors hover:bg-red-100 dark:border-red-900/30 dark:bg-red-950/20 dark:text-red-400"
                              >
                                Remove
                              </button>
                            )}
                          </div>
                          {nodeStatus?.status === 'needs_confirmation' && nodeStatus.serviceCheck && (
                            <div className="rounded-lg border border-orange-300 bg-orange-50 p-3 dark:border-orange-700 dark:bg-orange-950/20">
                              <div className="mb-2 flex items-start gap-2">
                                <Info className="h-4 w-4 text-orange-600 dark:text-orange-400 mt-0.5 flex-shrink-0" />
                                <div className="flex-1">
                                  <p className="text-sm font-medium text-orange-900 dark:text-orange-200">
                                    Service or port already in use
                                  </p>
                                  <div className="mt-1 space-y-1 text-xs text-orange-800 dark:text-orange-300">
                                    {nodeStatus.serviceCheck.service_exists && (
                                      <p>• {(isMySQLReplication || isMySQLGalera) ? `${vendorCatalog[form.vendor]?.fullName || 'MySQL'}` : 'PostgreSQL'} service exists{nodeStatus.serviceCheck.service_version ? ` (${nodeStatus.serviceCheck.service_version})` : ''}</p>
                                    )}
                                    {nodeStatus.serviceCheck.service_running && (
                                      <p>• Service is currently running</p>
                                    )}
                                    {nodeStatus.serviceCheck.port_in_use && (
                                      <p>• Port {form.serverPort || (isMySQLReplication || isMySQLGalera ? '3306' : '5432')} is in use{nodeStatus.serviceCheck.port_process ? `: ${nodeStatus.serviceCheck.port_process}` : ''}</p>
                                    )}
                                  </div>
                                </div>
                              </div>
                              {!isConfirmed ? (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setForm(prev => ({
                                      ...prev,
                                      nodeReplaceConfirmations: {
                                        ...prev.nodeReplaceConfirmations,
                                        [node]: true
                                      }
                                    }));
                                  }}
                                  className="w-full rounded-lg bg-orange-600 px-4 py-2 text-xs font-medium text-white transition-colors hover:bg-orange-700 dark:bg-orange-700 dark:hover:bg-orange-600"
                                >
                                  Confirm Replacement
                                </button>
                              ) : (
                                <p className="text-xs font-medium text-green-700 dark:text-green-400">
                                  ✓ Replacement confirmed. Existing service will be replaced.
                                </p>
                              )}
                            </div>
                          )}
                          {nodeStatus?.message && nodeStatus.status !== 'needs_confirmation' && (
                            <p className={`text-xs ${nodeStatus.status === 'success' ? 'text-green-600 dark:text-green-400' : nodeStatus.status === 'error' ? 'text-red-600 dark:text-red-400' : 'text-blue-600 dark:text-blue-400'}`}>
                              {nodeStatus.message}
                            </p>
                          )}
                        </div>
                      );
                    })}
                    {!isPgStandalone && (
                    <button
                      type="button"
                      onClick={() => {
                        setForm(prev => ({
                          ...prev,
                          primaryNodes: [...prev.primaryNodes, '']
                        }));
                      }}
                      className="w-full rounded-lg border-2 border-dashed border-gray-300 bg-white px-4 py-2.5 text-sm font-medium text-gray-700 transition-colors hover:border-brand hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300"
                    >
                      + Add Another {isPgedge ? 'Master' : isMySQLReplication ? 'Primary' : isMySQLGalera ? 'Galera' : 'Primary'} Node
                    </button>
                    )}
                  </div>
                )}
                <p className="mt-2 text-xs text-gray-500 dark:text-neutral-400">
                  IP address or hostname of the {isPgedge ? 'master' : isMySQLReplication ? 'primary' : isMySQLGalera ? 'Galera cluster' : 'primary'} {isMySQLReplication || isMySQLGalera ? `${vendorCatalog[form.vendor]?.fullName || form.vendor}` : 'PostgreSQL'} nodes (at least {isPgedge ? '2' : isMySQLGalera ? '3' : '1'} required{isPgedge ? ' for master-master' : isMySQLReplication ? ' for primary node' : isMySQLGalera ? ' for Galera quorum' : ''})
                </p>
                {isMySQLReplication && (
                  <div className="mt-3 rounded-lg border border-blue-200 bg-blue-50 p-3 dark:border-blue-800 dark:bg-blue-900/20">
                    <p className="text-xs text-blue-800 dark:text-blue-300">
                      <strong>Note:</strong> For {vendorCatalog[form.vendor]?.fullName || 'MySQL'} Replication, the primary accepts all writes.
                      Replica nodes receive replication from the primary asynchronously.
                      {form.vendor === 'mariadb' && ' MariaDB supports GTID and MySQL-compatible binary log replication.'}
                      {form.vendor === 'percona' && ' Percona Server supports GTID with additional performance and monitoring optimizations.'}
                    </p>
                  </div>
                )}
                {isMySQLGalera && (
                  <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 dark:border-amber-800 dark:bg-amber-900/20">
                    <p className="text-xs text-amber-800 dark:text-amber-300">
                      <strong>Galera Cluster Requirements:</strong>
                      <ul className="mt-1 ml-4 list-disc space-y-1">
                        <li>Minimum <strong>3 nodes</strong> required for quorum and high availability</li>
                        <li>All nodes are <strong>primary nodes</strong> and can accept writes</li>
                        <li>Data is kept in sync <strong>synchronously</strong> across all nodes</li>
                        <li>No replica nodes — every node has the same role</li>
                        <li>Network latency between nodes should be low (&lt;5ms recommended)</li>
                      </ul>
                      {form.primaryNodes.filter(n => n.trim()).length > 0 && form.primaryNodes.filter(n => n.trim()).length < 3 && (
                        <p className="mt-2 font-semibold text-red-600 dark:text-red-400">
                          ⚠️ Warning: Galera cluster requires at least 3 nodes. Currently only {form.primaryNodes.filter(n => n.trim()).length} node(s) added.
                        </p>
                      )}
                    </p>
                  </div>
                )}
                {isPgedge && (
                  <div className="mt-3 rounded-lg border border-blue-200 bg-blue-50 p-3 dark:border-blue-800 dark:bg-blue-900/20">
                    <p className="text-xs text-blue-800 dark:text-blue-300">
                      <strong>Note:</strong> For pgedge master-master, all nodes are masters.
                      Add every master node IP in the form above. There are no replica nodes in this topology.
                    </p>
                  </div>
                )}
              </div>

              {!isPgedge && !isPgStandalone && !isMySQLGalera && (
              <div>
                <div className="mb-2 flex items-center justify-between">
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
                    {isMySQLReplication ? 'Replica Nodes (Optional)' : 'Secondary/Replica Nodes (Optional)'}
                  </label>
                  <button
                    type="button"
                    onClick={() => {
                      setForm(prev => ({
                        ...prev,
                        replicaNodes: [...prev.replicaNodes, '']
                      }));
                    }}
                    className="text-sm font-medium text-brand hover:underline"
                  >
                    + Add Replica Node
                  </button>
                </div>
                
                {form.replicaNodes.length === 0 ? (
                  <div className="rounded-lg border-2 border-dashed border-gray-300 bg-gray-50 p-8 text-center dark:border-neutral-700 dark:bg-neutral-800">
                    <p className="text-sm text-gray-500 dark:text-neutral-400">
                      No replica nodes added. Click "Add Replica Node" to add your first node.
                    </p>
                    <button
                      type="button"
                      onClick={() => {
                        setForm(prev => ({
                          ...prev,
                          replicaNodes: ['']
                        }));
                      }}
                      className="mt-4 rounded-lg bg-brand px-4 py-2 text-sm font-medium text-white hover:bg-brand-dark"
                    >
                      Add your first node
                    </button>
                  </div>
                ) : (
                  <div className="space-y-3">
                    {form.replicaNodes.map((node, index) => {
                      const nodeStatus = replicaNodeStatus[index];
                      const isConfirmed = form.nodeReplaceConfirmations[node] === true;
                      const statusColor = nodeStatus?.status === 'success' 
                        ? 'border-green-500 bg-green-50 dark:border-green-600 dark:bg-green-950/20'
                        : nodeStatus?.status === 'error'
                        ? 'border-red-500 bg-red-50 dark:border-red-600 dark:bg-red-950/20'
                        : nodeStatus?.status === 'checking'
                        ? 'border-blue-500 bg-blue-50 dark:border-blue-600 dark:bg-blue-950/20'
                        : 'border-gray-300 dark:border-neutral-700';
                      
                      return (
                        <div key={index} className="space-y-1">
                          <div className="flex gap-2">
                            <div className="relative flex-1">
                              <input
                                type="text"
                                value={node}
                                onChange={(e) => {
                                  const newNodes = [...form.replicaNodes];
                                  newNodes[index] = e.target.value;
                                  setForm(prev => ({ ...prev, replicaNodes: newNodes }));
                                }}
                                placeholder="Node IP or hostname"
                                className={`w-full rounded-lg border-2 px-4 py-2.5 pr-10 text-sm transition-colors focus:outline-none focus:ring-2 focus:ring-brand/20 dark:bg-neutral-800 dark:text-white ${statusColor}`}
                              />
                              <div className="absolute right-3 top-1/2 -translate-y-1/2">
                                {nodeStatus?.status === 'checking' && (
                                  <Loader2 className="h-4 w-4 animate-spin text-blue-500" />
                                )}
                                {nodeStatus?.status === 'success' && (
                                  <CheckCircle2 className="h-4 w-4 text-green-500" />
                                )}
                                {nodeStatus?.status === 'needs_confirmation' && isConfirmed && (
                                  <CheckCircle2 className="h-4 w-4 text-green-500" />
                                )}
                                {nodeStatus?.status === 'needs_confirmation' && !isConfirmed && (
                                  <XCircle className="h-4 w-4 text-orange-500" />
                                )}
                                {nodeStatus?.status === 'error' && (
                                  <XCircle className="h-4 w-4 text-red-500" />
                                )}
                              </div>
                            </div>
                            <button
                              type="button"
                              onClick={() => {
                                const newNodes = form.replicaNodes.filter((_, i) => i !== index);
                                setForm(prev => ({ ...prev, replicaNodes: newNodes }));
                                setReplicaNodeStatus(prev => {
                                  const newStatus = { ...prev };
                                  delete newStatus[index];
                                  return newStatus;
                                });
                              }}
                              className="rounded-lg border border-red-300 bg-red-50 px-4 py-2.5 text-sm font-medium text-red-700 transition-colors hover:bg-red-100 dark:border-red-900/30 dark:bg-red-950/20 dark:text-red-400"
                            >
                              Remove
                            </button>
                          </div>
                          {nodeStatus?.status === 'needs_confirmation' && nodeStatus.serviceCheck && (
                            <div className="rounded-lg border border-orange-300 bg-orange-50 p-3 dark:border-orange-700 dark:bg-orange-950/20">
                              <div className="mb-2 flex items-start gap-2">
                                <Info className="h-4 w-4 text-orange-600 dark:text-orange-400 mt-0.5 flex-shrink-0" />
                                <div className="flex-1">
                                  <p className="text-sm font-medium text-orange-900 dark:text-orange-200">
                                    Service or port already in use
                                  </p>
                                  <div className="mt-1 space-y-1 text-xs text-orange-800 dark:text-orange-300">
                                    {nodeStatus.serviceCheck.service_exists && (
                                      <p>• {(isMySQLReplication || isMySQLGalera) ? `${vendorCatalog[form.vendor]?.fullName || 'MySQL'}` : 'PostgreSQL'} service exists{nodeStatus.serviceCheck.service_version ? ` (${nodeStatus.serviceCheck.service_version})` : ''}</p>
                                    )}
                                    {nodeStatus.serviceCheck.service_running && (
                                      <p>• Service is currently running</p>
                                    )}
                                    {nodeStatus.serviceCheck.port_in_use && (
                                      <p>• Port {form.serverPort || (isMySQLReplication || isMySQLGalera ? '3306' : '5432')} is in use{nodeStatus.serviceCheck.port_process ? `: ${nodeStatus.serviceCheck.port_process}` : ''}</p>
                                    )}
                                  </div>
                                </div>
                              </div>
                              {!isConfirmed ? (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setForm(prev => ({
                                      ...prev,
                                      nodeReplaceConfirmations: {
                                        ...prev.nodeReplaceConfirmations,
                                        [node]: true
                                      }
                                    }));
                                  }}
                                  className="w-full rounded-lg bg-orange-600 px-4 py-2 text-xs font-medium text-white transition-colors hover:bg-orange-700 dark:bg-orange-700 dark:hover:bg-orange-600"
                                >
                                  Confirm Replacement
                                </button>
                              ) : (
                                <p className="text-xs font-medium text-green-700 dark:text-green-400">
                                  ✓ Replacement confirmed. Existing service will be replaced.
                                </p>
                              )}
                            </div>
                          )}
                          {nodeStatus?.message && nodeStatus.status !== 'needs_confirmation' && (
                            <p className={`text-xs ${nodeStatus.status === 'success' ? 'text-green-600 dark:text-green-400' : nodeStatus.status === 'error' ? 'text-red-600 dark:text-red-400' : 'text-blue-600 dark:text-blue-400'}`}>
                              {nodeStatus.message}
                            </p>
                          )}
                        </div>
                      );
                    })}
                    <button
                      type="button"
                      onClick={() => {
                        setForm(prev => ({
                          ...prev,
                          replicaNodes: [...prev.replicaNodes, '']
                        }));
                      }}
                      className="w-full rounded-lg border-2 border-dashed border-gray-300 bg-white px-4 py-2.5 text-sm font-medium text-gray-700 transition-colors hover:border-brand hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300"
                    >
                      + Add Another Replica Node
                    </button>
                  </div>
                )}
              </div>
              )}
            </div>
          )}

          {/* Step 6: PostgreSQL Extensions (HA / standalone / pgedge / Timescale); ClickHouse/Redis/MySQL/MongoDB use step 6 as Review */}
          {step === 6 && (form.databaseType === 'postgresql' || form.databaseType === 'postgresql-standalone' || form.databaseType === 'postgresql-master-master' || form.databaseType === 'timescaledb') && (
            <div className="space-y-6">
              <div>
                <h2 className="mb-2 text-2xl font-bold text-gray-900 dark:text-white">
                  {isTimescale ? `TimescaleDB ${form.version} on PostgreSQL ${form.postgresMajor}` : `PostgreSQL ${form.version} Extensions`}
                </h2>
                <p className="text-sm text-gray-600 dark:text-neutral-400">
                  {isTimescale
                    ? `TimescaleDB ${form.version} is installed with these extensions on PostgreSQL ${form.postgresMajor}.`
                    : `Select extensions compatible with PostgreSQL ${form.version}. Extensions marked with ✨ are new in this version.`}
                </p>
              </div>

              {/* Version info banner */}
              <div className="rounded-lg border border-blue-200 bg-blue-50 p-3 dark:border-blue-800 dark:bg-blue-900/20">
                <p className="text-sm text-blue-800 dark:text-blue-300">
                  <strong>{isTimescale ? `TimescaleDB ${form.version} on PostgreSQL ${extensionPgVersion}` : `PostgreSQL ${form.version}`}</strong> — Showing {
                    Object.entries(POSTGRESQL_EXTENSIONS).filter(([_, ext]) => {
                      const pgVersion = extensionPgVersion;
                      return ext.minVersion <= pgVersion && (!ext.maxVersion || ext.maxVersion >= pgVersion);
                    }).length
                  } compatible extensions
                  {extensionPgVersion >= 16 && (
                    <span className="ml-1">• ✨ New extensions available!</span>
                  )}
                </p>
              </div>

              {/* Recommended extensions */}
              <div>
                <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-gray-700 dark:text-neutral-300">
                  <span className="text-green-500">★</span> Recommended Extensions
                </h3>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  {Object.entries(POSTGRESQL_EXTENSIONS)
                    .filter(([_, ext]) => {
                      const pgVersion = extensionPgVersion;
                      return ext.recommended && ext.minVersion <= pgVersion && (!ext.maxVersion || ext.maxVersion >= pgVersion);
                    })
                    .map(([id, ext]) => (
                      <label
                        key={id}
                        className={`flex cursor-pointer items-start gap-3 rounded-lg border-2 p-4 transition-all ${
                          form.extensions.includes(id)
                            ? 'border-green-500 bg-green-50 shadow-md dark:bg-green-900/20'
                            : 'border-gray-200 hover:border-green-300 dark:border-neutral-700 dark:hover:border-green-700'
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={form.extensions.includes(id)}
                          onChange={(e) => {
                            if (e.target.checked) {
                              setForm(prev => ({ ...prev, extensions: [...prev.extensions, id] }));
                            } else {
                              setForm(prev => ({ ...prev, extensions: prev.extensions.filter(x => x !== id) }));
                            }
                          }}
                          className="mt-0.5 h-4 w-4 rounded border-gray-300 text-green-500 focus:ring-green-500"
                        />
                        <div className="flex-1">
                          <div className="flex items-center gap-2">
                            <span className="font-medium text-gray-900 dark:text-white">{ext.name}</span>
                            <span className="text-xs text-green-600">★</span>
                          </div>
                          <div className="mt-0.5 text-xs text-gray-500 dark:text-neutral-400">{ext.description}</div>
                          {ext.notes && (
                            <div className="mt-1 text-xs text-blue-600 dark:text-blue-400">💡 {ext.notes}</div>
                          )}
                        </div>
                      </label>
                    ))}
                </div>
              </div>

              {/* Extensions by category */}
              {Object.entries(EXTENSION_CATEGORIES).map(([categoryId, category]) => {
                const categoryExtensions = Object.entries(POSTGRESQL_EXTENSIONS)
                  .filter(([_, ext]) => {
                    const pgVersion = extensionPgVersion;
                    return ext.category === categoryId && 
                           !ext.recommended &&
                           ext.minVersion <= pgVersion && 
                           (!ext.maxVersion || ext.maxVersion >= pgVersion);
                  });
                
                if (categoryExtensions.length === 0) return null;
                
                return (
                  <div key={categoryId}>
                    <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-gray-700 dark:text-neutral-300">
                      <span>{category.icon}</span> {category.label}
                      <span className="text-xs font-normal text-gray-400">({categoryExtensions.length})</span>
                    </h3>
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                      {categoryExtensions.map(([id, ext]) => {
                        const isNewInVersion = ext.minVersion === extensionPgVersion;
                        return (
                          <label
                            key={id}
                            className={`flex cursor-pointer items-start gap-3 rounded-lg border-2 p-4 transition-all ${
                              form.extensions.includes(id)
                                ? 'border-brand bg-brand/5 shadow-md'
                                : isNewInVersion
                                  ? 'border-purple-200 bg-purple-50/50 hover:border-purple-400 dark:border-purple-800 dark:bg-purple-900/10 dark:hover:border-purple-600'
                                  : 'border-gray-200 hover:border-gray-300 dark:border-neutral-700 dark:hover:border-neutral-600'
                            }`}
                          >
                            <input
                              type="checkbox"
                              checked={form.extensions.includes(id)}
                              onChange={(e) => {
                                if (e.target.checked) {
                                  setForm(prev => ({ ...prev, extensions: [...prev.extensions, id] }));
                                } else {
                                  setForm(prev => ({ ...prev, extensions: prev.extensions.filter(x => x !== id) }));
                                }
                              }}
                              className="mt-0.5 h-4 w-4 rounded border-gray-300 text-brand focus:ring-brand"
                            />
                            <div className="flex-1">
                              <div className="flex items-center gap-2 flex-wrap">
                                <span className="font-medium text-gray-900 dark:text-white">{ext.name}</span>
                                {isNewInVersion && (
                                  <span className="rounded-full bg-purple-100 px-1.5 py-0.5 text-[10px] font-medium text-purple-700 dark:bg-purple-900 dark:text-purple-300">
                                    ✨ New in PG{form.version}
                                  </span>
                                )}
                              </div>
                              <div className="mt-0.5 text-xs text-gray-500 dark:text-neutral-400">{ext.description}</div>
                              {ext.notes && (
                                <div className="mt-1 text-xs text-blue-600 dark:text-blue-400">💡 {ext.notes}</div>
                              )}
                              {ext.minVersion > 9 && !isNewInVersion && (
                                <div className="mt-1 text-[10px] text-gray-400">Requires PG {ext.minVersion}+</div>
                              )}
                            </div>
                          </label>
                        );
                      })}
                    </div>
                  </div>
                );
              })}

              {/* Selected extensions summary */}
              {form.extensions.length > 0 && (
                <div className="rounded-lg border border-green-200 bg-green-50 p-4 dark:border-green-800 dark:bg-green-900/20">
                  <h4 className="mb-2 text-sm font-semibold text-green-800 dark:text-green-300">
                    Selected Extensions ({form.extensions.length})
                  </h4>
                  <div className="flex flex-wrap gap-2">
                    {form.extensions.map(extId => (
                      <span
                        key={extId}
                        className="inline-flex items-center gap-1 rounded-full bg-green-100 px-2.5 py-1 text-xs font-medium text-green-800 dark:bg-green-800 dark:text-green-200"
                      >
                        {POSTGRESQL_EXTENSIONS[extId]?.name || extId}
                        <button
                          type="button"
                          onClick={() => setForm(prev => ({ ...prev, extensions: prev.extensions.filter(x => x !== extId) }))}
                          className="ml-1 hover:text-red-600"
                        >
                          ×
                        </button>
                      </span>
                    ))}
                  </div>
                </div>
              )}

              {/* Additional Services Section */}
              {form.databaseType === 'postgresql' && (
                <div className="mt-8 space-y-4 border-t border-gray-200 pt-6 dark:border-neutral-700">
                  <div>
                    <h3 className="mb-2 text-lg font-semibold text-gray-900 dark:text-white">
                      Additional Services
                    </h3>
                    <p className="text-sm text-gray-600 dark:text-neutral-400">
                      Optionally install HAProxy load balancer and PgBouncer connection pooler for better performance and high availability
                    </p>
                  </div>

                  <div className="space-y-3">
                    {/* HAProxy Option */}
                    <div className="rounded-lg border-2 p-4 transition-all hover:border-gray-300 dark:border-neutral-700 dark:hover:border-neutral-600">
                      <label className="flex cursor-pointer items-start gap-3">
                        <input
                          type="checkbox"
                          checked={form.installHaproxy}
                          onChange={(e) => {
                            setForm(prev => ({
                              ...prev,
                              installHaproxy: e.target.checked
                            }));
                          }}
                          className="mt-0.5 h-4 w-4 rounded border-gray-300 text-brand focus:ring-brand"
                        />
                        <div className="flex-1">
                          <div className="font-medium text-gray-900 dark:text-white">HAProxy Load Balancer</div>
                          <div className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                            High-performance TCP/HTTP load balancer for automatic failover and connection routing.
                            Recommended for production environments with multiple database nodes.
                          </div>
                        </div>
                      </label>
                      {form.installHaproxy && (
                        <div className="mt-4 space-y-2 pl-7">
                          <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
                            HAProxy Node IP (Optional)
                          </label>
                          <div className="relative">
                            <input
                              type="text"
                              value={form.haproxyNodeIp}
                              onChange={(e) => {
                                setForm(prev => ({
                                  ...prev,
                                  haproxyNodeIp: e.target.value.trim()
                                }));
                              }}
                              placeholder="Auto-select from primary node if empty"
                              className={`w-full rounded-md border px-3 py-2 pr-10 text-sm text-gray-900 placeholder-gray-500 focus:outline-none focus:ring-1 dark:bg-neutral-800 dark:text-white dark:placeholder-neutral-400 ${
                                haproxyNodeStatus?.status === 'success'
                                  ? 'border-green-500 focus:border-green-500 focus:ring-green-500'
                                  : haproxyNodeStatus?.status === 'error'
                                  ? 'border-red-500 focus:border-red-500 focus:ring-red-500'
                                  : haproxyNodeStatus?.status === 'checking'
                                  ? 'border-blue-500 focus:border-blue-500 focus:ring-blue-500'
                                  : 'border-gray-300 focus:border-brand focus:ring-brand dark:border-neutral-600'
                              }`}
                            />
                            {haproxyNodeStatus && (
                              <div className="absolute right-3 top-1/2 -translate-y-1/2">
                                {haproxyNodeStatus.status === 'checking' && (
                                  <Loader2 className="h-4 w-4 animate-spin text-blue-500" />
                                )}
                                {haproxyNodeStatus.status === 'success' && (
                                  <CheckCircle2 className="h-4 w-4 text-green-500" />
                                )}
                                {haproxyNodeStatus.status === 'error' && (
                                  <XCircle className="h-4 w-4 text-red-500" />
                                )}
                              </div>
                            )}
                          </div>
                          {haproxyNodeStatus?.message && (
                            <p className={`text-xs ${
                              haproxyNodeStatus.status === 'success'
                                ? 'text-green-600 dark:text-green-400'
                                : haproxyNodeStatus.status === 'error'
                                ? 'text-red-600 dark:text-red-400'
                                : 'text-blue-600 dark:text-blue-400'
                            }`}>
                              {haproxyNodeStatus.message}
                            </p>
                          )}
                          <p className="text-xs text-gray-500 dark:text-neutral-400">
                            Leave empty to auto-install on primary node, or specify IP/hostname for dedicated HAProxy node
                          </p>
                          <div className="mt-2 rounded-md bg-blue-50 p-2 text-xs text-blue-800 dark:bg-blue-900/20 dark:text-blue-300">
                            <strong>Flow:</strong> Application → HAProxy → PgBouncer → Database Nodes
                            <br />
                            HAProxy will automatically route connections to the active master node and handle failover.
                          </div>
                        </div>
                      )}
                    </div>

                    {/* PgBouncer Option */}
                    <div className="rounded-lg border-2 p-4 transition-all hover:border-gray-300 dark:border-neutral-700 dark:hover:border-neutral-600">
                      <label className="flex cursor-pointer items-start gap-3">
                        <input
                          type="checkbox"
                          checked={form.installPgbouncer}
                          onChange={(e) => {
                            setForm(prev => ({
                              ...prev,
                              installPgbouncer: e.target.checked
                            }));
                          }}
                          className="mt-0.5 h-4 w-4 rounded border-gray-300 text-brand focus:ring-brand"
                        />
                        <div className="flex-1">
                          <div className="font-medium text-gray-900 dark:text-white">PgBouncer Connection Pooler</div>
                          <div className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                            Lightweight connection pooler for PostgreSQL. Reduces connection overhead and improves performance.
                            If HAProxy is also selected, PgBouncer will connect through HAProxy for automatic failover.
                          </div>
                        </div>
                      </label>
                      {form.installPgbouncer && (
                        <div className="mt-4 space-y-2 pl-7">
                          <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
                            PgBouncer Node IP (Optional)
                          </label>
                          <div className="relative">
                            <input
                              type="text"
                              value={form.pgbouncerNodeIp}
                              onChange={(e) => {
                                setForm(prev => ({
                                  ...prev,
                                  pgbouncerNodeIp: e.target.value.trim()
                                }));
                              }}
                              placeholder="Auto-select from primary node if empty"
                              className={`w-full rounded-md border px-3 py-2 pr-10 text-sm text-gray-900 placeholder-gray-500 focus:outline-none focus:ring-1 dark:bg-neutral-800 dark:text-white dark:placeholder-neutral-400 ${
                                pgbouncerNodeStatus?.status === 'success'
                                  ? 'border-green-500 focus:border-green-500 focus:ring-green-500'
                                  : pgbouncerNodeStatus?.status === 'error'
                                  ? 'border-red-500 focus:border-red-500 focus:ring-red-500'
                                  : pgbouncerNodeStatus?.status === 'checking'
                                  ? 'border-blue-500 focus:border-blue-500 focus:ring-blue-500'
                                  : 'border-gray-300 focus:border-brand focus:ring-brand dark:border-neutral-600'
                              }`}
                            />
                            {pgbouncerNodeStatus && (
                              <div className="absolute right-3 top-1/2 -translate-y-1/2">
                                {pgbouncerNodeStatus.status === 'checking' && (
                                  <Loader2 className="h-4 w-4 animate-spin text-blue-500" />
                                )}
                                {pgbouncerNodeStatus.status === 'success' && (
                                  <CheckCircle2 className="h-4 w-4 text-green-500" />
                                )}
                                {pgbouncerNodeStatus.status === 'error' && (
                                  <XCircle className="h-4 w-4 text-red-500" />
                                )}
                              </div>
                            )}
                          </div>
                          {pgbouncerNodeStatus?.message && (
                            <p className={`text-xs ${
                              pgbouncerNodeStatus.status === 'success'
                                ? 'text-green-600 dark:text-green-400'
                                : pgbouncerNodeStatus.status === 'error'
                                ? 'text-red-600 dark:text-red-400'
                                : 'text-blue-600 dark:text-blue-400'
                            }`}>
                              {pgbouncerNodeStatus.message}
                            </p>
                          )}
                          <p className="text-xs text-gray-500 dark:text-neutral-400">
                            Leave empty to auto-install on primary node, or specify IP/hostname for dedicated PgBouncer node
                          </p>
                          <div className="mt-2 rounded-md bg-green-50 p-2 text-xs text-green-800 dark:bg-green-900/20 dark:text-green-300">
                            {form.installHaproxy ? (
                              <>
                                <strong>Flow:</strong> Application → HAProxy → PgBouncer → Database Nodes
                                <br />
                                PgBouncer will connect to HAProxy, which handles automatic failover to the active master.
                              </>
                            ) : (
                              <>
                                <strong>Flow:</strong> Application → PgBouncer → Database Nodes (direct)
                                <br />
                                PgBouncer will connect directly to database nodes. Consider enabling HAProxy for automatic failover.
                              </>
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Step 7: Review & Finalize (PostgreSQL) OR Step 6 Review for Redis/MySQL/MongoDB/ClickHouse */}
          {((step === 7 && !isCompactWizard) || (step === 6 && isCompactWizard)) && (
            <div className="space-y-6">
              <div>
                <h2 className="mb-2 text-2xl font-bold text-gray-900 dark:text-white">
                  Review & Finalize
                </h2>
                <p className="text-sm text-gray-600 dark:text-neutral-400">
                  Review your configuration before creating the cluster
                </p>
              </div>

              {/* Configuration Summary */}
              <div className="space-y-4">
                <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                  Configuration Summary
                </h3>

                {/* Auto-Generated Users Info (MySQL Replication and MySQL Galera) */}
                {(isMySQLReplication || isMySQLGalera || isMySQLOrchestrator) && (
                  <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-800 dark:bg-blue-900/20">
                    <div className="mb-2 flex items-center gap-2">
                      <Info className="h-4 w-4 text-blue-600 dark:text-blue-400" />
                      <h4 className="text-sm font-semibold text-blue-900 dark:text-blue-100">
                        Auto-Generated Database Users
                      </h4>
                    </div>
                    <p className="mb-3 text-xs text-blue-800 dark:text-blue-200">
                      The following users will be automatically created with strong random passwords during provisioning. All passwords are securely stored in Vault.
                    </p>
                    <div className="space-y-2 text-xs">
                      <div className="flex items-start gap-2">
                        <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 flex-shrink-0 text-blue-600 dark:text-blue-400" />
                        <div>
                          <span className="font-medium text-blue-900 dark:text-blue-100">monitoring</span>
                          <span className="text-blue-700 dark:text-blue-300"> - View Monitoring Metrics, View Performance Stats, View Replication Status</span>
                        </div>
                      </div>
                      <div className="flex items-start gap-2">
                        <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 flex-shrink-0 text-blue-600 dark:text-blue-400" />
                        <div>
                          <span className="font-medium text-blue-900 dark:text-blue-100">advisor</span>
                          <span className="text-blue-700 dark:text-blue-300"> - Query Analysis & Recommendations, Index Suggestions, Schema Analysis</span>
                        </div>
                      </div>
                      <div className="flex items-start gap-2">
                        <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 flex-shrink-0 text-blue-600 dark:text-blue-400" />
                        <div>
                          <span className="font-medium text-blue-900 dark:text-blue-100">management</span>
                          <span className="text-blue-700 dark:text-blue-300"> - DDL, DML, Grant Privileges, Revoke Privileges, Change User Password, Backup & Restore Database</span>
                        </div>
                      </div>
                    </div>
                  </div>
                )}

                {/* Database Configuration */}
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <h4 className="mb-3 text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                    Database Configuration
                  </h4>
                  <div className="grid grid-cols-2 gap-3 text-sm">
                    <div>
                      <span className="text-gray-600 dark:text-neutral-400">Type:</span>
                      <p className="font-semibold text-gray-900 dark:text-white">
                        {databaseTypes[form.databaseType as keyof typeof DEFAULT_DATABASE_TYPES]?.label}
                      </p>
                    </div>
                    <div>
                      <span className="text-gray-600 dark:text-neutral-400">Vendor:</span>
                      <p className="font-semibold text-gray-900 dark:text-white capitalize">
                        {form.vendor.replace('-', ' ')}
                      </p>
                    </div>
                    <div>
                      <span className="text-gray-600 dark:text-neutral-400">Version:</span>
                      <p className="font-semibold text-gray-900 dark:text-white">{form.version}</p>
                    </div>
                    <div>
                      <span className="text-gray-600 dark:text-neutral-400">Topology:</span>
                      <p className="font-semibold text-gray-900 dark:text-white capitalize">
                        {databaseTypes[form.databaseType as keyof typeof DEFAULT_DATABASE_TYPES]?.topology.replace('-', ' ')}
                      </p>
                    </div>
                  </div>
                </div>

                {/* Cluster Information */}
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <h4 className="mb-3 text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                    Cluster Information
                  </h4>
                  <div className="space-y-2 text-sm">
                    <div>
                      <span className="text-gray-600 dark:text-neutral-400">Name:</span>
                      <p className="font-semibold text-gray-900 dark:text-white">{form.name}</p>
                    </div>
                    {form.tags.length > 0 && (
                      <div>
                        <span className="text-gray-600 dark:text-neutral-400">Tags:</span>
                        <div className="mt-1 flex flex-wrap gap-1.5">
                          {form.tags.map((tag) => (
                            <span
                              key={tag}
                              className="inline-flex items-center rounded-full bg-brand/10 px-2 py-0.5 text-xs font-medium text-brand"
                            >
                              {tag}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                </div>

                {/* SSH Configuration */}
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <h4 className="mb-3 text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                    SSH Configuration
                  </h4>
                  <div className="grid grid-cols-2 gap-3 text-sm">
                    <div>
                      <span className="text-gray-600 dark:text-neutral-400">User:</span>
                      <p className="font-semibold text-gray-900 dark:text-white">{form.sshUser}</p>
                    </div>
                    <div>
                      <span className="text-gray-600 dark:text-neutral-400">Port:</span>
                      <p className="font-semibold text-gray-900 dark:text-white">{form.sshPort}</p>
                    </div>
                    {form.sshKeyPath && (
                      <div className="col-span-2">
                        <span className="text-gray-600 dark:text-neutral-400">Key Path:</span>
                        <p className="font-mono text-xs text-gray-900 dark:text-white">{form.sshKeyPath}</p>
                      </div>
                    )}
                    {form.sshPassword && (
                      <div className="col-span-2">
                        <span className="text-gray-600 dark:text-neutral-400">Authentication:</span>
                        <p className="font-semibold text-gray-900 dark:text-white">Password-based</p>
                      </div>
                    )}
                  </div>
                </div>

                {/* Node Configuration - MySQL Replication/Galera/Orchestrator */}
                {(isMySQLReplication || isMySQLGalera || isMySQLOrchestrator) && (
                  <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                    <h4 className="mb-3 text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                      Node Configuration
                    </h4>
                    <div className="grid grid-cols-2 gap-3 text-sm">
                      <div>
                        <span className="text-gray-600 dark:text-neutral-400">Server Port:</span>
                        <p className="font-semibold text-gray-900 dark:text-white">{form.serverPort || '3306'}</p>
                      </div>
                      <div>
                        <span className="text-gray-600 dark:text-neutral-400">Data Directory:</span>
                        <p className="font-mono text-xs text-gray-900 dark:text-white">{form.dataDirectory || '/var/lib/mysql'}</p>
                      </div>
                      <div>
                        <span className="text-gray-600 dark:text-neutral-400">Database User:</span>
                        <p className="font-semibold text-gray-900 dark:text-white">{form.dbUser || 'root'}</p>
                      </div>
                      <div>
                        <span className="text-gray-600 dark:text-neutral-400">Exporter Port:</span>
                        <p className="font-semibold text-gray-900 dark:text-white">{form.postgresExporterPort || '9104'}</p>
                      </div>
                      {isMySQLGalera && (
                        <div>
                          <span className="text-gray-600 dark:text-neutral-400">Replication User:</span>
                          <p className="font-semibold text-gray-900 dark:text-white">{form.replicationUser || 'replicator'}</p>
                        </div>
                      )}
                      <div>
                        <span className="text-gray-600 dark:text-neutral-400">SSL Encryption:</span>
                        <p className="font-semibold text-gray-900 dark:text-white">{form.enableSsl ? 'Enabled' : 'Disabled'}</p>
                      </div>
                    </div>
                  </div>
                )}

                {/* Node Configuration - ClickHouse */}
                {isMssql && (
                  <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                    <h4 className="text-sm font-semibold text-gray-900 dark:text-white mb-2">SQL Server</h4>
                    <div className="grid grid-cols-2 gap-3 text-sm">
                      <div>
                        <p className="text-xs text-gray-500">Port</p>
                        <p className="font-mono text-xs text-gray-900 dark:text-white">{form.serverPort || '1433'}</p>
                      </div>
                      <div>
                        <p className="text-xs text-gray-500">Data directory</p>
                        <p className="font-mono text-xs text-gray-900 dark:text-white">{form.dataDirectory || '/var/opt/mssql'}</p>
                      </div>
                      <div>
                        <p className="text-xs text-gray-500">User</p>
                        <p className="font-mono text-xs text-gray-900 dark:text-white">sa</p>
                      </div>
                    </div>
                  </div>
                )}
                {isClickhouse && (
                  <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                    <h4 className="mb-3 text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                      Node Configuration
                    </h4>
                    <div className="grid grid-cols-2 gap-3 text-sm">
                      <div>
                        <span className="text-gray-600 dark:text-neutral-400">HTTP Port:</span>
                        <p className="font-semibold text-gray-900 dark:text-white">{form.serverPort || '8123'}</p>
                      </div>
                      <div>
                        <span className="text-gray-600 dark:text-neutral-400">Data Directory:</span>
                        <p className="font-mono text-xs text-gray-900 dark:text-white">{form.dataDirectory || '/var/lib/clickhouse'}</p>
                      </div>
                      <div>
                        <span className="text-gray-600 dark:text-neutral-400">Database User:</span>
                        <p className="font-semibold text-gray-900 dark:text-white">{form.dbUser || 'default'}</p>
                      </div>
                      <div>
                        <span className="text-gray-600 dark:text-neutral-400">SSL Encryption:</span>
                        <p className="font-semibold text-gray-900 dark:text-white">{form.enableSsl ? 'Enabled' : 'Disabled'}</p>
                      </div>
                    </div>
                  </div>
                )}

                {/* Node Configuration - PostgreSQL (HA / standalone / pgedge / Timescale) */}
                {(form.databaseType === 'postgresql' || form.databaseType === 'postgresql-standalone' || form.databaseType === 'postgresql-master-master' || form.databaseType === 'timescaledb') && (
                  <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                    <h4 className="mb-3 text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                      Node Configuration
                    </h4>
                    <div className="grid grid-cols-2 gap-3 text-sm">
                      <div>
                        <span className="text-gray-600 dark:text-neutral-400">Server Port:</span>
                        <p className="font-semibold text-gray-900 dark:text-white">{form.serverPort || '5432'}</p>
                      </div>
                      <div>
                        <span className="text-gray-600 dark:text-neutral-400">Data Directory:</span>
                        <p className="font-mono text-xs text-gray-900 dark:text-white">{form.dataDirectory || `/var/lib/postgresql/${form.version?.split('.')[0] || '16'}/main`}</p>
                      </div>
                      <div>
                        <span className="text-gray-600 dark:text-neutral-400">Database User:</span>
                        <p className="font-semibold text-gray-900 dark:text-white">{form.dbUser || 'postgres'}</p>
                      </div>
                      <div>
                        <span className="text-gray-600 dark:text-neutral-400">SSL Encryption:</span>
                        <p className="font-semibold text-gray-900 dark:text-white">{form.enableSsl ? 'Enabled' : 'Disabled'}</p>
                      </div>
                      {isPgStandalone && (
                        <div className="col-span-2">
                          <span className="text-gray-600 dark:text-neutral-400">Topology:</span>
                          <p className="font-semibold text-gray-900 dark:text-white">Standalone (systemd postgresql@VER-main, no Patroni)</p>
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {/* Redis Configuration */}
                {isRedis && (
                  <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                    <h4 className="mb-3 text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                      Redis Configuration
                    </h4>
                    <div className="grid grid-cols-2 gap-3 text-sm">
                      <div>
                        <span className="text-gray-600 dark:text-neutral-400">Redis Port:</span>
                        <p className="font-semibold text-gray-900 dark:text-white">{form.serverPort || '6379'}</p>
                      </div>
                      <div>
                        <span className="text-gray-600 dark:text-neutral-400">Max Memory:</span>
                        <p className="font-semibold text-gray-900 dark:text-white">{form.dataDirectory || '2gb'}</p>
                      </div>
                      <div>
                        <span className="text-gray-600 dark:text-neutral-400">Exporter Port:</span>
                        <p className="font-semibold text-gray-900 dark:text-white">{form.postgresExporterPort || '9121'}</p>
                      </div>
                      {form.databaseType === 'redis-sentinel' && (
                        <>
                          <div>
                            <span className="text-gray-600 dark:text-neutral-400">Sentinel Port:</span>
                            <p className="font-semibold text-gray-900 dark:text-white">{form.sentinelPort || '26379'}</p>
                          </div>
                          <div>
                            <span className="text-gray-600 dark:text-neutral-400">Quorum:</span>
                            <p className="font-semibold text-gray-900 dark:text-white">{form.sentinelQuorum || '2'}</p>
                          </div>
                        </>
                      )}
                      {form.databaseType === 'redis-cluster' && (
                        <div>
                          <span className="text-gray-600 dark:text-neutral-400">Replicas per Master:</span>
                          <p className="font-semibold text-gray-900 dark:text-white">{form.dbUser || '1'}</p>
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {/* Nodes */}
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <h4 className="mb-3 text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                    {form.databaseType === 'redis-cluster' ? 'Cluster Nodes' : 'Cluster Nodes'}
                  </h4>
                  <div className="space-y-3 text-sm">
                    <div>
                      <span className="text-gray-600 dark:text-neutral-400">
                        {form.databaseType === 'redis-cluster' 
                          ? `Cluster Nodes (${form.primaryNodes.filter(n => n.trim()).length}):`
                          : isRedis 
                            ? `Master Node (${form.primaryNodes.filter(n => n.trim()).length}):`
                            : isMySQLGalera
                            ? `Galera Cluster Nodes (${form.primaryNodes.filter(n => n.trim()).length}):`
                            : `Primary Nodes (${form.primaryNodes.filter(n => n.trim()).length}):`}
                      </span>
                      <div className="mt-1 flex flex-wrap gap-1.5">
                        {form.primaryNodes.filter(n => n.trim()).map((node, idx) => (
                          <span
                            key={idx}
                            className="inline-flex items-center rounded-full bg-green-100 px-2 py-0.5 text-xs font-medium text-green-800 dark:bg-green-900/30 dark:text-green-400"
                          >
                            {node}
                          </span>
                        ))}
                      </div>
                    </div>
                    {!isMySQLGalera && form.replicaNodes.filter(n => n.trim()).length > 0 && (
                      <div>
                        <span className="text-gray-600 dark:text-neutral-400">Replica Nodes ({form.replicaNodes.filter(n => n.trim()).length}):</span>
                        <div className="mt-1 flex flex-wrap gap-1.5">
                          {form.replicaNodes.filter(n => n.trim()).map((node, idx) => (
                            <span
                              key={idx}
                              className="inline-flex items-center rounded-full bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-800 dark:bg-blue-900/30 dark:text-blue-400"
                            >
                              {node}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                    {isMySQLGalera && (
                      <div className="mt-2 rounded-md bg-amber-50 p-3 text-xs text-amber-800 dark:bg-amber-900/30 dark:text-amber-400">
                        <strong>Note:</strong> Galera Cluster uses synchronous multi-master replication. All nodes are primary nodes and can accept writes. No replica nodes are used in Galera topology.
                      </div>
                    )}
                  </div>
                </div>

                {/* Extensions (PostgreSQL family) */}
                {(form.databaseType === 'postgresql' || form.databaseType === 'postgresql-standalone' || form.databaseType === 'postgresql-master-master' || form.databaseType === 'timescaledb') && form.extensions.length > 0 && (
                  <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                    <h4 className="mb-3 text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                      PostgreSQL Extensions ({form.extensions.length})
                    </h4>
                    <div className="flex flex-wrap gap-1.5">
                      {form.extensions.map((ext) => (
                        <span
                          key={ext}
                          className="inline-flex items-center rounded-full bg-brand/10 px-2 py-0.5 text-xs font-medium text-brand"
                        >
                          {ext}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                {/* Additional Services */}
                {form.databaseType === 'postgresql' && (form.installHaproxy || form.installPgbouncer) && (
                  <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                    <h4 className="mb-3 text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                      Additional Services
                    </h4>
                    <div className="space-y-3 text-sm">
                      {/* HAProxy */}
                      {form.installHaproxy && (
                        <div className="rounded-md border border-blue-200 bg-blue-50 p-3 dark:border-blue-900 dark:bg-blue-950/20">
                          <div className="flex items-center gap-2">
                            <div className="h-2 w-2 rounded-full bg-blue-500" />
                            <span className="font-semibold text-blue-900 dark:text-blue-300">HAProxy Load Balancer</span>
                            <span className="ml-auto rounded-full bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-800 dark:bg-blue-900/30 dark:text-blue-400">
                              Enabled
                            </span>
                          </div>
                          <div className="mt-2 space-y-1 text-xs text-blue-800 dark:text-blue-300">
                            {form.haproxyNodeIp ? (
                              <div>
                                <span className="font-medium">Node IP:</span>
                                <span className="ml-1 font-mono">{form.haproxyNodeIp}</span>
                                {haproxyNodeStatus && (
                                  <span className={`ml-2 inline-flex items-center gap-1 ${
                                    haproxyNodeStatus.status === 'success' ? 'text-green-600 dark:text-green-400' :
                                    haproxyNodeStatus.status === 'error' ? 'text-red-600 dark:text-red-400' :
                                    'text-blue-600 dark:text-blue-400'
                                  }`}>
                                    {haproxyNodeStatus.status === 'success' && <CheckCircle2 className="h-3 w-3" />}
                                    {haproxyNodeStatus.status === 'error' && <XCircle className="h-3 w-3" />}
                                    {haproxyNodeStatus.status === 'checking' && <Loader2 className="h-3 w-3 animate-spin" />}
                                  </span>
                                )}
                              </div>
                            ) : (
                              <div>
                                <span className="font-medium">Node IP:</span>
                                <span className="ml-1 italic text-blue-600 dark:text-blue-400">Auto-select from primary node</span>
                              </div>
                            )}
                            <div className="mt-1 text-xs">
                              <span className="font-medium">Flow:</span>
                              <span className="ml-1">Application → HAProxy → {form.installPgbouncer ? 'PgBouncer → ' : ''}Database Nodes</span>
                            </div>
                          </div>
                        </div>
                      )}

                      {/* PgBouncer */}
                      {form.installPgbouncer && (
                        <div className="rounded-md border border-green-200 bg-green-50 p-3 dark:border-green-900 dark:bg-green-950/20">
                          <div className="flex items-center gap-2">
                            <div className="h-2 w-2 rounded-full bg-green-500" />
                            <span className="font-semibold text-green-900 dark:text-green-300">PgBouncer Connection Pooler</span>
                            <span className="ml-auto rounded-full bg-green-100 px-2 py-0.5 text-xs font-medium text-green-800 dark:bg-green-900/30 dark:text-green-400">
                              Enabled
                            </span>
                          </div>
                          <div className="mt-2 space-y-1 text-xs text-green-800 dark:text-green-300">
                            {form.pgbouncerNodeIp ? (
                              <div>
                                <span className="font-medium">Node IP:</span>
                                <span className="ml-1 font-mono">{form.pgbouncerNodeIp}</span>
                                {pgbouncerNodeStatus && (
                                  <span className={`ml-2 inline-flex items-center gap-1 ${
                                    pgbouncerNodeStatus.status === 'success' ? 'text-green-600 dark:text-green-400' :
                                    pgbouncerNodeStatus.status === 'error' ? 'text-red-600 dark:text-red-400' :
                                    'text-blue-600 dark:text-blue-400'
                                  }`}>
                                    {pgbouncerNodeStatus.status === 'success' && <CheckCircle2 className="h-3 w-3" />}
                                    {pgbouncerNodeStatus.status === 'error' && <XCircle className="h-3 w-3" />}
                                    {pgbouncerNodeStatus.status === 'checking' && <Loader2 className="h-3 w-3 animate-spin" />}
                                  </span>
                                )}
                              </div>
                            ) : (
                              <div>
                                <span className="font-medium">Node IP:</span>
                                <span className="ml-1 italic text-green-600 dark:text-green-400">Auto-select from primary node</span>
                              </div>
                            )}
                            <div className="mt-1 text-xs">
                              <span className="font-medium">Pool Mode:</span>
                              <span className="ml-1">Transaction (default)</span>
                            </div>
                            <div className="mt-1 text-xs">
                              <span className="font-medium">Flow:</span>
                              <span className="ml-1">
                                Application → {form.installHaproxy ? 'HAProxy → ' : ''}PgBouncer → Database Nodes
                                {!form.installHaproxy && ' (direct)'}
                              </span>
                            </div>
                          </div>
                        </div>
                      )}

                      {/* Connection Flow Summary */}
                      {(form.installHaproxy || form.installPgbouncer) && (
                        <div className="mt-3 rounded-md border border-gray-200 bg-gray-50 p-3 dark:border-neutral-700 dark:bg-neutral-900/50">
                          <div className="text-xs">
                            <span className="font-semibold text-gray-700 dark:text-neutral-300">Complete Connection Flow:</span>
                            <div className="mt-1 flex items-center gap-1 text-gray-600 dark:text-neutral-400">
                              <span>Application</span>
                              <ChevronRight className="h-3 w-3" />
                              {form.installHaproxy && (
                                <>
                                  <span className="font-medium text-blue-600 dark:text-blue-400">HAProxy</span>
                                  <ChevronRight className="h-3 w-3" />
                                </>
                              )}
                              {form.installPgbouncer && (
                                <>
                                  <span className="font-medium text-green-600 dark:text-green-400">PgBouncer</span>
                                  <ChevronRight className="h-3 w-3" />
                                </>
                              )}
                              <span>Database Nodes</span>
                            </div>
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {/* Deployment Options */}
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <h4 className="mb-3 text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                    Deployment Options
                  </h4>
                  <div className="space-y-1.5 text-sm">
                    <div className="flex items-center gap-2">
                      <div className={`h-2 w-2 rounded-full ${form.installSoftware ? 'bg-green-500' : 'bg-gray-300'}`} />
                      <span className={form.installSoftware ? 'font-medium text-gray-900 dark:text-white' : 'text-gray-500 dark:text-neutral-400'}>
                        Install Software: {form.installSoftware ? 'Yes' : 'No'}
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      <div className={`h-2 w-2 rounded-full ${form.disableFirewall ? 'bg-green-500' : 'bg-gray-300'}`} />
                      <span className={form.disableFirewall ? 'font-medium text-gray-900 dark:text-white' : 'text-gray-500 dark:text-neutral-400'}>
                        Disable Firewall: {form.disableFirewall ? 'Yes' : 'No'}
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      <div className={`h-2 w-2 rounded-full ${form.disableSelinux ? 'bg-green-500' : 'bg-gray-300'}`} />
                      <span className={form.disableSelinux ? 'font-medium text-gray-900 dark:text-white' : 'text-gray-500 dark:text-neutral-400'}>
                        Disable SELinux: {form.disableSelinux ? 'Yes' : 'No'}
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Navigation */}
        <div className="flex items-center justify-between border-t border-gray-200 px-6 py-4 dark:border-neutral-800">
          <button
            onClick={prevStep}
            disabled={step === 1}
            className="flex items-center gap-2 rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 transition-colors disabled:opacity-50 disabled:cursor-not-allowed hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300"
          >
            <ChevronLeft className="h-4 w-4" />
            Back
          </button>

          {/* For MySQL Replication, MySQL Galera, Redis, MongoDB, and ClickHouse, show Create Cluster button at step 6 (Review) */}
          {step === 6 && isCompactWizard ? (
            <button
              onClick={submit}
              disabled={loading || !form.projectId}
              className="flex items-center gap-2 rounded-lg bg-gradient-to-r from-brand to-brand-dark px-6 py-2 text-sm font-semibold text-white shadow-md transition-all disabled:opacity-50 disabled:cursor-not-allowed hover:shadow-lg"
            >
              {loading ? 'Creating...' : 'Create Cluster'}
            </button>
          ) : step < totalSteps ? (
            <button
              onClick={nextStep}
              disabled={
                (step === 1 && !canProceedStep1) ||
                (step === 2 && !canProceedStep4) ||
                (step === 3 && !canProceedStep5) ||
                (step === 4 && !canProceedStep6) ||
                (step === 5 && !canProceedStep7) ||
                (step === 6 && !canProceedStep8)
              }
              className="flex items-center gap-2 rounded-lg bg-gradient-to-r from-brand to-brand-dark px-6 py-2 text-sm font-semibold text-white shadow-md transition-all disabled:opacity-50 disabled:cursor-not-allowed hover:shadow-lg"
            >
              Next
              <ChevronRight className="h-4 w-4" />
            </button>
          ) : (
            <button
              onClick={submit}
              disabled={loading || !form.projectId}
              className="flex items-center gap-2 rounded-lg bg-gradient-to-r from-brand to-brand-dark px-6 py-2 text-sm font-semibold text-white shadow-md transition-all disabled:opacity-50 disabled:cursor-not-allowed hover:shadow-lg"
            >
              {loading ? 'Creating...' : 'Create Cluster'}
            </button>
          )}
        </div>
      </div>

      {/* Provisioning Progress Modal */}
      {showProvisioningProgress && provisioningClusterId && provisioningJobId && (
        <ClusterProvisioningProgress
          clusterId={provisioningClusterId}
          jobId={provisioningJobId}
          onComplete={() => {
            setShowProvisioningProgress(false);
            router.push(`/clusters/${provisioningClusterId}`);
          }}
          onClose={() => {
            setShowProvisioningProgress(false);
            router.push('/clusters');
          }}
          onFailure={(errorMessage) => {
            setShowProvisioningProgress(false);
            toast.error(errorMessage || 'Cluster provisioning failed.');
            router.push('/clusters');
          }}
        />
      )}
    </div>
  );
}


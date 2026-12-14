#!/bin/bash
# Run on each DB node when "etcd did not become healthy" fails.
# Usage: sudo ./etcd_health_diagnostics.sh [endpoint1] [endpoint2] ...
# Example: sudo ./etcd_health_diagnostics.sh 76.13.22.82 76.13.22.84
# If no args: uses 127.0.0.1 only.

set -e
NODES=("${@:-127.0.0.1}")
ENDPOINTS=""
for n in "${NODES[@]}"; do
  ENDPOINTS="${ENDPOINTS}http://${n}:2379,"
done
ENDPOINTS="${ENDPOINTS%,}"

echo "=== etcd health diagnostics (endpoints: $ENDPOINTS) ==="
echo ""

echo "=== 1. etcdctl endpoint health ==="
etcdctl --endpoints="$ENDPOINTS" endpoint health 2>&1 || true
echo ""

echo "=== 2. etcdctl endpoint status ==="
etcdctl --endpoints="$ENDPOINTS" endpoint status 2>&1 || true
echo ""

echo "=== 3. /etc/default/etcd (ETCD_LISTEN_*, ETCD_INITIAL_*) ==="
grep -E "ETCD_LISTEN_CLIENT_URLS|ETCD_LISTEN_PEER_URLS|ETCD_INITIAL_CLUSTER|ETCD_INITIAL_CLUSTER_STATE" /etc/default/etcd 2>/dev/null || echo "File not found or no matches"
echo ""

echo "=== 4. systemctl status etcd ==="
systemctl status etcd --no-pager -l 2>/dev/null || true
echo ""

echo "=== 5. Ports 2379 and 2380 on this host ==="
ss -tuln 2>/dev/null | grep -E ':2379|:2380' || netstat -tuln 2>/dev/null | grep -E ':2379|:2380' || echo "ss/netstat not found"
echo ""

echo "=== 6. Connectivity to other node(s) (port 2379) ==="
for n in "${NODES[@]}"; do
  if [ "$n" != "127.0.0.1" ]; then
    echo -n "  $n:2379 => "
    curl -s -m 3 "http://${n}:2379/health" 2>&1 | head -1 || echo "failed/timeout"
  fi
done
echo ""

echo "=== 7. Last 40 lines etcd journal ==="
journalctl -u etcd -n 40 --no-pager 2>/dev/null || echo "journalctl failed"
echo ""

echo "=== Done. Ensure 2379/2380 are open between DB nodes and ETCD_INITIAL_CLUSTER matches on both. ==="

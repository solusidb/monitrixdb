#!/bin/bash
# Run on each Patroni node (primary and replica) when health check returns 503.
# Usage: sudo ./patroni_503_diagnostics.sh [patroni_rest_port]
# Default port: 8008

set -e
REST_PORT="${1:-8008}"
PG_PORT="${2:-5432}"

echo "=== Patroni 503 diagnostics (port $REST_PORT, pg $PG_PORT) ==="
echo ""

echo "=== 1. Patroni /health (raw) ==="
curl -s -m 5 "http://127.0.0.1:${REST_PORT}/health" 2>/dev/null || echo "curl failed"
echo ""
echo ""

echo "=== 2. Patroni /master ==="
curl -s -m 5 "http://127.0.0.1:${REST_PORT}/master" 2>/dev/null || echo "curl failed"
echo ""
echo ""

echo "=== 3. systemctl status patroni ==="
systemctl status patroni --no-pager -l 2>/dev/null || true
echo ""

echo "=== 4. systemctl status etcd ==="
systemctl status etcd --no-pager -l 2>/dev/null || true
echo ""

echo "=== 5. etcd endpoint health ==="
etcdctl --endpoints=http://127.0.0.1:2379 endpoint health 2>/dev/null || echo "etcdctl failed"
echo ""

echo "=== 6. Ports 2379, 2380, ${PG_PORT}, ${REST_PORT} ==="
ss -tuln 2>/dev/null | grep -E ':(2379|2380|'"${PG_PORT}"'|'"${REST_PORT}"')[[:space:]]' || netstat -tuln 2>/dev/null | grep -E ':(2379|2380|'"${PG_PORT}"'|'"${REST_PORT}"')' || echo "ss/netstat not found"
echo ""

echo "=== 7. Last 80 lines patroni log ==="
journalctl -u patroni -n 80 --no-pager 2>/dev/null || echo "journalctl failed"
echo ""

echo "=== 8. Last 30 lines etcd log ==="
journalctl -u etcd -n 30 --no-pager 2>/dev/null || echo "journalctl failed"
echo ""

echo "=== Done. Share this output to debug 503. ==="

#!/bin/bash
# Allow FE (3000) and BE (8000) to be accessed from other devices on the network.
# Run this script, then run "sudo ./allow-network-access.sh" for firewall, then rebuild FE.

set -e
cd "$(dirname "$0")"

# Detect primary IP (first address only, no newlines)
get_ip() {
  local ip
  ip=$(ip -4 route get 8.8.8.8 2>/dev/null | grep -oP 'src \K\S+' | head -1)
  [ -n "$ip" ] && echo "$ip" && return
  ip=$(hostname -I 2>/dev/null | awk '{print $1; exit}')
  echo "$ip"
}

IP=$(get_ip | tr -d '\n\r ')
if [ -z "$IP" ]; then
  IP="YOUR_IP"
  echo "Could not detect IP. Set NEXT_PUBLIC_CONTROL_PLANE_URL=http://YOUR_IP:8000 in .env.local"
fi

# 1) Update .env.local so API calls from other devices go to this machine
if [ -n "$IP" ] && [ "$IP" != "YOUR_IP" ]; then
  echo "NEXT_PUBLIC_CONTROL_PLANE_URL=http://${IP}:8000" > .env.local
  echo "Updated .env.local: NEXT_PUBLIC_CONTROL_PLANE_URL=http://${IP}:8000"
fi

# 2) Open firewall (requires sudo)
if [ "$(id -u)" = "0" ]; then
  if command -v ufw &>/dev/null; then
    ufw allow 3000/tcp
    ufw allow 8000/tcp
    echo "Firewall: allowed 3000/tcp and 8000/tcp"
    ufw status | head -20
  else
    echo "ufw not found. If you use iptables/firewalld, allow ports 3000 and 8000."
  fi
else
  echo ""
  echo "To open firewall, run:"
  echo "  sudo ufw allow 3000/tcp && sudo ufw allow 8000/tcp"
  echo "  sudo ufw status"
  echo ""
fi

echo ""
echo "Next steps (on this machine):"
echo "  1. Rebuild FE so the new API URL is used:  npm run build"
echo "  2. Restart FE:  npm run start"
echo ""
echo "From another laptop, open:  http://${IP}:3000"
echo ""

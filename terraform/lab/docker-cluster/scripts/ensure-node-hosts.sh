#!/usr/bin/env bash
# Install a boot-time reconciler that adds every cluster node to /etc/hosts.
#
# Docker only injects --add-host entries when a container is created.  When
# NODE_COUNT grows, existing containers keep the old /etc/hosts, so the new
# node's FQDN is not resolvable on the older nodes.  This script is idempotent
# and installs:
#   /etc/ambari-cluster-hosts.list        authoritative "ip name" list
#   /usr/local/sbin/ambari-cluster-hosts  appends missing entries
#   /etc/systemd/system/ambari-cluster-hosts.service  runs it at boot
#
# Usage: ensure-node-hosts.sh <ip:name> [<ip:name> ...]
set -euo pipefail

list=/etc/ambari-cluster-hosts.list
helper=/usr/local/sbin/ambari-cluster-hosts
unit=/etc/systemd/system/ambari-cluster-hosts.service

: >"$list"
for pair in "$@"; do
  ip=${pair%%:*}
  name=${pair#*:}
  [[ -n $ip && -n $name ]] || {
    printf 'invalid host pair: %s\n' "$pair" >&2
    exit 1
  }
  printf '%s %s\n' "$ip" "$name" >>"$list"
done

install -d /usr/local/sbin

cat >"$helper" <<'EOF'
#!/bin/sh
set -eu
list=/etc/ambari-cluster-hosts.list
hosts=/etc/hosts
test -r "$list" || exit 0
while read -r ip name; do
  [ -n "$ip" ] && [ -n "$name" ] || continue
  # Match the hostname literally; do not duplicate an existing entry.
  if awk -v want="$name" '{
        for (i = 2; i <= NF; i++) if ($i == want) found = 1
      } END { exit found ? 0 : 1 }' "$hosts"; then
    continue
  fi
  printf '%s %s\n' "$ip" "$name" >>"$hosts"
done <"$list"
EOF
chmod 0755 "$helper"

cat >"$unit" <<'EOF'
[Unit]
Description=Ensure Ambari cluster host names in /etc/hosts
After=local-fs.target
Before=ambari-agent.service

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/ambari-cluster-hosts
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable ambari-cluster-hosts.service >/dev/null
systemctl start ambari-cluster-hosts.service

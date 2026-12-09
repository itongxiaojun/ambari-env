#!/usr/bin/env bash
# Agent 配置与启动（对应归档 playbook：install_ambari.yml → ambari-agent role
# 与 configure_ambari.yml 的注册部分）。CA 证书与 AMBARI_PASSPHRASE 由
# cluster-init.sh 在调用本脚本前写入，这里只做 ini 配置与启动。
set -euo pipefail

controller_fqdn=$1
ini=/etc/ambari-agent/conf/ambari-agent.ini

log() { printf '[ambari-agent] %s\n' "$*"; }
die() {
  printf '[ambari-agent] error: %s\n' "$*" >&2
  exit 1
}

[[ -f $ini ]] || die "缺少 $ini"
[[ -s /var/lib/ambari-agent/keys/ca.crt ]] || die "缺少 agent CA 证书"
[[ -s /var/lib/ambari-agent/ambari-env.sh ]] || die "缺少 agent enrollment passphrase"

sed -i "s|^hostname=.*|hostname=${controller_fqdn}|" "$ini"
sed -i "s|^run_as_user=.*|run_as_user=root|" "$ini"
grep -qE "^hostname=${controller_fqdn}$" "$ini" || die "写入 hostname 失败"

systemctl enable ambari-agent >/dev/null 2>&1
systemctl restart ambari-agent
for ((i = 1; i <= 30; i++)); do
  if systemctl is-active --quiet ambari-agent; then
    log "agent 已启动，指向 ${controller_fqdn}"
    exit 0
  fi
  sleep 2
done
systemctl status ambari-agent --no-pager -l 2>/dev/null | tail -20 || true
die "ambari-agent 未能启动"

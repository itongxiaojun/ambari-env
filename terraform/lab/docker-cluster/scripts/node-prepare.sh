#!/usr/bin/env bash
# 节点准备（对应归档 playbook：prepare_nodes.yml → common/database role）。
# 在节点容器内执行：写两个 .repo、装 OS 基线与 Ambari 包、设置内核/资源限制、
# 预装可选组件，并断言软件来源只有 Nexus 的两个仓库。
set -euo pipefail

ambari_repo=$1
bigtop_repo=$2
components=$3
role=$4

log() { printf '[node-prepare] %s\n' "$*"; }

# 1) 仓库：内容直接取自 Nexus raw 的 .repo 文件
curl -fsSL --retry 3 --max-time 30 "$ambari_repo" -o "/etc/yum.repos.d/${ambari_repo##*/}"
curl -fsSL --retry 3 --max-time 30 "$bigtop_repo" -o "/etc/yum.repos.d/${bigtop_repo##*/}"

# 2) OS 基线（Ambari 3.1.0 要求 Python 3.9+；组件要求 JDK 17；
#    ambari-agent 启动脚本依赖 diff）
dnf -y install python39 java-17-openjdk-headless diffutils mariadb-java-client >/dev/null

# BIGTOP Hive copies the connector from /usr/share/java, while EL8 can
# install it under /usr/lib/java.
jdbc_jar=/usr/share/java/mariadb-java-client.jar
if [[ ! -r "$jdbc_jar" && -r /usr/lib/java/mariadb-java-client.jar ]]; then
  install -d "$(dirname "$jdbc_jar")"
  ln -sfn /usr/lib/java/mariadb-java-client.jar "$jdbc_jar"
fi
if [[ ! -r "$jdbc_jar" ]]; then
  printf 'MariaDB JDBC connector is missing: %s\n' "$jdbc_jar" >&2
  exit 1
fi

# 3) 内核与资源限制（prepare_nodes: common role）
sysctl -q -w vm.max_map_count=2000000 fs.file-max=6553600
cat >/etc/security/limits.d/99-ambari.conf <<'EOF'
* soft nofile 655350
* hard nofile 655350
* soft nproc 655350
* hard nproc 655350
* soft memlock 5242880
* hard memlock 5242880
EOF

# 4) Ambari 包：所有节点都装 agent（playbook 的 ambari-agent role 覆盖全集群），
#    controller 另装 server 与 PostgreSQL JDBC 驱动。
dnf -y install ambari-agent >/dev/null
if [[ $role == controller ]]; then
  dnf -y install ambari-server postgresql-jdbc >/dev/null
fi

# ambari-agent 的启动脚本假定 ambari-sudo.sh 在 PATH 上（正常安装应在 /usr/sbin）。
if [[ ! -e /usr/sbin/ambari-sudo.sh ]]; then
  ln -s /var/lib/ambari-agent/ambari-sudo.sh /usr/sbin/ambari-sudo.sh
fi

# 5) 可选组件（Bigtop RPM，来自 bigtop330）
if [[ -n $components ]]; then
  # shellcheck disable=SC2086
  dnf -y install $components >/dev/null
fi

# 6) 断言：包来源只有两个 Nexus 仓库，且没有镜像内 file:// 仓库
# 注意：不要写成 `dnf ... | grep -q`——pipefail 下 grep -q 提前退出会让 dnf 收到
# SIGPIPE（141），导致断言“假失败”。
repolist=$(dnf repolist --enabled)
grep -qE '^ambari310' <<<"$repolist" || {
  echo "ambari310 仓库不可用" >&2
  exit 1
}
grep -qE '^bigtop330' <<<"$repolist" || {
  echo "bigtop330 仓库不可用" >&2
  exit 1
}
if grep -rqs 'file:///opt/ambari' /etc/yum.repos.d/; then
  echo "节点上仍存在镜像内本地仓库（file:///opt/ambari）" >&2
  exit 1
fi
rpm -q ambari-agent >/dev/null

log "ready: $(rpm -q ambari-agent)${role:+ }$([[ $role == controller ]] && rpm -q ambari-server || true)"

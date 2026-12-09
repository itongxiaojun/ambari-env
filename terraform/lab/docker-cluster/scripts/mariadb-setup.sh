#!/usr/bin/env bash
# 为 Hive 与 Ranger 准备本地 MariaDB（栈默认走 MySQL/MariaDB）。
# 在 controller 容器内执行：装服务、启动、建 DBA 与 Hive 账号（Ranger 自己建库建用户）。
set -euo pipefail

log() { printf '[mariadb] %s\n' "$*"; }

dnf -y install mariadb-server mariadb >/dev/null

systemctl enable --now mariadb >/dev/null 2>&1
for ((i = 1; i <= 30; i++)); do
  mysqladmin ping --silent 2>/dev/null && break
  sleep 2
done
mysqladmin ping --silent 2>/dev/null || {
  echo "MariaDB 未就绪" >&2
  exit 1
}

mysql --protocol=socket -uroot <<'SQL'
CREATE USER IF NOT EXISTS 'dba'@'%' IDENTIFIED BY 'dba';
GRANT ALL PRIVILEGES ON *.* TO 'dba'@'%' WITH GRANT OPTION;
CREATE USER IF NOT EXISTS 'hive'@'%' IDENTIFIED BY 'hive';
GRANT ALL PRIVILEGES ON *.* TO 'hive'@'%' WITH GRANT OPTION;
CREATE USER IF NOT EXISTS 'rangeradmin'@'%' IDENTIFIED BY 'rangeradmin';
GRANT ALL PRIVILEGES ON *.* TO 'rangeradmin'@'%' WITH GRANT OPTION;
CREATE DATABASE IF NOT EXISTS hive;
FLUSH PRIVILEGES;
SQL

log "MariaDB 就绪：dba/hive/rangeradmin 账号已创建，hive 库已建"

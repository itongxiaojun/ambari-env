#!/usr/bin/env bash
# 安装并启动 Ambari Server（对应归档 playbook：install_ambari.yml → ambari-server role）。
# 在 controller 容器内执行：PostgreSQL 初始化、库/角色/schema、DDL、ambari-server setup、启动。
set -euo pipefail

db_password=$1
schema=ambari

log() { printf '[ambari-server] %s\n' "$*"; }
die() {
  printf '[ambari-server] error: %s\n' "$*" >&2
  exit 1
}

# 1) PostgreSQL：初始化数据目录并启动
if [[ ! -f /var/lib/pgsql/data/PG_VERSION ]]; then
  postgresql-setup --initdb >/dev/null
fi
systemctl enable --now postgresql >/dev/null 2>&1
for ((i = 1; i <= 30; i++)); do
  pg_isready -q && break
  sleep 2
done
pg_isready -q || die "PostgreSQL 未就绪"

# 2) 允许 ambari 通过 TCP + 密码登录（Rocky 默认 pg_hba 用 ident）
hba=/var/lib/pgsql/data/pg_hba.conf
sed -i -E 's/^(host[[:space:]]+all[[:space:]]+all[[:space:]]+(127\.0\.0\.1\/32|::1\/128)[[:space:]]+)ident/\1md5/' "$hba"
grep -qE '^host[[:space:]]+all[[:space:]]+all[[:space:]]+127\.0\.0\.1/32[[:space:]]+md5' "$hba" ||
  printf 'host all all 127.0.0.1/32 md5\n' >>"$hba"
systemctl reload postgresql

# 3) 角色、数据库与 schema（幂等；schema 默认与 database name 相同）
role_exists=$(runuser -u postgres -- psql -tAc "SELECT 1 FROM pg_roles WHERE rolname='ambari'")
if [[ $role_exists != 1 ]]; then
  runuser -u postgres -- psql -v ON_ERROR_STOP=1 >/dev/null <<SQL
\set pw '$db_password'
CREATE ROLE ambari LOGIN SUPERUSER PASSWORD :'pw';
SQL
fi
db_exists=$(runuser -u postgres -- psql -tAc "SELECT 1 FROM pg_database WHERE datname='ambari'")
if [[ $db_exists != 1 ]]; then
  runuser -u postgres -- createdb -O ambari ambari
fi
runuser -u postgres -- psql -d ambari -v ON_ERROR_STOP=1 -q \
  -c "CREATE SCHEMA IF NOT EXISTS ${schema} AUTHORIZATION ambari" >/dev/null

# Ranger 用同一个 PostgreSQL：给 postgres 角色设置密码，供 Ranger setup 建库
runuser -u postgres -- psql -v ON_ERROR_STOP=1 -q \
  -c "ALTER USER postgres PASSWORD 'postgres'" >/dev/null

# 4) Ambari schema（判定与 playbook 一致：clusters 表存在即视为已初始化）
initialized=$(runuser -u postgres -- psql -tAc "SELECT to_regclass('${schema}.clusters') IS NOT NULL" -d ambari)
if [[ $initialized != t ]]; then
  PGOPTIONS="-c search_path=${schema}" PGPASSWORD=$db_password psql -h 127.0.0.1 -U ambari -d ambari \
    -v ON_ERROR_STOP=1 -q -f /var/lib/ambari-server/resources/Ambari-DDL-Postgres-CREATE.sql >/dev/null
  log "已初始化 Ambari schema（${schema}）"
fi

# 5) JDK 17（playbook 要求；节点上同时存在 JDK 8，必须显式选择 17）
java_home=$(ls -d /usr/lib/jvm/java-17-*/ 2>/dev/null | head -1 || true)
java_home=${java_home%/}
[[ -n $java_home && -x $java_home/bin/java ]] || die "未找到 JDK 17（/usr/lib/jvm/java-17-*）"
"$java_home/bin/java" -version 2>&1 | grep -q 'version "17' || die "JDK 17 校验失败"

# 6) ambari-server setup（用参数指纹做幂等标记；失败时打印日志而不是静默退出）
marker=/var/lib/ambari-server/.bootstrap-fingerprint
fingerprint=$(printf 'postgres|%s|%s|%s' "$db_password" "$java_home" "$schema" | sha256sum | cut -d' ' -f1)
setup_log=/var/log/ambari-server-setup.log
if [[ ! -f $marker || $(cat "$marker") != "$fingerprint" ]]; then
  systemctl stop ambari-server >/dev/null 2>&1 || true
  if ! timeout 600 ambari-server setup --jdbc-db=postgres \
    --jdbc-driver=/usr/share/java/postgresql-jdbc.jar >"$setup_log" 2>&1; then
    tail -30 "$setup_log" >&2
    die "ambari-server setup（JDBC）失败"
  fi
  if ! timeout 600 ambari-server setup --silent \
    --ambari-java-home="$java_home" --stack-java-home="$java_home" \
    --database=postgres --databasehost=127.0.0.1 --databaseport=5432 \
    --databasename=ambari --databaseusername=ambari --databasepassword="$db_password" \
    --postgresschema="$schema" >>"$setup_log" 2>&1; then
    tail -40 "$setup_log" >&2
    die "ambari-server setup 失败"
  fi
  printf '%s\n' "$fingerprint" >"$marker"
  log "ambari-server setup 完成（java=${java_home}, schema=${schema}）"
fi

# 7) 启动并等待 API 可用
systemctl enable ambari-server >/dev/null 2>&1
systemctl restart ambari-server
for ((i = 1; i <= 60; i++)); do
  if curl -fsS -u admin:admin http://127.0.0.1:8080/api/v1/stacks >/dev/null 2>&1; then
    log "Ambari Server 就绪（admin/admin）"
    exit 0
  fi
  sleep 5
done
tail -30 /var/log/ambari-server/ambari-server.log 2>/dev/null || true
die "Ambari Server 未在预期时间内就绪"

#!/usr/bin/env bash
# 集群启动入口，由 terraform_data 的 local-exec 调用。
#
#   SSH_TARGET=... AMBARI_REPO=... BIGTOP_REPO=... NODE_IMAGE=... NODE_COUNT=... \
#   bash cluster-init.sh up|down
#
# 本地只做编排：所有容器操作都在 SSH 目标主机上执行；节点内的安装/配置由
# scripts/ 下的分阶段脚本完成（对应归档 playbook 的 prepare_nodes /
# install_ambari / configure_ambari / apply_blueprint）。可重复执行，
# 已存在的网络、容器、Ambari 仓库版本、蓝图与集群都会复用。
set -euo pipefail

action=${1:-up}
: "${SSH_TARGET:?SSH_TARGET is required}"
: "${AMBARI_REPO:?AMBARI_REPO is required}"
: "${BIGTOP_REPO:?BIGTOP_REPO is required}"
: "${NODE_IMAGE:?NODE_IMAGE is required}"
: "${NODE_COUNT:?NODE_COUNT is required}"

cluster=${CLUSTER_NAME:-ambari-cluster}
subnet=${CLUSTER_SUBNET:-192.168.48.0/24}
domain=${CLUSTER_DOMAIN:-${cluster}.local}
port=${AMBARI_PORT:-28080}
db_password=${AMBARI_DB_PASSWORD:-ambari}
components=${COMPONENTS:-}

here=$(cd "$(dirname "$0")" && pwd)
ssh=(ssh -o BatchMode=yes -o ConnectTimeout=10 "$SSH_TARGET")
network="${cluster}-net"

log() { printf '[cluster] %s\n' "$*"; }
die() {
  printf '[cluster] error: %s\n' "$*" >&2
  exit 1
}

container_name() { printf '%s-node%s' "$cluster" "$1"; }
node_fqdn() { printf 'node%s.%s' "$1" "$domain"; }
node_ip() { printf '%s.%s' "${subnet%.0/24}" "$(($1 + 2))"; }

remote() { "${ssh[@]}" "$@"; }

# 在容器里执行仓库内的脚本：脚本经 stdin 送进 bash，参数按需透传。
run_in_node() {
  local container=$1 script=$2
  shift 2
  local args="" arg
  for arg in "$@"; do args+="$(printf '%q ' "$arg")"; done
  remote "docker exec -i ${container} bash -s -- ${args}" <"${here}/${script}"
}

wait_systemd() {
  local container=$1 attempt state
  # 容器内 systemd 首次启动可能超过 1 分钟（宿主机负载高时更慢），给到 600s。
  for ((attempt = 1; attempt <= 300; attempt++)); do
    state=$(remote "docker exec ${container} systemctl is-system-running 2>/dev/null" || true)
    case $state in
    running | degraded) return 0 ;;
    esac
    sleep 2
  done
  die "${container} 的 systemd 未就绪（最后状态：${state:-unknown}）"
}

create_network() {
  if remote "docker network inspect ${network} >/dev/null 2>&1"; then
    local current
    current=$(remote "docker network inspect ${network} --format '{{(index .IPAM.Config 0).Subnet}}'")
    [[ $current == "$subnet" ]] || die "网络 ${network} 已存在但子网是 ${current}，期望 ${subnet}"
  else
    remote "docker network create --driver bridge --subnet ${subnet} ${network} >/dev/null"
    log "创建网络 ${network} (${subnet})"
  fi
}

create_nodes() {
  remote "docker image inspect $(printf '%q' "$NODE_IMAGE") >/dev/null 2>&1 || docker pull $(printf '%q' "$NODE_IMAGE")"

  # 所有节点 IP 在建容器前就确定，每台容器都能拿到完整 /etc/hosts。
  local host_args="" i
  for ((i = 1; i <= NODE_COUNT; i++)); do
    host_args+=" --add-host $(node_fqdn "$i"):$(node_ip "$i") --add-host node${i}:$(node_ip "$i")"
  done

  for ((i = 1; i <= NODE_COUNT; i++)); do
    local name ip extra=""
    name=$(container_name "$i")
    ip=$(node_ip "$i")
    if [[ $i -eq 1 ]]; then
      extra=" -p ${port}:8080"
      local mapping
      for mapping in ${EXTRA_PORTS:-}; do
        extra+=" -p ${mapping}"
      done
    fi
    # HA 时第二个 master 上也有 ResourceManager，单独映射一个宿主端口便于访问 active RM
    if [[ ${HA_ENABLED:-false} == "true" && $i -eq 2 ]]; then
      extra+=" -p ${HA_RM2_PORT:-28078}:8088"
    fi
    if remote "docker container inspect ${name} >/dev/null 2>&1"; then
      local existing
      existing=$(remote "docker inspect --format '{{.Config.Image}}' ${name}")
      [[ $existing == "$NODE_IMAGE" ]] || die "容器 ${name} 已存在但镜像是 ${existing}，请先删除或换集群名"
      [[ $(remote "docker inspect --format '{{.State.Running}}' ${name}") == true ]] ||
        remote "docker start ${name} >/dev/null"
    else
      # --entrypoint '' 清空镜像 entrypoint，CMD 用 /sbin/init 让 systemd 成为 PID 1。
      remote "docker run -d --name ${name} --hostname node${i} --domainname ${domain} \
        --network ${network} --ip ${ip} --network-alias node${i} \
        ${host_args}${extra} --privileged --restart unless-stopped \
        --entrypoint '' $(printf '%q' "$NODE_IMAGE") /sbin/init >/dev/null"
      log "创建节点 ${name} (${ip}, $(node_fqdn "$i"))"
    fi
    wait_systemd "$name"
  done
}

# Existing containers keep the --add-host set they were created with.  When
# NODE_COUNT grows, Docker's per-container /etc/hosts is therefore incomplete
# on the older nodes.  Install an idempotent boot-time reconciler (and run it
# now) so every node can resolve every other node's FQDN.  This must happen on
# each `up`: Docker regenerates /etc/hosts from --add-host on container restart.
sync_node_hosts() {
  local i entries=() name
  for ((i = 1; i <= NODE_COUNT; i++)); do
    entries+=("$(node_ip "$i"):$(node_fqdn "$i")")
    entries+=("$(node_ip "$i"):node${i}")
  done
  for ((i = 1; i <= NODE_COUNT; i++)); do
    name=$(container_name "$i")
    run_in_node "$name" scripts/ensure-node-hosts.sh "${entries[@]}"
  done
  log "已同步 ${NODE_COUNT} 台节点的 /etc/hosts 主机名映射"
}

prepare_nodes() {
  local i role
  for ((i = 1; i <= NODE_COUNT; i++)); do
    role=agent
    [[ $i -eq 1 ]] && role=controller
    log "准备节点 $(container_name "$i")（${role}）"
    run_in_node "$(container_name "$i")" scripts/node-prepare.sh \
      "$AMBARI_REPO" "$BIGTOP_REPO" "$components" "$role"
  done
}

install_server() {
  log "安装并启动 Ambari Server（$(container_name 1)）"
  run_in_node "$(container_name 1)" scripts/ambari-server.sh "$db_password"
}

enroll_agents() {
  local controller ca passphrase i
  controller=$(container_name 1)
  ca=$(remote "docker exec ${controller} cat /var/lib/ambari-server/keys/ca.crt")
  passphrase=$(remote "docker exec ${controller} sh -c \"grep -oE 'AMBARI_PASSPHRASE=[0-9a-f]{32,}' /var/lib/ambari-server/ambari-env.sh | tail -1 | cut -d= -f2\"")
  [[ -n $ca && -n $passphrase ]] || die "无法从 Ambari Server 读取 CA 或 enrollment passphrase"

  for ((i = 1; i <= NODE_COUNT; i++)); do
    local name
    name=$(container_name "$i")
    # 入网材料先落盘，再启动 agent（agent 启动时读取 CA 与 passphrase）。
    printf '%s\n' "$ca" |
      remote "docker exec -i ${name} sh -c 'umask 077; mkdir -p /var/lib/ambari-agent/keys; cat > /var/lib/ambari-agent/keys/ca.crt'"
    printf 'AMBARI_PASSPHRASE=%s\n' "$passphrase" |
      remote "docker exec -i ${name} sh -c 'umask 077; cat > /var/lib/ambari-agent/ambari-env.sh'"
    run_in_node "$name" scripts/ambari-agent.sh "$(node_fqdn 1)"
  done
}

wait_agents() {
  local attempt body count
  for ((attempt = 1; attempt <= 60; attempt++)); do
    body=$(remote "curl -s -u admin:admin http://127.0.0.1:${port}/api/v1/hosts" || true)
    count=$(printf '%s' "$body" | grep -o '"host_name"' | wc -l | tr -d ' ')
    if [[ ${count:-0} -ge $NODE_COUNT ]]; then
      log "Agent 已全部注册（${count}）"
      return 0
    fi
    sleep 5
  done
  die "等待 Agent 注册超时（已注册 ${count:-0}/${NODE_COUNT}）"
}

deploy_cluster() {
  local fqdns="" i
  local mode=${1:-deploy}
  log "部署集群与服务（等价 apply_blueprint）"
  for ((i = 1; i <= NODE_COUNT; i++)); do
    fqdns+="$(node_fqdn "$i"),"
  done
  fqdns=${fqdns%,}
  # 仓库版本用 Nexus 的目录地址（.repo 去掉后缀再补 /）。
  remote "python3 - $(printf '%q' "http://127.0.0.1:${port}") $(printf '%q' "$cluster") \
    $(printf '%q' "$fqdns") $(printf '%q' "${AMBARI_REPO%.repo}/") $(printf '%q' "${BIGTOP_REPO%.repo}/") \
    $(printf '%q' "${HA_ENABLED:-false}") $(printf '%q' "$mode")" \
    <"${here}/scripts/ambari-cluster.py"
}

verify() {
  local attempt body count
  for ((attempt = 1; attempt <= 60; attempt++)); do
    body=$(remote "curl -s -u admin:admin http://127.0.0.1:${port}/api/v1/hosts" || true)
    count=$(printf '%s' "$body" | grep -o '"host_name"' | wc -l | tr -d ' ')
    if [[ ${count:-0} -ge $NODE_COUNT ]]; then
      log "已注册主机（${count}）："
      printf '%s' "$body" | grep -oE '"host_name" *: *"[^"]+"' | sed 's/^/  /'
      return 0
    fi
    sleep 5
  done
  die "等待 Agent 注册超时（已注册 ${count:-0}/${NODE_COUNT}）；查看 docker logs ${cluster}-node2"
}

case $action in
up)
  command -v ssh >/dev/null 2>&1 || die "本地没有 ssh"
  remote "command -v docker >/dev/null 2>&1" || die "目标主机没有 docker"
  create_network
  create_nodes
  sync_node_hosts
  prepare_nodes
  install_server
  enroll_agents
  wait_agents
  deploy_cluster
  verify
  log "完成：http://<docker-host>:${port}/  (admin/admin)"
  ;;
recover-hive)
  for ((i = 1; i <= NODE_COUNT; i++)); do
    remote "docker exec $(container_name "$i") sh -ec '
      target=/usr/share/java/mariadb-java-client.jar
      if ! test -r "\$target"; then
        test -r /usr/lib/java/mariadb-java-client.jar
        install -d /usr/share/java
        ln -sfn /usr/lib/java/mariadb-java-client.jar "\$target"
      fi
      test -r "\$target"
      if ! test -x /usr/lib/jvm/jre-1.8.0-openjdk/bin/java; then
        dnf -y install java-1.8.0-openjdk-headless
      fi
    '"
  done
  remote "docker exec $(container_name 1) sh -ec '
    ranger_ews=/usr/bigtop/current/ranger-admin/ews
    if test -d "\$ranger_ews"; then
      install -d -o ranger -g hadoop -m 0755 "\$ranger_ews/logs"
      rm -f \"\$ranger_ews/webapp/WEB-INF/classes/conf/ranger-admin-env-terraform.sh\"
      # Register Jackson for the Jersey bootstrap API.
      sed -i \"s|org.apache.ranger.rest,org.apache.ranger.common,xa.rest</param-value>|org.apache.ranger.rest,org.apache.ranger.common,xa.rest,org.codehaus.jackson.jaxrs</param-value>|\" \
        \"\$ranger_ews/webapp/WEB-INF/web.xml\"
    fi
  '"
  deploy_cluster recover-hive
  ;;

down)
  for ((i = 1; i <= NODE_COUNT; i++)); do
    name=$(container_name "$i")
    if remote "docker container inspect ${name} >/dev/null 2>&1"; then
      remote "docker rm -f ${name} >/dev/null"
      log "删除节点 ${name}"
    fi
  done
  if remote "docker network inspect ${network} >/dev/null 2>&1"; then
    remote "docker network rm ${network} >/dev/null 2>&1 || true"
    log "删除网络 ${network}"
  fi
  ;;
*)
  die "未知动作：${action}"
  ;;
esac

#!/usr/bin/env bash
# 对已有集群手动收敛：先断言节点容器存在，再执行幂等的 cluster-init.sh up。
# 变量与 up 相同：SSH_TARGET、AMBARI_REPO、BIGTOP_REPO、NODE_IMAGE、NODE_COUNT，
# 以及可选的 CLUSTER_NAME/CLUSTER_SUBNET/CLUSTER_DOMAIN/AMBARI_PORT/HA_ENABLED/EXTRA_PORTS。
set -euo pipefail

: "${SSH_TARGET:?SSH_TARGET is required}"
: "${NODE_COUNT:?NODE_COUNT is required}"

here=$(cd "$(dirname "$0")" && pwd)
cluster=${CLUSTER_NAME:-ambari-cluster}
ssh=(ssh -o BatchMode=yes -o ConnectTimeout=10 "$SSH_TARGET")

for ((i = 1; i <= NODE_COUNT; i++)); do
  "${ssh[@]}" "docker container inspect ${cluster}-node${i} >/dev/null 2>&1" ||
    {
      printf '[converge] 节点 %s-node%s 不存在；先执行 up\n' "$cluster" "$i" >&2
      exit 1
    }
done

exec bash "${here}/cluster-init.sh" up

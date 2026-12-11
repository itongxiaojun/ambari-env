# Ambari 运维检查（fireflyer-0003 / 192.168.100.103）

本目录存放对构建主机 `fireflyer-0003`（`192.168.100.103`）上 Ambari 集群的**只读**巡检脚本。
所有命令都不会重启/变更服务；带 🔴 标记的才是写操作。

当前该主机上的 Ambari 实例（`docker ps` 实测）：

| 容器 | UI/API | 集群 |
| --- | --- | --- |
| `ambari-community330-latest-*-controller-1` | <http://192.168.100.103:28082/> | `community330_latest` |
| `ambari-community-cluster-*-controller-1` | <http://192.168.100.103:28080/> | `community_cluster` |
| `redoop_test-*-node1` | <http://192.168.100.103:18082/> | 仅 ambari-server，无集群 |

> 8089 的 `bigtop-jenkins` 也是 `->8080` 映射，但不是 Ambari，脚本会自动排除。

## 1. 一键体检（推荐）

```bash
# 在本地跑：脚本自己 ssh 到 fireflyer@192.168.100.103
./scripts/ops/ambari-check.sh

# 机器可读（stdout 只有 JSON，进度信息在 stderr）
./scripts/ops/ambari-check.sh --json > /tmp/ambari.json
jq '.verdict, .clusters[] | {cluster, critical: .alerts.critical}' /tmp/ambari.json

# 只看某个集群
./scripts/ops/ambari-check.sh --cluster community330_latest
```

退出码：`0` 全绿、`1` 有告警（CRITICAL 告警 / 磁盘 >85% / 请求执行中）、`2` 有失败（容器、进程、API、服务、agent 异常）。

也可以把脚本拷到主机上直接跑：

```bash
scp scripts/ops/ambari-check.sh fireflyer@192.168.100.103:/tmp/
ssh fireflyer@192.168.100.103 'bash /tmp/ambari-check.sh --local'
```

## 2. 登录与基础检查

```bash
# 免密（本机 ~/.ssh/config 里还有别名 fireflyer-0003）
ssh fireflyer@192.168.100.103
ssh fireflyer-0003

# 外网：ssh config 里的 tssh 走 cloudflared 隧道到 103:22
ssh tssh
```

登上去之后：

```bash
hostname; uptime; free -g; df -h /

# ambari 相关容器（controller = 跑 ambari-server 的那台）
docker ps --format '{{.Names}}\t{{.Status}}\t{{.Ports}}' | grep -i ambari

# 裸机安装时用这些：
# systemctl status ambari-server ambari-agent
# ambari-server status
```

## 3. 单实例检查（容器内）

```bash
CTRL=ambari-community330-latest-85d4dadb-controller-1

# ambari-server 进程
docker exec "$CTRL" ambari-server status

# 所有节点的 agent
for c in $(docker ps --format '{{.Names}}' | grep ambari-community330-latest); do
  printf '%-52s ' "$c"; docker exec "$c" bash -lc 'ambari-agent status 2>&1 | grep -E "ambari-agent (running|currently not running)"'
done

# API 鉴权（容器内 8080，不依赖端口映射）
docker exec "$CTRL" curl -s -u admin:admin http://127.0.0.1:8080/api/v1/clusters | head -c 300
```

从本机直连（同一内网，实测可达）：

```bash
curl -s -u admin:admin http://192.168.100.103:28082/api/v1/clusters
```

## 4. 集群状态（Ambari REST API + jq）

```bash
C=community330_latest
B=http://192.168.100.103:28082/api/v1/clusters/$C

# 服务状态
curl -s -u admin:admin "$B/services?fields=ServiceInfo/service_name,ServiceInfo/state&page_size=1000" \
  | jq -r '.items[] | "\(.ServiceInfo.service_name)\t\(.ServiceInfo.state)"' | column -t

# 未 STARTED 的服务
curl -s -u admin:admin "$B/services?fields=ServiceInfo/service_name,ServiceInfo/state&page_size=1000" \
  | jq -r '.items[] | select(.ServiceInfo.state != "STARTED") | "\(.ServiceInfo.service_name)=\(.ServiceInfo.state)"'

# 主机健康
curl -s -u admin:admin "$B/hosts?fields=Hosts/host_name,Hosts/host_state&page_size=1000" \
  | jq -r '.items[] | "\(.Hosts.host_name)\t\(.Hosts.host_state)"'

# 告警统计 + CRITICAL 明细
curl -s -u admin:admin "$B/alerts?fields=Alert/state&page_size=1000" \
  | jq -r '.items | group_by(.Alert.state)[] | "\(.[0].Alert.state)=\(length)"'
curl -s -u admin:admin "$B/alerts?fields=Alert/label,Alert/service_name,Alert/text&Alert/state=CRITICAL&page_size=1000" \
  | jq -r '.items[] | "\(.Alert.label) [\(.Alert.service_name)] \(.Alert.text)"'

# 执行中的请求（有请求时服务状态可能是过渡态，不要急着判定故障）
curl -s -u admin:admin "$B/requests?fields=Requests/id,Requests/request_status,Requests/request_context&page_size=1000" \
  | jq -r '.items[] | select(.Requests.request_status=="IN_PROGRESS" or .Requests.request_status=="PENDING")
           | "\(.Requests.id)\t\(.Requests.request_status)\t\(.Requests.request_context)"'

# 某个请求的明细
curl -s -u admin:admin "$B/requests/40/tasks?fields=Tasks/host_name,Tasks/role,Tasks/command,Tasks/status&page_size=1000" \
  | jq -r '.items[] | "\(.Tasks.host_name)\t\(.Tasks.role)\t\(.Tasks.command)\t\(.Tasks.status)"'
```

> 请求接口的属性名是 `request_status`（不是 `status`），用错会返回 400。

## 5. 日志

本镜像（`jialiangcai/ambari-community`）里 logback 输出到 stdout，**实际文件是 `ambari-server.out`**，没有 `ambari-server.log`：

```bash
CTRL=ambari-community330-latest-85d4dadb-controller-1
docker exec "$CTRL" ls -lh /var/log/ambari-server/
docker exec "$CTRL" tail -100 /var/log/ambari-server/ambari-server.out
docker exec "$CTRL" grep -iE 'ERROR|Exception' /var/log/ambari-server/ambari-server.out | tail -20

# agent 侧
docker exec "$CTRL" tail -100 /var/log/ambari-agent/ambari-agent.log
```

## 6. 🔴 重启（会影响集群管理面，先确认没有执行中的请求）

```bash
CTRL=ambari-community330-latest-85d4dadb-controller-1
docker exec "$CTRL" ambari-server restart

# 等 API 恢复
for i in $(seq 1 30); do
  code=$(curl -s -o /dev/null -w '%{http_code}' -u admin:admin http://192.168.100.103:28082/api/v1/clusters)
  echo "api=$code"; [ "$code" = 200 ] && break; sleep 5
done

# agent 重启（部署在节点容器内）
docker exec <node-container> ambari-agent restart
```

## 7. 排查顺序

1. `ambari-server status` / API 是否 200 —— 管理面是否活着
2. 有无 `IN_PROGRESS` 请求 —— 过渡态 vs 真故障
3. 主机是否 `HEALTHY`、agent 是否在跑 —— 心跳丢失先看 agent 和网络
4. 服务 `STARTED` 情况 + `CRITICAL` 告警明细
5. 日志 `ambari-server.out` 中最近的 ERROR/Exception
6. 磁盘：`df -h /`，以及 `ambari-server.out` 是否过大（会一路涨到几十 GB）

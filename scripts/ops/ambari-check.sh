#!/usr/bin/env bash
# =============================================================================
# ambari-check.sh — 对 fireflyer-0003 (192.168.100.103) 上的 Ambari 做只读体检
#
# 在本地（macOS/任意有 ssh 的机器）直接运行即可，脚本会自己 ssh 到目标主机执行：
#     ./scripts/ops/ambari-check.sh
#
# 检查内容（全部只读，不会重启/变更任何服务）：
#   1. 主机：hostname / uptime / load / 内存 / 根盘使用率
#   2. 发现：所有映射 8080 端口的容器，逐个验证是否真跑着 ambari-server
#   3. 服务：ambari-server 进程、API 鉴权（HTTP 200）、UI 端口映射
#   4. 集群：服务状态、主机健康、告警（CRITICAL/WARNING 明细）、进行中的请求
#   5. Agent：按 compose 项目分组检查各节点的 ambari-agent
#
# 用法：
#   ./scripts/ops/ambari-check.sh                 # ssh 到默认主机体检
#   ./scripts/ops/ambari-check.sh --json          # 机器可读输出（jq 可解析）
#   ./scripts/ops/ambari-check.sh --cluster community330_latest
#   ./scripts/ops/ambari-check.sh --local         # 已经在目标主机上时，本地直跑
#   ./scripts/ops/ambari-check.sh --help
#
# 环境变量：
#   AMBARI_SSH_HOST   ssh 目标，默认 fireflyer@192.168.100.103
#   AMBARI_USER       Ambari API 用户，默认 admin
#   AMBARI_PASS       Ambari API 密码，默认 admin
#   API_TIMEOUT       curl 超时秒数，默认 10
#   NO_COLOR          非空则关闭颜色（ssh 非交互时本来也无颜色）
#
# 退出码：0=全部正常；1=有告警；2=有失败（容器/进程/API/服务/agent 异常）
# =============================================================================
set -uo pipefail
export LC_ALL=C

AMBARI_SSH_HOST="${AMBARI_SSH_HOST:-fireflyer@192.168.100.103}"
AMBARI_USER="${AMBARI_USER:-admin}"
AMBARI_PASS="${AMBARI_PASS:-admin}"
API_TIMEOUT="${API_TIMEOUT:-10}"

usage() {
  sed -n '2,30p' "$0" | sed 's/^# \{0,1\}//'
}

# -----------------------------------------------------------------------------
# 本地模式：把脚本自身通过 ssh 送到目标主机执行（不进交互 shell、不落盘）
# -----------------------------------------------------------------------------
if [ "${AMBARI_ON_HOST:-0}" != "1" ] && [ "${1:-}" != "--local" ]; then
  case "${1:-}" in
    -h | --help) usage; exit 0 ;;
  esac
  if [ ! -r "$0" ]; then
    echo "无法读取脚本自身（$0），请以文件方式运行，例如 ./scripts/ops/ambari-check.sh" >&2
    exit 64
  fi
  command -v ssh >/dev/null 2>&1 || { echo "本机没有 ssh 命令" >&2; exit 64; }

  remote_args=""
  for a in "$@"; do remote_args="$remote_args $(printf '%q' "$a")"; done
  remote_cmd="AMBARI_ON_HOST=1"
  remote_cmd="$remote_cmd AMBARI_USER=$(printf '%q' "$AMBARI_USER")"
  remote_cmd="$remote_cmd AMBARI_SSH_HOST=$(printf '%q' "$AMBARI_SSH_HOST")"
  remote_cmd="$remote_cmd AMBARI_PASS=$(printf '%q' "$AMBARI_PASS")"
  remote_cmd="$remote_cmd API_TIMEOUT=$(printf '%q' "$API_TIMEOUT")"
  remote_cmd="$remote_cmd bash -s --$remote_args"

  exec ssh -o BatchMode=yes -o ConnectTimeout=8 -o ServerAliveInterval=20 \
    -o ServerAliveCountMax=3 "$AMBARI_SSH_HOST" "$remote_cmd" <"$0"
fi

[ "${1:-}" = "--local" ] && shift

# -----------------------------------------------------------------------------
# 参数
# -----------------------------------------------------------------------------
JSON=0
CLUSTER_FILTER=""
while [ $# -gt 0 ]; do
  case "$1" in
    --json) JSON=1 ;;
    --cluster) CLUSTER_FILTER="${2:-}"; shift ;;
    --cluster=*) CLUSTER_FILTER="${1#*=}" ;;
    -h | --help) usage; exit 0 ;;
    *) echo "未知参数：$1（--help 查看用法）" >&2; exit 64 ;;
  esac
  shift
done

if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
  C_OK=$'\033[32m' C_WARN=$'\033[33m' C_ERR=$'\033[31m' C_DIM=$'\033[2m' C_RST=$'\033[0m'
else
  C_OK="" C_WARN="" C_ERR="" C_DIM="" C_RST=""
fi

FAIL=0
WARN=0
TMP_CLUSTERS=$(mktemp)
TMP_SERVERS=$(mktemp)
trap 'rm -f "$TMP_CLUSTERS" "$TMP_SERVERS"' EXIT

section() { printf '\n%s== %s ==%s\n' "$C_DIM" "$1" "$C_RST"; }
ok()      { printf '  %s✓%s %s\n' "$C_OK" "$C_RST" "$*"; }
warn()    { WARN=$((WARN + 1)); printf '  %s!%s %s\n' "$C_WARN" "$C_RST" "$*"; }
fail()    { FAIL=$((FAIL + 1)); printf '  %s✗%s %s\n' "$C_ERR" "$C_RST" "$*"; }
info()    { printf '    %s\n' "$*"; }
dim()     { printf '  %s%s%s\n' "$C_DIM" "$*" "$C_RST"; }

command -v jq >/dev/null 2>&1 || { echo "目标主机缺少 jq，无法解析 Ambari API，请先安装 jq" >&2; exit 2; }
command -v docker >/dev/null 2>&1 || { echo "目标主机没有 docker 命令" >&2; exit 2; }

# --json 时：人类可读输出改走 stderr，stdout 只留最终 JSON（fd3 = 真 stdout）
if [ "$JSON" -eq 1 ]; then
  exec 3>&1 1>&2
fi

printf '%s\n' "================================================================================"
printf ' Ambari 体检 @ %s   %s\n' "$(hostname -f 2>/dev/null || hostname)" "$(date '+%Y-%m-%d %H:%M:%S %Z')"
printf ' ssh: %s\n' "$AMBARI_SSH_HOST"
printf '%s\n' "================================================================================"

# -----------------------------------------------------------------------------
# 1. 主机基础信息
# -----------------------------------------------------------------------------
HOSTNAME_F=$(hostname -f 2>/dev/null || hostname)
UPTIME_P=$(uptime -p 2>/dev/null | sed 's/^up //' || true)
LOADAVG=$(cut -d' ' -f1-3 /proc/loadavg 2>/dev/null || echo "n/a")
CORES=$(nproc 2>/dev/null || echo "?")
MEM=$(awk '/MemTotal/{t=$2} /MemAvailable/{a=$2} END{printf "%.1f/%.1f GiB", (t-a)/1048576, t/1048576}' /proc/meminfo 2>/dev/null || echo "n/a")
ROOT_DISK=$(df -P / 2>/dev/null | awk 'NR==2{printf "%s/%s (%s)", $3, $2, $5}')
ROOT_PCT=$(df -P / 2>/dev/null | awk 'NR==2{gsub("%","",$5); print $5+0}')

section "主机 $HOSTNAME_F"
info "uptime : $UPTIME_P"
info "load   : $LOADAVG  (${CORES} cores)"
info "内存   : $MEM"
info "磁盘 / : $ROOT_DISK"
if [ "${ROOT_PCT:-0}" -ge 90 ]; then
  fail "根分区使用率 ${ROOT_PCT}%，已接近写满"
elif [ "${ROOT_PCT:-0}" -ge 85 ]; then
  warn "根分区使用率 ${ROOT_PCT}%，建议清理（HDFS 数据 / 日志 / 无用镜像）"
else
  ok "根分区余量充足（${ROOT_PCT}%）"
fi

# -----------------------------------------------------------------------------
# 2. 发现 ambari-server：先找映射 8080 的容器，再逐个验证（Jenkins 等会被排除）
# -----------------------------------------------------------------------------
section "Ambari 实例发现"

CANDIDATES=$(docker ps --format '{{.Names}}|{{.Ports}}' 2>/dev/null | grep -F -- '->8080/tcp' || true)
SERVERS=""
while IFS='|' read -r c ports; do
  [ -z "${c:-}" ] && continue
  if docker exec "$c" bash -lc 'ambari-server status 2>&1' 2>/dev/null | grep -q 'Ambari Server running'; then
    hp=$(printf '%s' "$ports" | sed -n 's/.*:\([0-9]\{2,5\}\)->8080\/tcp.*/\1/p' | head -1)
    SERVERS="$SERVERS$c|$hp
"
  else
    dim "跳过（不是 Ambari）：$c"
  fi
done <<<"$CANDIDATES"

if [ -z "$SERVERS" ]; then
  fail "没有发现运行中的 ambari-server（已检查映射 8080 的容器）"
  docker ps --format '  {{.Names}}  {{.Status}}' 2>/dev/null | head -20
  SERVERS=""
fi

# -----------------------------------------------------------------------------
# 3. 每个 ambari-server：进程 / API / 集群 / agent
# -----------------------------------------------------------------------------
while IFS='|' read -r cur hport; do
  [ -z "${cur:-}" ] && continue
  section "ambari-server: $cur"

  if [ "$(docker inspect -f '{{.State.Running}}' "$cur" 2>/dev/null)" != "true" ]; then
    fail "容器未运行"
    continue
  fi
  [ -n "$hport" ] && ok "UI/API：http://192.168.100.103:$hport/  （容器 8080）"

  SRV_STATUS=$(docker exec "$cur" bash -lc 'ambari-server status 2>&1' 2>/dev/null || true)
  pid=$(printf '%s' "$SRV_STATUS" | sed -n 's/.*PID: *\([0-9]*\).*/\1/p' | head -1)
  ok "ambari-server 运行中${pid:+（pid $pid）}"

  # 日志文件（本镜像 logback 输出到 stdout，实际落在 ambari-server.out）
  log_bytes=$(docker exec "$cur" bash -lc 'stat -c %s /var/log/ambari-server/ambari-server.out 2>/dev/null' 2>/dev/null || echo 0)
  case "$log_bytes" in '' | *[!0-9]*) log_bytes=0 ;; esac
  if [ "$log_bytes" -ge 1073741824 ]; then
    warn "ambari-server.out $(awk -v b="$log_bytes" 'BEGIN{printf "%.1f", b/1073741824}') GB，日志过大（DEBUG 级别），注意滚动/清理"
  fi

  # API：走容器内 127.0.0.1:8080，不依赖端口映射
  api() {
    docker exec "$cur" curl -sS -m "$API_TIMEOUT" -u "$AMBARI_USER:$AMBARI_PASS" \
      -H 'X-Requested-By: ambari-check' "http://127.0.0.1:8080$1" 2>/dev/null
  }
  api_code() {
    docker exec "$cur" curl -sS -m "$API_TIMEOUT" -o /dev/null -w '%{http_code}' \
      -u "$AMBARI_USER:$AMBARI_PASS" -H 'X-Requested-By: ambari-check' \
      "http://127.0.0.1:8080$1" 2>/dev/null || echo "000"
  }

  code=$(api_code "/api/v1/clusters")
  api_ok=0
  case "$code" in
    200) ok "API 鉴权通过（HTTP 200）"; api_ok=1 ;;
    401 | 403) fail "API 鉴权失败（HTTP $code），检查 AMBARI_USER / AMBARI_PASS（当前 $AMBARI_USER）" ;;
    *) fail "API 不可达（HTTP $code）" ;;
  esac

  # --- 集群列表
  names=""
  [ "$api_ok" -eq 1 ] && names=$(api "/api/v1/clusters" | jq -r '.items[]?.Clusters.cluster_name // empty' 2>/dev/null)

  # --- agent：同一部署前缀下的节点容器（controller-1、worker2-1、worker3-1…）
  ag_total=0
  ag_run=0
  ag_bad=""
  if [ -n "$names" ]; then
    if [[ "$cur" =~ ^(.*-[0-9a-f]{8})- ]]; then
      GRP="${BASH_REMATCH[1]}-"
    else
      GRP=""
    fi
    if [ -n "$GRP" ]; then
      GRP_CTRS=$(docker ps --format '{{.Names}}' 2>/dev/null | grep -F "$GRP" || true)
    else
      GRP_CTRS="$cur"
    fi
    while IFS= read -r gc; do
      [ -z "$gc" ] && continue
      # 只统计确实装了 ambari-agent 的节点容器（跳过 pg 之类的旁挂容器）
      docker exec "$gc" bash -lc 'command -v ambari-agent >/dev/null 2>&1' >/dev/null 2>&1 || continue
      ag_total=$((ag_total + 1))
      if docker exec "$gc" bash -lc 'ambari-agent status 2>/dev/null | grep -q "ambari-agent running"' >/dev/null 2>&1; then
        ag_run=$((ag_run + 1))
      else
        ag_bad="$ag_bad $gc"
      fi
    done <<<"$GRP_CTRS"
    if [ "$ag_total" -eq 0 ]; then
      warn "节点容器里没有找到 ambari-agent"
    elif [ "$ag_run" -eq "$ag_total" ]; then
      ok "ambari-agent：$ag_run/$ag_total 正常运行"
    else
      fail "ambari-agent：$ag_run/$ag_total 正常，异常节点：$ag_bad"
    fi
  fi

  if [ -z "$names" ]; then
    [ "$api_ok" -eq 1 ] && info "该实例上还没有部署集群（API 返回空列表，跳过服务/告警检查）"
    jq -n --arg container "$cur" --arg host_port "$hport" --argjson api_code "${code:-0}" \
      --argjson agents "$(jq -n --argjson total "$ag_total" --argjson running "$ag_run" '{total:$total, running:$running}')" \
      '{container:$container, host_port:$host_port, api_http_code:$api_code, agents:$agents, clusters:[]}' >>"$TMP_SERVERS"
    continue
  fi

  for cl in $names; do
    [ -n "$CLUSTER_FILTER" ] && [ "$cl" != "$CLUSTER_FILTER" ] && continue
    section "集群 $cl"

    cl_ver=$(api "/api/v1/clusters/$cl?fields=Clusters/version" | jq -r '.Clusters.version // "?"' 2>/dev/null)
    info "版本：$cl_ver"

    # 服务
    svc_json=$(api "/api/v1/clusters/$cl/services?fields=ServiceInfo/service_name,ServiceInfo/state&page_size=1000")
    svc_total=$(printf '%s' "$svc_json" | jq '.items | length' 2>/dev/null || echo 0)
    svc_started=$(printf '%s' "$svc_json" | jq '[.items[] | select(.ServiceInfo.state=="STARTED")] | length' 2>/dev/null || echo 0)
    svc_installed=$(printf '%s' "$svc_json" | jq -r '[.items[] | select(.ServiceInfo.state=="INSTALLED") | .ServiceInfo.service_name] | join(", ")' 2>/dev/null || true)
    svc_bad_json=$(printf '%s' "$svc_json" | jq -c '[.items[]
        | select(.ServiceInfo.state != "STARTED" and .ServiceInfo.state != "INSTALLED")
        | {name: .ServiceInfo.service_name, state: .ServiceInfo.state}]' 2>/dev/null || echo '[]')
    svc_bad_cnt=$(printf '%s' "$svc_bad_json" | jq 'length' 2>/dev/null || echo 0)

    printf '  服务 %s 个：STARTED %s' "$svc_total" "$svc_started"
    [ "$svc_total" -gt "$svc_started" ] && [ -n "$svc_installed" ] && printf '，已安装未启动：%s' "$svc_installed"
    printf '\n'
    if [ "$svc_bad_cnt" -gt 0 ]; then
      fail "状态异常：$(printf '%s' "$svc_bad_json" | jq -r 'map("\(.name)=\(.state)") | join(", ")')"
    else
      ok "无 STARTING/STOPPED/UNKNOWN 服务"
    fi

    # 主机
    host_json=$(api "/api/v1/clusters/$cl/hosts?fields=Hosts/host_name,Hosts/host_state&page_size=1000")
    hosts_total=$(printf '%s' "$host_json" | jq '.items | length' 2>/dev/null || echo 0)
    hosts_healthy=$(printf '%s' "$host_json" | jq '[.items[] | select(.Hosts.host_state=="HEALTHY")] | length' 2>/dev/null || echo 0)
    hosts_bad_json=$(printf '%s' "$host_json" | jq -c '[.items[]
        | select(.Hosts.host_state != "HEALTHY")
        | {host: .Hosts.host_name, state: .Hosts.host_state}]' 2>/dev/null || echo '[]')
    if [ "$hosts_total" -gt 0 ] && [ "$hosts_healthy" -eq "$hosts_total" ]; then
      ok "主机：$hosts_healthy/$hosts_total HEALTHY"
    else
      fail "主机异常：$hosts_healthy/$hosts_total HEALTHY，$(printf '%s' "$hosts_bad_json" | jq -r 'map("\(.host)=\(.state)") | join(", ")')"
    fi

    # 告警
    alert_json=$(api "/api/v1/clusters/$cl/alerts?fields=Alert/state&page_size=1000")
    a_crit=$(printf '%s' "$alert_json" | jq '[.items[] | select(.Alert.state=="CRITICAL")] | length' 2>/dev/null || echo 0)
    a_warn=$(printf '%s' "$alert_json" | jq '[.items[] | select(.Alert.state=="WARNING")] | length' 2>/dev/null || echo 0)
    a_ok=$(printf '%s' "$alert_json" | jq '[.items[] | select(.Alert.state=="OK")] | length' 2>/dev/null || echo 0)
    crit_json=$(api "/api/v1/clusters/$cl/alerts?fields=Alert/label,Alert/service_name,Alert/text&Alert/state=CRITICAL&page_size=1000" \
      | jq -c '[.items[] | {label: .Alert.label, service: .Alert.service_name, text: .Alert.text}]' 2>/dev/null || echo '[]')
    if [ "$a_crit" -gt 0 ]; then
      warn "告警：CRITICAL $a_crit / WARNING $a_warn / OK $a_ok"
      printf '%s' "$crit_json" | jq -r '.[] | "      - \(.label) [\(.service)] \(.text)"' 2>/dev/null | head -8
    elif [ "$a_warn" -gt 0 ]; then
      warn "告警：CRITICAL 0 / WARNING $a_warn / OK $a_ok"
    else
      ok "告警：全部 OK（$a_ok 条）"
    fi

    # 请求
    req_json=$(api "/api/v1/clusters/$cl/requests?fields=Requests/id,Requests/request_status,Requests/request_context&page_size=1000")
    req_busy_json=$(printf '%s' "$req_json" | jq -c '[.items[]
        | select(.Requests.request_status=="IN_PROGRESS" or .Requests.request_status=="PENDING")
        | {id: .Requests.id, status: .Requests.request_status, context: .Requests.request_context}]' 2>/dev/null || echo '[]')
    req_busy=$(printf '%s' "$req_busy_json" | jq 'length' 2>/dev/null || echo 0)
    if [ "$req_busy" -gt 0 ]; then
      warn "有 $req_busy 个请求执行中：$(printf '%s' "$req_busy_json" | jq -r 'map("\(.id)(\(.status))") | join(", ")')"
    else
      ok "无执行中的请求"
    fi

    jq -n \
      --arg name "$cl" --arg version "$cl_ver" --arg controller "$cur" \
      --argjson services "$(jq -n --argjson total "$svc_total" --argjson started "$svc_started" \
        --arg installed "$svc_installed" --argjson bad "$svc_bad_json" \
        '{total:$total, started:$started, installed_not_started:$installed, bad:$bad}')" \
      --argjson hosts "$(jq -n --argjson total "$hosts_total" --argjson healthy "$hosts_healthy" --argjson bad "$hosts_bad_json" \
        '{total:$total, healthy:$healthy, bad:$bad}')" \
      --argjson alerts "$(jq -n --argjson critical "$a_crit" --argjson warning "$a_warn" --argjson ok "$a_ok" --argjson details "$crit_json" \
        '{critical:$critical, warning:$warning, ok:$ok, critical_details:$details}')" \
      --argjson requests_in_progress "$req_busy_json" \
      '{cluster:$name, version:$version, controller:$controller, services:$services, hosts:$hosts, alerts:$alerts, requests_in_progress:$requests_in_progress}' \
      >>"$TMP_CLUSTERS"
  done

  jq -n --arg container "$cur" --arg host_port "$hport" --argjson api_code "${code:-0}" \
    --argjson agents "$(jq -n --argjson total "$ag_total" --argjson running "$ag_run" '{total:$total, running:$running}')" \
    '{container:$container, host_port:$host_port, api_http_code:$api_code, agents:$agents}' >>"$TMP_SERVERS"
done <<<"$SERVERS"

if [ -n "$CLUSTER_FILTER" ] && [ ! -s "$TMP_CLUSTERS" ]; then
  fail "未找到集群 $CLUSTER_FILTER"
fi

# -----------------------------------------------------------------------------
# 4. 结论
# -----------------------------------------------------------------------------
verdict="PASS"
[ "$WARN" -gt 0 ] && verdict="WARN"
[ "$FAIL" -gt 0 ] && verdict="FAIL"
exit_code=0
[ "$verdict" = "WARN" ] && exit_code=1
[ "$verdict" = "FAIL" ] && exit_code=2

if [ "$JSON" -eq 1 ]; then
  jq -n \
    --arg host "$HOSTNAME_F" \
    --arg generated_at "$(date -Iseconds)" \
    --argjson warn "$WARN" \
    --argjson fail "$FAIL" \
    --arg verdict "$verdict" \
    --argjson exit_code "$exit_code" \
    --arg root_disk_pct "${ROOT_PCT:-0}" \
    --slurpfile servers "$TMP_SERVERS" \
    --slurpfile clusters "$TMP_CLUSTERS" \
    '{host:$host, generated_at:$generated_at, root_disk_percent:$root_disk_pct,
      servers:$servers, clusters:$clusters,
      warning_count:$warn, failure_count:$fail, verdict:$verdict, exit_code:$exit_code}' >&3
fi

printf '\n%s\n' "--------------------------------------------------------------------------------"
if [ "$verdict" = "PASS" ]; then
  printf ' 结论: %s全部正常%s\n' "$C_OK" "$C_RST"
elif [ "$verdict" = "WARN" ]; then
  printf ' 结论: %s有 %d 项告警%s（服务可用，建议跟进上面的 CRITICAL/WARNING）\n' "$C_WARN" "$WARN" "$C_RST"
else
  printf ' 结论: %s失败 %d 项 / 告警 %d 项%s\n' "$C_ERR" "$FAIL" "$WARN" "$C_RST"
  printf ' 排查: docker ps | grep -i ambari; docker logs <controller>; docker exec <controller> tail -100 /var/log/ambari-server/ambari-server.out\n'
fi
printf '%s\n' "--------------------------------------------------------------------------------"

exit "$exit_code"

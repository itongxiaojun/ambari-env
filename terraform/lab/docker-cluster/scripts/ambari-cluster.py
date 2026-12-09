#!/usr/bin/env python3
# 在 Ambari 上注册 Nexus 仓库版本、导入蓝图并创建集群（等价 apply_blueprint）。
# 在目标主机上执行（通过 ssh），只使用标准库；可重复执行：已存在的仓库版本/蓝图/集群会复用。
#
#   python3 ambari-cluster.py <base_url> <cluster_name> <fqdn1,fqdn2,...> <ambari_base> <bigtop_base> <ha:true|false>
import base64
import json
import sys
import time
import urllib.error
import urllib.request

BASE = sys.argv[1]
CLUSTER = sys.argv[2]
FQDNS = [item for item in sys.argv[3].split(",") if item]
AMBARI_BASE = sys.argv[4]
BIGTOP_BASE = sys.argv[5]
HA = len(sys.argv) > 6 and sys.argv[6].lower() == "true"

STACK, VERSION = "BIGTOP", "3.3.0"
REPO_VERSION = "3.3.0"
BLUEPRINT = "bigtop-3node"
USER, PASSWORD = "admin", "admin"
NAMESERVICE = "bigtopcluster"

# 所有节点都有的客户端与 VictoriaMetrics agent
COMMON = ["VMAGENT", "ZOOKEEPER_SERVER", "ZOOKEEPER_CLIENT", "HDFS_CLIENT", "YARN_CLIENT", "MAPREDUCE2_CLIENT",
          "HBASE_CLIENT"]

# HBase 走栈默认（HDFS + ZK），不需要额外数据库。
# Hive/Ranger 暂未启用：本栈把 hive-env/hive_database 标成 overridable=false，
# Ambari 会强制要求在蓝图里放 MYSQL_SERVER 组件，Ranger 又需要该 MySQL 的 root 凭据
# （由 Ambari 内部生成，无法从蓝图注入），见 README「Hive/Ranger 的限制」。
SERVICE_MASTER = ["HBASE_MASTER"]
SERVICE_WORKER = ["HBASE_REGIONSERVER"]

# 标准拓扑：1 NameNode + 1 SecondaryNameNode + 1 ResourceManager（master），worker 跑 DataNode/NodeManager
STANDARD_MASTER = ["VICTORIAMETRICS_SERVER", "NAMENODE", "SECONDARY_NAMENODE", "RESOURCEMANAGER",
                   "APP_TIMELINE_SERVER", "HISTORYSERVER"] + SERVICE_MASTER
STANDARD_WORKER = ["DATANODE", "NODEMANAGER"] + SERVICE_WORKER

# HA 拓扑：2 NameNode + 2 ZKFC（与 NN 同机）+ 3 JournalNode + 2 ResourceManager，不用 SecondaryNameNode
HA_MASTER = ["VICTORIAMETRICS_SERVER", "NAMENODE", "ZKFC", "JOURNALNODE", "RESOURCEMANAGER",
             "APP_TIMELINE_SERVER", "HISTORYSERVER"] + SERVICE_MASTER
HA_SECONDARY = ["NAMENODE", "ZKFC", "JOURNALNODE", "RESOURCEMANAGER", "DATANODE", "NODEMANAGER"] + SERVICE_WORKER
HA_WORKER = ["JOURNALNODE", "DATANODE", "NODEMANAGER"] + SERVICE_WORKER


def log(message):
    print(f"[ambari-cluster] {message}", flush=True)


def call(method, path, body=None, timeout=120):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(BASE + path, data=data, method=method)
    request.add_header("Authorization", "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode())
    request.add_header("X-Requested-By", "ambari")
    request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read()
            return response.status, (json.loads(payload) if payload else {})
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


def hbase_configs(host):
    """HBase 使用 HDFS（HA 时走 nameservice）与 ZooKeeper。"""
    return [
        {
            "hbase-site": {
                "hbase.rootdir": f"hdfs://{'bigtopcluster' if HA else host + ':8020'}/hbase",
                "hbase.zookeeper.quorum": zk_quorum(),
                "hbase.cluster.distributed": "true",
            }
        }
    ]


def zk_quorum():
    return ",".join(f"{fqdn}:2181" for fqdn in FQDNS)


def journal_quorum():
    return ";".join(f"{fqdn}:8485" for fqdn in FQDNS[:3])


def configurations():
    """栈里标 require-input 的 VictoriaMetrics 路径，以及 HA 模式的 HDFS/YARN 配置。"""
    conf = [
        {
            "victoriametrics": {
                "server_data_dir": "/var/lib/ambari-metrics/victoriametrics/server-data",
                "vmstorage_data_dir": "/var/lib/ambari-metrics/victoriametrics/storage-data",
                "vmselect_cache_dir": "/var/lib/ambari-metrics/victoriametrics/select-cache",
            }
        },
        {
            "victoriametrics-scrape": {
                "vmagent_data_dir": "/var/lib/ambari-metrics/victoriametrics/vmagent-data",
            }
        },
        {
            "victoriametrics-env": {
                "victoriametrics_binary_dir": "/usr/lib/ambari-metrics/providers/victoriametrics/bin",
                "victoriametrics_config_dir": "/etc/ambari-metrics/victoriametrics",
                "victoriametrics_log_dir": "/var/log/ambari-metrics/victoriametrics",
                "victoriametrics_pid_dir": "/var/run/ambari-metrics/victoriametrics",
            }
        },
        {
            # 宿主机磁盘使用率较高（>90%）时 NodeManager 会被判为 UNHEALTHY，放宽阈值。
            "yarn-site": {
                "yarn.nodemanager.disk-health-checker.max-disk-utilization-per-disk-percentage": "95",
            }
        },
    ]
    if HA:
        nn1, nn2 = FQDNS[0], FQDNS[1]
        conf.append({
            # HA 下客户端要通过 nameservice 访问，覆盖栈默认的 hdfs://localhost:8020
            "core-site": {"fs.defaultFS": f"hdfs://{NAMESERVICE}"}
        })
        conf.append({
            "hdfs-site": {
                "dfs.nameservices": NAMESERVICE,
                f"dfs.ha.namenodes.{NAMESERVICE}": "nn1,nn2",
                f"dfs.namenode.rpc-address.{NAMESERVICE}.nn1": f"{nn1}:8020",
                f"dfs.namenode.rpc-address.{NAMESERVICE}.nn2": f"{nn2}:8020",
                f"dfs.namenode.http-address.{NAMESERVICE}.nn1": f"{nn1}:50070",
                f"dfs.namenode.http-address.{NAMESERVICE}.nn2": f"{nn2}:50070",
                "dfs.namenode.shared.edits.dir": f"qjournal://{journal_quorum()}/{NAMESERVICE}",
                "dfs.journalnode.edits.dir": "/hadoop/hdfs/journalnode",
                "dfs.ha.automatic-failover.enabled": "true",
                # ZKFC 没有 fencing 会拒绝启动（lab 环境用 shell(/bin/true) 占位）
                "dfs.ha.fencing.methods": "shell(/bin/true)",
                "ha.zookeeper.quorum": zk_quorum(),
                f"dfs.client.failover.proxy.provider.{NAMESERVICE}":
                    "org.apache.hadoop.hdfs.server.namenode.ha.ConfiguredFailoverProxyProvider",
            }
        })
        conf.append({
            "yarn-site": {
                "yarn.resourcemanager.ha.enabled": "true",
                "yarn.resourcemanager.ha.rm-ids": "rm1,rm2",
                "yarn.resourcemanager.cluster-id": NAMESERVICE,
                "yarn.resourcemanager.hostname.rm1": nn1,
                "yarn.resourcemanager.hostname.rm2": nn2,
                "yarn.resourcemanager.address.rm1": f"{nn1}:8032",
                "yarn.resourcemanager.address.rm2": f"{nn2}:8032",
                "yarn.resourcemanager.scheduler.address.rm1": f"{nn1}:8030",
                "yarn.resourcemanager.scheduler.address.rm2": f"{nn2}:8030",
                "yarn.resourcemanager.webapp.address.rm1": f"{nn1}:8088",
                "yarn.resourcemanager.webapp.address.rm2": f"{nn2}:8088",
                "yarn.resourcemanager.resource-tracker.address.rm1": f"{nn1}:8025",
                "yarn.resourcemanager.resource-tracker.address.rm2": f"{nn2}:8025",
                "yarn.resourcemanager.admin.address.rm1": f"{nn1}:8033",
                "yarn.resourcemanager.admin.address.rm2": f"{nn2}:8033",
                "yarn.resourcemanager.ha.automatic-failover.enabled": "true",
                "yarn.resourcemanager.recovery.enabled": "true",
                "yarn.resourcemanager.store.class":
                    "org.apache.hadoop.yarn.server.resourcemanager.recovery.ZKRMStateStore",
                "yarn.resourcemanager.zk-address": zk_quorum(),
                "yarn.nodemanager.disk-health-checker.max-disk-utilization-per-disk-percentage": "95",
            }
        })
    return conf


def topology():
    """返回 (host_groups, 每个组的主机)。"""
    if HA:
        if len(FQDNS) < 3:
            raise SystemExit("HA 模式至少需要 3 个节点（2 个 NameNode + 1 个 worker）")
        groups = [
            ({"name": "master", "cardinality": "1", "components": [{"name": n} for n in HA_MASTER + COMMON]},
             [FQDNS[0]]),
            ({"name": "secondary-master", "cardinality": "1", "components": [{"name": n} for n in HA_SECONDARY + COMMON]},
             [FQDNS[1]]),
            ({"name": "worker", "cardinality": str(len(FQDNS) - 2), "components": [{"name": n} for n in HA_WORKER + COMMON]},
             FQDNS[2:]),
        ]
    else:
        groups = [
            ({"name": "master", "cardinality": "1", "components": [{"name": n} for n in STANDARD_MASTER + COMMON]},
             [FQDNS[0]]),
        ]
        if len(FQDNS) > 1:
            groups.append(({"name": "worker", "cardinality": str(len(FQDNS) - 1),
                            "components": [{"name": n} for n in STANDARD_WORKER + COMMON]}, FQDNS[1:]))
        else:
            groups[0][0]["components"] += [{"name": n} for n in STANDARD_WORKER]
    return groups


def repository_version_exists():
    status, body = call("GET", f"/api/v1/stacks/{STACK}/versions/{VERSION}/repository_versions?fields=RepositoryVersions/*")
    if status != 200:
        return False
    return any(
        item.get("RepositoryVersions", {}).get("repository_version") == REPO_VERSION
        for item in body.get("items", [])
    )


def ensure_repository_version():
    if repository_version_exists():
        log(f"仓库版本 {REPO_VERSION} 已存在")
        return
    body = {
        "RepositoryVersions": {"display_name": f"{STACK} {VERSION} Nexus", "repository_version": REPO_VERSION},
        "operating_systems": [
            {
                "OperatingSystems": {"os_type": "redhat8"},
                "repositories": [
                    {"Repositories": {"repo_id": "bigtop330", "repo_name": f"Bigtop {VERSION} (Nexus)",
                                      "base_url": BIGTOP_BASE, "verify_base_url": True}},
                    {"Repositories": {"repo_id": "ambari310", "repo_name": "Ambari 3.1.0 (Nexus)",
                                      "base_url": AMBARI_BASE, "verify_base_url": True}},
                ],
            }
        ],
    }
    status, response = call("POST", f"/api/v1/stacks/{STACK}/versions/{VERSION}/repository_versions", body)
    if status == 409:
        if repository_version_exists():
            log(f"仓库版本 {REPO_VERSION} 已存在（忽略 409）")
            return
        raise SystemExit(f"仓库版本名冲突且找不到 {REPO_VERSION}：{response}")
    if status not in (200, 201):
        raise SystemExit(f"注册仓库版本失败：{status} {response}")
    log(f"已注册仓库版本 {REPO_VERSION}")


def ensure_blueprint(rebuild):
    status, _ = call("GET", f"/api/v1/blueprints/{BLUEPRINT}")
    if status == 200 and not rebuild:
        log(f"蓝图 {BLUEPRINT} 已存在")
        return
    if status == 200:
        # 集群还没建时允许重建蓝图，保证组件清单（HA 开关）与脚本一致。
        call("DELETE", f"/api/v1/blueprints/{BLUEPRINT}")
    groups = [group for group, _ in topology()]
    body = {
        "Blueprints": {"blueprint_name": BLUEPRINT, "stack_name": STACK, "stack_version": VERSION},
        "host_groups": groups,
        "configurations": configurations(),
    }
    status, response = call("POST", f"/api/v1/blueprints/{BLUEPRINT}", body)
    if status not in (200, 201):
        raise SystemExit(f"创建蓝图失败：{status} {response}")
    log(f"已创建蓝图 {BLUEPRINT}（{'HA' if HA else 'standard'}，host_groups={[g['name'] for g in groups]}）")


def cluster_exists():
    status, _ = call("GET", f"/api/v1/clusters/{CLUSTER}")
    return status == 200


def create_cluster():
    host_groups = [{"name": group["name"], "hosts": [{"fqdn": fqdn} for fqdn in hosts]}
                   for group, hosts in topology()]
    body = {
        "blueprint": BLUEPRINT,
        "repository_version": REPO_VERSION,
        "default_password": "admin",
        "host_groups": host_groups,
    }
    status, response = call("POST", f"/api/v1/clusters/{CLUSTER}", body)
    if status not in (200, 202):
        raise SystemExit(f"创建集群失败：{status} {response}")
    request_id = response.get("Requests", {}).get("id")
    log(f"集群 {CLUSTER} 创建请求已提交（request={request_id}），等待部署完成")
    wait_request(request_id)


def wait_request(request_id, timeout=3000):
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, body = call("GET", f"/api/v1/clusters/{CLUSTER}/requests/{request_id}")
        if status != 200:
            time.sleep(10)
            continue
        request_status = body.get("Requests", {}).get("request_status", "?")
        progress = body.get("Requests", {}).get("progress_percent", 0)
        if request_status in ("COMPLETED", "FAILED", "ABORTED", "TIMEDOUT"):
            log(f"部署请求 {request_id} 结束：{request_status}（{progress:.0f}%）")
            if request_status != "COMPLETED":
                raise SystemExit(f"部署失败：{request_status}")
            return
        log(f"部署进行中：{progress:.0f}%")
        time.sleep(20)
    raise SystemExit("等待部署超时")


def ensure_ha_core_site():
    """HA 下 Ambari 仍把 core-site 的 fs.defaultFS 写成 localhost，需要显式改成 nameservice。"""
    if not HA:
        return
    status, body = call("GET", f"/api/v1/clusters/{CLUSTER}/configurations?type=core-site&tag=INITIAL")
    if status != 200 or not body.get("items"):
        log("读取 core-site 失败，跳过 fs.defaultFS 修正")
        return
    item = body["items"][0]
    props = item.get("properties", {})
    target = f"hdfs://{NAMESERVICE}"
    if props.get("fs.defaultFS") == target:
        log(f"fs.defaultFS 已是 {target}")
        return
    props["fs.defaultFS"] = target
    status, response = call("PUT", f"/api/v1/clusters/{CLUSTER}", {"Clusters": {"desired_config": [
        {"type": "core-site", "tag": "fs-ha", "properties": props,
         "properties_attributes": item.get("properties_attributes", {})}]}})
    if status not in (200, 201):
        raise SystemExit(f"修正 fs.defaultFS 失败：{status} {response}")
    log(f"已把 core-site fs.defaultFS 指向 {target}")


def ensure_service_started(name, timeout=1500):
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, body = call("GET", f"/api/v1/clusters/{CLUSTER}/services/{name}?fields=ServiceInfo/state")
        state = body.get("ServiceInfo", {}).get("state") if status == 200 else None
        if state == "STARTED":
            log(f"{name} 已 STARTED")
            return
        if state in ("INSTALLED", "STOPPED"):
            log(f"启动 {name}（当前 {state}）")
            call("PUT", f"/api/v1/clusters/{CLUSTER}/services/{name}", {"ServiceInfo": {"state": "STARTED"}})
        time.sleep(20)
    raise SystemExit(f"{name} 未在预期时间内 STARTED")


def summarize():
    status, body = call("GET", f"/api/v1/clusters/{CLUSTER}/services?fields=ServiceInfo/service_name,ServiceInfo/state")
    if status != 200:
        log(f"读取服务状态失败：{status}")
        return
    states = {item["ServiceInfo"]["service_name"]: item["ServiceInfo"].get("state") for item in body.get("items", [])}
    log("服务状态：" + ", ".join(f"{name}={state}" for name, state in sorted(states.items())))
    failed = [name for name, state in states.items() if state in ("INSTALL_FAILED", "UNKNOWN")]
    if failed:
        raise SystemExit(f"服务安装失败：{', '.join(sorted(failed))}；请彻底重建集群（destroy 后 apply）")

    status, body = call("GET", f"/api/v1/clusters/{CLUSTER}/hosts?fields=Hosts/host_name,Hosts/host_state")
    hosts = [f"{item['Hosts']['host_name']}={item['Hosts'].get('host_state')}" for item in body.get("items", [])] if status == 200 else []
    log(f"主机（{len(hosts)}）：" + ", ".join(hosts))


def main():
    if HA and len(FQDNS) < 3:
        raise SystemExit("HA 模式至少需要 3 个节点")
    log(f"部署模式：{'HA（2 NN + 2 ZKFC + 3 JN + 2 RM）' if HA else '标准（1 NN + 1 SNN + 1 RM）'}")
    ensure_repository_version()
    exists = cluster_exists()
    ensure_blueprint(rebuild=not exists)
    if exists:
        log(f"集群 {CLUSTER} 已存在，跳过创建")
    else:
        create_cluster()
    ensure_ha_core_site()
    if HA:
        ensure_service_started("YARN")
        ensure_service_started("MAPREDUCE2")
    summarize()


if __name__ == "__main__":
    main()

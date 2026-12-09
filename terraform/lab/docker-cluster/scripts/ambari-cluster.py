#!/usr/bin/env python3
# 在 Ambari 上注册 Nexus 仓库版本、导入 3 节点蓝图并创建集群（等价 apply_blueprint）。
# 在目标主机上执行（通过 ssh），只使用标准库；可重复执行：已存在的仓库版本/蓝图/集群会复用。
#
#   python3 ambari-cluster.py <base_url> <cluster_name> <fqdn1,fqdn2,...> <ambari_base> <bigtop_base>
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

STACK, VERSION = "BIGTOP", "3.3.0"
REPO_VERSION = "3.3.0"
BLUEPRINT = "bigtop-3node"
USER, PASSWORD = "admin", "admin"

MASTER_COMPONENTS = [
    "VICTORIAMETRICS_SERVER",
    "VMAGENT",
    "NAMENODE",
    "SECONDARY_NAMENODE",
    "RESOURCEMANAGER",
    "APP_TIMELINE_SERVER",
    "HISTORYSERVER",
    "ZOOKEEPER_SERVER",
    "ZOOKEEPER_CLIENT",
    "HDFS_CLIENT",
    "YARN_CLIENT",
    "MAPREDUCE2_CLIENT",
]
# VictoriaMetrics 的路径类配置在栈里是 require-input，必须由蓝图显式给出。
CONFIGURATIONS = [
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
        # 宿主机磁盘使用率较高（>90%）时 NodeManager 会被判为 UNHEALTHY，放宽阈值。
        "yarn-site": {
            "yarn.nodemanager.disk-health-checker.max-disk-utilization-per-disk-percentage": "95",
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
]

WORKER_COMPONENTS = [
    "VMAGENT",
    "DATANODE",
    "NODEMANAGER",
    "ZOOKEEPER_SERVER",
    "ZOOKEEPER_CLIENT",
    "HDFS_CLIENT",
    "YARN_CLIENT",
    "MAPREDUCE2_CLIENT",
]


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
                    {
                        "Repositories": {
                            "repo_id": "bigtop330",
                            "repo_name": f"Bigtop {VERSION} (Nexus)",
                            "base_url": BIGTOP_BASE,
                            "verify_base_url": True,
                        }
                    },
                    {
                        "Repositories": {
                            "repo_id": "ambari310",
                            "repo_name": "Ambari 3.1.0 (Nexus)",
                            "base_url": AMBARI_BASE,
                            "verify_base_url": True,
                        }
                    },
                ],
            }
        ],
    }
    status, response = call("POST", f"/api/v1/stacks/{STACK}/versions/{VERSION}/repository_versions", body)
    if status == 409:
        # 409 = 同名 display_name 已存在；只要目标 repository_version 在列表里就继续。
        if repository_version_exists():
            log(f"仓库版本 {REPO_VERSION} 已存在（忽略 409）")
            return
        raise SystemExit(f"仓库版本名冲突且找不到 {REPO_VERSION}：{response}")
    if status not in (200, 201):
        raise SystemExit(f"注册仓库版本失败：{status} {response}")
    log(f"已注册仓库版本 {REPO_VERSION}（{AMBARI_BASE}、{BIGTOP_BASE}）")


def ensure_blueprint(rebuild):
    status, _ = call("GET", f"/api/v1/blueprints/{BLUEPRINT}")
    if status == 200 and not rebuild:
        log(f"蓝图 {BLUEPRINT} 已存在")
        return
    if status == 200:
        # 集群还没建时允许重建蓝图，保证组件清单（如 VictoriaMetrics）与脚本一致。
        call("DELETE", f"/api/v1/blueprints/{BLUEPRINT}")
    host_groups = [
        {"name": "master", "cardinality": "1", "components": [{"name": name} for name in MASTER_COMPONENTS]},
    ]
    if len(FQDNS) > 1:
        host_groups.append(
            {"name": "worker", "cardinality": str(len(FQDNS) - 1), "components": [{"name": name} for name in WORKER_COMPONENTS]}
        )
    body = {
        "Blueprints": {"blueprint_name": BLUEPRINT, "stack_name": STACK, "stack_version": VERSION},
        "host_groups": host_groups,
        "configurations": CONFIGURATIONS,
    }
    status, response = call("POST", f"/api/v1/blueprints/{BLUEPRINT}", body)
    if status not in (200, 201):
        raise SystemExit(f"创建蓝图失败：{status} {response}")
    log(f"已创建蓝图 {BLUEPRINT}（master×1，worker×{max(len(FQDNS) - 1, 0)}）")


def cluster_exists():
    status, _ = call("GET", f"/api/v1/clusters/{CLUSTER}")
    return status == 200


def create_cluster():
    host_groups = [{"name": "master", "hosts": [{"fqdn": FQDNS[0]}]}]
    if len(FQDNS) > 1:
        host_groups.append({"name": "worker", "hosts": [{"fqdn": fqdn} for fqdn in FQDNS[1:]]})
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


def wait_request(request_id, timeout=2400):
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


def summarize():
    status, body = call("GET", f"/api/v1/clusters/{CLUSTER}/services?fields=ServiceInfo/service_name,ServiceInfo/state")
    if status != 200:
        log(f"读取服务状态失败：{status}")
        return
    states = {}
    for item in body.get("items", []):
        info = item.get("ServiceInfo", {})
        states[info.get("service_name")] = info.get("state")
    log("服务状态：" + ", ".join(f"{name}={state}" for name, state in sorted(states.items())))
    failed = [name for name, state in states.items() if state in ("INSTALL_FAILED", "UNKNOWN")]
    if failed:
        raise SystemExit(f"服务安装失败：{', '.join(sorted(failed))}；请彻底重建集群（destroy 后 apply）")

    status, body = call("GET", f"/api/v1/clusters/{CLUSTER}/hosts?fields=Hosts/host_name,Hosts/host_state")
    hosts = [
        f"{item.get('Hosts', {}).get('host_name')}={item.get('Hosts', {}).get('host_state')}"
        for item in body.get("items", [])
    ] if status == 200 else []
    log(f"主机（{len(hosts)}）：" + ", ".join(hosts))


def main():
    ensure_repository_version()
    exists = cluster_exists()
    ensure_blueprint(rebuild=not exists)
    if exists:
        log(f"集群 {CLUSTER} 已存在，跳过创建")
    else:
        create_cluster()
    summarize()


if __name__ == "__main__":
    main()

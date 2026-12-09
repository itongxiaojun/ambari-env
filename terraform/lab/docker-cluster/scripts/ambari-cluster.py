#!/usr/bin/env python3
# 在 Ambari 上注册 Nexus 仓库版本、导入蓝图并创建集群（等价 apply_blueprint）。
# 在目标主机上执行（通过 ssh），只使用标准库；可重复执行：已存在的仓库版本/蓝图/集群会复用。
#
#   python3 ambari-cluster.py <base_url> <cluster_name> <fqdn1,fqdn2,...> <ambari_base> <bigtop_base> <ha:true|false>
import base64
import json
import os
from pathlib import Path
import secrets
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
TEZ_LAUNCH_OPTIONS = ("tez.am.launch.cmd-opts", "tez.task.launch.cmd-opts")
TEZ_LAUNCH_ENVS = ("tez.am.launch.env", "tez.task.launch.env")

# Tez 运行时必须与 HiveServer2 使用同一个 Java 8：Hive 3.1.3 的
# SerializationUtilities 仍反射 ArrayList$SubList.parentOffset，
# 在 Java 17 的 Tez AM 里会 NoSuchFieldException。
TEZ_JAVA_HOME = "/usr/lib/jvm/jre-1.8.0-openjdk"


def java8_tez_opts(options):
    """去掉 Java 9+ 才支持的 -Xlog / --add-opens，保留 Java 8 可用的参数。"""
    return " ".join(
        token for token in options.split()
        if not token.startswith("-Xlog:") and not token.startswith("--add-opens=")
    )

# 所有节点都有的客户端与 VictoriaMetrics agent
COMMON = ["VMAGENT", "ZOOKEEPER_SERVER", "ZOOKEEPER_CLIENT", "HDFS_CLIENT", "YARN_CLIENT", "MAPREDUCE2_CLIENT",
          "HBASE_CLIENT", "HIVE_CLIENT", "HCAT", "TEZ_CLIENT"]

# HBase 走栈默认（HDFS + ZK），不需要额外数据库。
# Hive/Ranger 暂未启用：本栈把 hive-env/hive_database 标成 overridable=false，
# Ambari 会强制要求在蓝图里放 MYSQL_SERVER 组件，Ranger 又需要该 MySQL 的 root 凭据
# （由 Ambari 内部生成，无法从蓝图注入），见 README「Hive/Ranger 的限制」。
# Hive 用 Ambari 托管的 MYSQL_SERVER（栈强制要求）；Ranger 用现有 PostgreSQL。
SERVICE_MASTER = ["HBASE_MASTER", "MYSQL_SERVER", "HIVE_METASTORE", "HIVE_SERVER", "WEBHCAT_SERVER", "RANGER_ADMIN"]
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


def ranger_configs(host):
    """Ranger 用 controller 上已有的 PostgreSQL（ambari-server.sh 已给 postgres 设密码）。"""
    passwords = ranger_credentials()
    jdbc = f"jdbc:postgresql://{host}:5432/ranger"
    return [
        {
            "ranger-env": {
                "db_flavor": "POSTGRES",
                "db_host": host,
                "db_name": "ranger",
                "db_user": "rangeradmin",
                "db_password": "rangeradmin",
                "db_root_user": "postgres",
                "db_root_password": "postgres",
                "create_db_dbuser": "true",
                "ranger_admin_password": passwords["ranger_admin_password"],
                "admin_password": passwords["admin_password"],
                "rangerusersync_user_password": passwords["rangerusersync_user_password"],
                "rangertagsync_user_password": passwords["rangertagsync_user_password"],
                "keyadmin_user_password": passwords["keyadmin_user_password"],
                "ranger_privelege_user_jdbc_url": jdbc,
                "xasecure.audit.destination.solr": "false",
                "xasecure.audit.destination.db": "true",
                "xasecure.audit.destination.hdfs": "false",
            }
        },
        {
            "ranger-admin-site": {
                "ranger.jpa.jdbc.driver": "org.postgresql.Driver",
                "ranger.jpa.jdbc.url": jdbc,
                "ranger.jpa.jdbc.user": "rangeradmin",
                "ranger.jpa.jdbc.password": "rangeradmin",
                "ranger.jpa.jdbc.dialect": "org.eclipse.persistence.jpa.dialect.postgresql",
                "SQL_CONNECTOR_JAR": "/usr/share/java/postgresql-jdbc.jar",
                "ranger.service.https.attrib.keystore.pass": "changeit",
                "ranger.audit.source.type": "db",
            }
        },
    ]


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
                raise SystemExit(f"部署请求 {request_id} 失败：{request_status}")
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
        raise SystemExit(f"服务安装失败：{', '.join(sorted(failed))}；请检查 Ambari 失败任务")

    status, body = call("GET", f"/api/v1/clusters/{CLUSTER}/hosts?fields=Hosts/host_name,Hosts/host_state")
    hosts = [f"{item['Hosts']['host_name']}={item['Hosts'].get('host_state')}" for item in body.get("items", [])] if status == 200 else []
    log(f"主机（{len(hosts)}）：" + ", ".join(hosts))


def update_and_wait(path, body):
    status, result = call("PUT", path, body)
    if status not in (200, 202, 204):
        raise SystemExit(f"Ambari 更新失败：HTTP {status} {result}")
    request_id = result.get("Requests", {}).get("id")
    if request_id is not None:
        wait_request(request_id)


def repair_snapshot_repository():
    path = f"/api/v1/stacks/{STACK}/versions/{VERSION}/repository_versions"
    status, result = call("GET", f"{path}?fields=RepositoryVersions/*,operating_systems/repositories/*")
    if status != 200:
        raise SystemExit(f"读取仓库版本失败：HTTP {status}")
    for item in result["items"]:
        version = item["RepositoryVersions"]
        if version["repository_version"] != REPO_VERSION:
            continue
        operating_systems = []
        changed = False
        for os_item in item["operating_systems"]:
            repositories = []
            for repo in os_item["repositories"]:
                info = repo["Repositories"]
                url = info["base_url"]
                if info["repo_id"] == f"{STACK}-{VERSION}" and url.startswith(
                    "https://bigtop-snapshot.s3.amazonaws.com/"
                ):
                    url = BIGTOP_BASE
                    changed = True
                repositories.append({"Repositories": {
                    "repo_id": info["repo_id"], "repo_name": info["repo_name"], "base_url": url,
                }})
            operating_systems.append({
                "OperatingSystems": {"os_type": os_item["OperatingSystems"]["os_type"]},
                "repositories": repositories,
            })
        if changed:
            with urllib.request.urlopen(BIGTOP_BASE + "repodata/repomd.xml", timeout=20):
                pass
            update_and_wait(f"{path}/{version['id']}", {
                "RepositoryVersions": {"id": version["id"]},
                "operating_systems": operating_systems,
            })
            log("已将 Ambari 的 Bigtop 快照仓库切换到 Nexus")


def current_config(config_type):
    path = f"/api/v1/clusters/{CLUSTER}"
    status, cluster = call("GET", f"{path}?fields=Clusters/desired_configs")
    if status != 200:
        raise SystemExit(f"读取集群配置失败：HTTP {status}")
    tag = cluster["Clusters"]["desired_configs"][config_type]["tag"]
    status, config = call("GET", f"{path}/configurations?type={config_type}&tag={tag}")
    if status != 200 or not config["items"]:
        raise SystemExit(f"读取 {config_type} 失败：HTTP {status}")
    return config["items"][0]


def merge_config(config_type, updates, current=None):
    config = current if current is not None else current_config(config_type)
    properties = config["properties"]
    if all(properties.get(key) == value for key, value in updates.items()):
        return
    status, _ = call("PUT", f"/api/v1/clusters/{CLUSTER}", {"Clusters": {"desired_config": [{
        "type": config_type, "tag": f"terraform-recovery-{time.time_ns()}",
        "properties": {**properties, **updates},
        "properties_attributes": config.get("properties_attributes", {}),
    }]}})
    if status not in (200, 201, 202):
        raise SystemExit(f"更新 {config_type} 失败：HTTP {status}")
    log(f"已更新 {config_type}")


def repair_hive_runtime():
    java_home = "/usr/lib/jvm/jre-1.8.0-openjdk"
    cluster_env = current_config("cluster-env")
    overrides = json.loads(cluster_env["properties"].get("java_home_overrides") or "{}")
    overrides["HIVE"] = {"home": java_home, "version": 8}
    merge_config("cluster-env", {"java_home_overrides": json.dumps(overrides)}, cluster_env)
    hive_env = current_config("hive-env")
    content = hive_env["properties"]["content"]
    # schematool also sources hive-env.sh but is launched without JAVA_HOME.
    export = f"export JAVA_HOME={java_home}\n"
    if export not in content:
        merge_config("hive-env", {"content": export + content}, hive_env)

    hive_site = current_config("hive-site")
    url_key = "javax.jdo.option.ConnectionURL"
    url = hive_site["properties"].get(url_key, "")
    updates = {}
    if url.startswith("jdbc:mariadb:") and "useMysqlMetadata=" not in url:
        separator = "&" if "?" in url else "?"
        updates[url_key] = url + separator + "useMysqlMetadata=true"
    if hive_site["properties"].get("hive.execution.engine") != "tez":
        updates["hive.execution.engine"] = "tez"
    # The Tez service check may render tez-site on a different node than
    # HiveServer2. Pass the same launch options in Hive's config.
    tez_site = current_config("tez-site")["properties"]
    for key in (*TEZ_LAUNCH_OPTIONS, *TEZ_LAUNCH_ENVS,
                "tez.session.am.dag.submit.timeout.secs"):
        value = tez_site.get(key, "")
        if key in TEZ_LAUNCH_OPTIONS:
            value = java8_tez_opts(value).replace("{{heap_dump_opts}}", "")
        value = " ".join(value.split())
        if hive_site["properties"].get(key) != value:
            updates[key] = value
    # hive.tez.java.opts 由 Hive 侧传给 Tez 任务；栈默认带 -Xlog，Java 8 不认。
    hive_tez_opts = hive_site["properties"].get("hive.tez.java.opts", "")
    cleaned = java8_tez_opts(hive_tez_opts)
    if cleaned != hive_tez_opts:
        updates["hive.tez.java.opts"] = cleaned
    content = current_config("hive-env")["properties"]["content"]
    tez_classpath = (
        'export HADOOP_CLASSPATH="/etc/tez/conf:/usr/bigtop/current/tez-client/*:'
        '/usr/bigtop/current/tez-client/lib/*${HADOOP_CLASSPATH:+:$HADOOP_CLASSPATH}"'
    )
    previous_tez_export = (
        'export HIVE_AUX_JARS_PATH="/usr/bigtop/current/tez-client/*,'
        '/usr/bigtop/current/tez-client/lib/*${HIVE_AUX_JARS_PATH:+,$HIVE_AUX_JARS_PATH}"'
    )
    changed = tez_classpath not in content
    if changed:
        content = content.replace(previous_tez_export + "\n", "")
        merge_config("hive-env", {"content": content + "\n" + tez_classpath + "\n"})
    merge_config("hive-site", updates, hive_site)
    return bool(updates) or changed


def ranger_credentials():
    keys = ("admin_password", "ranger_admin_password", "rangerusersync_user_password",
            "rangertagsync_user_password", "keyadmin_user_password", "db_password")
    directory = Path.home() / ".local" / "state" / "ambari-lab" / CLUSTER
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / "ranger.json"
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as output:
            passwords = {key: "A1" + secrets.token_hex(18) for key in keys}
            passwords["admin_password"] = passwords["ranger_admin_password"]
            json.dump(passwords, output)
    except FileExistsError:
        passwords = json.loads(path.read_text())
    log(f"Ranger 凭据文件：{path}")
    return passwords


def repair_ranger_config():
    passwords = ranger_credentials()
    settings = ranger_configs("127.0.0.1")
    env = settings[0]["ranger-env"]
    admin = {key: env.pop(key) for key in (
        "db_host", "db_name", "db_user", "db_root_user", "db_root_password", "db_password"
    )}
    admin["DB_FLAVOR"] = env.pop("db_flavor")
    admin["db_password"] = passwords.pop("db_password")
    admin["policymgr_external_url"] = f"http://{FQDNS[0]}:6080"
    site = settings[1]["ranger-admin-site"]
    site["ranger.jpa.jdbc.password"] = admin["db_password"]
    site["ranger.jpa.jdbc.dialect"] = "org.eclipse.persistence.platform.database.PostgreSQLPlatform"
    site["ranger.externalurl"] = admin["policymgr_external_url"]
    merge_config("admin-properties", admin)
    ranger_env = current_config("ranger-env")
    content = ranger_env["properties"]["content"]
    env["content"] = content.replace("export JAVA_HOME={{java_home}}",
                                      "export JAVA_HOME=/usr/lib/jvm/jre-1.8.0-openjdk")
    merge_config("ranger-env", {**env, **passwords}, ranger_env)
    merge_config("ranger-admin-site", site)
    merge_config("ranger-ugsync-site", {
        "ranger.usersync.keystore.password": passwords["rangerusersync_user_password"],
    })


def ensure_tez():
    cluster_path = f"/api/v1/clusters/{CLUSTER}"
    service_path = f"{cluster_path}/services/TEZ"

    def ensure(path, body):
        status, _ = call("GET", path)
        if status == 200:
            return False
        if status != 404:
            raise SystemExit(f"读取 Tez 对象失败：HTTP {status}")
        status, _ = call("POST", path, body)
        if status not in (200, 201, 202, 409):
            raise SystemExit(f"创建 Tez 对象失败：HTTP {status} {path}")
        return True

    created = ensure(service_path, {"ServiceInfo": {"service_name": "TEZ"}})
    status, result = call("GET", f"/api/v1/stacks/{STACK}/versions/{VERSION}/services/TEZ/configurations"
                          "?fields=StackConfigurations/property_name,StackConfigurations/property_value,StackConfigurations/type")
    if status != 200:
        raise SystemExit(f"读取 Tez 栈默认配置失败：HTTP {status}")
    defaults = {}
    for item in result["items"]:
        prop = item["StackConfigurations"]
        defaults.setdefault(prop["type"].removesuffix(".xml"), {})[prop["property_name"]] = prop["property_value"]
    status, cluster = call("GET", f"{cluster_path}?fields=Clusters/desired_configs")
    if status != 200:
        raise SystemExit(f"读取集群配置失败：HTTP {status}")
    active = cluster["Clusters"]["desired_configs"]
    for config_type, properties in defaults.items():
        if config_type not in active:
            merge_config(config_type, properties, {"properties": {}})
    tez_site = current_config("tez-site")
    tez_options = {}
    # Tez AM/tasks 统一使用 Java 8，并清掉 Java 9+ 专属参数。
    for key in TEZ_LAUNCH_OPTIONS:
        options = tez_site["properties"].get(key, "")
        updated = java8_tez_opts(options)
        if key == "tez.task.launch.cmd-opts":
            # Hive contributes its own G1GC task option.
            updated = updated.replace("-XX:+UseParallelGC", "")
        updated = " ".join(updated.split())
        if updated != options:
            tez_options[key] = updated
    for key in TEZ_LAUNCH_ENVS:
        env = tez_site["properties"].get(key, "") or ""
        entries = [item for item in env.split(",") if item and not item.startswith("JAVA_HOME=")]
        entries.append(f"JAVA_HOME={TEZ_JAVA_HOME}")
        value = ",".join(entries)
        if value != env:
            tez_options[key] = value
    merge_config("tez-site", tez_options, tez_site)
    ensure(f"{service_path}/components/TEZ_CLIENT", {"ServiceComponentInfo": {"component_name": "TEZ_CLIENT"}})
    installed = False
    for host in FQDNS:
        path = f"{cluster_path}/hosts/{host}/host_components/TEZ_CLIENT"
        ensure(path, {"HostRoles": {"component_name": "TEZ_CLIENT"}})
        status, result = call("GET", path + "?fields=HostRoles/state")
        if status != 200:
            raise SystemExit(f"读取 {host} 的 Tez 客户端失败：HTTP {status}")
        if result["HostRoles"]["state"] in ("INIT", "INSTALL_FAILED"):
            update_and_wait(path, {"HostRoles": {"state": "INSTALLED"}})
            installed = True
    if tez_options and not created and not installed:
        # tez-site 变更后必须重装 TEZ_CLIENT，否则 /etc/tez/conf 仍是旧值。
        for host in FQDNS:
            path = f"{cluster_path}/hosts/{host}/host_components/TEZ_CLIENT"
            call("PUT", path, {"HostRoles": {"state": "INIT"}})
            update_and_wait(path, {"HostRoles": {"state": "INSTALLED"}})
            log(f"已刷新 {host} 的 Tez 客户端配置")
    check_context = "Stage Tez runtime and run service check"
    status, requests = call("GET", f"{cluster_path}/requests?fields=Requests/request_context,Requests/request_status")
    if status != 200:
        raise SystemExit(f"读取 Tez 检查记录失败：HTTP {status}")
    previous = [item["Requests"] for item in requests["items"]
                if item["Requests"]["request_context"] == check_context]
    if previous and previous[-1]["request_status"] in ("PENDING", "IN_PROGRESS", "QUEUED"):
        wait_request(previous[-1]["id"])
        return bool(tez_options)
    if created or installed or tez_options or not previous or previous[-1]["request_status"] != "COMPLETED":
        status, result = call("POST", f"{cluster_path}/requests", {
            "RequestInfo": {"command": "TEZ_SERVICE_CHECK", "context": check_context},
            "Requests/resource_filters": [{"service_name": "TEZ", "hosts": FQDNS[0]}],
        })
        request_id = result.get("Requests", {}).get("id") if status == 202 else None
        if request_id is None:
            raise SystemExit(f"提交 Tez 检查失败：HTTP {status} {result}")
        wait_request(request_id)
    return bool(tez_options)


def recover_hive_install():
    cluster_path = f"/api/v1/clusters/{CLUSTER}"
    status, hosts = call("GET", f"{cluster_path}/hosts?fields=host_components/HostRoles/state")
    if status != 200:
        raise SystemExit(f"读取组件状态失败：HTTP {status}")
    failures = [
        component["HostRoles"]
        for host in hosts["items"]
        for component in host["host_components"]
        if component["HostRoles"]["state"] == "INSTALL_FAILED"
    ]
    if failures:
        repair_snapshot_repository()
        log(f"重试 {len(failures)} 个失败组件的安装")
        update_and_wait(
            f"{cluster_path}/host_components?HostRoles/state=INSTALL_FAILED",
            {"RequestInfo": {"context": "Retry failed component installs after Hive JDBC repair"},
             "Body": {"HostRoles": {"state": "INSTALLED"}}},
        )
    ensure_ha_core_site()
    startup_failures = []
    for service in ("ZOOKEEPER", "HDFS", "YARN", "MAPREDUCE2", "HBASE", "VICTORIAMETRICS", "RANGER", "HIVE"):
        path = f"{cluster_path}/services/{service}"
        status, result = call("GET", path + "?fields=ServiceInfo/state")
        if status == 404:
            continue
        if status != 200:
            raise SystemExit(f"读取 {service} 状态失败：HTTP {status}")
        state = result["ServiceInfo"]["state"]
        if service == "HIVE":
            tez_updated = ensure_tez()
        if service == "HIVE" and state == "STARTED":
            if repair_hive_runtime() or tez_updated:
                update_and_wait(path, {"ServiceInfo": {"state": "INSTALLED"}})
                state = "INSTALLED"
        if state == "INSTALLED":
            try:
                if service == "HIVE":
                    repair_hive_runtime()
                elif service == "RANGER":
                    repair_ranger_config()
                update_and_wait(path, {"ServiceInfo": {"state": "STARTED"}})
            except SystemExit as error:
                startup_failures.append(f"{service}: {error}")
                continue
            status, result = call("GET", path + "?fields=ServiceInfo/state")
            if status != 200 or result["ServiceInfo"]["state"] != "STARTED":
                startup_failures.append(f"{service}: 未达到 STARTED")
    summarize()
    if startup_failures:
        raise SystemExit("服务启动失败：" + "; ".join(startup_failures))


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
    if len(sys.argv) > 7 and sys.argv[7] == "recover-hive":
        recover_hive_install()
    else:
        main()

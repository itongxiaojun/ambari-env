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

STACK, VERSION = "REDOOP", "9.2.0"
REPO_VERSION = "9.2.0"
BLUEPRINT = "bigtop-3node"
USER, PASSWORD = "admin", "admin"
NAMESERVICE = "bigtopcluster"
RANGER_ADMIN_PORT = 6080
HA_COMMON = ["ZOOKEEPER_SERVER", "ZOOKEEPER_CLIENT", "HDFS_CLIENT"]
STANDARD_COMMON = ["HDFS_CLIENT"]
RANGER_MASTER = ["RANGER_ADMIN", "RANGER_USERSYNC"]

# 精简集群：只部署 HDFS 与 RANGER；HA 模式下 ZOOKEEPER 是 HDFS HA 的必需依赖。
# 标准拓扑：1 NameNode + 1 SecondaryNameNode，DataNode 全节点，无 ZooKeeper。
# HA 拓扑：2 NameNode + 2 ZKFC（与 NN 同机）+ 3 JournalNode + 3 节点 ZooKeeper，
# DataNode 全节点；Ranger Admin/Usersync 在 master。
STANDARD_MASTER = ["NAMENODE", "SECONDARY_NAMENODE", "DATANODE"] + RANGER_MASTER + STANDARD_COMMON
STANDARD_WORKER = ["DATANODE"] + STANDARD_COMMON

HA_MASTER = ["NAMENODE", "ZKFC", "JOURNALNODE", "DATANODE"] + RANGER_MASTER + HA_COMMON
HA_SECONDARY = ["NAMENODE", "ZKFC", "JOURNALNODE", "DATANODE"] + HA_COMMON
HA_WORKER = ["JOURNALNODE", "DATANODE"] + HA_COMMON


def hdfs_default_fs():
    """客户端访问 HDFS 的 fs.defaultFS；HA 用 nameservice，标准模式用首节点 RPC。"""
    return f"hdfs://{NAMESERVICE}" if HA else f"hdfs://{FQDNS[0]}:8020"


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
                "xasecure.audit.destination.hdfs": "true",
                "xasecure.audit.destination.hdfs.dir": f"{hdfs_default_fs()}/ranger/audit",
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


def zk_quorum():
    return ",".join(f"{fqdn}:2181" for fqdn in FQDNS)


def journal_quorum():
    return ";".join(f"{fqdn}:8485" for fqdn in FQDNS[:3])


def configurations():
    """HA 模式下 HDFS 需要的 core-site / hdfs-site 配置。"""
    conf = []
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
    # Ranger HDFS 插件配置在蓝图阶段就写入：HDFS 安装时 package condition
    # should_install_ranger_hdfs_plugin 才能把插件包一起装上。
    by_type = {next(iter(item)): item for item in conf}
    for config_type, properties in ranger_hdfs_plugin_overrides().items():
        if config_type in by_type:
            by_type[config_type][config_type].update(properties)
        else:
            entry = {config_type: dict(properties)}
            conf.append(entry)
            by_type[config_type] = entry
    return conf


def topology():
    """返回 (host_groups, 每个组的主机)。"""
    if HA:
        if len(FQDNS) < 3:
            raise SystemExit("HA 模式至少需要 3 个节点（2 个 NameNode + 1 个 worker）")
        groups = [
            ({"name": "master", "cardinality": "1", "components": [{"name": n} for n in HA_MASTER]},
             [FQDNS[0]]),
            ({"name": "secondary-master", "cardinality": "1", "components": [{"name": n} for n in HA_SECONDARY]},
             [FQDNS[1]]),
            ({"name": "worker", "cardinality": str(len(FQDNS) - 2), "components": [{"name": n} for n in HA_WORKER]},
             FQDNS[2:]),
        ]
    else:
        groups = [
            ({"name": "master", "cardinality": "1", "components": [{"name": n} for n in STANDARD_MASTER]},
             [FQDNS[0]]),
        ]
        if len(FQDNS) > 1:
            groups.append(({"name": "worker", "cardinality": str(len(FQDNS) - 1),
                            "components": [{"name": n} for n in STANDARD_WORKER]}, FQDNS[1:]))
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
                    {"Repositories": {"repo_id": "bigtop920", "repo_name": f"Redoop {VERSION} (Nexus)",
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
        # 集群创建只完成安装（INSTALL_ONLY）；启动由 recover_services 按服务逐个发起。
        "provision_action": "INSTALL_ONLY",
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



def ensure_ha_initial_namenodes():
    """首次启动 HDFS HA 前设置初始 active/standby NameNode。

    Ambari 的 HDFS 启动脚本依赖 cluster-env 的
    dfs_ha_initial_namenode_active / dfs_ha_initial_namenode_standby：
    ZKFC 只有在 active 已设置时才自动 formatZK，standby NameNode 才会
    bootstrapStandby。Ambari 蓝图创建后这两个值为空，干净集群首次启动
    会在 ZKFC 等待/失败。这里在首次启动 HDFS 前写入持久化部署配置。
    """
    if not HA:
        return
    active, standby = FQDNS[1], FQDNS[0]
    env = current_config("cluster-env")
    updates = {
        "dfs_ha_initial_namenode_active": active,
        "dfs_ha_initial_namenode_standby": standby,
    }
    if all(env["properties"].get(k) == v for k, v in updates.items()):
        log(f"HA 初始 NameNode 已设置：active={active}, standby={standby}")
        return
    merge_config("cluster-env", updates, env)
    log(f"已设置 HA 初始 NameNode：active={active}, standby={standby}")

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


def _config_value_matches(key, current, expected):
    if current is None:
        return False
    if str(current) == str(expected):
        return True
    if str(expected).strip().lower() in ("true", "false", "yes", "no"):
        if str(current).strip().lower() == str(expected).strip().lower():
            return True
    # Ambari 对 password 属性 GET 返回 SECRET:... 引用，非空即视为已设置。
    return key.endswith("PASSWORD") and bool(str(current).strip())


PLUGIN_CONFIG_SERVICE = {
    "ranger-env": "RANGER",
    "hdfs-site": "HDFS",
    "ranger-hdfs-plugin-properties": "HDFS",
    "ranger-hdfs-security": "HDFS",
    "ranger-hdfs-audit": "HDFS",
    "ranger-hdfs-policymgr-ssl": "HDFS",
}


def ranger_hdfs_repo_credentials():
    """Ranger HDFS 仓库的配置用户凭据（与 Ranger Admin 用户口令分开保存）。"""
    directory = Path.home() / ".local" / "state" / "ambari-lab" / CLUSTER
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / "ranger-hdfs-repo.json"
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as output:
            credentials = {
                "repo_name": f"{CLUSTER}_hadoop",
                "username": "hdfs",
                "password": "Aa1!" + secrets.token_hex(16),
            }
            json.dump(credentials, output)
        log(f"Ranger HDFS 仓库凭据文件：{path}")
    except FileExistsError:
        credentials = json.loads(path.read_text())
    return credentials


def ranger_hdfs_plugin_overrides():
    """Ranger HDFS 插件在蓝图和启动前必须落到实际值的配置。"""
    repo = ranger_hdfs_repo_credentials()
    repo_name = repo["repo_name"]
    repo_dir = f"/etc/ranger/{repo_name}"
    audit_dir = f"{hdfs_default_fs()}/ranger/audit"
    return {
        "ranger-env": {
            "ranger-hdfs-plugin-enabled": "Yes",
            "xasecure.audit.destination.hdfs": "true",
            "xasecure.audit.destination.hdfs.dir": audit_dir,
        },
        "ranger-hdfs-plugin-properties": {
            "ranger-hdfs-plugin-enabled": "Yes",
            "REPOSITORY_CONFIG_USERNAME": repo["username"],
            "REPOSITORY_CONFIG_PASSWORD": repo["password"],
        },
        "ranger-hdfs-security": {
            "ranger.plugin.hdfs.service.name": repo_name,
            "ranger.plugin.hdfs.policy.rest.url": f"http://{FQDNS[0]}:{RANGER_ADMIN_PORT}",
            "ranger.plugin.hdfs.policy.cache.dir": f"{repo_dir}/policycache",
            # Ranger 是唯一授权源；否则 HDFS 原生 rwx 权限仍会在 Ranger 拒绝时放行。
            "xasecure.add-hadoop-authorization": "false",
        },
        "ranger-hdfs-audit": {
            "ranger.plugin.hdfs.ambari.cluster.name": CLUSTER,
            "xasecure.audit.destination.hdfs": "true",
            "xasecure.audit.destination.hdfs.dir": audit_dir,
        },
        "ranger-hdfs-policymgr-ssl": {
            "xasecure.policymgr.clientssl.keystore.credential.file": f"jceks://file{repo_dir}/cred.jceks",
            "xasecure.policymgr.clientssl.truststore.credential.file": f"jceks://file{repo_dir}/cred.jceks",
        },
        "hdfs-site": {
            "dfs.permissions.enabled": "true",
            "dfs.namenode.inode.attributes.provider.class":
                "org.apache.ranger.authorization.hadoop.RangerHdfsAuthorizer",
        },
    }


def ensure_ranger_hdfs_plugin_configs():
    """把 Ranger HDFS 插件配置收敛到实际值；返回是否修改了配置。"""
    overrides = ranger_hdfs_plugin_overrides()
    status, cluster = call("GET", f"/api/v1/clusters/{CLUSTER}?fields=Clusters/desired_configs")
    if status != 200:
        raise SystemExit(f"读取集群配置失败：HTTP {status}")
    available = cluster.get("Clusters", {}).get("desired_configs", {})
    pending = {}
    for config_type, wanted in overrides.items():
        if config_type not in available:
            raise SystemExit(f"集群缺少配置类型 {config_type}，无法启用 Ranger HDFS 插件")
        current = current_config(config_type)
        properties = current.get("properties", {})
        updates = {
            key: value for key, value in wanted.items()
            if not _config_value_matches(key, properties.get(key), value)
        }
        if updates:
            pending[config_type] = (current, updates)
    if not pending:
        log("Ranger HDFS 插件配置已就绪")
        return False
    groups = {}
    for config_type, (current, updates) in pending.items():
        service = PLUGIN_CONFIG_SERVICE[config_type]
        groups.setdefault(service, []).append((config_type, current, updates))
    for service, entries in groups.items():
        desired = []
        for config_type, current, updates in entries:
            properties = dict(current.get("properties", {}))
            properties.update(updates)
            desired.append({
                "type": config_type,
                "tag": f"ranger-hdfs-plugin-{time.time_ns()}",
                "properties": properties,
                "properties_attributes": current.get("properties_attributes", {}),
            })
        status, result = call("PUT", f"/api/v1/clusters/{CLUSTER}", {"Clusters": {"desired_config": desired}})
        if status not in (200, 201, 202):
            raise SystemExit(f"更新 Ranger HDFS 插件配置失败：HTTP {status} {result}")
        request_id = result.get("Requests", {}).get("id") if isinstance(result, dict) else None
        if request_id is not None:
            wait_request(request_id)
        log(f"已更新 {service} 的 Ranger HDFS 插件配置："
            + ", ".join(config_type for config_type, _, _ in entries))
    return True


def ranger_admin_api_base():
    """宿主机直连 Ranger Admin 的地址（Ambari 主机 API 给出节点容器 IP）。"""
    status, body = call("GET", f"/api/v1/clusters/{CLUSTER}/hosts?fields=Hosts/host_name,Hosts/ip")
    if status != 200:
        raise SystemExit(f"读取主机 IP 失败：HTTP {status}")
    for item in body.get("items", []):
        host = item.get("Hosts", {})
        if str(host.get("host_name", "")).lower() == FQDNS[0].lower() and host.get("ip"):
            return f"http://{host['ip']}:{RANGER_ADMIN_PORT}"
    raise SystemExit(f"未找到 {FQDNS[0]} 的节点 IP，无法连接 Ranger Admin")


def verify_ranger_hdfs_repository():
    """确认 NameNode 启动时的 setup_ranger_hdfs 已把 HDFS 仓库注册到 Ranger。"""
    credentials = ranger_credentials()
    repo_name = ranger_hdfs_repo_credentials()["repo_name"]
    url = ranger_admin_api_base() + "/service/public/v2/api/service?serviceType=hdfs"
    token = base64.b64encode(f"admin:{credentials['admin_password']}".encode()).decode()
    deadline = time.time() + 180
    last_error = "unknown"
    while time.time() < deadline:
        try:
            request = urllib.request.Request(url)
            request.add_header("Authorization", "Basic " + token)
            with urllib.request.urlopen(request, timeout=20) as response:
                repositories = json.loads(response.read())
                names = [item.get("name") for item in repositories]
                if repo_name in names:
                    log(f"Ranger HDFS 仓库已注册：{repo_name}")
                    return
                last_error = f"仓库列表中没有 {repo_name}：{names}"
        except Exception as error:
            last_error = str(error)
        time.sleep(10)
    raise SystemExit(f"Ranger HDFS 仓库未注册：{repo_name}（{last_error}）")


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
    # Ranger keeps Ambari's JDK 17 (its ranger_service.py adds Java 17 JAXB
    # module opens). Do not force it onto the Hadoop Java 8 baseline.
    ranger_java_home = "/usr/lib/jvm/java-17-openjdk-17.0.21.1.2-2.1.el8_10.x86_64"
    env["content"] = content.replace(
      "export JAVA_HOME={{java_home}}",
      "export JAVA_HOME=" + ranger_java_home,
    ).replace(
      "export JAVA_HOME=/usr/lib/jvm/jre-1.8.0-openjdk",
      "export JAVA_HOME=" + ranger_java_home,
    )
    merge_config("ranger-env", {**env, **passwords}, ranger_env)
    merge_config("ranger-admin-site", site)
    merge_config("ranger-ugsync-site", {
        "ranger.usersync.keystore.password": passwords["rangerusersync_user_password"],
    })


def _component_snapshot():
    status, body = call("GET", f"/api/v1/clusters/{CLUSTER}/hosts"
                        "?fields=Hosts/host_name,host_components/HostRoles/component_name,host_components/HostRoles/state")
    if status != 200:
        return []
    rows = []
    for item in body.get("items", []):
        host = item.get("Hosts", {}).get("host_name")
        for component in item.get("host_components", []):
            role = component.get("HostRoles", {})
            rows.append((host, role.get("component_name"), role.get("state")))
    return rows


def retry_start_failed_components():
    """对状态为 START_FAILED 的组件重试一次启动。"""
    retried = 0
    for host, component, state in _component_snapshot():
        if state != "START_FAILED" or not host or not component:
            continue
        path = f"/api/v1/clusters/{CLUSTER}/hosts/{host}/host_components/{component}"
        log(f"重试启动失败组件 {host}/{component}")
        try:
            update_and_wait(path, {"HostRoles": {"state": "STARTED"}})
        except SystemExit as error:
            log(f"重试 {host}/{component} 仍失败：{error}")
        retried += 1
    return retried

def recover_services():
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
            {"RequestInfo": {"context": "Retry failed component installs"},
             "Body": {"HostRoles": {"state": "INSTALLED"}}},
        )
    ensure_ha_core_site()
    ensure_ha_initial_namenodes()
    plugin_config_changed = ensure_ranger_hdfs_plugin_configs()
    if plugin_config_changed:
        status, result = call("GET", f"{cluster_path}/services/HDFS?fields=ServiceInfo/state")
        if status == 200 and result.get("ServiceInfo", {}).get("state") == "STARTED":
            log("Ranger HDFS 插件配置已更新，先停止 HDFS 以便带新配置重启")
            update_and_wait(f"{cluster_path}/services/HDFS", {"ServiceInfo": {"state": "INSTALLED"}})
    startup_failures = []
    # 按依赖顺序启动：RANGER 先于 HDFS，NameNode 启动时 setup_ranger_hdfs 需要 Ranger Admin 可用。
    for service in ("ZOOKEEPER", "RANGER", "HDFS"):
        path = f"{cluster_path}/services/{service}"
        status, result = call("GET", path + "?fields=ServiceInfo/state")
        if status == 404:
            continue
        if status != 200:
            raise SystemExit(f"读取 {service} 状态失败：HTTP {status}")
        state = result["ServiceInfo"]["state"]
        if state == "INSTALLED":
            try:
                if service == "RANGER":
                    repair_ranger_config()
                update_and_wait(path, {"ServiceInfo": {"state": "STARTED"}})
            except SystemExit as error:
                # Ambari 的启动脚本在重负载下可能在进程 exec 完成前检查命令行
                # 并返回 START_FAILED；组件实际随后会进入 STARTED。这里对
                # START_FAILED 组件做一次重试，再等待最多 60 秒确认服务正常。
                log(f"{service} 启动请求失败：{error}；检查并重试失败组件")
                retry_start_failed_components()
                deadline = time.time() + 60
                recovered = False
                while time.time() < deadline:
                    status, result = call("GET", path + "?fields=ServiceInfo/state")
                    state_now = result.get("ServiceInfo", {}).get("state") if status == 200 else None
                    failed_now = [
                        (host, component, state)
                        for host, component, state in _component_snapshot()
                        if state in ("START_FAILED", "INSTALL_FAILED")
                    ]
                    if state_now == "STARTED" and not failed_now:
                        recovered = True
                        break
                    time.sleep(5)
                if recovered:
                    log(f"{service} 组件已全部恢复 STARTED，按成功继续")
                    continue
                startup_failures.append(f"{service}: {error}")
                continue
            status, result = call("GET", path + "?fields=ServiceInfo/state")
            if status != 200 or result["ServiceInfo"]["state"] != "STARTED":
                startup_failures.append(f"{service}: 未达到 STARTED")
    summarize()
    if startup_failures:
        raise SystemExit("服务启动失败：" + "; ".join(startup_failures))
    verify_ranger_hdfs_repository()


def main():
    if HA and len(FQDNS) < 3:
        raise SystemExit("HA 模式至少需要 3 个节点")
    log(f"部署模式：{'HA（2 NN + 2 ZKFC + 3 JN + 3 ZK + Ranger）' if HA else '标准（1 NN + 1 SNN + Ranger）'}")
    ensure_repository_version()
    exists = cluster_exists()
    ensure_blueprint(rebuild=not exists)
    if exists:
        log(f"集群 {CLUSTER} 已存在，跳过创建")
    else:
        create_cluster()
    ensure_ha_core_site()
    ensure_ha_initial_namenodes()
    # Service startup is handled after installation by recover_services, which
    # starts ZOOKEEPER, RANGER, then HDFS (Ranger HDFS plugin needs Ranger Admin).
    summarize()


if __name__ == "__main__":
    if len(sys.argv) > 7 and sys.argv[7] == "recover-services":
        recover_services()
    else:
        main()

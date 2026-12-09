# Hive / Ranger 接入方案（借鉴旧部署器 `up` 的做法）

| 项 | 内容 |
| --- | --- |
| 日期 | 2026-12-09 |
| 目标 | 在 `terraform/lab/docker-cluster` 里加入 Hive 与 Ranger，并让两者稳定启动 |
| 结论 | **不需要 `MYSQL_SERVER`**；用一个自建 MariaDB，按旧部署器的配置方式（`Existing MySQL / MariaDB Database`）接入 Hive，Ranger 复用同一实例 |
| 依据 | 镜像内 `ambari_deploy` 的 Ansible 角色与 `cluster_templates/*.j2`（已归档到 [deployer/ambari-community](../deployer/ambari-community/README.md) 的兄弟目录，模板在镜像内） |

> **实施结果（2026-12-09 23:30）**：最终未采用下方“自建 MariaDB 共库”的原始结论。受 BIGTOP 栈 `hive_database` 约束，Hive 改用 Ambari 托管 `MYSQL_SERVER`，Ranger 改用 controller 上的 PostgreSQL；Tez 运行时切到 Java 8。下文保留原始分析作为背景，现状见 [进度 checklist](terraform-ambari-progress-checklist.md)。

---

## 1. 背景：我们卡在哪

把 HIVE、RANGER 加进 Terraform 蓝图后，Ambari 拓扑校验拒绝：

```text
400 Topology validation failed: Component [MYSQL_SERVER] must explicitly be set
in the blueprint when hive database is configured with the current settings.
HIVE service validation failed.
```

同时 HIVE_CLIENT 安装失败：

```text
cp --remove-destination /usr/share/java/mariadb-java-client.jar \
   /usr/bigtop/current/hive-client/lib/mariadb-java-client.jar
cp: cannot stat '/usr/share/java/mariadb-java-client.jar': No such file or directory
```

而旧的 `docker run … up --nodes 3` 却能把这套服务装起来——说明它走的是另一条配置路径。

## 2. 旧部署器怎么装 Hive / Ranger

### 2.1 数据库先行（Ansible `database` role，在 `prepare_nodes` 阶段）

`resources/ansible/playbooks/roles/database/tasks/database.yml` 在安装 Ambari 服务之前，按 `database` 变量（mysql / postgres）先建库建用户：

```text
Prepare the ambari database   → database_options.ambari_*
Prepare the hive database     → database_options.hive_db_*        （components 含 hive 时）
Prepare the ranger database   → database_options.rangeradmin_db_* （components 含 ranger 时）
Prepare the rangerkms database→ database_options.rangerkms_db_*   （components 含 ranger_kms 时）
```

也就是说：**库不是 Ambari 建的，是部署器提前建好的**，所以蓝图里不需要 `MYSQL_SERVER`。

### 2.2 Hive 的配置方式（关键证据）

`resources/cluster_templates/hive_configuration.json.j2`：

```jinja
"hive-env" : {
  {% if database == "mysql" or database == "mariadb" -%}
  "hive_database": "Existing MySQL / MariaDB Database",
  "hive_database_type": "mysql",
  {% endif -%}
  "hive_database_name": "{{ database_options.hive_db_name }}",
}
"hive-site" : {
  "javax.jdo.option.ConnectionDriverName": "com.mysql.jdbc.Driver",
  "javax.jdo.option.ConnectionURL": "jdbc:mysql://{{ database_hostname }}:{{ mysql_port }}/{{ hive_db_name }}",
  "javax.jdo.option.ConnectionUserName": "{{ hive_db_username }}",
  "javax.jdo.option.ConnectionPassword": "{{ hive_db_password }}",
  "ambari.hive.db.schema.name": "{{ hive_db_name }}"
}
```

对照栈定义（`BIGTOP/3.2.0/services/HIVE/configuration/hive-env.xml`），`hive_database` 是 `value-list`，**合法值只有四个**：

```text
New MySQL Database
Existing MySQL / MariaDB Database
Existing PostgreSQL Database
Existing Oracle Database
```

### 2.3 Ranger 的配置方式

`resources/cluster_templates/ranger_configuration.json.j2`：

```jinja
"admin-properties": {
  "DB_FLAVOR": "{{ database|replace('mariadb','mysql')|upper }}",
  "db_host": "{{ database_hostname }}",
  "db_name": "{{ rangeradmin_db_name }}",
  "db_user": "{{ rangeradmin_db_username }}",
  "db_password": "{{ rangeradmin_db_password }}",
  "policymgr_external_url": "http://{{ rangeradmin_hosts[0] }}:6080"
},
"ranger-admin-site": {
  "ranger.externalurl": "http://{{ rangeradmin_hosts[0] }}:6080",
  "ranger.jpa.jdbc.driver": "com.mysql.jdbc.Driver",
  "ranger.jpa.jdbc.url": "jdbc:mysql://{{ database_hostname }}:3306/{{ rangeradmin_db_name }}",
  "ranger.audit.source.type": "solr",
  "ranger.audit.solr.zookeepers": "<zk1>:2181,<zk2>:2181,<zk3>:2181/infra-solr"
}
```

Ranger 的建库同样发生在 Ansible 阶段（`rangeradmin_db_*`），Ranger 自己只做 schema 初始化。

### 2.4 与我们的实现对照

| 维度 | 旧部署器 | 我们（失败版本） | 结论 |
| --- | --- | --- | --- |
| Hive 的库 | 预建 MySQL/MariaDB 库 | 想在蓝图里写「已有 MySQL」，但值写成 `Existing MySQL Database`（非法枚举） | **改对枚举值即可** |
| Ranger 的库 | 预建库 + `db_*` 配置 | 走 PostgreSQL | 可改为同一 MariaDB |
| `MYSQL_SERVER` 组件 | 不使用 | Ambari 因默认值要求它 | 不需要，填对枚举后自动跳过 |
| JDBC 驱动 | 栈期望 `/usr/share/java/mariadb-java-client.jar` | 节点没装 `mariadb-java-client` | **节点预装该包** |

## 3. 根因

1. **拓扑校验**：相邻 Ambari 源码中的 `HiveServiceValidator` 仅在配置值等于默认值时要求 `MYSQL_SERVER`。目前没有证据表明错误枚举会回落到默认值。应在隔离环境提交两份除 `hive_database` 外相同的建集群请求，比较默认值与 `Existing MySQL / MariaDB Database`，记录实际安装包版本及响应。
2. **客户端安装**：安装脚本复制 `/usr/share/java/mariadb-java-client.jar`。部署前在每个 Hive 客户端节点检查该路径可读，并记录 RPM 版本。

## 4. 新方案：一个 MariaDB 同时服务 Hive 和 Ranger

```text
node1 (controller)
├── MariaDB 3306（scripts/mariadb-setup.sh）
│   ├── DB hive      ← user hive/hive        （Hive metastore schema）
│   └── DB ranger    ← user rangeradmin/rangeradmin（Ranger Admin schema）
├── Ambari Server 8080 → 宿主 28080
├── HiveServer2 10000 → 宿主 28010
└── Ranger Admin 6080 → 宿主 28060
```

### 4.1 组件（蓝图）

```text
master（node1）:
  HIVE_METASTORE, HIVE_SERVER, WEBHCAT_SERVER
  RANGER_ADMIN
  + 现有 HDFS/YARN/MR2/ZK/VM/HBASE 组件
all nodes:
  HIVE_CLIENT, HCAT
```

不使用 `MYSQL_SERVER`。

### 4.2 配置

```python
# hive-env：必须是这个精确值
{"hive-env": {
    "hive_database": "Existing MySQL / MariaDB Database",
    "hive_database_type": "mysql",
    "hive_database_name": "hive",
}}
# hive-site
{"hive-site": {
    "javax.jdo.option.ConnectionURL": "jdbc:mariadb://node1:3306/hive",
    "javax.jdo.option.ConnectionDriverName": "org.mariadb.jdbc.Driver",
    "javax.jdo.option.ConnectionUserName": "hive",
    "javax.jdo.option.ConnectionPassword": "hive",
    "ambari.hive.db.schema.name": "hive",
    "hive.metastore.uris": "thrift://node1:9083",
}}
# Ranger（同一 MariaDB；预建库，因此不让它再建库）
{"admin-properties": {
    "DB_FLAVOR": "MYSQL", "db_host": "node1",
    "db_name": "ranger", "db_user": "rangeradmin", "db_password": "<ranger-db-secret>",
}}
{"ranger-env": {
    "create_db_dbuser": "false",
    "ranger_admin_password": "admin", "admin_password": "admin",
    "ranger_privelege_user_jdbc_url": "jdbc:mariadb://node1:3306/ranger",
    "xasecure.audit.destination.solr": "false",
    "xasecure.audit.destination.db": "true",
}}
{"ranger-admin-site": {
    "ranger.jpa.jdbc.driver": "org.mariadb.jdbc.Driver",
    "ranger.jpa.jdbc.url": "jdbc:mariadb://node1:3306/ranger",
    "ranger.jpa.jdbc.user": "rangeradmin",
    "ranger.jpa.jdbc.password": "rangeradmin",
    "ranger.jpa.jdbc.dialect": "org.eclipse.persistence.jpa.dialect.mysql",
    "SQL_CONNECTOR_JAR": "/usr/share/java/mariadb-java-client.jar",
    "ranger.service.https.attrib.keystore.pass": "changeit",
    "ranger.audit.source.type": "db",
}}
```

### 4.3 节点依赖

`scripts/node-prepare.sh` 安装：`python39`、`java-17-openjdk-headless`、`diffutils`、**`mariadb-java-client`**。目标节点实际安装的 `2.7.1-2.el8` 将 JAR 放在 `/usr/lib/java`。节点准备脚本为 Hive 安装脚本期望的 `/usr/share/java/mariadb-java-client.jar` 建立兼容链接。

### 4.4 数据库准备（`scripts/mariadb-setup.sh`，已有）

- 装 `mariadb-server` 并启动；
- 建账号 `hive`/`rangeradmin`（各自只授权自己的库）；
- 建 `hive`、`ranger` 两个库（Ranger 需要 `ranger` schema，usersync/tagsync 未启用）。

### 4.5 幂等与校验

- `mariadb-setup.sh` 用 `CREATE ... IF NOT EXISTS`，可重复执行；
- 集群创建后脚本检查 `HIVE=STARTED`、`RANGER=STARTED`，失败则报错并打印容器日志提示；
- 从目标客户端网络运行 `HIVE_JDBC_URL=jdbc:hive2://<docker-host>:28010/default bash terraform/lab/docker-cluster/scripts/verify-hive.sh`（替换宿主机地址）。脚本建临时库，写入并读回一行，再清理。
- Ranger Admin 通过映射端口完成认证并读取策略列表。目标 BIGTOP 3.3.0 源码中的 `params.py` 从 `ranger-env` 读取 `create_db_dbuser`。目标机安装包也确认 `DB_FLAVOR` 来自 `admin-properties`。其余字段和预建库的 schema 初始化仍需验证。

## 5. 实施步骤

| 步骤 | 内容 | 预计 |
| --- | --- | --- |
| 1 | `scripts/mariadb-setup.sh` 增加 `ranger` 库/用户 | 5 min |
| 2 | `scripts/ambari-cluster.py`：去掉 `MYSQL_SERVER`；加 HIVE/RANGER 组件与上述配置 | 10 min |
| 3 | `scripts/node-prepare.sh`：加 `mariadb-java-client` | 已完成 |
| 4 | `main.tf`/`cluster-init.sh`：跑 `mariadb-setup.sh`；端口 `28010`、`28060` | 5 min |
| 5 | 在可丢弃的独立集群验证 Hive，再验证 Ranger 和共库 | 约 20–25 min |
| 6 | 更新 README/验证记录并提交 | 5 min |

## 6. 风险与回滚

| 风险 | 说明 | 应对 |
| --- | --- | --- |
| Hive schema 初始化失败 | `schematool` 用 MariaDB 驱动连库；若库不存在或权限不足会失败 | 建库先行 + 授权 `hive.*`；失败时看 `/var/log/hive/hadoop-hive-metastore-*.log` |
| Ranger 审计源 | 旧部署器用 Solr（`INFRA_SOLR` + ZK），我们先用 DB（少一个服务依赖） | 需要集中审计时再启 `SOLR` 服务并切 `ranger.audit.source.type=solr` |
| Ranger 插件 | 旧部署器默认启用 HDFS/Hive 插件；无策略时会拒绝访问 | 本期不启用插件，只跑 Ranger Admin |
| 单机 MariaDB | 单点 | lab 可接受；生产改外部 DB（改 `db_host` 即可） |
| 回滚 | 两服务加入会拉长启动时间、增加内存 | 独立实验集群可重建。存量接入按增量运维方案执行，先备份数据库并演练恢复 |

## 7. 待确认

1. Ranger 审计用 DB（本期）还是按旧部署器上 Solr（多一个 SOLR 服务 + 端口）？
2. Ranger 插件（HDFS/Hive 鉴权）是否要在本期启用（需要预置策略，否则会拒绝访问）？
3. Hive 的 `WEBHCAT_SERVER` 是否保留（旧部署器部署了，但实际很少用）？

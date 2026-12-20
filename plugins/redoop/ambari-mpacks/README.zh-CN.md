<!--
Licensed to the Apache Software Foundation (ASF) under one
or more contributor license agreements. See the NOTICE file
distributed with this work for additional information
regarding copyright ownership. The ASF licenses this file
to you under the Apache License, Version 2.0 (the
"License"); you may not use this file except in compliance
with the License. You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
-->

# Ambari 第三方管理包

[English](README.md) | 简体中文

> **合并快照说明：** 本副本于 2026-12-15 从 `fireflyer@192.168.100.103` 整理到
> `ambari-env` 仓库。每个服务只保留一个管理包：包含工作树独有的 `dbxio`、`haproxy`、
> `k8s`、`rustfs` 和较新的 `minio` 1.1.0.0；旧的 GENERIC/ARM64 `elasticsearch`、
> `minio-bigtop`、`minio-generic`、`rustfs-bigtop` 变体已移除。原
> `elasticsearch-bigtop` 包和 `ELASTICSEARCH_BIGTOP/1.0` 扩展已更名为
> `elasticsearch` 和 `ELASTICSEARCH/1.0`。各包的确切版本、来源分支和提交见
> [SOURCES.md](SOURCES.md)；本副本以 `release.json` 为准。

本仓库存放独立版本化的 Apache Ambari 第三方管理包，包括服务定义、配置模板和
运行时安装脚本。管理包的制作工具和 HTTP 客户端 `ambari-mpack` 位于 Ambari 核心
仓库。管理包描述 Ambari 如何管理服务；**导入管理包不会在主机上安装该服务**。

## 适用范围

目前的基础验收目标是使用 systemd 的 Rocky Linux 8/aarch64；MinIO BIGTOP、Cloudeon 平台扩展、Elasticsearch BIGTOP 和 Seata BIGTOP 扩展另外在 Rocky Linux 8 x86_64 上完成验收；etcd 的 BIGTOP 扩展已完成三成员现场验收；Milvus 的 BIGTOP 扩展已在 Rocky Linux 8 x86_64 上完成单节点现场验收（因 ETCD 占用 2379、TiDB PD 占用 12379，内嵌 etcd 使用 12479）；Nebula 的 BIGTOP 扩展已在 Rocky Linux 8 x86_64 上完成三组件现场验收；Doris 4.1.5 按主机选择 x86_64 或 aarch64 归档，并已在 x86_64 上完成单 FE/单 BE 现场验收（因 YARN 占用 8040，BE HTTP 端口使用 8041）；OnlyOffice 扩展已在 Rocky Linux 8 x86_64 上完成单节点现场验收；TiDB 扩展（TiDB、TiKV、PD 8.5.0）已在 Rocky Linux 8 x86_64 上完成单实例现场验收；JuiceFS 的 BIGTOP 扩展已在 Rocky Linux 8 x86_64 上完成真实 FUSE 挂载的单客户端和双客户端共享卷现场验收；Oracle AI Database 26ai 扩展（Free 版）已在 Rocky Linux 8 x86_64 上完成单节点现场验收（单实例；不含 RAC、Data Guard 或 TLS）；其余包仍只在 aarch64 上验证。仓库保留了 Ubuntu
定义，但本轮验收没有覆盖 Ubuntu。各组件 README 和
[验收记录](docs/five-component-implementation.md)列出已测版本、主机前提、拓扑
限制和仍待解决的安全能力。基础验收不等于生产环境或高可用认证。

完整商店包含一个共享包和三十九个服务包：

| 管理包 | 用途及重要前提 | 详细说明 |
| --- | --- | --- |
| `generic-base` | 服务包共用的定义 | [目录](mpacks/generic-base/) |
| `nginx` | 使用操作系统软件包管理 Nginx，不依赖 Hadoop 或 stack-select | [目录](mpacks/nginx/) |
| `postgresql` | 使用操作系统软件包管理 PostgreSQL，不依赖 Hadoop 或 stack-select | [目录](mpacks/postgresql/) |
| `rancher` | 面向既有 BIGTOP K8S 集群的 Rancher v2.16.0 服务，使用 Helm 部署单实例 Rancher 与独立 Traefik 入口；尚未做现场验收 | [README](mpacks/rancher/README.md) |
| `kyuubi` | 扩展 BIGTOP 的 Spark、Hadoop 和 ZooKeeper 环境 | [README](mpacks/kyuubi/README.md) |
| `airflow` | 独立 Python 环境及外部 PostgreSQL 14-18 数据库 | [README](mpacks/airflow/README.md) |
| `celeborn` | 固定版本的官方二进制包；基础单 Master 拓扑 | [README](mpacks/celeborn/README.md) |
| `dolphinscheduler` | 独立的运行时与配置 | [README](mpacks/dolphinscheduler/README.md) |
| `trino` | Trino 483 服务扩展，coordinator 1 + worker `1+`，Linux x86_64/aarch64；1.0.2.3 要求至少一个 worker，已在 node4 coordinator + node2/node3 workers 上线，服务/组件 `STARTED`，通过服务检查、版本检查、配置漂移与启停验收；已加入 HAProxy portal（`Trino UI`，`:18123/ui/`，28 links（Presto 加入后顺延）；当前服务配置 v1 `http-server.process-forwarded=true`）；组件启停/增删/服务卸载重装已测；Nexus 程序与插件已发布 | [README](mpacks/trino/README.md) |
| `presto` | Presto 0.300 服务扩展，REDOOP/9.2.0、Rocky Linux 8 x86_64、Java 17，coordinator 1 + worker `0+`，TPCH-only；初始三节点（node4 + node2/node3）验收后追加 node1 worker，最终为 node4 coordinator + node1/node2/node3 三 worker 四节点集群；最终 SERVICE_CHECK 991、VERSION_CHECK 992–995、四节点 STOP 989/START 990 全部通过；Nexus 程序与插件 1.0.0.3 已发布；限制：单 coordinator、无 HA/TLS/认证、仅 TPCH、HTTP `binary_url` 不支持、未验证 worker 移除/缩容 | [README](mpacks/presto/README.md) / [验收](docs/presto-acceptance.md) |
| `doris` | 面向 REDOOP/9.2.0 的 Apache Doris 4.1.5 单 FE/单 BE；按主机选择 x86_64 或 aarch64 官方归档；已完成 x86_64 单 FE/单 BE 现场验收 | [README](mpacks/doris/README.md) |
| `duckdb` | 面向 REDOOP/9.2.0 的 DuckDB 2.0.1 多节点 Quack 服务，运行于 Rocky Linux 8 x86_64；`DUCKDB_SERVER` 基数 `1+`，每主机独立实例、共享 token、全主机原生查询检查和每节点配置生效摘要；最终 1.0.0.2 已部署到 node1-node4，SERVICE_CHECK 1055、VERSION_CHECK 1049-1052 通过，数据/隔离/重启/漂移/恢复已测；Nexus 插件与程序产物已发布并匿名校验；静态校验 15 文件、17 项本包测试、全仓 840 tests OK（1 skipped） | [README](mpacks/duckdb/README.md) / [验收](docs/duckdb-acceptance.md) / [安装](docs/duckdb-install.md) |
| `minio` | 面向 REDOOP/9.2.0 的 MinIO RELEASE.2021-04-22T15-44-28Z 扩展，运行于 Rocky Linux 8 x86_64；支持单节点与多节点（MNMD），已完成 4×1 现场验收 | [README](mpacks/minio/README.md) |
| `elasticsearch` | 面向 REDOOP/9.2.0 的 Elasticsearch 8.19.5 扩展，运行于 Rocky Linux 8 x86_64；支持单节点/多节点（共享 CA TLS），现场验收见文档 | [README](mpacks/elasticsearch/README.md) |
| `etcd` | 面向 REDOOP/9.2.0 的 etcd 3.5.18 扩展，运行于 Rocky Linux 8 x86_64；已完成三成员现场验收，仅 HTTP 的实验室拓扑，服务检查会验证所有成员 | [README](mpacks/etcd/README.md) |
| `seata` | 面向 REDOOP/9.2.0 的 Apache Seata 2.5.0 TC Server 扩展，运行于 Rocky Linux 8 x86_64；单节点 file 模式，不含控制台 | [README](mpacks/seata/README.md) |
| `gravitino` | 面向 REDOOP/9.2.0 的 Apache Gravitino 1.3.0 元数据湖服务扩展，运行于 Rocky Linux 8 x86_64；一个 `GRAVITINO_SERVER`、JDK 17、HTTP/UI 8090，默认嵌入式 H2 实体库，可选外部 JDBC；单服务端，无 HA/认证/授权；已在 node1 上线，最终 SERVICE_CHECK 1097、VERSION_CHECK 1098 `APPLIED`，停启与 H2 metalake 数据保留已验证；HAProxy portal 已加入 `Gravitino UI`（18105/ui/）并通过 HTTP 验证；浏览器 UI 未验收；1.0.0.5 新增 17 个 Ambari 可配置的 Pinpoint/SkyWalking Java Agent 字段，SkyWalking 端到端已验证，Pinpoint 端到端因既有 HDFS/HBase 故障被阻塞 | [README](mpacks/gravitino/README.md) / [验收](docs/gravitino-acceptance.md) / [监控验收](docs/gravitino-monitoring-acceptance.md) |
| `seatunnel` | 面向 REDOOP/9.2.0 的 Apache SeaTunnel 3.1.0 Zeta hybrid 集群扩展，运行于 Rocky Linux 8 x86_64；JDK 17，18081 提供 REST API v2/Web UI，HTTP Basic Auth，本地文件 checkpoint，跨节点服务检查、FakeSource→Console 自检，已自动加入 HAProxy 18116 | [README](mpacks/seatunnel/README.md) |
| `skywalking` | Apache SkyWalking 11.1.0 OAP 及独立 Horizon UI 1.1.0/Node.js 24.24.0 LTS 组件，面向 REDOOP/9.2.0 的 Rocky Linux 8 x86_64；JDK 17；`SKYWALKING_SERVER` 与 `SKYWALKING_UI` 基数均为 1；REST/GraphQL 12800、gRPC 11800、外部 Elasticsearch 8.19.5 HTTPS。最终 `skywalking/1.1.0.1` 已在 node1 部署，服务/组件 `STARTED`，effective snapshot `eace2cc8…`。Ambari 拒绝为已部署服务新增组件，故按用户批准的方案 B 备份、停止/删除服务元数据后以双组件重新 ADD_SERVICE；`1.1.0.0` 的 live OAP 模板检查（420 个模板、约 1.52 MB）超过 1 MiB 上限，`1.1.0.1` 修复。最终 SERVICE_CHECK 1229、VERSION_CHECK 1230/1231、HAProxy 刷新/检查 1232/1233 与经门户 18123 的 admin 登录均通过。静态校验 20 文件、25 项本包测试、全仓 875 tests（9 failures/6 errors）、两次构建一致（mpack `68269585…`、bundle `0797644d…`）。Nexus 1.1.0.1 未发布；浏览器点击验收未执行。 | [README](mpacks/skywalking/README.md) / [UI 验收](docs/skywalking-ui-acceptance.md) / [UI 安装](docs/skywalking-ui-install.md) / [UI 开发](docs/skywalking-ui-development.md) / [1.0.0.1 验收](docs/skywalking-acceptance.md) |
| `streampark` | 面向 REDOOP/9.2.0 的 Apache StreamPark 2.1.7 控制台扩展，运行于 Rocky Linux 8 x86_64；支持单服务端内嵌 H2 或多服务端共享 MySQL 兼容元数据与 workspace，JDK 17，必须配置 Ambari 管理员口令；已在 node1/node2 部署并通过现场验收 | [README](mpacks/streampark/README.md) |
| `clickhouse` | 面向 REDOOP/9.2.0 的 ClickHouse 26.8.66.20 LTS 多服务端扩展，运行于 Rocky Linux 8 x86_64；`CLICKHOUSE_SERVER` `1+`、必须依赖既有 ZooKeeper、每主机一个 shard/单 replica（分片非 HA）；原生 9100/HTTP 8123/interserver 9009；原生 config/users 内容编辑、管理员/只读/cluster 三个口令、逐主机配置 digest 和全节点服务检查；三节点 live 验收已完成 | [README](mpacks/clickhouse/README.md) |
| `cloudberry` | 面向 REDOOP/9.2.0 的 Apache CloudBerry (Incubating) 2.2.0 扩展，运行于 Rocky Linux 8 x86_64；官方 RPM、可选 standby、primary/mirror segment、gpadmin SSH 引导、gpinitsystem 与 gpconfig 运行时配置；最终 1.0.0.2 修复 OpenSSH hostkey 生成和 coordinator 优先 STOP 顺序；已在 ambari-cluster 上线（4 primary + 4 mirror + standby），检查通过；Nexus 已发布 | [README](mpacks/cloudberry/README.md) |
| `milvus` | 面向 REDOOP/9.2.0 的 Milvus 2.6.3 扩展，官方 amd64 RPM、单节点 Standalone、Rocky Linux 8 x86_64；已完成单节点现场验收，内嵌 etcd 端口可配置以避开 ETCD 的 2379 冲突 | [README](mpacks/milvus/README.md) |
| `nebula` | 面向 REDOOP/9.2.0 的 NebulaGraph 3.8.0 扩展，运行于 Rocky Linux 8 x86_64；metad/storaged/graphd 已完成三组件现场验收（glibc 检测不再依赖 `platform.libc_ver`） | [README](mpacks/nebula/README.md) |
| `juicefs` | 面向 REDOOP/9.2.0 的 JuiceFS 1.4.2 FUSE 客户端扩展，运行于 Rocky Linux 8 x86_64；元数据引擎与对象存储为外部依赖；已完成单客户端和双客户端共享卷现场验收（SQLite 与共享 etcd 元数据、复用已有 MinIO bucket、真实 FUSE 挂载） | [README](mpacks/juicefs/README.md) |
| `onlyoffice` | 面向 REDOOP/9.2.0 的 OnlyOffice 文档服务器 9.0.2 扩展，运行于 Rocky Linux 8 x86_64；Nginx、PostgreSQL、RabbitMQ、Redis 为同机外部前置依赖；已在 node2 完成单节点现场验收（RabbitMQ 取自 GitHub、msttcore 字体取自 rpmfind、未安装默认可选插件） | [README](mpacks/onlyoffice/README.md) |
| `tidb` | 面向 REDOOP/9.2.0 的 TiDB、TiKV、PD 8.5.0 扩展，运行于 Rocky Linux 8 x86_64；PD 为必需组件，已完成单实例现场验收（因 ETCD 占用 2379/2380，PD 使用 12379/12380） | [README](mpacks/tidb/README.md) |
| `oceanbase` | 面向 REDOOP/9.2.0 的 OceanBase Database Community Edition 4.4.2.3 LTS observer 扩展，运行于 Rocky Linux 8 x86_64；`OCEANBASE_SERVER` 基数 `1+`、原生 `-o` 内容编辑、sys 租户引导、逐主机 `DBA_OB_SERVERS`/`GV$OB_PARAMETERS` 检查；**最终 1.0.0.2 已部署于 node2/node3/node4 三 Zone，SERVICE_CHECK/VERSION_CHECK `APPLIED`，配置漂移/停启/数据保留验收通过；Nexus `ambari-env/oceanbase/1.0.0.2/` 已发布；浏览器 UI 未执行**，不含 OBProxy/OBAgent/OCP/租户管理/HA | [README](mpacks/oceanbase/README.md) |
| `maxkey` | 面向 REDOOP/9.2.0 的 MaxKey 4.2.0 IAM/SSO 扩展，运行于 Rocky Linux 8 x86_64；单 `MAXKEY_SERVER`、JDK 21、nginx 网关；必须使用现有 `OCEANBASE` 服务作为外部 OceanBase 数据库（MySQL 协议，不安装 MySQL），需配置数据库与初始管理员口令；静态校验、40 项单测、全仓测试与隔离 OceanBase 入库/后端启动通过；未执行 Ambari 部署与 Nexus 发布 | [README](mpacks/maxkey/README.md) |
| `openldap` | 从固定源码归档构建的独立 OpenLDAP 2.6.16 | [README](mpacks/openldap/README.md) |
| `kerberos` | 单 Master MIT Kerberos KDC，默认使用服务自有的本地数据库，可选 OpenLDAP kldap 后端；BIGTOP 的 KERBEROS 客户端仍单独提供 | [README](mpacks/kerberos/README.md) |
| `cloudeon` | 安装 CloudEon v2.0.0-beta.2 平台服务端的 Ambari 服务扩展；单服务端、H2/MySQL，Kubernetes 集群需在安装后单独注册 | [README](mpacks/cloudeon/README.md) |
| `dbxio` | 面向 REDOOP/9.2.0 的 DBX Web 0.6.81 扩展，运行于 Rocky Linux 8 x86_64；单服务端、端口 4224，必须配置 `DBX_PASSWORD` | [README](mpacks/dbxio/README.md) |
| `haproxy` | 面向 REDOOP/9.2.0 的 HAProxy 3.4.9 服务扩展，运行于 Rocky Linux 8 x86_64；单服务端、受管配置编辑、统计页、服务门户与组件端点覆盖（`component_endpoints`，1.0.0.10） | [README](mpacks/haproxy/README.md) |
| `k8s` | 面向 REDOOP/9.2.0 的 Kubernetes 1.37.4 扩展，运行于 Rocky Linux 8 x86_64；单控制面，可选工作节点 | [README](mpacks/k8s/README.md) |
| `rustfs` | 面向 REDOOP/9.2.0 的 RustFS 1.0.7 扩展，运行于 Rocky Linux 8 x86_64；支持单节点与多节点（MNMD），已完成 4×1 现场验收 | [README](mpacks/rustfs/README.md) |
| `oracle` | 面向 REDOOP/9.2.0 的 Oracle AI Database 26ai（Free 版）23.26.4 单实例扩展，运行于 Rocky Linux 8 x86_64；一个 `ORACLE_SERVER`，CDB `FREE`/PDB `FREEPDB1`，监听 1521，不含 RAC/Data Guard/TLS/APEX；已完成单节点现场验收 | [README](mpacks/oracle/README.md) |
| `jumpserver` | 面向 REDOOP/9.2.0 的 JumpServer Community Edition 5.2.1 单节点扩展，运行于 Rocky Linux 8 x86_64；一个 `JUMPSERVER_SERVER`、私有 Docker daemon 与官方安装器、带四个必需 PASSWORD 属性的原生 `config.txt` 内容编辑、公开 health/web 服务检查；仅完成静态校验与构建，**尚未部署** | [README](mpacks/jumpserver/README.md) |
| `openbao` | 面向 REDOOP/9.2.0 的 OpenBao 2.7.4（MPL-2.0）密钥管理扩展，运行于 Rocky Linux 8 x86_64；单 `OPENBAO_SERVER` 主机、集成 Raft、仅 HTTP 的实验室监听 8200/8201、Shamir 初始化、内置 UI 与 KV 应用标记；最终 1.0.0.1（1.0.0.0 因初始化 API 超时导致首次启动失败）已在 node1 部署并验收：Python 3.10/3.6 各 25 项本包测试、SERVICE_CHECK/VERSION_CHECK、停启数据保留与配置漂移检测；已通过 REFRESH_PROXY_CONFIG 请求 1264/task 3363 与 HAPROXY_SERVICE_CHECK 请求 1265/task 3364 将 OpenBao UI 加入 HAProxy 门户（http://192.168.100.103:18115/ui/，34 条链接，宿主 nginx 发布 18100-18133）；Nexus 插件/程序已校验；未实现浏览器 UI 点击验收、多节点 HA、TLS 与生产级密钥托管 | [README](mpacks/openbao/README.md) / [验收](docs/openbao-acceptance.md) / [安装](docs/openbao-install.md) |

StreamPark 的实现、测试和打包记录见 [docs/streampark-acceptance.md](docs/streampark-acceptance.md)，多服务端现场验收已完成。
OpenBao 的实现、打包和单节点现场验收记录见 [docs/openbao-acceptance.md](docs/openbao-acceptance.md)，安装说明见 [docs/openbao-install.md](docs/openbao-install.md)。 另已完成 RustFS 1.0.7 与 OpenBao OIDC 的 Console SSO / STS 权限集成：通过 client `rustfs-console` 与 OpenBao 用户组（`readonly`/`readwrite`）映射 RustFS 内置策略，详见 [docs/openbao-rustfs-oidc-acceptance.md](docs/openbao-rustfs-oidc-acceptance.md) 与 [docs/openbao-rustfs-oidc-evidence.json](docs/openbao-rustfs-oidc-evidence.json)；OpenBao SSO 固定 Console 入口为 http://192.168.100.103:18134/rustfs/console/。
ClickHouse 的实现、测试、打包和三节点 live 验收记录见 [docs/clickhouse-acceptance.md](docs/clickhouse-acceptance.md)，安装说明见 [docs/clickhouse-install.md](docs/clickhouse-install.md)。最终包为 `clickhouse/1.1.0.2`，服务与组件已在 node2/node3/node4 `STARTED`，最终服务检查为 `APPLIED`。
CloudBerry 的实现、测试、打包、临时容器和 Ambari 集群上线验收记录见 [docs/cloudberry-acceptance.md](docs/cloudberry-acceptance.md)。最终 1.0.0.2 已在 `ambari-cluster` 上线，浏览器 UI 验收尚待执行。
Oracle AI Database 26ai 的实现、测试、打包和单节点现场验收记录见 [docs/oracle-acceptance.md](docs/oracle-acceptance.md)（1.0.0.2 行为验收）和 [docs/oracle-display-name-acceptance.md](docs/oracle-display-name-acceptance.md)（1.0.0.3 展示名更新）；仅支持单实例 Free 版。
JumpServer Community Edition 5.2.1 的实现、测试和构建验证记录见 [docs/jumpserver-acceptance.md](docs/jumpserver-acceptance.md)。首版为单节点并使用私有 Docker daemon；尚未执行 Ambari 导入、集群部署、浏览器 UI 或 Nexus 发布。
OceanBase Community Edition 4.4.2.3 observer 的实现、测试、确定性构建、Ambari 三节点部署和验收记录见 [docs/oceanbase-acceptance.md](docs/oceanbase-acceptance.md)。最终活动包为 `oceanbase/1.0.0.2`：服务 `OCEANBASE` 与组件 `OCEANBASE_SERVER` 已在 node2/node3/node4（三个 Zone）`STARTED`，最终 SERVICE_CHECK 630/task 1170、VERSION_CHECK 631/tasks 1171–1173 为 `APPLIED`；保存未应用配置漂移、停止/启动恢复与 SQL 数据保留通过；Nexus `ambari-env/oceanbase/1.0.0.2/` 已通过匿名 GET 与 SHA-256 校验。浏览器 UI 验收未执行。

Kerberos KDC 的实验室验收记录见 [docs/kerberos-acceptance.md](docs/kerberos-acceptance.md)。 可选 OpenLDAP 后端的容器验收记录见 [docs/kdc-ldap-acceptance.md](docs/kdc-ldap-acceptance.md)。
MinIO BIGTOP 的实验室验收记录见 [docs/minio-20210422-acceptance.md](docs/minio-20210422-acceptance.md)。
Cloudeon 平台扩展的实验室验收记录见 [docs/cloudeon-acceptance.md](docs/cloudeon-acceptance.md)。
Elasticsearch BIGTOP 的实验室验收记录见 [docs/elasticsearch-acceptance.md](docs/elasticsearch-acceptance.md)。
Doris 单 FE/单 BE 的实验室验收记录见 [docs/doris-acceptance.md](docs/doris-acceptance.md)。
etcd、Seata、Milvus、Nebula 的实现/测试/打包记录见 [docs/etcd-acceptance.md](docs/etcd-acceptance.md)、[docs/seata-acceptance.md](docs/seata-acceptance.md)、[docs/milvus-acceptance.md](docs/milvus-acceptance.md)、[docs/nebula-acceptance.md](docs/nebula-acceptance.md)、[docs/juicefs-acceptance.md](docs/juicefs-acceptance.md)。其中 etcd 已包含三成员现场验收记录，Seata 已包含单节点现场验收记录；Milvus 已包含单节点现场验收记录；Nebula 已包含三组件现场验收记录；JuiceFS 已包含单客户端和双客户端共享卷真实 FUSE 挂载现场验收记录。ONLYOFFICE 的实现/测试/打包记录见 [docs/onlyoffice-acceptance.md](docs/onlyoffice-acceptance.md)，已在 node2 完成单节点现场验收。TiDB 的实现/测试/打包与单实例现场验收记录见 [docs/tidb-acceptance.md](docs/tidb-acceptance.md)。

DuckDB 2.0.1 多节点实现、安装/升级说明和四节点现场验收见 [docs/duckdb-acceptance.md](docs/duckdb-acceptance.md) 与 [docs/duckdb-install.md](docs/duckdb-install.md)。最终包为 `duckdb/1.0.0.2`；服务 `DUCKDB` 及 node1-node4 的 `DUCKDB_SERVER` 均为 `STARTED`，最终生效快照 `5977baa4…`；Nexus `ambari-env/duckdb/1.0.0.2/` 与 `ambari-env/duckdb/2.0.1/` 已发布并匿名校验。这是四台独立 DuckDB 实例，不是分布式数据库；浏览器 UI 验收未执行。

`release.json` 是管理包路径和**精确管理定义版本**的权威索引。这些版本不代表主机
上已安装软件的版本。需要较小的交付包时，`profiles/infrastructure.json` 只选择
`generic-base`、`nginx` 和 `postgresql`。`tooling.lock` 记录匹配的制作工具及
manifest schema 版本。

## 构建完整商店

在隔离环境中使用 Python 3.10 或更新版本，从兼容的 Ambari 核心源码安装
`ambari-mpack`。选择工具版本前先核对 `tooling.lock`。以下命令假定已激活
Python 虚拟环境：

```sh
python3 -m pip install /path/to/ambari/dev-support/mpack
ambari-mpack --help
```

在本仓库根目录校验单个管理包，并按 `release.json` 构建所有当前版本：

```sh
ambari-mpack --json validate mpacks/nginx
ambari-mpack --json build --all --repository . --output dist --bundle mpackstore
```

构建结果包括 `dist/` 下独立版本的管理包归档，以及用于交付的
`dist/mpackstore.bundle.tar.gz`。分发时保持 bundle 完整。如只需基础设施包，
将 `--all` 换成 `--profile infrastructure` 并使用不同的 bundle 名称；如需指定
包，改用 `--packs generic-base,nginx,postgresql`。bundle 应包含全部必要依赖，
除非目标 Server 已导入这些依赖。这些选择方式都读取 `release.json` 中的
精确版本。构建 bundle 不会连接 Ambari Server。

## 导入并选择服务

目标 Ambari Server 必须支持 HTTP Management Packs API。在 Ambari 界面打开
**Management Packs**，上传 `dist/mpackstore.bundle.tar.gz`，选择
**Import Packages**。导入只注册商店中的包，不启用定义，也不运行包的 hook。
随后在 **Available Services** 中选择所需服务，指定新集群或兼容的现有集群。
Server 会解析必要的 provider 包和扩展绑定；选择一个服务不会部署 bundle 中的
全部服务。

也可以使用只通过 HTTP 与 Server 通信的 CLI：

```sh
ambari-mpack --server "$AMBARI_SERVER_URL" import dist/mpackstore.bundle.tar.gz
ambari-mpack --server "$AMBARI_SERVER_URL" services
```

执行前把 `AMBARI_SERVER_URL` 设为目标 Server 地址。使用私有 CA 的 HTTPS
连接应给 CLI 传入 `--ca-file`。交互式终端会安全提示输入 Ambari 密码；不要把密码
写在命令行或仓库文件中。自动化调用应通过受保护的环境或
密钥存储提供 `AMBARI_PASSWORD`。默认情况下，导入命令会等待操作结束。保存返回的
精确 operation ID；需要诊断时执行
`ambari-mpack --server "$AMBARI_SERVER_URL" operations show OPERATION_ID`。
若提交过程被中断，可使用 `operations resume SUBMISSION_ID` 恢复；不能仅凭
上传成功就认定导入完成。

## 配置、更新和恢复

[配置文件指南](docs/content-configuration.md)说明十项服务的完整内容编辑器，以及
原有标量配置的迁移行为。用户已保存的完整内容不会从包默认值静默重建。导入新版本
不会自动替换正在使用的定义，也不会升级主机软件；激活与部署是独立操作。定义变更
时应发布新的包版本并更新 `release.json`，不要覆盖已有版本的归档。

在线激活阶段执行的包 hook 必须声明 `scope: "DEFINITIONS"`，并遵守包的资源边界；
这一声明并不能隔离任意代码。PostgreSQL 参考实现的 BACKUP 会生成经过校验、关联
具体操作的归档；RESTORE 要求指定隔离目标，不会覆盖源数据库。它不提供自动故障
转移、多实例身份管理或任意前端插件。

本仓库的命令不会直接修改 Ambari Server 的文件系统或数据库。软件来源应通过
Ambari 仓库记录配置；验收结果应以权威操作状态和 Service Check 为准。

## 仓库导航

- `mpacks/`：版本化管理定义和组件各自的 README。
- `shared/`：由包声明引用的共享运行时辅助代码。
- `release.json`、`profiles/`、`tooling.lock`：版本选择和工具契约。
- `docs/content-configuration.md`：配置内容编辑与迁移。
- `docs/component-expansion-results.md` 和
  `docs/five-component-implementation.md`：验收证据与限制。
- `docs/component-expansion-plan.md`：SeaTunnel、Superset、Iceberg catalog 等
  潜在后续服务。

贡献者可运行 `python3 -m unittest discover -s tests -v` 检查本仓库的针对性测试。
增加服务时，不应顺带重复提供已有 BIGTOP 服务的 provider。

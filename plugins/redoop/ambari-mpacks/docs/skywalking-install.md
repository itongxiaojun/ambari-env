# SkyWalking 1.0.0.1 安装与部署说明

> **历史版本说明：** 本文描述历史部署的 **1.0.0.1**（Quick Link 为 OAP health）。后续
> `SKYWALKING_UI` 组件已通过 1.1.0.0 迁移部署，并在 1.1.0.1 修正 live 模板响应检查后完成
> 最终验收；当前生效版本为 **1.1.0.1**。安装与配置见
> [skywalking-ui-install.md](skywalking-ui-install.md)，最终验收见
> [skywalking-ui-acceptance.md](skywalking-ui-acceptance.md)，开发测试见
> [skywalking-ui-development.md](skywalking-ui-development.md)。  
> 适用于 `skywalking` 管理包 1.0.0.1（Apache SkyWalking OAP 11.1.0）；1.0.0.0 的基线部署与验收见验收记录。  
> 目标环境：`ambari-cluster`（`BIGTOP/3.3.0`，Rocky Linux 8 x86_64，Ambari 3.1.0）。
> 凭据请使用受保护的环境变量或 `0600` 文件，不要写入命令、日志、仓库或截图。

## 1. 产物位置

Nexus raw `ambari-env`：

| 内容 | 地址 |
| --- | --- |
| 插件 1.0.0.1 | <http://192.168.100.103:8081/repository/raw/ambari-env/skywalking/1.0.0.1/> |
| 程序 11.1.0 | <http://192.168.100.103:8081/repository/raw/ambari-env/skywalking/11.1.0/> |
| 插件归档 | `.../skywalking/1.0.0.1/skywalking-1.0.0.1.tar.gz` |
| 插件合集 | `.../skywalking/1.0.0.1/skywalking-mpackstore.bundle.tar.gz` |
| 官方程序归档 | `.../skywalking/11.1.0/apache-skywalking-apm-11.1.0-bin.tar.gz` |
| 校验清单 | 两个目录各自的 `SHA256SUMS`；程序归档另有 `.sha512` |

## 2. 前置条件

- Rocky Linux 8 x86_64、systemd；Ambari Agent 可用。
- Java 11、17、21 或 25；本包优先选择 JDK 17。
- 已有可达的 Elasticsearch/OpenSearch（本环境为 Elasticsearch 8.19.5，HTTPS 9200，启用认证）。
  SkyWalking 11.1.0 **不包含**嵌入式 H2/JDBC 存储。
- SkyWalking OAP 访问 Elasticsearch 的账号；本环境创建了专用文件用户 `skywalking`
  （`elasticsearch-users`，当前实验室配置为 `superuser`，生产环境应改用最小权限角色）。
- 若使用 HTTPS，需要一个包含 Elasticsearch CA 证书的 JKS truststore，放在
  `/etc/skywalking/ambari` 下（本环境为 `es-truststore.jks`）。本包既支持
  `SW_STORAGE_ES_SSL_JKS_PATH` + secrets 文件，也支持通过 JVM 参数
  `-Djavax.net.ssl.trustStore=...` 指定。
- 本包不提供 UI：SkyWalking 11.1.0 的 OAP 发行版已不再内置 UI，Horizon UI 是独立项目。
- 本包不安装 agent。

本环境曾因 Elasticsearch 数据盘使用率超过默认 high watermark 导致新索引分片无法分配。
安装前应确认数据盘空间；如现场无法立即扩容，需要由运维评估是否临时提高 watermark，
并记录该环境变更（本次验收记录中有具体证据）。

## 3. 校验、测试和打包

```sh
cd /home/fireflyer/work/ambari-mpacks
ambari-mpack --json validate mpacks/skywalking
python3 -m unittest tests.test_skywalking -v
ambari-mpack --json build --packs skywalking --repository . \
  --output <新输出目录> --bundle mpackstore
```

`skywalking-1.0.0.1.tar.gz` 和 `mpackstore.bundle.tar.gz` 的 SHA-256 记录在
`SHA256SUMS` 和验收记录中。

## 4. 导入、启用、绑定并添加服务

导入只注册定义，不等于安装：

```sh
ambari-mpack --json --server "$AMBARI_SERVER_URL" import dist/mpackstore.bundle.tar.gz
```

本环境实际使用的操作 ID：

- IMPORT：`72543609-9e67-493f-a96f-21f330bdde60`
- ENABLE：`3a907647-44f0-4249-abb0-43735bd49280`
- BIND（`SKYWALKING/1.0` 绑定到 `BIGTOP/3.3.0`）：`0e2661ea-71e6-4367-9f76-62a2c974cbb4`

若 CLI 的 `enable`/`bind` 因目录查询缓慢或本地目录选择问题不可用，可直接通过
Management Packs API 提交计划与操作：

```text
POST /api/v1/mpack_plans                    # ENABLE / BIND mutation
POST /api/v1/mpack_operations               # {"schema_version":1,"plan_id":"..."}
GET  /api/v1/mpack_operations/<operation-id>
```

使用 `X-Requested-By: ambari`，并携带 Ambari 认证。不要绕过定义目录直接伪造服务。

添加服务（`ADD_SERVICE` 请求体本身作为 HTTP body，不要再套 `RequestInfo`）：

```text
POST /api/v1/clusters/ambari-cluster/services
```

示例配置（JSON 片段，密码替换为实际受保护值）：

```json
{
  "operation_type": "ADD_SERVICE",
  "stack_name": "BIGTOP",
  "stack_version": "3.3.0",
  "provision_action": "INSTALL_ONLY",
  "services": [{"name": "SKYWALKING", "provision_action": "INSTALL_ONLY"}],
  "components": [{
    "name": "SKYWALKING_SERVER",
    "hosts": [{"fqdn": "node1.ambari-cluster.local"}]
  }],
  "configurations": [{
    "skywalking-env": {
      "properties": {
        "storage_host": "node1.ambari-cluster.local",
        "storage_port": "9200",
        "storage_protocol": "https",
        "storage_namespace": "skywalking",
        "storage_user": "skywalking",
        "storage_password": "<ES_PASSWORD>",
        "storage_truststore_path": "",
        "storage_truststore_password": "",
        "java_home": "",
        "heap_size": "2g",
        "metaspace_size": "512m",
        "data_directory": "/var/lib/skywalking",
        "log_directory": "/var/log/skywalking"
      }
    }
  }]
}
```

添加完成后服务/组件处于 `INSTALLED`；再切换为 `STARTED`：

```text
PUT /api/v1/clusters/ambari-cluster/services/SKYWALKING
{"ServiceInfo":{"state":"STARTED"}}
```

## 5. 本环境实际使用的配置要点

- 存储：`https://node1.ambari-cluster.local:9200`，命名空间 `skywalking`，专用用户 `skywalking`。
- 口令只通过 Ambari PASSWORD 配置写入
  `/etc/skywalking/ambari/es-secrets.properties`（0600），OAP 通过
  `SW_ES_SECRETS_MANAGEMENT_FILE` 读取。
- HTTPS：JKS 由 Elasticsearch CA 生成；本环境最终通过 `skywalking-jvm` 内容中的
  `-Djavax.net.ssl.trustStore=/etc/skywalking/ambari/es-truststore.jks` 和
  `-Djavax.net.ssl.trustStorePassword=<TRUSTSTORE_PASSWORD>` 指定（密码使用受保护的配置值，
  这里不记录实际口令；`storage_truststore_*` 也受支持）。
- `skywalking-oap-env` 追加了 Elasticsearch 超时和副本设置：
  ```text
  SW_STORAGE_ES_RESPONSE_TIMEOUT=120000
  SW_STORAGE_ES_SOCKET_TIMEOUT=120000
  SW_STORAGE_ES_CONNECT_TIMEOUT=10000
  SW_STORAGE_ES_INDEX_REPLICAS_NUMBER=0
  ```
  这些设置用于适配本环境较慢的存储 I/O；不是包默认值。

## 6. 验收命令

服务检查：

```text
POST /api/v1/clusters/ambari-cluster/requests
{
  "RequestInfo": {
    "context": "SKYWALKING Service Check",
    "command": "SKYWALKING_SERVICE_CHECK",
    "operation_level": {"level": "CLUSTER", "cluster_name": "ambari-cluster"}
  },
  "Requests/resource_filters": [{"service_name": "SKYWALKING"}]
}
```

版本检查：

```text
POST /api/v1/clusters/ambari-cluster/requests
{
  "RequestInfo": {
    "context": "SKYWALKING version check",
    "command": "VERSION_CHECK",
    "operation_level": {
      "level": "host_component",
      "cluster_name": "ambari-cluster",
      "service_name": "SKYWALKING",
      "component_name": "SKYWALKING_SERVER",
      "host_name": "node1.ambari-cluster.local"
    }
  },
  "Requests/resource_filters": [{
    "service_name": "SKYWALKING",
    "component_name": "SKYWALKING_SERVER",
    "hosts": "node1.ambari-cluster.local"
  }]
}
```

OAP 健康端点：`http://node1.ambari-cluster.local:12800/healthcheck`（200 健康；503 不健康）。
服务检查还验证 systemd 单元、已应用配置摘要和 gRPC 11800 端口。

## 7. 停止、重启和数据

- 停止服务不会删除 `/var/lib/skywalking`、`/etc/skywalking/ambari` 或 Elasticsearch 索引。
- 修改配置后必须重启 SkyWalking 服务；仅保存不会重新生成 `runtime.json`。
- 服务检查会比较 Ambari 下发的配置与主机上已应用的 `runtime.json`/secrets，
  并验证 `started.json`，因此“保存但未重启”会失败。
- 卸载定义不会自动清理主机目录或 ES 索引。


## 8. Quick Links 与 HAProxy

`skywalking` 1.0.0.1 在服务定义中加入 Ambari Quick Link **SkyWalking OAP Health**：

- 组件：`SKYWALKING_SERVER`
- URL 模板：`%@://%@:%@/healthcheck`
- 端口配置：`skywalking-env/rest_port`，默认 `12800`
- 该链接打开 OAP 的 HTTP 健康检查端点；SkyWalking 11.1.0 不包含浏览器 UI，
  因此这不是 UI 入口。

HAProxy 的 `haproxy-proxy` 默认使用 `ambari_source=local`，从当前生效定义快照读取
Quick Links，并在 `REFRESH_PROXY_CONFIG`（或配置/启动刷新）时自动生成路由。定义更新后，
在当前集群执行：

```text
POST /api/v1/clusters/ambari-cluster/requests
{
  "RequestInfo": {
    "context": "Refresh HAProxy proxy config for SkyWalking Quick Link",
    "command": "REFRESH_PROXY_CONFIG",
    "operation_level": {
      "level": "host_component",
      "cluster_name": "ambari-cluster",
      "service_name": "HAPROXY",
      "component_name": "HAPROXY_SERVER",
      "host_name": "node1.ambari-cluster.local"
    }
  },
  "Requests/resource_filters": [{
    "service_name": "HAPROXY",
    "component_name": "HAPROXY_SERVER",
    "hosts": "node1.ambari-cluster.local"
  }]
}
```

本环境生成后的入口为
<http://192.168.100.103:18121/healthcheck>，服务门户为
<http://192.168.100.103:18080/>。由于 HAProxy 当前使用 `port` 模式并从 `18100` 顺序分配端口，
插入 `SKYWALKING` 后，排序在它之后的 `streampark`、`tidb`（含 PD/TiKV）、`trino`、
`victoriametrics`、`yarn`、`zookeeper` 端口均顺延 1。采用此方式前应通知依赖这些门户
URL 的使用者，或在维护窗口切换为 `vhost` 模式。

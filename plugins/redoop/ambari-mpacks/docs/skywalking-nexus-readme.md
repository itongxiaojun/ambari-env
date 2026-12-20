# Apache SkyWalking 11.1.0 的 Ambari 管理包（1.0.0.1）

本目录是 **`skywalking` 管理包 1.0.0.1** 的分发产物，服务于 Apache Ambari 3.1.0 的
`BIGTOP/3.3.0` 栈。它管理 Apache SkyWalking **OAP 11.1.0** 的单节点部署。

## 产物

| 文件 | 说明 |
| --- | --- |
| `skywalking-1.0.0.1.tar.gz` | 管理包归档，供 `ambari-mpack` 校验、导入和构建 |
| `skywalking-mpackstore.bundle.tar.gz` | 包含 `skywalking` 的 store 合集 bundle |
| `README.md` | 本文件 |
| `INSTALL.md` | 前置条件、配置、Quick Links 和部署步骤 |
| `skywalking-acceptance.md` | 2026-12-19 的完整验收证据（含 1.0.0.0 基线与 1.0.0.1 增量） |
| `skywalking-quicklinks-evidence.json` | 1.0.0.1 Quick Links / HAProxy 增量验收的结构化证据 |
| `LICENSE` / `NOTICE` | 管理包许可证和声明 |
| `SHA256SUMS` | 本目录文件的 SHA-256 |

## 内容与限制

- 服务/组件：`SKYWALKING` / `SKYWALKING_SERVER`（MASTER，基数 1）。
- OAP REST/GraphQL `12800`，gRPC `11800`，systemd 单元 `ambari-skywalking-oap.service`。
- 存储使用外部 Elasticsearch/OpenSearch；11.1.0 不再提供嵌入式 H2/JDBC 存储。
- 11.1.0 的 OAP 发行版不包含 UI；Horizon UI 是独立项目，本包不提供。
- 无 OAP HA、TLS、认证或授权；本实验室使用 JVM truststore 访问 HTTPS Elasticsearch。
- 本环境 Elasticsearch 文件用户为 `superuser`，且 ES 集群 transient disk watermark 被
  临时调整；这些属于现场环境限制，不是生产推荐配置。

## Quick Links 与 HAProxy

1.0.0.1 新增 Ambari Quick Link **SkyWalking OAP Health**，指向
`http://<SKYWALKING_SERVER>:<rest_port>/healthcheck`。1.0.0.1 不包含 Web UI，
该链接是 OAP 健康检查端点，不是 UI 入口。

HAProxy 的 local 发现会从生效定义快照读取该 Quick Link；执行 `REFRESH_PROXY_CONFIG`
后，服务门户会自动增加对应路由。本环境生成后的地址为
<http://192.168.100.103:18121/healthcheck>，门户为
<http://192.168.100.103:18080/>。

**注意：** HAProxy 使用 `port` 模式按字母顺序分配前端端口。加入 SkyWalking 后，
`streampark`、`tidb`（含 PD/TiKV）、`trino`、`victoriametrics`、`yarn`、`zookeeper`
的既有门户端口顺延 1。依赖这些 URL 的环境应同步更新，或改用 `vhost` 模式。

## 验收状态

2026-12-19 已完成 1.0.0.0 基线上线和 1.0.0.1 Quick Links 增量验收。当前生效包为
1.0.0.1，`SKYWALKING` 服务/组件和 `HAPROXY` 均为 `STARTED`。1.0.0.1 更新后
`SERVICE_CHECK` 请求 1188 / task 3268、`VERSION_CHECK` 请求 1190 / task 3270 均
`COMPLETED`；HAProxy 刷新请求 1183 / task 3263、HAProxy 服务检查请求 1186 / task 3266
均 `COMPLETED`。Quick Link 经 Ambari API、HAProxy manifest 和 HTTP 路由验证；
浏览器点击式 UI 验收未执行。详细记录见 `skywalking-acceptance.md`。

## 安装

见 `INSTALL.md`。**导入不等于部署**：需要依次导入 bundle、启用/绑定定义，再通过
Ambari 添加服务并启动。

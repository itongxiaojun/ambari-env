# SkyWalking 1.0.0.0 / 1.0.0.1 验收记录

> 日期：2026-12-19（Asia/Shanghai）  
> 状态：**记录时已上线并完成集群验收**（`ambari-cluster`，node1）；当时生效包为 **1.0.0.1**（含 Quick Links / HAProxy 增量），1.0.0.0 为首版基线上线。最终当前生效版本为 **1.1.0.1**，见 [skywalking-ui-acceptance.md](skywalking-ui-acceptance.md)。  
> 提示词：[plugins/docs/2026-12-19-skywalking-mpack-prompt.md](../../docs/2026-12-19-skywalking-mpack-prompt.md)  
> 安装说明：[skywalking-install.md](skywalking-install.md)  
> 包路径：`mpacks/skywalking`
>
> **历史部署记录：** 本记录对应当时已部署的 **1.0.0.1**。后续 `SKYWALKING_UI`
> （Horizon UI + Node）经 1.1.0.0 迁移部署，并由 1.1.0.1 修正 live 模板响应检查后完成最终验收；
> 最终记录见 [skywalking-ui-acceptance.md](skywalking-ui-acceptance.md)、
> [skywalking-ui-install.md](skywalking-ui-install.md) 与
> [skywalking-ui-development.md](skywalking-ui-development.md)。
>
> 第 1–10 节保留 1.0.0.0 首版上线证据；1.0.0.1 的 Quick Links/HAProxy 增量验收见第 11 节。

## 1. 范围与版本

- 管理包：`skywalking` **1.0.0.1**（当前）；`1.0.0.0` 为 2026-12-19 首版基线
- 扩展 / 服务定义：`SKYWALKING/1.0`
- 服务 / 组件：`SKYWALKING` / `SKYWALKING_SERVER`（MASTER，基数 1）
- 被管理软件：Apache SkyWalking OAP **11.1.0**，Apache-2.0
- 平台：Rocky Linux 8 x86_64、systemd
- JDK：本环境实际使用 `java-17-openjdk-17.0.21.1.2-2.1.el8_10.x86_64`
- 拓扑：单节点 OAP，node1；REST/GraphQL 12800，gRPC 11800
- 存储：外部 Elasticsearch **8.19.5**，`https://node1.ambari-cluster.local:9200`，命名空间 `skywalking`
- 11.1.0 不包含 UI；本包不安装 Horizon UI 或 SkyWalking Agent。

## 2. 产物与摘要

| 产物 | SHA-256 |
| --- | --- |
| `skywalking-1.0.0.0.tar.gz` | `4f7e480f76b5dc751fd9ba02306e3ba1aa0c69ee47048c05d58a13ad94bd5e40` |
| `skywalking-mpackstore.bundle.tar.gz`（构建时文件名 `mpackstore.bundle.tar.gz`） | `73f00bc8703c699585efd9b13fd6e574ce293522239fb8c8d12888852a2c20ac` |
| `apache-skywalking-apm-11.1.0-bin.tar.gz` | `c9c3593ee38bc6c1a0f576e4f064f6c9f62a1214a37e0e6584cad994e9ad2156` |
| 程序归档 SHA-512 | `1ba4de809d9a4c6c0ed71cbf89e6773d4fce07c3829e3a5d7c83158839ea91be1d7d6cb9d4ad436907287870dd14c0d60ec8f48089dbba2560a336cfe20e2439` |

Nexus raw `raw/ambari-env` 目录：

- 插件：<http://192.168.100.103:8081/repository/raw/ambari-env/skywalking/1.0.0.0/>
- 程序：<http://192.168.100.103:8081/repository/raw/ambari-env/skywalking/11.1.0/>
- 1.0.0.1 插件（当前）：<http://192.168.100.103:8081/repository/raw/ambari-env/skywalking/1.0.0.1/>

上传内容包含归档、bundle、README、INSTALL、LICENSE、NOTICE、本验收记录及 `SHA256SUMS`。

## 3. 验证层次与结果（1.0.0.0 基线）

| 层次 | 结果 |
| --- | --- |
| 静态校验 | `ambari-mpack --json validate mpacks/skywalking`：15 个文件，`STATIC`，版本 `1.0.0.0` |
| 本包单元测试 | 14 tests，Python 3.14.3 和 Python 3.6.8 均为 `OK` |
| 全仓库回归 | 864 tests，`FAILED (failures=9, errors=6)`；与不含本包的 850-test 基线具有完全相同的失败/错误测试名（全部属于其他包或测试环境，详见第 8 节） |
| 确定性构建 | 两次独立构建产物 SHA-256 完全一致；归档 23 个文件，无 `__pycache__`/`._*` |
| 导入 / 启用 / 绑定 | 均成功，记录见第 4 节 |
| 集群部署 | `ADD_SERVICE` 请求 1150 `COMPLETED`；最终服务与组件 `STARTED` |
| SERVICE_CHECK | 最终请求 **1177** / task **3254** `COMPLETED`，exit 0 |
| VERSION_CHECK | 最终请求 **1178** / task **3255** `COMPLETED`，exit 0 |
| 停止 / 启动 | 停启请求 1160/1162、1166/1167、1175/1176 均完成；停止时检查失败，启动后恢复 |
| 配置漂移 | 保存配置但不重启：请求 1165 失败；执行停止/启动后恢复；随后恢复默认配置并重新通过检查 |
| UI 验收 | **浏览器 UI 验收未执行**；全部验收通过 REST/API/CLI 和主机观察完成 |

## 4. 导入、启用和绑定证据

| 动作 | 标识 |
| --- | --- |
| IMPORT | operation `72543609-9e67-493f-a96f-21f330bdde60`，`phase=SUCCEEDED`，effective snapshot `1e0f1a8ccd426cdf2b19be6e8b4df435658650814157f26adb52ddf59c370385`，plan digest `d048359c3612f6581def17aece38fe9d2c358460cde129090065101dac9cca5a` |
| ENABLE `skywalking/1.0.0.0` | plan `7d1c927b-9918-49d8-b002-326945e26d00`，digest `1b1112554b85b6ecfaf45baf7171704aaeb611ab4506a830d31a897e15b30313`，operation `3a907647-44f0-4249-abb0-43735bd49280`，`SUCCEEDED`，effective snapshot `10442c205ed2f01cbf663030fda6718729c6c93dca5344850e635da054704952` |
| BIND `SKYWALKING/1.0` → `BIGTOP/3.3.0` | plan `134f390b-e093-4595-8ab6-1515053576e7`，digest `9fdf064e3952dd84f4c1d6942ea04e920590c68370c9b86c8ca70ef4e3a7e08b`，operation `0e2661ea-71e6-4367-9f76-62a2c974cbb4`，`SUCCEEDED`，effective snapshot `c602493322747c041b92cfc60e9b8fc76e038c0cfaa3f218f2463e55dac1ef32` |
| ADD_SERVICE | request **1150** `COMPLETED`；服务 `SKYWALKING`、组件 `SKYWALKING_SERVER` 在 node1 为 `INSTALLED` |

说明：本环境 `ambari-mpack services` / `mpack_service_plans` 的服务目录查询和 CLI 选择受快照物化耗时影响；
实际 `ENABLE`/`BIND` 通过 `POST /api/v1/mpack_plans` + `POST /api/v1/mpack_operations` 提交，使用与
CLI 相同的 mutation 结构和 operation 校验；`ADD_SERVICE` 使用 Ambari 标准请求。

## 5. 初始启动失败与修复过程

> 失败记录保留，不把失败尝试写成已通过。

| 请求 | 结果 | 观察与修复 |
| --- | --- | --- |
| 1153 | FAILED | OAP 未 ready；OAP 日志创建 Elasticsearch 索引时出现 `ClosedSessionException` / `ClientFactory has been closed` |
| 1154 | FAILED | 重试仍失败；随后改用 JVM `-Djavax.net.ssl.trustStore` 信任配置，并保留 `storage_truststore_*` 为空 |
| 1155 | FAILED | Elasticsearch 索引创建 `ResponseTimeoutException`；随后将 ES `RESPONSE/SOCKET_TIMEOUT` 提高到 120 秒 |
| 1156 | FAILED | 仍为 `ResponseTimeoutException`，并出现 `resource_already_exists_exception`；检查发现 ES 数据盘使用率超过默认 high watermark，索引分片无法分配 |
| 1157 | COMPLETED | 将 ES 集群 transient disk watermark 调为 low=97%、high=98%、flood_stage=99% 后，索引转绿，OAP 启动成功 |

修复后的证据：

- OAP 单元 `ambari-skywalking-oap.service` 为 `active`，`http://127.0.0.1:12800/healthcheck` 返回 200，
  11800/12800 监听正常。
- Elasticsearch 索引为 `green`（见第 6 节）。
- 最终部署配置通过 `skywalking-jvm` 使用 JKS truststore；`skywalking-env/storage_truststore_*` 为空。
- ES 的 transient watermark 修改仍保留在当前 ES 集群中，记录为现场环境变更；应在数据盘扩容/清理后恢复为默认值。

## 6. 存储/运行证据

### 6.1 最终已应用运行配置

`/etc/skywalking/ambari/runtime.json` 关键字段：

- `version=11.1.0`
- `host=node1.ambari-cluster.local`
- `rest_port=12800`，`grpc_port=11800`
- `storage_protocol=https`，`storage_host=node1.ambari-cluster.local`，`storage_port=9200`
- `storage_namespace=skywalking`，`storage_authenticated=true`
- `storage_truststore=""`
- `java_home=/usr/lib/jvm/java-17-openjdk-17.0.21.1.2-2.1.el8_10.x86_64`
- `heap_size=2g`，`metaspace_size=512m`
- `configuration_sha256=eeb3886cd59eb48e58da4e4baf76f73cffddcb791e5ac263d8afa863c74fab78`
- `environment_sha256=a3eead889e1391088f823834eca83058a230b5b9b004589eef1148f33327ccf3`

`/etc/skywalking/ambari/started.json`：

```json
{"runtime_sha256": "55b931992c2d5f6ca2d98b67aec53e27f449afe11375dca5cfe3f245c8df79e1", "schema_version": 1}
```

systemd 最终环境包含 `SW_ES_SECRETS_MANAGEMENT_FILE=/etc/skywalking/ambari/es-secrets.properties`、
`SW_STORAGE_ES_RESPONSE_TIMEOUT=120000`、`SW_STORAGE_ES_INDEX_REPLICAS_NUMBER=0`，以及 JDK 17、
REST 12800、gRPC 11800。用于漂移测试的 `SW_CORE_RECORD_DATA_TTL=4` 已通过后续配置恢复删除。

### 6.2 Elasticsearch 索引

`_cat/indices/skywalking*` 中以下 11 个索引均为 `green open`：

```text
skywalking_log-20261218
skywalking_metrics-all-20261218
skywalking_browser_error_log-20261218
skywalking_zipkin_span-20261218
skywalking_segment-20261218
skywalking_otlp_span-20261218
skywalking_records-all-20261218
skywalking_gen_ai_evaluation_record-20261218
skywalking_ai_agent_session_flow-20261218
skywalking_ai_agent_session_data-20261218
skywalking_management
```

### 6.3 本环境对已有服务的操作

为使 SkyWalking 具备真实存储依赖，本次验收对已有环境做了以下变更（不是本管理包的自动行为）：

1. 通过 Ambari 请求 **1104** 启动原本处于 `INSTALLED` 的 `ELASTICSEARCH` 服务；四个
   `ELASTICSEARCH_NODE` 节点均变为 `STARTED`。
2. 在 Elasticsearch 中通过 `elasticsearch-users` 创建文件用户 `skywalking`，当前角色为
   `superuser`（仅用于本实验室；生产应改为最小权限角色）。口令保存在受保护的
   一个受保护的本机文件，未写入仓库/命令输出。
3. 使用 `/etc/elasticsearch/ambari/ca.crt` 生成 JKS
   `/etc/skywalking/ambari/es-truststore.jks`（`keytool`，alias `skywalking-es-ca`）。
4. 将 ES 集群 transient watermark 调为 `low=97%`、`high=98%`、`flood_stage=99%`，以适配
   当前数据盘高使用率，使 SkyWalking 索引分片可分配。该变更需运维知悉并后续恢复。
5. 为绕过 Ambari 快照物化在慢盘上的长时间 I/O，期间曾临时使用 tmpfs 缓存
   `/var/lib/ambari-server/mpack-store/snapshots`；所有新增快照随后已写回原持久化目录，
   tmpfs 与绑定挂载已卸载，Ambari 以正常持久化目录重新启动。最终 SkyWalking 服务不受影响。

## 7. 行为验收记录

### 7.1 正向检查

- 最终 `SERVICE_CHECK`：请求 **1177** / task **3254**，`COMPLETED`，exit 0。
- 最终 `VERSION_CHECK`：请求 **1178** / task **3255**，`COMPLETED`，exit 0。
- 更早的成功检查：请求 **1158** / task **3108**、请求 **1159** / task **3109**、请求 **1168** / task
  **3155**、请求 **1171** / task **3202** 均 `COMPLETED`，exit 0。
- 服务/组件最终均为 `STARTED`；OAP systemd 单元 `active`；`/healthcheck` 返回 200。

### 7.2 停止与恢复

1. 服务停止请求 **1160** `COMPLETED`；服务/组件变为 `INSTALLED`，systemd 单元为 `inactive`。
2. 停止状态执行服务检查，请求 **1161** `FAILED`，task **3111**，错误：
   `SkyWalking unit is not active on node1.ambari-cluster.local`。
3. 启动请求 **1162** `COMPLETED`；OAP 恢复 `active`，后续检查通过。
4. 配置漂移应用阶段再次停止/启动：请求 **1166** / **1167** 均 `COMPLETED`。
5. 恢复默认配置后再次停止/启动：请求 **1175** / **1176** 均 `COMPLETED`。

停止操作未删除 `/var/lib/skywalking`、`/etc/skywalking/ambari` 或 Elasticsearch 索引。

### 7.3 配置漂移

1. 通过 Ambari 保存新 `skywalking-oap-env` 内容（追加 `SW_CORE_RECORD_DATA_TTL=4`），
   tag `SKYWALKING_DRIFT_1797633902`，配置版本 **4**，未重启。
2. 服务检查请求 **1165** `FAILED`，task **3152**，错误：
   `SkyWalking saved configuration has not been applied on node1.ambari-cluster.local`。
   由此证明“保存但未重启”可被服务检查检出。
3. 通过停止/启动应用该配置；之后保存恢复配置（tag `SKYWALKING_RESTORE_1797634388`，
   配置版本 **5**，删除 TTL 漂移项），再次停止/启动并重新检查通过。
4. 最终 `started.json` 与 `runtime.json` 摘要一致，且 systemd 环境中不再含 TTL 漂移项。

### 7.4 版本检查重试说明

请求 1169 的 `VERSION_CHECK` 曾因 Ambari Agent 下载服务包资源时出现
`Connection refused` 而失败（环境瞬时问题，非服务脚本逻辑错误）；紧接的重试请求 1171
在 Ambari 可访问后 `COMPLETED`，最终 1178 再次成功。失败记录保留在此，不当作通过。

## 8. 全仓库回归明细（1.0.0.0 基线）

Python 3.6.8 容器内运行 `python3 -m unittest discover -s tests`：**864 tests**，
`FAILED (failures=9, errors=6)`。失败测试与不含 `skywalking` 的 850-test 基线完全相同：

- errors：`test_dolphinscheduler`（api-server）、`test_expansion` 导入、
  `test_jumpserver`、`test_nebula`、`test_onlyoffice`、`test_tidb`
- failures：`test_clickhouse` ×2、`test_dbx_ambari_connection_sync`、`test_elasticsearch`、
  `test_onlyoffice`、`test_seata` ×2、`test_seatunnel`、`test_streampark`

## 9. 未执行 / 已知限制

- 未执行浏览器 UI 验收；本包无 UI，Horizon UI 不在范围内。
- 未测试 OAP 多实例/HA、TLS、OAP 认证授权、Kerberos、外部 BanyanDB。
- 未在现代 ES/慢盘以外的性能场景做容量/压力测试。
- OAP 的 JDK 17 truststore 通过 JVM 参数指定；`storage_truststore_*` 配置项已实现但本环境最终未启用。
- Elasticsearch 文件用户为 `superuser`，且 ES 数据盘高水位设置了临时覆盖；生产需整改。
- 1.0.0.0 和 1.0.0.1 的 `source.json` 仍保留 `validation_status=IMPLEMENTED_PENDING_ACCEPTANCE`；
  包内 README 指向仓库验收记录。已发布归档在验收后不再改写，部署状态以本外部验收记录和根 README 为准。

## 10. 仓库状态

本仓库中相关变更（`plugins/` 为新增/未跟踪工作区，未提交、未推送）：见根 `plugins/README.md`
的 `skywalking` 条目和 `git status`。本验收未执行 `git push`。


## 11. 1.0.0.1 Quick Links / HAProxy 增量验收

### 11.1 包变更与构建

- 新版本：`skywalking` **1.0.0.1**；新增
  `extensions/SKYWALKING/1.0/services/SKYWALKING/quicklinks/quicklinks.json`，
  并在服务 `metainfo.xml` 中声明默认 `quicklinks.json`。
- Quick Link：`SkyWalking OAP Health`，组件 `SKYWALKING_SERVER`，
  URL 模板 `%@://%@:%@/healthcheck`，端口取 `skywalking-env/rest_port`（默认 12800）。
  这是 OAP 健康端点，不是 Web UI。
- 静态校验：`ambari-mpack --json validate mpacks/skywalking` → 16 个文件，
  `STATIC`，版本 `1.0.0.1`。
- 单元测试：15 tests，Python 3.14.3 和 Python 3.6.8 均为 `OK`。
- 全仓库回归：**865 tests**，`FAILED (failures=9, errors=6)`；失败/错误测试名与
  850-test 基线完全一致，仍全部属于其他包或测试环境。
- 确定性构建：两次独立构建结果一致：
  - `skywalking-1.0.0.1.tar.gz`：`6fac62a805351cf0e2e577c64d2a2f7e84b8ae76a815c27c196091b05343a4f3`
  - `skywalking-mpackstore.bundle.tar.gz`：`b6b983188b7689a08b3a6de83d46a1c7dd4438b565f96e043fe6228a0b26db2c`

### 11.2 导入与定义更新

| 动作 | 标识 |
| --- | --- |
| IMPORT 1.0.0.1 | operation `444d9894-7d53-4edb-95e5-bf89c12542bc`，`SUCCEEDED`；plan digest `2677d89faaa58a994c9b47eee91e7e9b829590cb4aa15a3a115af128ab812bb7`；effective snapshot `c77680561384d25a190cfa7c637bb43e3e8b3ec10a98ab87e949aa4e0594fc80` |
| UPDATE 1.0.0.0 → 1.0.0.1 | plan `5f49fd5c-b5be-4bff-af6b-d5f89d74b24e`，digest `5af8cd29002cc26440a1a1fdeefa65a7963e528e83dd6c3a730efaed5d779f28`；mutation `UPDATE`，`release_ids=[skywalking/1.0.0.0]`、新归档摘要、`bindings` 保留 `BIGTOP/3.3.0 ↔ SKYWALKING/1.0`、`maintenance=true`；`initializing_releases=[skywalking/1.0.0.1]`；operation `0d5ac934-aec9-4162-ae13-9b6beadc9332`，`SUCCEEDED`；effective snapshot `7ddd7624493689283c4a03e25dfddf33d00f6c8e8cc358d556a7bc07855f91c0`，generation 277 |

控制记录 `control/global` 的 active release 为 `skywalking/1.0.0.1`，无挂起操作；
`SKYWALKING` 服务/组件保持 `STARTED`，OAP 运行没有因定义更新而重启或重装。

### 11.3 Ambari Quick Links 与 HAProxy 路由

- Ambari API
  `GET /api/v1/stacks/BIGTOP/versions/3.3.0/services/SKYWALKING/quicklinks` 返回
  `default=true` 的 `quicklinks.json`，其中包含 `SkyWalking OAP Health`、
  `SKYWALKING_SERVER`、`/healthcheck` 和 `rest_port` 端口定义。
- 直连 OAP：`http://node1.ambari-cluster.local:12800/healthcheck` 返回 HTTP 200。
- HAProxy 刷新：请求 **1183** / task **3263**（`REFRESH_PROXY_CONFIG`）`COMPLETED`，exit 0；
  HAProxy 服务检查请求 **1186** / task **3266** `COMPLETED`，exit 0。
- HAProxy `portal.json` 链接数从 **30** 变为 **31**；新增
  `skywalking-skywalking-server`，标签 `SkyWalking OAP Health`，URL
  <http://192.168.100.103:18121/healthcheck>。`proxy-manifest.json` 的 source 为 `local`，
  新链接出现在 links 中，不再出现在 skipped。
- 经 HAProxy 访问健康端点返回 HTTP 200（`200 OK`）；服务门户
  <http://192.168.100.103:18080/> 返回 HTTP 200。
- 受 `port` 模式顺序分配影响，插入 SkyWalking 后以下既有门户端口顺延 1：
  `streampark-streampark-server`（18121→18122）、`tidb-tidb`（18122→18123）、
  `tidb-tidb-pd`（18123→18124）、`tidb-tikv`（18124→18125）、
  `trino-trino-coordinator`（18125→18126）、`victoriametrics-victoriametrics-server`
  （18126→18127）、`victoriametrics-vmagent`（18127→18128）、
  `yarn-resourcemanager`（18128→18129）、`zookeeper-zookeeper-server`（18129→18130）。
- 1.0.0.1 更新后的 SkyWalking 服务检查与版本检查再次通过：请求 **1188** / task **3268**
 （`SERVICE_CHECK`）和请求 **1190** / task **3270**（`VERSION_CHECK`）均 `COMPLETED`，exit 0。
- 未执行浏览器点击式 UI 验收；Ambari Quick Links API、HAProxy manifest 与 HTTP 路由已实测。
  由于没有 SkyWalking UI，该 Quick Link 明确指向健康端点。

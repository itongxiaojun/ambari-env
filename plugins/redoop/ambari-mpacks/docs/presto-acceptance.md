# Presto 1.0.0.3 验收记录

## 1. 状态与范围

- **当前状态：`DEPLOYED / ACCEPTED_WITH_LIMITATIONS`**（2026-12-17，Asia/Shanghai）。
- 2026-12-17 追加：共享 DBX 0.6.81 已新增连接 `ambari-dbx-presto`（`db_type=prestosql`），连接、catalog 浏览和 SQL 实测通过；服务复测 SERVICE_CHECK request **996** / task **2267** 通过。详见第 9 节。
- 最终管理包：`presto` **1.0.0.3**；扩展 `PRESTO/1.0`；服务 `PRESTO`；
  `PRESTO_COORDINATOR` 基数 `1`、`PRESTO_WORKER` 基数 `0+`。
- 被管理软件：Presto（PrestoDB）**0.300**，Apache-2.0；官方归档
  `presto-server-0.300.tar.gz`，686,448,511 字节，SHA-512
  `b440ad7e47875402ff8e6e86b9e0943abd0a0a4e1baf3b7c5631fbeb8f57ec2521ee964417c2230325c1c719454ebcf92c84f77b07f12db79766a52c7c692195`。
- 目标平台：Rocky Linux 8.10 x86_64、systemd、Java 17、BIGTOP/3.3.0。
- 实际集群拓扑：`ambari-cluster` 中
  - coordinator：`node4.ambari-cluster.local`（`192.168.48.6:8089`）；
  - workers：`node1.ambari-cluster.local`（`192.168.48.3:8089`，后加入）、
    `node2.ambari-cluster.local`（`192.168.48.4:8089`）、
    `node3.ambari-cluster.local`（`192.168.48.5:8089`）。
- 当前 Ambari 生效快照：
  `78da73ba4d9b957bade5b6e8ea492a49995d30ad4fae45116c0f48c7a7c91608`；
  当前服务配置版本 **3**（tag `PRESTO_ACCEPTANCE_RESTORE_1797509372`，
  `query.max-history=100`）；
  当前生效环境：`production_d503d4990dd36011`（四节点拓扑摘要
  `d503d4990dd36011fa8d47b7512d884db1ed8602ac806545336f014e77802184`）；
  四个 HostComponent 和 service 均为 `STARTED`（见第 5.4、6 节）。
- 完整验收证据：下文 request/task/operation ID、摘要、生效快照、真实
  `/v1/info`、`/v1/status`、`system.runtime.nodes`、TPCH 查询和任务分布均来自
  2026-12-17 在目标主机 `/home/fireflyer/work/presto-deploy/` 的实际输出。

## 2. 最终制品、构建与测试

| 制品 | SHA-256 / SHA-512 |
| --- | --- |
| `presto-1.0.0.3.tar.gz` | SHA-256 `d040aeed19776143ff6017068b4498740baf8abd45a43b5ea1f3dd347695b884` |
| `presto-mpackstore.bundle.tar.gz` | SHA-256 `ebe1a11d26a13c2adaf5297b3dd29718557b10f5bc8298e92ff2a51c8b53e4b9` |
| `presto-server-0.300.tar.gz` | SHA-512 `b440ad7e47875402ff8e6e86b9e0943abd0a0a4e1baf3b7c5631fbeb8f57ec2521ee964417c2230325c1c719454ebcf92c84f77b07f12db79766a52c7c692195` |

- 构建目录 `/home/fireflyer/work/presto-1003-a`、`presto-1003-b` 和
  `presto-1003-verify` 三次独立构建的归档和 bundle 摘要逐字节一致。
- `ambari-mpack --json validate mpacks/presto`：
  `{"files":22,"name":"presto","schema_version":1,"validation":"STATIC","version":"1.0.0.3"}`。
- mpack 归档 30 个成员（22 个包源文件 + 8 个共享模块），无
  `__pycache__`/`.pyc`/`._*`/AppleDouble。
- 本包单元测试：`python3 -m unittest tests.test_presto tests.test_presto_config`
  **14 tests OK**（本机 Python 3.14.3、目标主机系统 Python 3.10.12，以及
  node4 容器 Python 3.6.8 均通过）。
- 最终源码全仓库测试：目标验证目录
  `/home/fireflyer/work/presto-1003-verify-src` 上
  `python3 -m unittest discover -s tests` → **823 tests OK (skipped=1)**，用时
  45.663 s（系统 Python 3.10.12，带 PyYAML）。
- 最终源码静态校验和构建复核目录：
  `/home/fireflyer/work/presto-1003-verify-src` 与 `presto-1003-verify`。

## 3. 环境基线与权限

- 目标主机 `fireflyer@192.168.100.103`；Ambari `http://127.0.0.1:28080`
  （对外 `http://192.168.100.103:28080`），集群 `ambari-cluster`，栈
  `BIGTOP/3.3.0`，`security_type=NONE`。
- 节点为 Docker 容器 `ambari-cluster-node1..4`（Rocky Linux 8.10，systemd，
  Python 3.6.8），均含 Java 17；实际运行 JDK 路径
  `/usr/lib/jvm/java-17-openjdk-17.0.21.1.2-2.1.el8_10.x86_64`。
- 凭据仅通过 `~/.config/ambari-mpack.env`（`0600`）和受保护 netrc 注入；
  本记录和设备日志中不含任何口令或 keytab。
- 只对 `PRESTO` 服务和 `ambari-env/presto/` 下的制品执行修改；同一时段其他
  会话对 Trino/HAProxy 的操作不属于本记录。集群原有其他 34 个服务的配置和
  进程未被本轮 Presto 操作修改。

## 4. 实现修正（1.0.0.0 → 1.0.0.3）

最终发布 **1.0.0.3**；此前版本仅在开发过程中导入/更新，已全部被取代，**未发布
到 Nexus**。

1. **1.0.0.0 的集群摘要缺陷**：初版把角色和单节点渲染文件纳入摘要，导致
   coordinator 与 worker 的 `node.environment` 不同（worker 无法加入 Presto
   discovery）。真实 API 证据：`/v1/status` 中 coordinator 为
   `production_dfd3271b4ab70d71`，workers 为 `production_9ddad483f2cd1540`；
   `system.runtime.nodes` 只列出 coordinator。
2. **1.0.0.1 的集群级摘要与成员校验**：摘要改为覆盖集群拓扑、端口、环境、
   `java_home`、堆大小及 coordinator/worker 两套渲染配置的 SHA-256；角色、
   主机名和 `node.id` 不纳入摘要。服务检查新增 coordinator 的
   `system.runtime.nodes` 查询，要求恰好包含分配的 active node ID 及正确角色。
   但 coordinator 未启用内嵌 discovery server，worker 向
   `/v1/announcement/...` 和 `/v1/service/...` 公告收到 HTTP 404。
3. **1.0.0.2 的 discovery 属性范围错误**：为所有节点写入
   `discovery-server.enabled`（coordinator `true`、worker `false`），但 Presto
   0.300 只在 coordinator 绑定 `EmbeddedDiscoveryConfig`，worker 启动时报
   `Configuration property 'discovery-server.enabled' was not used` 并退出。
4. **1.0.0.3 的最终修复**（`runtime.py`、测试、包 README、`mpack.json`、
   `release.json`）：
   - 仅 coordinator 生成受管的 `discovery-server.enabled=true`；worker 不生成
     该键，且尝试注入时在配置阶段拒绝；
   - 保留集群级摘要和 `system.runtime.nodes` 成员校验；
   - 服务检查、`VERSION_CHECK`、配置漂移和启停链路均按最终快照验证通过。
   - 包内验证：静态 22 文件；14 个包测试（含 coordinator/worker 摘要一致、
     worker 禁用该属性、成员缺失/重复/非 active/角色错误等用例）；Python 3.6.8
     通过。

## 5. Ambari 控制面操作记录

`mpack_services` 目录 API 在该环境持续超时/不可用，故 IMPORT 使用 CLI
`--store-only`（store 导入不改变生效快照），ENABLE/UPDATE 使用标准
`mpack_plans` + `mpack_operations` 流程；实际请求和任务如下。

### 5.1 导入、启用与首次部署（开发版本）

| 操作 | 结果 |
| --- | --- |
| IMPORT `presto/1.0.0.0` | operation `bfe4b945-f144-4354-a2ef-d6241b756f41`，plan `53a54f26-e4eb-4d2f-915a-92341295d85e`，generation **231**，`SUCCEEDED`，snapshot `2bf6724c78bb0b71dbc524a6d440af28100c57813ccafec1089efd6bb1de34a4` |
| ENABLE / bind `PRESTO/1.0` | plan `7cfc498b-631d-4f6d-abc8-cbfc2c9bfc24`（digest `c7585141672e87f6d06f9a1d0d2dfb36cc4a1bab226a35bed9bc353e9bd08b46`），operation `8c6fe1aa-ef4a-427a-8db6-c1fa4f3079ec`，generation **232**，`SUCCEEDED`，snapshot `394fcaac842eb109f5f40d9da0a880a135a65cbb2b72a76177e00e6a4e981003` |
| ADD_SERVICE | request **900**；tasks **2109**（node2 worker）、**2110**（node3 worker）、**2111**（node4 coordinator），全部 `COMPLETED`，install `outcome=APPLIED`，归档 SHA-512 校验通过，`verified_files=9` |
| 首次 START | request **903**（task **2112** 因 Ambari Agent 心跳中断/命令未下发而 `ABORTED`）；同一期望状态被内部重试为 request **904**，tasks **2115**（node4 coordinator）、**2116**（node2）、**2117**（node3）全部 `COMPLETED` / `APPLIED` |
| 启动后观测 | 三个 unit 为 active，但 coordinator 与 worker 环境摘要不一致，`system.runtime.nodes` 仅 coordinator（1.0.0.0 缺陷） |

### 5.2 1.0.0.1 和 1.0.0.2 开发迭代（未发布）

| 操作 | 结果 |
| --- | --- |
| IMPORT `presto/1.0.0.1` | operation `f50c857e-6216-493a-9914-bda8a8be1946`，generation **233**，`SUCCEEDED`，snapshot 仍为 `394fcaac…` |
| UPDATE `1.0.0.0 → 1.0.0.1` | plan `66ca083e-15a4-4fe5-a7d0-4401228fa9c4`（digest `160ed211bbcdbaf9f5f6598c9f89aef7e0eba6cfcf7462c7ef9ec636f2879f01`），operation `294aedcb-3bb2-4331-894d-3f918bde1474`，generation **234**，`SUCCEEDED`，snapshot `faf4715222d178a8587d8e5f7040414fd55cd68b73ac902cd7a4cfd34c31cd62` |
| 重启后验证 1.0.0.1 | workers 共享新环境但 discovery 公告 404；`system.runtime.nodes` 仍只含 coordinator（发现 coordinator discovery server 未启用） |
| IMPORT `presto/1.0.0.2` | operation `e10e1ca5-bc71-46ac-9576-333899d3fe3d`，generation **235**，`SUCCEEDED` |
| UPDATE `1.0.0.1 → 1.0.0.2` | operation `a8a00f28-a0ac-4da4-9502-4b7742d7ce33`，generation **236**，`SUCCEEDED`，snapshot `294feadc2e3917e3e92a38be4d6ce41302f76b04de658ee5a54149e0ed2f8acc` |
| 重启后验证 1.0.0.2 | coordinator 有 discovery server，但 workers 因 `discovery-server.enabled` 未使用属性启动失败（journal 明确报错），服务状态不健康 |
| IMPORT `presto/1.0.0.3` | operation `d9dc04a5-38a5-454f-8480-5aceef995696`，plan `b366c32d-c668-425e-932e-fe092c9fe35f`，generation **237**，`SUCCEEDED`，snapshot 仍为 `294feadc…` |
| UPDATE `1.0.0.2 → 1.0.0.3` | plan `f33912e0-2c66-4aae-a5fe-190200b05844`（digest `2fbac430082b9003e33ba2dac0abfd07f33776bf01103ffce4075c76c43df593`），operation `2613d3ba-5fa9-4629-bac7-5cf01b6b2dd8`，generation **238**，`SUCCEEDED`，**最终 snapshot** `78da73ba4d9b957bade5b6e8ea492a49995d30ad4fae45116c0f48c7a7c91608` |

### 5.3 1.0.0.3 三节点阶段（node4 + node2/node3）的启动、服务检查与版本检查

| 操作 | 结果 |
| --- | --- |
| START（1.0.0.3 首次） | request **942**；tasks **2178**（node4 coordinator）、**2179**（node2 worker）、**2180**（node3 worker），全部 `COMPLETED` / `APPLIED`，definition snapshot `78da73ba…` |
| SERVICE_CHECK（首次） | request **950**，task **2190**，`COMPLETED` / `APPLIED`；`nation_count=25`；三节点均 active，runtime nodes 查询 `20261217_120625_00021_jxzug`，TPCH 查询 `20261217_120625_00022_jxzug` |
| VERSION_CHECK | request **952**（coordinator/node4，task 2192）、**953**（worker/node2，task 2193）、**954**（worker/node3，task 2194）均 `COMPLETED` / `APPLIED`；均报告 Java 17.0.21.1 与软件回执 `0.300` + 归档 SHA-512 |
| 显式 STOP / 停止验证 | request **956**，tasks **2196**（node2）、**2197**（node3）、**2198**（node4）全部 `COMPLETED` / `APPLIED`；service/三个 HostComponent 均为 `INSTALLED`；三个节点 `ambari-presto.service` inactive、无 `com.facebook.presto.server.PrestoServer` 进程、8089 端口关闭 |
| 显式 START | request **959**，tasks **2201**（node4）、**2202**（node2）、**2203**（node3）全部 `COMPLETED` / `APPLIED` |
| 配置漂移保存（version 2） | `presto-config` 的 `query.max-history` 由 100 改为 101；`PRESTO_SERVICE_CHECK` request **960**、task **2204** 按预期 `FAILED`（`ConfigurationError`，真实环境与新摘要不匹配） |
| 漂移重启与检查 | STOP request **961**（tasks **2205/2206/2207**）+ START request **965**（tasks **2211/2212/2213**）；SERVICE_CHECK request **966**、task **2214** `COMPLETED` / `APPLIED`，环境 `production_36e51e60109a3a3b`，nation_count 25 |
| 恢复配置（version 3，当前） | tag `PRESTO_ACCEPTANCE_RESTORE_1797509372`，`query.max-history=100`；未重启时 SERVICE_CHECK request **967**、task **2215** 按预期 `FAILED`；STOP request **968**（tasks **2216/2217/2218**）+ START request **969**（tasks **2219/2220/2221**）全部 `COMPLETED` / `APPLIED` |
| 三节点阶段 SERVICE_CHECK | request **970**、task **2222**，`COMPLETED` / `APPLIED`；snapshot `78da73ba…`；环境 `production_f692e60a10706541`；runtime nodes 查询 `20261217_121103_00000_qpctc`，TPCH 查询 `20261217_121104_00001_qpctc`，`nation_count=25` |
| 三节点阶段 VERSION_CHECK | request **971/972/973**，tasks **2223/2224/2225**，全部 `COMPLETED` / `APPLIED`；software `0.300`、archive SHA-512 匹配、JDK 17.0.21.1 |

### 5.4 追加：node1 worker 安装与四节点验收（2026-12-17 20:22–20:33）

在完成三节点验收后，通过 Ambari UI/API 发起新增 `PRESTO_WORKER`（node1）并完成四节点验收：

| 操作 | 结果 |
| --- | --- |
| 安装 node1 worker | request **979**（`安装 Presto Worker`），task **2239**（node1，`INSTALL`），`COMPLETED` / `APPLIED`；node1 从官方 Maven Central 下载 `presto-server-0.300.tar.gz`（686,448,511 字节）并校验 SHA-512，回执 `verified_files=9`、`name=presto`、`version=0.300`；node1 生成新 node id `3877a621-3408-4ac1-b471-2108df72b9f0` |
| 首次带 node1 启停 | STOP request **987**（tasks **2247/2248/2249**）+ START request **988**（tasks **2250** node4、**2251** node1、**2252** node2、**2253** node3），全部 `COMPLETED` / `APPLIED`；四节点环境切换为 `production_d503d4990dd36011` |
| 四节点显式 STOP | request **989**，tasks **2254**（node1）、**2255**（node2）、**2256**（node3）、**2257**（node4）全部 `COMPLETED` / `APPLIED`；service/四个 HostComponent 均为 `INSTALLED`，四个节点 unit inactive、8089 关闭、node id 保留 |
| 四节点显式 START | request **990**，tasks **2258**（node4 coordinator）、**2259**（node1 worker）、**2260**（node2 worker）、**2261**（node3 worker）全部 `COMPLETED` / `APPLIED`；四个 HostComponent 回到 `STARTED` |
| **最终 SERVICE_CHECK（四节点）** | request **991**，task **2262**，`COMPLETED` / `APPLIED`；snapshot `78da73ba…`；环境 `production_d503d4990dd36011`，配置摘要 coordinator/worker 均为 `d503d4990dd36011fa8d47b7512d884db1ed8602ac806545336f014e77802184`；runtime nodes 查询 `20261217_123115_00005_28wb3`，TPCH 查询 `20261217_123115_00006_28wb3`，`nation_count=25`；四节点 role/environment/node id 全部校验通过 |
| **最终 VERSION_CHECK（四节点）** | request **992**（node4 coordinator，task **2263**）、**993**（node1 worker，task **2264**）、**994**（node2 worker，task **2265**）、**995**（node3 worker，task **2266**）全部 `COMPLETED` / `APPLIED`；均报告 software `0.300`、archive SHA-512 匹配、JDK 17.0.21.1 |
| 四节点直连查询 | `tpch.sf1.lineitem` 返回 `6001215`（query `20261217_123216_00011_28wb3`）；`system.runtime.tasks` 分布 node4=**26**、node1=**19**、node2=**17**、node3=**21**（query `20261217_123217_00012_28wb3`）；`system.runtime.nodes` 返回恰好四行 active（query `20261217_123217_00013_28wb3`） |

## 6. 最终实时状态与真实验证

最终四节点验收与重启后（2026-12-17 20:30–20:33 Asia/Shanghai）：

- Ambari service `PRESTO`：`STARTED`、maintenance OFF；`PRESTO_COORDINATOR`
  `started_count=1/1`，`PRESTO_WORKER` `started_count=3/3`；四个 HostComponent
  均 `state=STARTED, desired_state=STARTED`。
- 当前服务配置版本仍为 **3**（tag `PRESTO_ACCEPTANCE_RESTORE_1797509372`，
  `query.max-history=100` 已恢复）；`presto-env` 保持 `http_port=8089`、
  `heap_size=2G`、`node_environment=production`、`java_home=""`、
  `binary_url=""`；`presto-catalogs` 仅 TPCH。拓扑从两 worker 变为三 worker
  后，配置摘要和 `node.environment` 自动变为四节点摘要
  `d503d4990dd36011fa8d47b7512d884db1ed8602ac806545336f014e77802184` /
  `production_d503d4990dd36011`。
- 四个节点 `/v1/info` 与 `/v1/status` 实测：
  - node1：worker，`nodeId=3877a621-3408-4ac1-b471-2108df72b9f0`，
    `http://192.168.48.3:8089`；
  - node2：worker，`nodeId=2921ae49-6622-4f37-9b6f-31b6e894aebc`，
    `http://192.168.48.4:8089`；
  - node3：worker，`nodeId=e840b210-8ee7-4441-b292-e11789286251`，
    `http://192.168.48.5:8089`；
  - node4：coordinator，`nodeId=c264d2b5-1e8a-480c-88b5-93e9f0e4b132`，
    `http://192.168.48.6:8089`；
  - 四节点 `nodeVersion.version=0.300-01f660f`，
    `environment=production_d503d4990dd36011`，`heapAvailable=2147483648`，
    `starting=false`；coordinator 的 `config.properties` 含
    `discovery-server.enabled=true`，三个 worker 均无此属性。
- `SELECT node_id, http_uri, node_version, coordinator, state FROM
  system.runtime.nodes ORDER BY coordinator DESC, http_uri` 返回**恰好四行**，
  角色/地址/状态均正确（query_id `20261217_123217_00013_28wb3`）。
- `SERVICE_CHECK` request **991** / task **2262** 通过，runtime nodes 查询
  `20261217_123115_00005_28wb3`、TPCH `SELECT count(*) FROM
  tpch.tiny.nation` 查询 `20261217_123115_00006_28wb3` 返回 `[[25]]`；DBX
  接入复测 request **996** / task **2267** 也通过（见第 9 节）。
- 直连查询：`tpch.sf1.lineitem` 返回 `6001215`（query
  `20261217_123216_00011_28wb3`）；`system.runtime.tasks` 按节点统计为
  coordinator/node4 **26**、node1 **19**、node2 **17**、node3 **21**（query
  `20261217_123217_00012_28wb3`），证明任务真实分布到四个节点。
- 四节点 VERSION_CHECK request **992/993/994/995**（tasks
  **2263/2264/2265/2266**）全部 `APPLIED`；node1 worker 安装 task **2239**
  校验归档 SHA-512 和 9 个必需文件。
- 服务检查已覆盖“配置摘要 + 角色/版本/node id + `system.runtime.nodes`
  全体已分配节点 active 成员”四重核对，因此两节点、三节点或四节点拓扑下
  worker 未注册都会失败；三节点阶段曾以 request 970 / task 2222（两 worker）
  验证，四节点阶段以 request 991 / task 2262（三 worker）验证。

## 7. Nexus 发布

| Nexus raw 路径 | 内容 | 校验 |
| --- | --- | --- |
| `http://192.168.100.103:8081/repository/raw/ambari-env/presto/0.300/` | `presto-server-0.300.tar.gz`、`presto-server-0.300.tar.gz.sha512`、`README.md` | 匿名 HTTP GET/HEAD 200；归档 Content-Length 686,448,511，SHA-512 与固定值一致；`.sha512` 与归档值一致 |
| `http://192.168.100.103:8081/repository/raw/ambari-env/presto/1.0.0.3/` | `presto-1.0.0.3.tar.gz`、`presto-mpackstore.bundle.tar.gz`、`README.md`、`INSTALL.md`、`presto-acceptance.md`、`LICENSE`、`NOTICE`、`SHA256SUMS` | 上传后逐文件匿名获取并核对 `SHA256SUMS` 与本地字节摘要；详见 `SHA256SUMS` |

发布使用受保护 `~/.config/nexus-streampark-upload.netrc`，未打印或写入凭据。
node1 新增 worker 后的四节点验收记录已同步刷新到 Nexus 目录下的
`presto-acceptance.md` 与 `SHA256SUMS`；`INSTALL.md` 也刷新为四节点拓扑，
8 个文件均重新逐文件匿名 GET 和 SHA-256 校验通过；1.0.0.3 归档、bundle、
README、LICENSE、NOTICE 内容未改变。旧开发版本 `presto/1.0.0.0`、`1.0.0.1`、
`1.0.0.2` 仍作为 Ambari store 中的历史 release 保留，未上传到 Nexus，也未作为
最终链接发布。
Nexus 上的程序归档仅用于归档/下载；初始 node2/node3/node4 使用预置缓存
`/var/cache/ambari-mpacks/presto-0.300.tar.gz`，后加入的 node1 通过官方
Maven Central HTTPS 下载同一归档并校验 SHA-512（install task 2239），
`presto-env/binary_url` 保持为空。

## 8. 未执行与限制

- 未做浏览器 UI/Quick Link 点击验收。另一项 Trino 生命周期刷新触发的 HAProxy
  auto-discovery（request **957** / task **2199**，HAProxy `SERVICE_CHECK`
  request **958** / task **2200**）已将 Presto Quick Link 加入 portal：当前
  portal **28 links**，Presto 入口位于 18114（Trino `Trino UI` 顺延至 18123）；
  Presto 包本身未改 HAProxy，本轮未点击 Presto UI 页面。
- 已验证 worker 新增（node1）和四节点启停；未验证 worker 移除/缩容、coordinator
  增删或 HA；node1 上 Ambari Server 等原有服务未受影响。
- 未实现或验证 TLS、认证、Kerberos/LDAP/Ranger、Hive/第三方 connector、
  资源组、事件监听器、HA/多 coordinator、备份恢复、自动升级/回滚或滚动重启。
- 本包只支持一个内嵌 `tpch` catalog 和管理员显式维护的 JSON catalog；外部
  catalog 不会被自动安装。HTTP(S) 二进制 URL 仍受共享下载器限制：HTTP 非
  HTTPS 地址不能作为 `binary_url`（因此 Nexus raw 仅作归档，安装使用节点缓存
  或官方 HTTPS 源）。
- 未扩展 `mpack_services` 目录 API 的可用性；该环境仍使用 direct plan 的
  ENABLE/UPDATE 路径。
- 未清理 Ambari store 中历史开发 release（`presto/1.0.0.0`、`1.0.0.1`、
  `1.0.0.2`）以及 `/home/fireflyer/work/` 下开发用验证/构建目录；Nexus 和
  当前服务只引用最终 1.0.0.3 快照。未删除服务或卸载软件。
- 本地 `plugins/` 在 Git 工作区中为未提交内容；未执行 `git commit`/`git push`，
  未改动主仓库 `main` 工作树中的既有改动。

## 9. DBX 接入验收（2026-12-17 20:35–20:50 Asia/Shanghai）

共享 DBX 0.6.81（`node1.ambari-cluster.local:4224`，
`0.6.81-beta.20261214.1`）已新增 **`ambari-dbx-presto`**（显示名
`Ambari - Presto`）。

### 9.1 Presto 服务复测

- Ambari 中 `PRESTO`、`PRESTO_COORDINATOR`（node4）和 `PRESTO_WORKER`
  （node1/node2/node3）均为 `STARTED`。
- 四节点 `/v1/info` 返回 `nodeVersion.version=0.300-01f660f`、
  `environment=production_d503d4990dd36011`；node4 为 coordinator，其余三个
  节点为 worker。
- `SELECT * FROM system.runtime.nodes` 返回 4 个 active 节点；TPCH
  `SELECT count(*) FROM tpch.tiny.nation` 返回 **25**。
- `PRESTO_SERVICE_CHECK` request **996** / task **2267** 为
  `COMPLETED` / `APPLIED`。

### 9.2 DBX 连接与 JDBC 驱动

- DBX 的 Presto 类型是外部 JDBC 连接（`db_type=prestosql`，`runtimeMode=external`）。
  2026-12-17 已安装官方 **JDBC plugin 0.1.58**
  （`dbx-jdbc-plugin-latest.zip`，9,779,274 字节，SHA-256
  `9d9a9179cc1a649ff5769f09592d2c97c18c6925f440d66a08e2ab228a26ea55`），
  `/api/jdbc/plugin/status` 返回 `installed=true`、`compatible=true`。
- 通过 `/api/jdbc/drivers/prestosql` 安装官方 **PrestoSQL JDBC driver 350**
  （`io.prestosql:presto-jdbc:350`，6,656,599 字节，SHA-256
  `664a23e517c120c1d5a9bb88b215612b117415b9f1649bc22c48298eaf3f979b`）。
  DBX 0.6.81 把 JAR 落盘为 `presto-jdbc-350.jar.tmp`，导致
  `/api/jdbc/drivers` 看不到驱动，连接测试报
  `Missing Java class io.prestosql.jdbc.PrestoDriver`；本次将其改名为
  `presto-jdbc-350.jar` 并同步修正 bundle `manifest.json` 后恢复正常。
- 保存的连接使用 coordinator `node4.ambari-cluster.local:8089`、用户名
  `dbx_readonly`、空密码、`read_only=true`、`is_production=true`，并显式携带
  `jdbc_driver_class=io.prestosql.jdbc.PrestoDriver` 及
  `jdbc_driver_paths=/var/lib/ambari-dbx/data/plugins/jdbc/drivers/maven/io.prestosql_presto-jdbc_350/jars/presto-jdbc-350.jar`。
- `/api/connection/test` 返回 `Connection successful`；同步工具
  `--only ambari-dbx-presto --apply` 返回 `tested`、`saved`、
  `saved=1 failures=0`。通过已保存连接，DBX 的 `/api/schema/databases`
  返回 `system`、`tpch`，`/api/schema/schemas?database=tpch` 返回 TPCH
  schemas（含 `tiny`），`/api/query/execute` 的 TPCH nation count 为 25，
  `system.runtime.nodes` 返回 4 个 active 节点。
- 声明式目录条目在
  [tools/dbx_ambari_connections.json](../tools/dbx_ambari_connections.json)；
  当前 DBX 连接目录含 **17** 个已启用的 Ambari 连接。接入完成后已重启
  `ambari-dbx`，JDBC plugin、PrestoSQL 驱动和 `ambari-dbx-presto` 连接均
  保留；重启后再次通过该连接执行 TPCH nation count 仍返回 25，Trino 连接
  也仍在连接列表中。

### 9.3 限制

- Presto 当前只有 HTTP，无 TLS、无认证；`dbx_readonly` 只是名义用户名，
  不是 Presto 账号或权限边界，DBX 的 `read_only` 是唯一写入保护。
- PrestoSQL JDBC bundle 的 `.jar.tmp` 问题属于 DBX 0.6.81 的安装路径缺陷；
  后续升级 DBX、JDBC plugin 或重装该驱动时需复核 bundle 内 JAR 扩展名和
  `jdbc_driver_paths`。连接目录当前保存的是 DBX 服务器上的绝对路径。
- 本次未复核 Presto 的 DBX 浏览器 UI；以上结论基于 DBX API、catalog 和 SQL
  实测。

# DuckDB 2.0.1 多节点 mpack 最终验收记录

- 日期：2026-12-18（Asia/Shanghai）
- 目标主机：`fireflyer@192.168.100.103`
- 集群：`ambari-cluster`，栈 `BIGTOP/3.3.0`，`security_type=NONE`
- **最终状态：`DEPLOYED / ACCEPTED_WITH_LIMITATIONS`**
- 最终管理包：`duckdb` **1.0.0.2**；扩展 `DUCKDB/1.0`；服务 `DUCKDB`；组件
  `DUCKDB_SERVER` 基数 **1+**
- 最终生效快照：`5977baa440c71399f50a468feb40a502486d901f5256bb23836785c3d261b943`
- 最终配置：`duckdb-env` 版本 **3**，tag
  `DUCKDB_ACCEPTANCE_RESTORE_1797525974`，`threads=4`
- 最终服务：`DUCKDB` `STARTED`；四个 `DUCKDB_SERVER` 主机组件均为
  `STARTED / desired STARTED`；维护模式 `OFF`
- 最终检查：SERVICE_CHECK request **1055**、task **2407**（在 node2 执行，校验
  node1-node4 四台）；1.0.0.2 的四台 VERSION_CHECK 为 request **1049-1052**、
  task **2395-2398**；最终数据写入/读取/清理在 `threads=4` 下完成。

本记录之前的单节点 `1.0.0.0` 进程级验证已归档到
[duckdb-single-node-acceptance.md](duckdb-single-node-acceptance.md)。本轮用户明确授权
修改 `ambari-cluster` 并执行多节点打包、部署、测试、验收以及 Nexus 发布。1.0.0.0
和 1.0.0.1 均未发布到 Nexus；本记录对应最终发布的 **1.0.0.2**。

## 1. 最终拓扑与运行形态

| 主机 | IP | 组件 | 最终状态 | 端口 |
| --- | --- | --- | --- | --- |
| `node1.ambari-cluster.local` | `192.168.48.3` | `DUCKDB_SERVER` | `STARTED` | `9494` |
| `node2.ambari-cluster.local` | `192.168.48.4` | `DUCKDB_SERVER` | `STARTED` | `9494` |
| `node3.ambari-cluster.local` | `192.168.48.5` | `DUCKDB_SERVER` | `STARTED` | `9494` |
| `node4.ambari-cluster.local` | `192.168.48.6` | `DUCKDB_SERVER` | `STARTED` | `9494` |

四台主机均为 Rocky Linux 8.10 x86_64 容器，systemd 管理，Python 3.6.8。每个节点
独立运行 DuckDB 2.0.1，使用同一份 Ambari `quack_token`，但各自拥有独立的
`/var/lib/ambari-duckdb/duckdb.duckdb`、WAL 和 systemd 单元。**这不是分布式
数据库**：没有跨节点查询、共享表、复制、多写、共识或故障切换；四台节点不共享
表数据。最终 `duckdb-env` 为 `listen_host=0.0.0.0`、`quack_port=9494`、
`database_file=duckdb.duckdb`、`data_directory=/var/lib/ambari-duckdb`、
`threads=4`、`memory_limit=2GB`。

四台 `VERSION_CHECK` 均报告
`v2.0.1 (Cyanoptera) 8d78114e90`、`httpfs`/`quack` 两扩展均加载、安装回执
`verified_files=3`、归档 SHA-512 为
`e7ea23dc7f13bb9bc09e59b4ac0af2722de5d4ed3b95e3c6d9d83b8c94cf0880ab8c0467ada60ef1ddc7e3438eeb1ec8325351c4e3b1def7bd87a6a8dfa49a77`。
最终 token 指纹为
`f9a85b9b8d88c64358627f2c9955081e4484f2e88fd624c616572d1d5eaf2334`；原始 token
未写入本记录、仓库、构建归档或日志。

## 2. 最终制品与确定性构建

| 制品 | 大小 | SHA-256 |
| --- | --- | --- |
| `duckdb-1.0.0.2.tar.gz` | 38,819 | `a1bda53f7f47c0a60ba5d6fddc2d541e5a2475a8ae610b4343cc4e4c2791a8e7` |
| `duckdb.bundle.tar.gz` | 39,200 | `abb9ce71ffb283433d8c9c06eacd3e11bc5bdef9097c2707c42da1e36254699b` |

- 最终构建位于 `/home/fireflyer/work/duckdb-1002-validate/dist-1002-a` 和
  `dist-1002-b`；两次构建逐一字节相同。
- `ambari-mpack --json validate mpacks/duckdb`：`{"files":15,"name":"duckdb",
  "schema_version":1,"validation":"STATIC","version":"1.0.0.2"}`。
- mpack 归档 22 个条目，包含 15 个同步源文件和 7 个共享模块；没有
  `__pycache__`、`.pyc`、`._*` 或 AppleDouble。
- 本包测试 17 项，在目标主机系统 Python 3.10.12 和 node1 容器 Python 3.6.8
  上均 `OK`。所有包脚本和测试文件均完成 `py_compile`。
- 全仓库测试：目标验证目录执行 `python3 -m unittest discover -s tests`，
  **840 tests，OK (skipped=1)**。
- 本包测试覆盖：mpack/source/release 元数据与共享文件摘要、基数 `1+`、`server_hosts`
  多主机解析和重复/空主机拒绝、检查主机必须在分配列表中、全主机 SERVICE_CHECK
  循环、每节点独立配置摘要、Quack 错误脱敏、token 日志脱敏、HTTP banner、
  port bind 30 秒重试、安装回执和扩展加载。

上游程序制品（与最终 Nexus `duckdb/2.0.1/` 目录相同）：

| 制品 | 大小 | SHA-512 | SHA-256 |
| --- | --- | --- | --- |
| `duckdb-cli-linux-amd64.tar.gz` | 24,797,496 | `e7ea23dc…49a77` | `b676268be4d39e4e41a904442c9796c9914e645cc085c7505f048f2c992b5eca` |
| `quack.duckdb_extension.gz` | 19,252,446 | `afc476e4…948ce` | `f213adc7c1a810599604f39f1d9a4bdbc70f366dd159883092ef72d223fab9b5` |
| `httpfs.duckdb_extension.gz` | 8,521,226 | `4d90137a…0b5df` | `c88a9686336b93d2cde3ef574ad7101f1c7be5396a2af8a6eb53c9cad1db2dc2` |

上游为 DuckDB 2.0.1（`v2.0.1`，commit
`8d78114e90a53823803660bf821f6073ac87da8c`，MIT）。`quack` 和 `httpfs` 均显式
加载；`httpfs` 是 Quack 客户端依赖，避免每次查询在临时 home 自动下载导致慢查询
和超时。DuckDB CLI 归档内二进制为 78,117,056 字节，SHA-256
`47d96c334a04beb3b6b9d6571eb49b97af9f6ab2d4f96d4d8eb9a3f406962117`。

## 3. 多节点实现与运行语义

1. **基数与拓扑**：`DUCKDB_SERVER` 基数 `1+`；`duckdb-env/server_hosts` 由
   Ambari `clusterHostInfo/duckdb_server_hosts` 推导。每个 `server` 和 `service
   check` 都要求本地 hostname 在分配列表内；重复或空主机直接拒绝。
2. **每节点独立实例**：每台主机独立安装同一 DuckDB 2.0.1 CLI 和同样的两个扩展，
   独立生成 `startup.sql`、`quack.token`、`launcher.py`、systemd unit 和本地
   数据库。节点之间没有共享表或分布式执行。
3. **服务检查覆盖所有节点**：SERVICE_CHECK 在任意一个分配的
   `DUCKDB_SERVER` 主机执行，逐个请求四台节点的 Quack HTTP `/` banner，并执行
   真实 `quack_query(...)`；校验每台节点自己的 hostname、port、listen host、
   软件版本、threads、配置摘要和 token 指纹。当前实际检查曾在 node2、node3、
   node4 上被调度，均完成四节点校验。未分配主机、未运行节点、缺 marker 或保存
   配置未生效都会使检查失败。
4. **配置生效检测**：启动 SQL 在每台节点写入
   `ambari_duckdb_runtime.identity`；检查根据 Ambari 当前 `duckdb-env` 重算每台
   的 SHA-256，并不只比较软件版本。将 `threads` 从 4 改为 8 后未重启时，
   SERVICE_CHECK 明确返回
   `has saved configuration that has not been applied; restart the service`。
   重启后恢复通过；最终已将配置恢复为 `threads=4`。
5. **端口重试**：1.0.0.2 在停止后的立即启动场景，对 inactive unit 的端口 bind
   预检查增加最长 30 秒、每秒一次的重试；以此修复 1.0.0.1 实测到的短暂端口
   占用竞态。检查成功后仍启动真实 unit 并等待 HTTP/身份就绪。
6. **数据测试与服务检查分离**：SERVICE_CHECK 只读。独立验收通过 DuckDB 客户端
   在四台节点分别创建表、写入本节点唯一标识和数值、读回并验证；节点彼此不可见
   对方数据，证明实例独立。数据在多次 stop/start 后保留。验收表最后被删除。
7. **共享 token 的边界**：四个节点共用服务级 `quack_token`；任何持有者均可在
   该节点执行完整 SQL。没有 TLS、Kerberos/LDAP、SQL 角色或每节点独立 token。
   1.0.0.2 不是生产级多租户安全方案，也不是 HA。

## 4. Ambari 操作与证据

### 4.1 初始多节点部署（1.0.0.1，中间版本）

| 操作 | 结果 |
| --- | --- |
| IMPORT `duckdb/1.0.0.1` `--store-only` | operation `dea97df5-36be-4b2b-b0c9-ab9f034131d7`，plan `fffa4953-7abc-465a-bb4b-9027bf0f2e67`，generation **239**，`SUCCEEDED`，生效快照未变 `78da73ba…` |
| ENABLE/BIND `duckdb/1.0.0.1` | plan `16c84bca-b0cf-4765-b38f-525b3521d640`，digest `2149fff9c76541484dbb31aa6b11e000f56bda917b2a6770431571077c977884`，operation `9d091d54-b3e5-4b84-ab23-65c7e26f26a0`，generation **240**，`SUCCEEDED`，快照 `b52f01604564f63383652464173f21f7b42bfe9aaa1d7dc9e21ba95b520a17bb` |
| ADD_SERVICE + 四节点 INSTALL | request **1015**；tasks **2331**（node1）、**2332**（node2）、**2333**（node3）、**2334**（node4），全部 `COMPLETED`，`outcome=APPLIED`，`verified_files=3`，`extensions=["httpfs","quack"]`；服务 `INSTALLED` |
| 四节点首次 START | request **1018**；tasks **2335-2338**，全部 `COMPLETED`；每台节点报告独立配置摘要，token 指纹一致，`configuration_applied=true` |
| SERVICE_CHECK | request **1020**；task **2340**（node2 执行），`COMPLETED`；`node_count=4`，校验四台 |
| VERSION_CHECK | requests **1021-1024**；tasks **2341-2344**；四台均 `COMPLETED`，DuckDB 2.0.1、两扩展均加载 |

首次安装后主机端口和目录均在预期位置；每节点安装回执、二进制、
`quack.duckdb_extension`、`httpfs.duckdb_extension` 均验证。所有任务中的
`definition_snapshot` 为 `b52f0160…`。

### 4.2 数据、启停、负向检查

| 操作 | 结果 |
| --- | --- |
| 数据写入与读回 | 四台节点分别写入 `run_id=20261218-multinode` 的单行数据：node1=101、node2=102、node3=103、node4=104。每节点只能看到自己的节点名和数值。 |
| 服务 STOP | request **1025**；tasks **2345-2348**，全部 `COMPLETED`；每台 `database_preserved=/var/lib/ambari-duckdb/duckdb.duckdb`，unit `inactive` |
| 停止状态 SERVICE_CHECK | request **1026**；task **2349**（node3 执行），`FAILED`；node1 endpoint 不可达，`outcome=UNRESOLVED`。这是预期的负向结果。 |
| 服务 START | request **1027**；tasks **2350-2353**，全部 `COMPLETED`；四台恢复 active |
| 重启后 SERVICE_CHECK | request **1028**；task **2354**（node2 执行），`COMPLETED`；四台身份和摘要均匹配 |
| 重启后数据读回 | node1-node4 的 101/102/103/104 均保留，`run_id` 和行数不变 |
| 错误 token | 四台节点分别用故意错误的 token 连接，全部被拒绝；没有暴露正确 token |
| 最终数据清理 | 验收表 `ambari_duckdb_acceptance.node_rows` 在四台均删除，schema 一并清理 |

### 4.3 配置漂移与 1.0.0.1 端口竞态

- 通过 Ambari API 将 `duckdb-env` 的 `threads` 从 4 改为 8，保存为版本 **2**
  （tag `DUCKDB_ACCEPTANCE_DRIFT_1797524533`），不重启。
- SERVICE_CHECK request **1029**、task **2355** 在 node4 执行，`FAILED`：
  `DuckDB on node1.ambari-cluster.local:9494 has saved configuration that has not
  been applied; restart the service`。
- STOP request **1030**（tasks **2356-2359**）后立即 START request **1031**
  （tasks **2360-2363**）：node2-4 启动成功；node1 task 2360 返回
  `DuckDB port 9494 is not available on 0.0.0.0`，服务进入部分启动。重试 START
  request **1032**、task **2364**，node1 成功；随后 SERVICE_CHECK request
  **1033**、task **2365** 通过。
- 复现与修复：该失败是停止后立即启动时，停止动作返回后本机端口短暂不可用的
  竞态；不是 DuckDB 进程或数据损坏。最终增加 `_port_available(..., wait_seconds=30)`
  有界重试并发布 **1.0.0.2**，随后在 1.0.0.2 上再次执行立即 STOP/START
  （request **1046/1047** 和 **1053/1054**）均成功。
- 同一窗口的一次内部 stop request **1034**（tasks **2366-2369**）被 Ambari
  控制面置为 `ABORTED`，所有 DuckDB 进程仍在运行，主机状态出现短暂
  `UNKNOWN`。这是 Ambari 内部状态/心跳调度异常；通过 request **1035**
  （任务 **2370**，停 node4）、request **1036**（任务 **2371**，启 node4）、
  request **1037**（任务 **2372**，VERSION_CHECK 刷新 node2）、一次返回 200
  的 service state 更新和 request **1039**（tasks **2373-2376**）完成状态
  对齐。该异常未修改软件包；后续所有四节点 stop/start、SERVICE_CHECK 和
  VERSION_CHECK 均通过。

### 4.4 升级到最终 1.0.0.2

1. 在四节点均 `INSTALLED` 时把 `duckdb/1.0.0.2` store-only 导入；operation
   `e995fc00-8dd0-4200-8f8e-1bc9e17a1905`，plan
   `ecd98e8e-394f-4e42-82de-801cd3b12984`，generation **241**，生效快照仍为
   `b52f0160…`。
2. UPDATE plan 以 **已安装的 1.0.0.1** 为 `release_ids`，以新归档摘要
   `a1bda53f…` 为 `archive_digests`，binding `DUCKDB/1.0` 到 `BIGTOP/3.3.0`，
   `maintenance=true`：plan `990b123b-29b2-4c08-985f-4b5f25bc4738`，digest
   `79ddc383d71c56587e8310b0051a7c048b2ecf4cf60da020bdca609961de02ac`。
   operation `672d2ce8-06ea-4e50-a5a5-6bdb464dedd8`，generation **242**，
   `SUCCEEDED`，最终生效快照
   `5977baa440c71399f50a468feb40a502486d901f5256bb23836785c3d261b943`。
3. 1.0.0.2 首次 START request **1040**，tasks **2377-2380**，四台成功；SERVICE_CHECK
   request **1041**、task **2381**（node4 执行）四台通过；VERSION_CHECK
   requests **1042-1045**、tasks **2382-2385** 四台通过。
4. 1.0.0.2 立即 STOP/START request **1046/1047**（tasks **2386-2389**、
   **2390-2393**）成功；SERVICE_CHECK request **1048**、task **2394** 四台
   通过；VERSION_CHECK requests **1049-1052**、tasks **2395-2398** 四台通过。
5. 随后将 `threads` 恢复为 4，配置版本 **3**（tag
   `DUCKDB_ACCEPTANCE_RESTORE_1797525974`）；STOP request **1053**（tasks
   **2399-2402**）、START request **1054**（tasks **2403-2406**）成功后，
   最终 SERVICE_CHECK request **1055**、task **2407**（在 node2 执行）四台
   通过并报告 `threads=4`。最终数据写入/读回/清理也在该配置下完成。
6. 升级后 Ambari agent 缓存中，四台节点均存在快照 `5977baa4…` 下的
   `runtime.py`，并包含 `wait_seconds=30`；服务最终全部 active。
7. 使用 `ambari-mpack update` CLI 时，该商店存在较多 release，plan 创建耗时
   超过 CLI 固定的 60 秒 HTTP 超时；最终使用同一 REST API 并在 900 秒超时下完成
   plan 创建和 operation 提交。CLI 的 store 导入使用的归档摘要与更新 plan
   一致，均为 `a1bda53f…`。

## 5. 本地证据

证据位于目标主机 `/home/fireflyer/work/duckdb-deploy/`，包括：

- `add-1001.log`、`start-1001.log`、`check-initial.log`、`version-initial.log`；
- `data-init.log`、`data-verify-after-restart.log`、`data-negative-token.log`；
- `check-while-stopped.log`、`check-config-drift.log`、`start-drift.log`、
  `start-retry.log`；
- `stop-before-update-1002.log`、`start-reconcile-1002.log`、
  `stop-before-update-1002-retry2.log`；
- `import-1002.json`、`update-1002-plan.json`、`update-1002-operation.json`、
  `start-1002.log`、`check-1002-start.log`、`version-1002.log`；
- `final-stop-1002.log`、`final-start-1002.log`、`final-check-1002.log`、
  `final-version-1002.log`、`final-stop-restore.log`、`final-start-restore.log`、
  `final-check-restore.log`、`final-1002-data-init.log`、
  `final-1002-data-verify.log`、`final-1002-data-cleanup.log`；
- `final-state-summary.json`、`final-summary.json`、`nexus-upload-main.log`。

仓库内保留了一组可复核的日志与部署脚本副本，见
[evidence/duckdb-1.0.0.2/](evidence/duckdb-1.0.0.2/)。运行证据中没有 Ambari
密码、Quack token 或 Nexus 凭据。

## 6. Nexus 发布与匿名校验

已发布到 Nexus raw 仓库：

- 插件目录：`http://192.168.100.103:8081/repository/raw/ambari-env/duckdb/1.0.0.2/`
- DuckDB 程序制品目录：`http://192.168.100.103:8081/repository/raw/ambari-env/duckdb/2.0.1/`

### 6.1 主文件（本次匿名校验）

Nexus 认证通过（`/service/rest/v1/security/users` HTTP 200），预检确认没有同名
资产覆盖；以下 20 个文件均上传成功（HTTP 204），随后以匿名 GET 逐个下载并
比较 SHA-256，全部 HTTP 200 且与暂存文件一致：

| 目录 | 文件 | 大小 | 匿名 GET 得到的 SHA-256 |
| --- | --- | --- | --- |
| `duckdb/1.0.0.2/` | `duckdb-1.0.0.2.tar.gz` | 38,819 | `a1bda53f7f47c0a60ba5d6fddc2d541e5a2475a8ae610b4343cc4e4c2791a8e7` |
| `duckdb/1.0.0.2/` | `duckdb.bundle.tar.gz` | 39,200 | `abb9ce71ffb283433d8c9c06eacd3e11bc5bdef9097c2707c42da1e36254699b` |
| `duckdb/1.0.0.2/` | `README.md` | 15,479 | `0d21721268120a5f8ae947ac4c609bd5215774c69247a2f789c6a874df29199f` |
| `duckdb/1.0.0.2/` | `INSTALL.md` | 12,939 | `8da28ae08a51b99cbea413b80161239533463f476ce9012c1acd062882da1a0d` |
| `duckdb/1.0.0.2/` | `LICENSE` | 42,618 | `6fcb884c684c264416e1b6557af31c9d4c9ec9ce52f4d5339b88bb2f3055fbbd` |
| `duckdb/1.0.0.2/` | `NOTICE` | 1,402 | `4647685aff93b352bf11a380d92f0ece965c7c01d857e76cf75a40134f64ef9f` |
| `duckdb/2.0.1/` | `duckdb-cli-linux-amd64.tar.gz` | 24,797,496 | `b676268be4d39e4e41a904442c9796c9914e645cc085c7505f048f2c992b5eca` |
| `duckdb/2.0.1/` | `duckdb-cli-linux-amd64.tar.gz.sha256` | 96 | `419e8038ae149a5e1a47f586a552fa4ab635857deab076e29c08c06529dca9e4` |
| `duckdb/2.0.1/` | `duckdb-cli-linux-amd64.tar.gz.sha512` | 160 | `77bb21d8f4d7dbc264f5bfe41fc35567941ff86c665b1b8741691da54a8b48be` |
| `duckdb/2.0.1/` | `quack.duckdb_extension.gz` | 19,252,446 | `f213adc7c1a810599604f39f1d9a4bdbc70f366dd159883092ef72d223fab9b5` |
| `duckdb/2.0.1/` | `quack.duckdb_extension.gz.sha256` | 92 | `5793e90ffa0d7096b792eadd183186ed96c1d3bcaa3426fe033dfd2cd8fd90ec` |
| `duckdb/2.0.1/` | `quack.duckdb_extension.gz.sha512` | 156 | `2d0b6217e2fc3d3581fddda6e58d3d3f4e4bb40c73b1c09231ad3a830c9a6b8f` |
| `duckdb/2.0.1/` | `httpfs.duckdb_extension.gz` | 8,521,226 | `c88a9686336b93d2cde3ef574ad7101f1c7be5396a2af8a6eb53c9cad1db2dc2` |
| `duckdb/2.0.1/` | `httpfs.duckdb_extension.gz.sha256` | 93 | `5f2fd790c776d37d26f67d58ee2aea99819031cca47a30661c06c2088e2cb9d9` |
| `duckdb/2.0.1/` | `httpfs.duckdb_extension.gz.sha512` | 157 | `5e98a15b3e86baeff2ce1cff7f280f110135629c5d3f3167842ba0542248d18f` |
| `duckdb/2.0.1/` | `README.md` | 3,270 | `d9209d2b0a572b844544ebe3475de44501cb6f0c6ddfa2cce4a0803d1b48c2d7` |
| `duckdb/2.0.1/` | `LICENSE` | 1,085 | `f471e34d20872c8402cb3a65062d08cb7c9c56d24e883ec4b8cd9cb8d909c5fb` |
| `duckdb/2.0.1/` | `NOTICE` | 363 | `7a261cd8ddbd143a9c6a30410b9e8efe72c955abeeb71b41b02c6d1599ca511f` |
| `duckdb/2.0.1/` | `SHA256SUMS` | 504 | `b21147e425cd28f4def702b22ea3c0bdc562ab0a027f4a85bfed8e1bc03acd4e` |
| `duckdb/2.0.1/` | `SHA512SUMS` | 473 | `680fd594e9b9ea02b2fd28bbc849823b80b9bb10692d0eaa2f2a1e5203812ee3` |

### 6.2 最终插件文档

本次验收记录和插件目录 `SHA256SUMS` 是在上述主文件校验后追加的最终文档；它们
按 Nexus 同名路径发布，并用同样的匿名 GET + 哈希方式复核。`SHA256SUMS` 包含
`duckdb-acceptance.md` 和主文件的 SHA-256。最终记录不重复声称其自身下载结果，
以最后的发布输出为准。

Nexus raw 是 HTTP，而管理包的下载 URL 要求 HTTPS；因此验收和安装文档要求把
Nexus 中的三个程序文件按缓存名预置到目标主机，或在包属性中选择上游 HTTPS。
验收中的 1.0.0.2 安装使用预置的已验证缓存，包仍校验与 Nexus/上游相同的摘要。

## 7. 边界、限制与未执行项

- **不是分布式数据库**：四台独立 DuckDB；没有跨节点表可见性、共享 SQL、复制、
  共识、自动故障转移、备份/恢复/PITR。最终验收只证明四台独立实例可安装、
  启停、检查、写入、读回和重启保留。
- 未执行动态增加/删除第五个主机、单节点故障注入（除全停止后的 SERVICE_CHECK
  失败）或跨节点数据共享的自定义验收；全主机循环、缺失主机校验和每节点摘要
  由 17 项本包测试覆盖。
- 未执行浏览器 UI 验收入口；本服务不包含 DuckDB UI 扩展或自建页面。
- 本包不包含 `iceberg` 扩展，服务实例也未配置外部 Iceberg catalog；2026-12-18
  的 DuckDB + RustFS S3 Tables 1 万行测试使用独立 DuckDB 2.0.1 CLI 和临时扩展
  HOME，属于外部客户端验证，见
  [duckdb-rustfs-iceberg-acceptance.md](duckdb-rustfs-iceberg-acceptance.md)。
- 未实现 TLS/证书、Kerberos/LDAP、SQL 角色/授权、审计、Ranger、每节点
  token、外部 catalog 或备份调度。`listen_host=0.0.0.0` 仅用于受信任实验网络。
- 未执行动态回滚到旧版本、扩展升级、数据迁移或服务重装。1.0.0.2 的 UPDATE 为
  已验证的最终路径；1.0.0.1 未发布。
- `source.json` 的 `validation_status` 在不可变 1.0.0.2 包中仍保留
  `IMPLEMENTED_PENDING_ACCEPTANCE`；本文件是后续验收记录，不修改已导入包。
- 未在 Nexus 覆盖或删除旧版本；`1.0.0.1` 未发布，`1.0.0.2` 的
  `duckdb/1.0.0.2/` 与 `duckdb/2.0.1/` 路径均为新路径。已通过 Nexus 认证和
  匿名 GET 校验，但未对 Nexus 目录执行清理。
- 所有服务级操作仅针对 `DUCKDB` 和本轮新增主机制品；没有修改 Ambari 核心、
  集群安全模式、既有服务配置或数据。Ambari 内部 stop request 1034 的异常及
  API 状态对齐记录在第 4.3 节。

## 8. 最终结论

`duckdb` **1.0.0.2** 已在 `ambari-cluster` 的 node1-node4 四台主机上完成多节点
安装、启动、SERVICE_CHECK、四台 VERSION_CHECK、真实数据读写与隔离性验证、
停止/启动、配置漂移检测和配置恢复，最终四台均为 `STARTED`，最终生效快照为
`5977baa4…`。最终管理包、安装文档、许可证、验收记录及 DuckDB 2.0.1 程序制品
均已保存到 `plugins/ambari-mpacks/` 并在 Nexus `ambari-env` 下发布校验。该验收
是**单节点独立实例的多节点部署**，不是 DuckDB 分布式集群。

# 整理来源与合并记录

- 整理时间：2026-12-15 23:45（Asia/Shanghai）；版本裁剪：2026-12-15 23:55；组件重命名：2026-12-16 00:00
- 2026-12-18 `duckdb` 多节点 **1.0.0.2** 上线：DuckDB 2.0.1（`v2.0.1`，commit `8d78114e90a53823803660bf821f6073ac87da8c`，MIT），`DUCKDB/1.0`、`DUCKDB_SERVER` 基数 `1+`，四节点各自独立实例，Quack HTTP 9494。2026-12-17 首版 1.0.0.0 及中间 1.0.0.1 均未发布；1.0.0.2 修复停止后立即启动的端口竞态（30 秒 bind 重试），最终包 `duckdb/1.0.0.2` 已上线 `ambari-cluster` 的 node1-node4，最终生效快照 `5977baa4…`，SERVICE_CHECK 1055、VERSION_CHECK 1049-1052 通过；真实数据写入/隔离/重启保留、错误 token、配置漂移与恢复通过；静态校验 15 文件、17 项本包测试、Python 3.6.8 节点测试、全仓 840 tests OK（1 skipped）、两次构建一致（mpack `a1bda53f…`、bundle `abb9ce71…`）。源码由本地编写，不来自既有 worktree；已同步目标主机 `/home/fireflyer/work/ambari-mpacks`（未提交），Nexus `ambari-env/duckdb/1.0.0.2/` 与 `ambari-env/duckdb/2.0.1/` 匿名校验。详见 `docs/duckdb-acceptance.md`、`docs/duckdb-install.md` 和提示词 `plugins/docs/2026-12-18-duckdb-multinode-mpack-prompt.md`。
- 服务器：`fireflyer@192.168.100.103`
- 2026-12-17 `rustfs` 更新：从 worktree `rustfs-multinode` 已提交 `421f832`（1.2.0.2）同步到本地，并在本地叠加 **1.2.0.3** 的 Console quicklink 路径修复（`/rustfs/console/`）；1.2.0.3 未构建、未导入、未部署，线上仍为 1.2.0.2。
- 2026-12-17 `presto` 完成四节点上线与验收：最终 **1.0.0.3**，Presto（PrestoDB）0.300 官方 Maven Central 归档（`presto-server-0.300.tar.gz`，SHA-512 `b440ad7e…`，686,448,511 字节），`PRESTO/1.0`、`PRESTO` 服务、`PRESTO_COORDINATOR` 基数 1 + `PRESTO_WORKER` 基数 `0+`，Rocky Linux 8 x86_64，Java 17；修复 1.0.0.0 角色相关摘要、1.0.0.1 coordinator discovery server 未启用、1.0.0.2 discovery 属性误写 worker 的缺陷；初始三节点（node4 + node2/node3）验收后追加 node1 worker（request 979/task 2239，官方归档 SHA-512 与 9 文件校验通过），最终 node4 coordinator + node1/node2/node3 workers，环境 `production_d503d4990dd36011`，四节点 STOP 989/START 990、SERVICE_CHECK 991/task 2262、VERSION_CHECK 992–995（tasks 2263–2266）通过；静态校验 22 文件、本包 14 tests、全仓 823 tests OK（1 skipped）、Python 3.6.8 节点测试通过、确定性构建一致（mpack `d040aeed…`、bundle `ebe1a11d…`）；Nexus 程序 `ambari-env/presto/0.300/` 与最终插件 `ambari-env/presto/1.0.0.3/`（8 文件，验收记录已刷新）匿名校验通过；详见 `docs/presto-acceptance.md`、`docs/presto-install.md` 与提示词 `plugins/docs/2026-12-17-presto-mpack-prompt.md`。
- 2026-12-17 `trino` 本地更新为 **1.0.2.0** 并完成多节点上线：在 main 的 `1.0.1.0` 基础上适配当前 x86_64 集群，新增按主机架构选择 launcher 的 `trino_archive.py`、HTTP(S) Nexus 镜像下载和幂等服务账号，保留 ARM64 路径并声明 x86_64/aarch64。目标主机静态校验 21 文件、本包 12 项测试、全仓库 389 tests OK（1 skipped）、两次构建一致；最终在 `ambari-cluster` 部署 node4 coordinator + node2/node3 workers，服务/组件 `STARTED`，最初 SERVICE_CHECK 887、VERSION_CHECK 888–890 通过，配置漂移/恢复和停止后再启动验证通过。Nexus 程序/JDK 在 `ambari-env/trino/483/`，插件在 `ambari-env/trino/1.0.2.0/`。2026-12-17 追加 HAProxy UI：最初 refresh 891/task 2096，portal 27 links、`Trino UI` 18122；服务配置加入 `http-server.process-forwarded=true`。随后 Presto 加入后当前为 28 links、`Trino UI` 18123、宿主 nginx 18127。组件生命周期（worker 启停、删除/重新添加、服务卸载/重新添加）已测；当前生效快照 `78da73ba…`、服务配置 v1；最新 SERVICE_CHECK 948、VERSION_CHECK 962–964，节点/数据保留。详见 [提示词](../docs/2026-12-17-trino-mpack-prompt.md) 和 [验收记录](docs/trino-acceptance.md)。
- 主仓库：`/home/fireflyer/work/ambari-mpacks`，分支 `main`，HEAD `81bbf24`
  （`Add MinIO 2021-04-22 BIGTOP service extension`），工作区有未提交的已验收插件代码
- 工作树：`/home/fireflyer/work/ambari-mpacks-worktrees/` 下各分支的**已提交 HEAD**
- 2026-12-16 增补：从 worktree `streampark` 分支 `agent/20261216-streampark` 追加 `mpacks/streampark`。1.0.0.0（提交 `bd7a537`）为单节点初版；**1.1.0.1（实现提交 `f18bf52`、验收文档提交 `ca3da7b`）为最终多服务端版本**，已部署 node1/node2 并完成 live 验收；最终包本包 20 tests、目标 worktree 全量 120 tests OK（skipped=1）、静态校验 17 文件、Python 3.6 编译通过；制品已上传 Nexus `ambari-env/streampark/1.1.0.1/` 并经匿名 GET/`SHA256SUMS` 验证（见 `docs/streampark-acceptance.md`）。
- 2026-12-16 增补：`mpacks/oracle` 1.0.0.3 由本地 `plugins` 新增，不来自服务器 `main`/worktree。1.0.0.3 仅调整展示名/产品文案；上游实际软件仍为 Oracle AI Database 26ai（Free 版）23.26.4 单实例；`redoop/redoop-services` 的 `dataops` 分支无 Oracle 实现。1.0.0.0 在 Ambari 集成时暴露缺少 `import sys`，未安装；1.0.0.1 修复后完成 RPM 安装与 DBCA；1.0.0.2 补充服务检查证据并让已配置但未运行的数据库在 `VERSION_CHECK` 中失败。1.0.0.3 只改展示名/文案，RPM、许可证、限制和数据库均未变；Ambari UI 已验证新名称。本包 21 tests、目标副本全量 403 tests OK（skipped=1）、静态校验 15 文件、两次构建一致；Rocky 8 临时容器和 `ambari-cluster` node4 单节点 live 验收完成（见 `docs/oracle-acceptance.md` 与 `docs/oracle-display-name-acceptance.md`）。Nexus `ambari-env/oracle/1.0.0.2/` 共 9 个文件、`ambari-env/oracle/1.0.0.3/` 共 10 个文件（含 `SHA256SUMS`）；两版的匿名 GET HTTP 200 与 SHA-256 校验均通过。
- 2026-12-16 增补并上线：`mpacks/oceanbase` 最终 **1.0.0.2** 由本地 `plugins` 新增，不来自服务器 `main`/worktree；上游 OceanBase CE 4.4.2.3 LTS（官方 `oceanbase-ce` EL8 x86_64 RPM，固定摘要 `bbdb9d…9161e`）。1.0.0.0 首次导入后三节点首启因 bootstrap 60 秒读超时失败；1.0.0.1 将读超时提高到 300 秒并处理瞬时/断连后成功上线，root 口令设置、SQL 版本、成员/参数检查通过；1.0.0.2 更新文档和默认 Nexus 镜像路径，作为最终活动版本。本包 15 tests、全量 628 tests OK（skipped=1）、静态校验 14 文件、两次构建一致（mpack `4dc01eb8…`、bundle `355045b2…`）；node2/node3/node4 三 Zone `STARTED`，SERVICE_CHECK 630/task 1170、VERSION_CHECK 631/tasks 1171–1173 `APPLIED`；配置漂移/恢复、停止/启动、数据保留验收通过；Nexus `ambari-env/oceanbase/1.0.0.2/` 已上传并匿名 SHA-256 校验。浏览器 UI 未执行；见 `docs/oceanbase-acceptance.md`。
- 2026-12-16 增补并上线：`mpacks/cloudberry` **1.0.0.2** 由本地 `plugins` 新增，不来自服务器 `main`/worktree。上游 Apache CloudBerry (Incubating) 2.2.0（tag `2.2.0-incubating`，commit `13d3c58eaa0c07afab350dcafbbae7ef610aa862`），固定官方 el8 x86_64 RPM；1.0.0.0 因缺少 OpenSSH hostkeys 安装失败，1.0.0.1 修复 hostkey 生成、1.0.0.2 修复 coordinator-first STOP 顺序；本包 36 tests、目标临时副本全量 613 tests OK（skipped=1，系统 Python 3.10 + PyYAML）、静态校验 20 文件、两次 1.0.0.2 构建一致；Ambari `ambari-cluster` 已上线（node1 coordinator、node2 standby、node1-4 segments，4 primary + 4 mirror + standby），SERVICE_CHECK/VERSION_CHECK、保存未应用 GUC、init 配置变更、停启和数据保留验收通过；Nexus `ambari-env/cloudberry/` 已发布并匿名校验；浏览器 UI 未执行（见 `docs/cloudberry-acceptance.md`）。
- 2026-12-16 DBX 连接扩展：`dbxio` 分支提交 `8a14f53` 将 Oracle、ClickHouse、CloudBerry 加入 DBX 只读/受保护连接目录；现场已保存 14 个连接。Oracle agent 0.1.86 经官方包摘要校验后安装；CloudBerry 只读角色使用 `pg_read_all_data`，并新增仅允许 DBX 主机 `192.168.48.3/32` 的 `pg_hba` 规则。详见 `docs/dbx-ambari-connections-acceptance.md`。
- 2026-12-16 DBX HBase 扫描网关修复：`dbxio` 分支提交 `85f777c` 将 node2 的只读 HBase REST 直连替换为 loopback-only 可写后端 + Nginx 方法/路径过滤网关，修复 DBX 表浏览器 `PUT /<table>/scanner` 的 403；DBX 连接 `ambari-dbx-hbase`（node2:8080，`read_only` + `is_production`）保持不变，`dbx_test_10000` 的 10,000 条数据保留。旧 `dbx-hbase-rest.service` 已停用并删除，部署与验证见 `docs/dbx-hbase-scan-gateway.md`。
- 2026-12-16 增补并上线：`mpacks/seatunnel` **1.0.0.1** 从 worktree `seatunnel` 分支 `agent/20261216-seatunnel`（实现提交 `8faea20`、HEAD `b0a87a7`）追加。Apache SeaTunnel 3.1.0 Zeta hybrid 集群；`SEATUNNEL/1.0`、`SEATUNNEL`/`SEATUNNEL_SERVER` 基数 `1+`，18081 REST API v2/Web UI、5801 Hazelcast，JDK 17，默认 HTTP Basic Auth，本地文件 checkpoint；node1/node2 已部署，SERVICE_CHECK 674/task 1220、VERSION_CHECK 644/645、SMOKE_TEST 646/job `1185501443013017602` 通过；静态校验 15 文件、本包 23 tests、全仓 123 tests OK（skipped=1）、Python 3.6 编译、两次构建一致（mpack `9eddd199…`、bundle `af2f221d…`）；官方归档已镜像到 Nexus `ambari-env/seatunnel/3.1.0/`，mpack 未上传；HAProxy 自动发现并加入 18116，REFRESH_PROXY_CONFIG 675/task 1221、HAPROXY_SERVICE_CHECK 676/task 1222，portal 25 links；浏览器 UI 未执行；见 `docs/seatunnel-acceptance.md`。
- 2026-12-16 增补：`mpacks/rancher` 1.0.0.0 由本地 `plugins` 新增，不来自服务器 `main` 或既有 worktree。Rancher v2.16.0 部署到既有 K8S（Kubernetes 1.37.4）集群，独立 Traefik 43.3.0/ v3.8.2、自签名私有 CA、HTTPS NodePort 30443；`RANCHER/1.0`、`RANCHER_SERVER` 基数 1；静态校验 15 文件、本包 31 tests、目标节点 Python 3.6.8 测试通过、两次构建一致（archive `3010cee9…`、bundle `0560c401…`）；**未导入/未部署/未做 UI**。本包不是 Rancher UI extension，也不是 Apache Ranger。详见 `docs/rancher-acceptance.md`。
- 校验：整理时（29 个包）`ambari-mpack --json validate` 全部通过；`python3 -m unittest discover -s tests`
  共 534 tests，OK（skipped=1），在服务器上用 Python 3.10.12 执行。随后按“每个组件只保留一个版本”
  裁剪为 25 个包、去掉组件名中的 bigtop 并更新测试；最终复跑：25 个包静态校验 0 失败，
  `python3 -m unittest discover -s tests` 共 501 tests，OK（skipped=1）。

## 包 / 版本 / 来源（原裁剪后 25 个包，2026-12-16 增补至 30 个）

| 包 | 版本 | 来源工作树 | 分支 | 提交 | 备注 |
| --- | --- | --- | --- | --- | --- |
| `trino` | 1.0.2.0 | main 1.0.1.0 + 本地 x86_64 多节点适配 | — | — | 支持 x86_64/aarch64 launcher、HTTP Nexus 镜像、服务账号；静态 21 文件、12 项本包测试、全仓库 389 tests OK（1 skipped）、两次构建一致；已部署 node4 coordinator + node2/node3 workers，服务/组件 `STARTED`，SERVICE_CHECK/VERSION_CHECK 通过，配置漂移/启停验收通过；Nexus 程序+JDK `ambari-env/trino/483/`、插件 `ambari-env/trino/1.0.2.0/`；已加入 HAProxy portal（当前 `Trino UI` 18123，28 links，配置 v1 `process-forwarded=true`）；组件启停/增删/服务卸载重装已测；详见 [提示词](../docs/2026-12-17-trino-mpack-prompt.md) 与 [验收记录](docs/trino-acceptance.md) |
| `dbxio` | 1.0.0.0 | `dbxio` | `agent/20261215-dbxio` | `1e1986c` | 同时带入其 `tools/dbx_*` 与 docs；连接目录于 2026-12-16 扩展至 14 项（工具/文档提交 `8a14f53`）；HBase 扫描网关于 2026-12-16 修复（提交 `85f777c`） |
| `haproxy` | 1.0.0.9 | `haproxy` | `agent/20261215-haproxy` | `89ccb2d` | 含 `docs/haproxy-acceptance/` 截图及 StreamPark/SeaTunnel 验收记录 |
| `k8s` | 1.0.0.25 | `k8s` | `agent/20261214-k8s` | `5ad976e` | |
| `milvus` | 1.0.0.5 | main 工作区 | `main` | `81bbf24` | 工作树有未提交的 1.0.0.7 草稿，未纳入 |
| `minio` | 1.1.0.0 | `minio-multinode` | `agent/20261215-minio-multinode` | `55ce075` | 取代 main 中旧的 1.0.1.0 |
| `rustfs` | 1.2.0.3 | `rustfs-multinode` + 本地修复 | `agent/20261215-rustfs-multinode` | `421f832` + 本地 1.2.0.3 | 1.2.0.2 同步自服务器；本地修正 Console quicklink 至 `/rustfs/console/`；未部署 |
| `streampark` | 1.1.0.1 | `streampark` | `agent/20261216-streampark` | `f18bf52` | Apache StreamPark 2.1.7 多服务端；node1/node2 live 部署验收；Nexus `ambari-env/streampark/1.1.0.1/` |
| `seatunnel` | 1.0.0.1 | `seatunnel` | `agent/20261216-seatunnel` | `8faea20` | Apache SeaTunnel 3.1.0 Zeta hybrid；node1/node2 live 部署验收；Nexus 仅镜像官方归档；见 `docs/seatunnel-acceptance.md` |
| `presto` | 1.0.0.3 | 本地 plugins（完成四节点上线） | — | — | Presto 0.300；coordinator 1 + worker `0+`，Java 17、x86_64、TPCH-only；node4 coordinator + node1/node2/node3 workers 四节点上线；SERVICE_CHECK 991、VERSION_CHECK 992–995、STOP/START 989/990 通过；Nexus `ambari-env/presto/1.0.0.3/` |
| `oracle` | 1.0.0.3 | 本地 plugins | — | — | Oracle AI Database 26ai（Free 版）23.26.4 单实例；node4 live；见 `docs/oracle-acceptance.md`、`docs/oracle-display-name-acceptance.md` |
| `oceanbase` | 1.0.0.2 | 本地 plugins | — | — | OceanBase CE 4.4.2.3 LTS observer，`OCEANBASE_SERVER` `1+`；node2/node3/node4 三 Zone 已上线并验收，Nexus `ambari-env/oceanbase/1.0.0.2/` 已发布；浏览器 UI 未执行；见 `docs/oceanbase-acceptance.md` |

其余 18 个包均来自 main 工作区快照（`trino` 已移至上方本地适配行）：

`airflow 1.0.1.0`、`celeborn 1.0.1.0`、`cloudeon 1.0.0.2`、`dolphinscheduler 1.0.1.0`、
`doris 1.0.2.0`、`elasticsearch 1.0.0.0`、`etcd 1.0.0.1`、
`generic-base 1.0.0.3`、`juicefs 1.0.0.3`、`kerberos 1.0.1.0`、`kyuubi 1.0.1.0`、
`nebula 1.0.0.1`、`nginx 1.0.1.1`、`onlyoffice 1.0.0.3`、`openldap 1.0.0.1`、
`postgresql 1.0.1.1`、`seata 1.0.0.1`、`tidb 1.0.0.3`。

## 合并规则

1. 先取 main 工作区快照（不含 `.git`、`dist-*`、`__pycache__`、`.pyc`、AppleDouble `._*`）。
2. 用工作树分支已提交 HEAD 的 `mpacks/<包>` 覆盖/补充：`dbxio`、`haproxy`、`k8s`、`rustfs`、
   `minio`；`milvus` 保持 main 的 1.0.0.5。
3. 测试取对应来源树：`test_dbxio.py`、`test_dbx_ambari_connection_sync.py`（dbxio）、
   `test_haproxy.py`、`test_k8s.py`、`test_rustfs_bigtop.py`（rustfs 1.2.0.3）、
   `test_minio.py`、`test_expansion.py`、`test_new_release.py`（minio-multinode）。
4. `tools/` 叠加 dbxio 分支的 `dbx_ambari_connection_sync.py`、`dbx_ambari_connections.json`、
   `systemd/`；`docs/` 合并 main 与各工作树分支的文档（不含 `docs/plugins/` 提示词副本）。
   `doris-acceptance.md`、`juicefs-acceptance.md`、`minio-20210422-acceptance.md`、
   `onlyoffice-acceptance.md` 保留 main 版本；`rustfs-acceptance.md` 保留 `rustfs-multinode`
   分支版本（覆盖旧的 `rustfs` 分支同文件）。
5. `release.json` 按最终 `mpacks/` 目录重新生成，版本取各包 `mpack.json`。
6. 未纳入：服务器上的 `dist-*` 构建产物与 .git 历史；工作树中未提交的进行中改动（收集时
   `milvus`、`dbxio` 等存在未提交修改，除 main 工作区外一律以 `git archive HEAD` 导出）。

## 版本裁剪（每个服务只保留一个包）

同一服务名只保留一个管理包，以下旧变体已移除：

| 移除的包 | 原版本 | 保留 | 依据 |
| --- | --- | --- | --- |
| `elasticsearch` | 1.0.1.0（GENERIC/ARM64，软件 9.5.4） | `elasticsearch` 1.0.0.0（软件 8.19.5） | 当前目标是 BIGTOP/3.3.0 + Elasticsearch 8.19.5 |
| `minio-bigtop` | 1.0.0.1（单节点，`MINIO_BIGTOP/1.0`） | `minio` 1.1.0.0（`MINIO/1.0`） | 新包覆盖单节点/多节点 |
| `minio-generic` | 1.0.1.0（旧 GENERIC） | `minio` 1.1.0.0 | 同上 |
| `rustfs-bigtop` | 1.0.0.0（单节点，`RUSTFS_BIGTOP/1.0`） | `rustfs` 1.2.0.3（`RUSTFS/1.0`） | 新包覆盖单节点/多节点 |

裁剪时同步：

- 删除只测试上述旧包的测试：`test_elasticsearch.py`、`test_minio_bigtop.py`、
  `test_minio_generic.py`、`test_rustfs_bigtop_legacy.py`。
- 更新 `tests/test_expansion.py`：MinIO 配置检查改用 `mpacks/minio`。
- 更新 `tests/test_new_release.py`：从 NEW 列表中移除 `elasticsearch` 和 `minio-generic`。
- 重新生成 `release.json`（25 项），同步更新本 README、仓库 `plugins/README.md` 和包表。
- `docs/` 中的历史验收记录（如 `minio-20210422-acceptance.md`）保留作历史资料。

## 组件命名（去掉 bigtop 后缀）

按要求，组件/管理包名称不保留 `bigtop` 后缀：

- `mpacks/elasticsearch-bigtop` → `mpacks/elasticsearch`
- 扩展 `ELASTICSEARCH_BIGTOP/1.0` → `ELASTICSEARCH/1.0`
- 扩展目录 `extensions/ELASTICSEARCH_BIGTOP/1.0` → `extensions/ELASTICSEARCH/1.0`
- 管理包名 `elasticsearch-bigtop` → `elasticsearch`；artifact `elasticsearch-bigtop-definitions` → `elasticsearch-definitions`
- systemd 单元 `ambari-elasticsearch-bigtop.service` → `ambari-elasticsearch.service`
- 配置/数据/日志目录 `/etc|var/lib|var/log/elasticsearch/ambari-bigtop` → `.../ambari`
- 测试 `tests/test_elasticsearch_bigtop.py` → `tests/test_elasticsearch.py`
- 验收记录 `docs/elasticsearch-bigtop-acceptance.md` → `docs/elasticsearch-acceptance.md`（顶部注明改名历史）
- 包的版本仍为 `1.0.0.0`；这是整理时的重命名，不是新的运行时验收。

## 复现/更新

在服务器上可按下述方式重新导出（注意先确认工作区状态，避免把进行中的改动混入）：

```sh
# 主仓库工作区快照
rsync -a --exclude .git --exclude 'dist*' --exclude __pycache__ \
  --exclude '*.pyc' --exclude '._*' ~/work/ambari-mpacks/ /tmp/ambari-mpacks-consolidated/

# 工作树分支只取已提交内容
git -C ~/work/ambari-mpacks-worktrees/rustfs-multinode archive HEAD -- mpacks/rustfs \
  | tar -x -C /tmp/ambari-mpacks-consolidated
```

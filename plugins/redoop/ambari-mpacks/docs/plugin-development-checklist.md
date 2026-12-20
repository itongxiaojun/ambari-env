# Ambari 插件开发 Checklist

> 更新时间：2026-12-14 22:23（Asia/Shanghai）
> 目标主机：`fireflyer@192.168.100.103`
> 主仓库：`/home/fireflyer/work/ambari-mpacks`，`main`，HEAD `81bbf24`
> 提示词副本：`/home/fireflyer/work/plugin-prompts/`
> 本文件本地路径：`docs/plugins/CHECKLIST.md`；目标主机副本：`/home/fireflyer/work/ambari-mpacks/docs/plugin-development-checklist.md` 与 `/home/fireflyer/work/plugin-prompts/CHECKLIST.md`。
> 目的：认领组件、记录状态、避免多个 Agent/会话重复开发；开发前先看本表，**只做 `NOT_STARTED` 且未被认领的行**。

## 0. 规则（所有 Agent 必读）

1. **不重复认领**：`DONE`、`IN_PROGRESS`、`BLOCKED` 的行不要再开工。要接手别人未完成的行，先和主控/用户确认；不能直接覆盖或删除对方的 worktree/分支/文件。
2. **隔离开发**：本轮并行开发使用独立 Git worktree（`git worktree`）和分支，路径在 `/home/fireflyer/work/ambari-mpacks-worktrees/<component>`；不要直接改主仓库 `/home/fireflyer/work/ambari-mpacks`，不要动别人的分支/worktree。
3. **遵守提示词**：先读 `/home/fireflyer/work/plugin-prompts/` 下对应组件提示词、`README.md`、`ambari-mpack-plugin-prompt-template.md`，再读近期成功范例 `mpacks/minio-bigtop`（BIGTOP 3.3.0 / x86_64）和 `mpacks/openldap`、`mpacks/kerberos`、`mpacks/elasticsearch`、`mpacks/doris`。
4. **本波范围**：只做实现、配置、脚本、单元测试、静态校验、打包、文档，并在自己的分支提交；**不 IMPORT/ENABLE/ADD_SERVICE、不部署、不启停集群服务、不改 Ambari 核心、不上传 Nexus、不 `git push`**。导入/启用/部署/验收由主控在代码审查和集成后串行执行。
5. **禁止覆盖**：不修改 `mpacks/openldap`、`mpacks/kerberos`、`mpacks/minio-bigtop`、`mpacks/cloudeon`、`mpacks/elasticsearch`（现有 ARM/GENERIC 包）等已完成/进行中内容。Elasticsearch 目标适配优先新建 BIGTOP 兼容包，不原地改写现有包。
6. **凭据**：不打印/不写入任何 Ambari、数据库、文件系统、服务密钥；遵循各提示词的安全边界。
7. **提交**：只在 assigned worktree 的分支提交自己的改动；不要用 `git add -A` 夹带无关文件；不要产生 `__pycache__`、AppleDouble `._*`、临时包等。
8. **更新**：完成/阻塞时向主控报告，并在分支中提供可审查的提交和简短报告；主控负责把状态写回本 Checklist。其他并发会话如看到本文件，也应先认领再开工。

## 1. 状态定义

| 状态 | 含义 |
| --- | --- |
| `DONE` | 已合并/已验收或不需继续；不要重复开发 |
| `IN_PROGRESS` | 已被某个 Agent/会话认领并正在实现；不要接手 |
| `IMPLEMENTED` | Agent 已在隔离 worktree 完成实现/测试/打包，主控代码审查/集成/验收尚未完成；不要重复写代码 |
| `INTEGRATED` | 已合入主仓库工作区并通过静态校验/测试/构建；live acceptance 可能仍待执行；不要重复开发 |
| `DEPLOYED` | 已通过 Ambari 在目标集群完成 IMPORT/ENABLE/ADD_SERVICE/安装/启动/服务检查；源码分支集成/完整负向验收可能仍待完成；不要重复安装 |
| `NOT_STARTED` | 可认领 |
| `BLOCKED` | 缺少用户决策/依赖/环境，先不要写实现 |
| `N/A` | Ambari 已有组件，仅版本不一致；不是本目录的新插件任务 |

## 2. 22 项需求总表

| # | 组件（要求版本） | 提示词（/home/fireflyer/work/plugin-prompts/） | 状态 | 负责人 / 会话 | worktree / 分支 / 包路径 | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Kerberos 1.19.2 | `2026-12-14-kerberos-mpack-prompt.md` | DONE（KDC） | 前序工作 | `mpacks/kerberos` | KRB5 已部署；集群安全模式仍为 NONE，客户端/端到端按既有 Kerberos 提示词，不在本表重复 |
| 2 | OpenLDAP 2.4.57 | 模板内的前序工作，无单独 plugins 提示词 | DONE | 前序工作 | `mpacks/openldap` | 已导入/启用/部署；不要动 |
| 3 | ZooKeeper 3.8.4 | — | N/A | — | Ambari 栈内 | 栈版本 3.7.2；版本对齐另开任务 |
| 4 | Elasticsearch 8.19.5 | `2026-12-14-elasticsearch-mpack-prompt.md` | DEPLOYED / INTEGRATED | `es-agent` + 主控 | `/home/fireflyer/work/ambari-mpacks-worktrees/elasticsearch`；分支 `agent/20261214-elasticsearch`；commit `d690137`；已合入主仓库 `mpacks/elasticsearch-bigtop` | 已 IMPORT（22:37/`23ee7f83`）、ENABLE 到 cluster 2（22:43/`ab1b7e4c`，snapshot `a610f43e`）；ADD_SERVICE 请求 96 / task 263，START 请求 99 / task 264，SERVICE_CHECK 请求 100 / task 265 通过；服务在 `node3.ambari-cluster.local`、状态 `STARTED`，检查返回 version 8.19.5 / green / 1 node / cleanup true。配置保存未重启、停止恢复等完整负向验收仍待完成；已合入主仓库工作区并更新 `docs/elasticsearch-bigtop-acceptance.md`（记录 22:54 的 live 安装/启动/检查证据）；不要重复 ADD_SERVICE/START。 |
| 5 | Ranger 2.4.0 | — | N/A | — | Ambari 栈内 | 栈版本 2.6.0；版本对齐另开任务 |
| 6 | MinIO 20210422 | `2026-12-14-minio-mpack-prompt.md` | DONE | 前序 Agent | `mpacks/minio-bigtop`，commit `81bbf24`；1.0.0.1 | 已验收见 `docs/minio-20210422-acceptance.md`；不要重复开发 |
| 7 | HDFS 3.3.6 | — | DONE | Ambari 内建 | — | — |
| 8 | TiDB/TiKV 8.5.0 | `2026-12-14-tidb-tikv-mpack-prompt.md` | DEPLOYED | `tidb-agent-3` + 主控 | 分支 `agent/20261214-tidb2`；commit `50e9578`；主仓库 `mpacks/tidb` 1.0.0.3 | 单实例 live 验收完成：node1=PD、node2=TiKV、node3=TiDB（PD 用 12379/12380，避开 ETCD 的 2379/2380）；IMPORT/ENABLE/ADD_SERVICE（请求 167）→ 1.0.0.1 因缺 `import sys` 失败 → 1.0.0.2 修复（请求 171 INSTALL、173 START）；VERSION_CHECK 请求 175、SERVICE_CHECK 请求 174/183 `APPLIED`；STOP/START 数据保留、保存未重启检测（188 失败/189 通过）均实测。1.0.0.3 为文档/验收版本。303 测试 30、主仓库全量 **358 tests OK**。未做 UI/HA/TLS/负向注入 |
| 9 | JuiceFS 1.4.2 | `2026-12-14-juicefs-mpack-prompt.md` | DEPLOYED | `juicefs-deploy-agent` | 分支 `agent/20261215-juicefsfix`（`8388818`）；主仓库 `mpacks/juicefs` **1.0.0.3** | 单客户端 live 验收通过：node1 `JUICEFS_CLIENT` `STARTED`，`/mnt/juicefs` 真实 FUSE 挂载（fuse.juicefs rw, allow_other）；元数据 SQLite `sqlite3:///var/lib/juicefs/meta/juicefs.db`，对象存储=已有 MINIO 的专用 bucket `juicefs-ambari-vol`（专用账号）；root/hdfs 用户读写删除测试通过；SERVICE_CHECK 请求 251/task 457 `APPLIED`、VERSION_CHECK 请求 252（1.4.2）、START 请求 250、INSTALL task 452。包修复：1.0.0.1 metadata status 以 root 执行→service user；1.0.0.2 客户端 category 改 SLAVE；1.0.0.3 文档。主仓库全量 **375 tests OK**，构建 `juicefs-1.0.0.3.tar.gz` SHA-256 `bf250338…`、bundle `429c2b2a…` |
| 10 | YARN 3.3.6 | — | DONE | Ambari 内建 | — | — |
| 11 | Iceberg 1.6.1 | `2026-12-14-iceberg-mpack-prompt.md` | BLOCKED | — | — | 需先决定 A（引擎配置集成）还是 B（ICEBERG_CLIENT 服务）；Iceberg 1.6.1 无 Flink 1.20 runtime，需确认 |
| 12 | Hive 3.1.3 | — | DONE | Ambari 内建 | — | — |
| 13 | Spark 3.5.5 | — | N/A | — | Ambari 栈内 | 栈版本 3.5.6；版本对齐另开任务 |
| 14 | Flink 1.20.3 | — | N/A | — | Ambari 栈内 | 栈版本 1.19.3；版本对齐另开任务 |
| 15 | Kafka 3.2.0 | — | N/A | — | Ambari 栈内 | 栈版本 3.4.1；版本对齐另开任务 |
| 16 | Doris 4.1.5 | `2026-12-14-doris-mpack-prompt.md` | DEPLOYED | `doris-deploy-agent` | 分支 `agent/20261215-dorisfix`（`bcee8fd`）；主仓库 `mpacks/doris` 1.0.2.0 | 单 FE/单 BE 已 `STARTED`：FE=node3（8030/9020/9030/9010）、BE=node2（9060/8041/9050/8060）；因 YARN 占 8030/8040，FE 放 node3、BE HTTP 改 8041。IMPORT `7c0557a5`、ENABLE `9bf727de`（service-id `c371201c…`）、ADD_SERVICE 请求 225、INSTALL task 430/431、START 请求 228、SERVICE_CHECK 请求 229（`row_count=1, value_sum=42, cleanup=true`）、VERSION_CHECK 230/231 均 `APPLIED`，版本 4.1.5。**无包缺陷、无新版本**；未完成：STOP 数据保留/未重启检测/负向、aarch64、UI |
| 17 | Etcd 3.5.18 | `2026-12-14-etcd-mpack-prompt.md` | DEPLOYED | `etcd-fix-agent` | 分支 `agent/20261214-etcd`；commit `73cdf6d`；主仓库 `mpacks/etcd` 1.0.0.1 | 三节点全部 `STARTED`（desired=STARTED，unit active/enabled）；`etcdctl` 3 成员 started、URL 为 IP、leader 为 node3、健康 3/3；START 请求 156（task 339-341）与 SERVICE_CHECK 请求 157（task 342）均 `APPLIED`，快照 `31bd6bc2…`。1.0.0.0→1.0.0.1 修复 FQDN URL 缺陷（IMPORT `303bd86a`、UPDATE `1b552175`）。产物 `etcd-1.0.0.1.tar.gz` SHA-256 `180e7283…`、bundle `1284950d…`。未做 STOP/VERSION_CHECK/UI。**注意：Agent 报告进程列表曾显示 Ambari 凭据，建议轮换** |
| 18 | Milvus 2.6.3 | `2026-12-14-milvus-mpack-prompt.md` | DEPLOYED | `milvus-port-agent` + `milvus-defaults-agent` | 分支 `agent/20261214-milvus`；commit `b24305b`；主仓库 `mpacks/milvus` **1.0.0.5** | 1.0.0.5 修复两处默认值/依赖：`listen_address` 默认改为空（自动解析被分配主机 IPv4，显式 0.0.0.0 明确失败）、`osSpecifics` 补 `libquadmath`。IMPORT `ac172efd`、UPDATE（`--stack BIGTOP/3.3.0 --maintenance`）`a12621be`，快照 `62b15785…`；SERVICE_CHECK 请求 203/task 406 `APPLIED`（configuration_applied=true，embedded_etcd_port=12479）。主仓库全量 **371 tests OK (skipped=1)**，构建 `milvus-1.0.0.5.tar.gz` SHA-256 `37dfde6f…`、bundle `6423f8b3…`。线上配置未变（listen 192.168.48.3 / etcd 12479 / grpc 19530 / metrics 9091） |
| 19 | SandBox 1.0.0 | `2026-12-14-sandbox-mpack-prompt.md` | BLOCKED | — | — | 语义未确认；不得猜一个同名项目安装 |
| 20 | Seata 2.5.0 | `2026-12-14-seata-mpack-prompt.md` | DEPLOYED / INTEGRATED | `seata-agent` | 分支 `agent/20261214-seata`；commit `b9709f9`；主仓库 `mpacks/seata` 1.0.0.1，验收文档已合并 | Agent 自行完成部署：IMPORT `e6bc4dcf`、ENABLE `afacbc38`、ADD_SERVICE 请求 101、首发 START 失败后发布 1.0.0.1 并 UPDATE（`6da71a71`），最终 SEATA `STARTED`（node1，8091，JDK 17，file 模式）；SERVICE_CHECK/配置变更生效/停止恢复/数据保留均实测通过。详见 `docs/seata-acceptance.md` |
| 21 | OnlyOffice 9.0.2 | `2026-12-14-onlyoffice-mpack-prompt.md` | DEPLOYED | `onlyoffice-deploy-agent` | 分支 `agent/20261215-onlyofficefix`（`eb4777d`）；主仓库 `mpacks/onlyoffice` **1.0.0.3** | node2 单节点 live 验收通过：`ONLYOFFICE`/`ONLYOFFICE_DOCUMENTSERVER` `STARTED`，`/healthcheck`=true，版本 9.0.2；**显示名改为 `OnlyOffice`**（服务与组件，内部名不变）。依赖：nginx 1.14.1、PG 10.23、Redis 5.0.3、Xvfb；RabbitMQ 走 GitHub（erlang 27.3.4.21 + rabbitmq-server 4.3.9）；msttcore 字体走 rpmfind（2.6-1，未用 --nodeps）。最终 SERVICE_CHECK 请求 264/task 467、VERSION_CHECK 265/468 均 `APPLIED`。修包：拓扑键 `onlyoffice_documentserver_hosts`（4a983ce）、权限/用户冲突（314552d）、显示名+版本（86be818）。主仓库全量 **379 tests OK**，构建 `onlyoffice-1.0.0.3.tar.gz` SHA-256 `0afb6d1d…`、bundle `ce9540eb…`。遗留：source.json 仍标 `IMPLEMENTED_PENDING_ACCEPTANCE`、包内 README 仍写 pending（需 1.0.0.4 纯文档版）；未装可选插件；未做 UI/HTTPS/转换探针 |
| 22 | Nebula 3.8.0 | `2026-12-14-nebula-mpack-prompt.md` | DEPLOYED | `nebula-deploy-agent` | 分支 `agent/20261214-nebula`；`ee41b8b`；主仓库 `mpacks/nebula` **1.0.0.1** | 三组件 `STARTED`：node1=METAD（9559/9560/19559）、node2=STORAGED（9779/9778/9780/19779）、node3=GRAPHD（9669/19669）；`SHOW HOSTS` 三类均 ONLINE、`SHOW META LEADER`=node1；SERVICE_CHECK 请求 220 `APPLIED`（space 读写清理、flags 31）、VERSION_CHECK 221/222/223 `APPLIED`（3.8.0）。1.0.0.0 glibc 误判（`platform.libc_ver()`）→ 1.0.0.1 改 `os.confstr`+`ldd` 回退。主仓库全量 **373 tests OK**，构建 `nebula-1.0.0.1.tar.gz` SHA-256 `a1f8e425…`、bundle `55926417…` |

## 3. 额外任务（不属于图片 22 项，避免撞车）

| 任务 | 提示词 | 状态 | 负责人 / 证据 | 说明 |
| --- | --- | --- | --- | --- |
| K8S 插件 | `2026-12-14-k8s-mpack-prompt.md` | IN_PROGRESS（其他会话） | worktree `/home/fireflyer/work/ambari-mpacks-worktrees/k8s`，分支 `agent/20261214-k8s`，commit `491ecc6`（Kubernetes 1.37.4）、`c440acf`；主仓库尚无 `mpacks/k8s` | 不要启动/不要改其 worktree；等其会话完成并由用户确认版本/拓扑 |
| Cloudeon 平台插件 | `2026-12-14-cloudeon-mpack-prompt.md` | IN_PROGRESS（其他会话） | 主仓库有 `mpacks/cloudeon`（版本 1.0.0.2）、`release.json` 有 cloudeon 条目、`docs/cloudeon-acceptance.md`；集群 CLOUDEON 已 STARTED | 不要改 `mpacks/cloudeon`/`tests/test_cloudeon.py`/README 的 Cloudeon 段落；等其完成 |
| RustFS 插件 | `2026-12-14-rustfs-mpack-prompt.md` | IN_PROGRESS（其他会话） | worktree `/home/fireflyer/work/ambari-mpacks-worktrees/rustfs`，分支 `agent/20261214-rustfs`，尚未提交；主仓库尚无 `mpacks/rustfs` | 其他会话已认领；不要启动/修改；对象存储 Apache-2.0 1.0.7，BIGTOP/3.3.0 x86_64，Rocky 8 glibc 2.28 需 musl 构建，首版 SNSD |
| KDC 参考实现对齐 | `2026-12-15-kdc-reference-alignment-prompt.md` | NOT_STARTED | — | 在现有 `mpacks/kerberos`（v1.0.0.0，local KDB，已部署）上按 Redoop XIAOMATECH KDC 参考实现增加可选 OpenLDAP 后端；多 KDC/Nginx 81/OPENLDAP 插件改动待确认。不要动现有 KRB5/OPENLDAP 数据与配置 |

## 4. 本轮并行开发（Wave 1）

| 组件 | 认领 Agent | worktree（已创建） | 分支 | 交付到分支的内容 |
| --- | --- | --- | --- | --- |
| Etcd | `etcd-agent` | `/home/fireflyer/work/ambari-mpacks-worktrees/etcd` | `agent/20261214-etcd` | 包、配置、脚本、单测、README/验收记录、release.json 自己的条目、构建产物摘要 |
| Seata | `seata-agent` | `/home/fireflyer/work/ambari-mpacks-worktrees/seata` | `agent/20261214-seata` | 同上 |
| Milvus | `milvus-agent` | `/home/fireflyer/work/ambari-mpacks-worktrees/milvus` | `agent/20261214-milvus` | 同上 |
| Nebula | `nebula-agent` | `/home/fireflyer/work/ambari-mpacks-worktrees/nebula` | `agent/20261214-nebula` | 同上 |
| Elasticsearch | `es-agent` | `/home/fireflyer/work/ambari-mpacks-worktrees/elasticsearch` | `agent/20261214-elasticsearch` | 优先新建 BIGTOP 兼容包，保留现有 ARM/GENERIC 包；同上 |

主控将在 Agent 完成后：审查分支、运行测试、检查 `release.json`/README 合并、把通过的分支合入主仓库，再串行执行 Ambari IMPORT/ENABLE/ADD_SERVICE 与部署验收；本表会在每一步更新。

## 5. Wave 2（已认领，进行中）

| 组件 | 认领 Agent | worktree（已创建） | 分支 | 备注 |
| --- | --- | --- | --- | --- |
| Doris 4.1.5 | `doris-agent` | `/home/fireflyer/work/ambari-mpacks-worktrees/doris` | `agent/20261214-doris` | 修改现有 `mpacks/doris`（4.1.4/ARM64）为 x86_64/4.1.5，递增 mpack 版本；不新建第二个 DORIS 服务 |
| TiDB/TiKV 8.5.0 | `tidb-agent` | `/home/fireflyer/work/ambari-mpacks-worktrees/tidb` | `agent/20261214-tidb` | 新包 `mpacks/tidb`，必须含 PD |
| JuiceFS 1.4.2 | `juicefs-agent` | `/home/fireflyer/work/ambari-mpacks-worktrees/juicefs` | `agent/20261214-juicefs` | 新包 `mpacks/juicefs`；先验证 FUSE/容器权限与元数据/对象存储依赖 |
| OnlyOffice 9.0.2 | `onlyoffice-agent` | `/home/fireflyer/work/ambari-mpacks-worktrees/onlyoffice` | `agent/20261214-onlyoffice` | 新包 `mpacks/onlyoffice`；先核对 OS/依赖支持 |

已排除的非 22 项任务：K8s（已有 worktree/commits）、Cloudeon（主仓库进行中）、RustFS（worktree 进行中）——均不要碰。

需要用户先澄清/决定：

- Iceberg 1.6.1 交付形态（A/B）与 Flink 1.20 兼容性
- SandBox 1.0.0 的产品/项目身份

## 6. 主仓库当前状态（供集成参考）

- `main` HEAD：`81bbf24`（Add MinIO 2021-04-22 BIGTOP service extension）。
- 主工作区有未提交/未跟踪的 openldap、kerberos、cloudeon、release.json/README 改动；现已叠加 etcd、seata、milvus、nebula、elasticsearch-bigtop 五个集成包，以及对应测试/验收文档/registry/README 条目；仍未提交。**这些不属于他人 worktree**，Agent 不得修改/回滚它们。主仓库 HEAD 仍为 `81bbf24`，集成改动在主工作区未提交。
- 主仓库当前已有 `mpacks/minio-bigtop`、`mpacks/cloudeon`（进行中）；`mpacks/elasticsearch` 和 `mpacks/doris` 是旧的 ARM/GENERIC 包，不要覆盖。
- `release.json` 中已存在 `minio-bigtop`、`cloudeon` 等条目；Agent 在各自 worktree 里只添加自己组件条目，主控合并时保留主工作区新增的 openldap/kerberos/cloudeon 条目。

## 7. 变更记录

- 2026-12-14 22:23：创建本 Checklist；登记 MinIO/OpenLDAP/Kerberos 已完成、Cloudeon/K8s 进行中；认领并启动 Etcd、Seata、Milvus、Nebula、Elasticsearch 五个 worktree 的并行开发。
- 2026-12-14 22:34：`es-agent` 完成 Elasticsearch 8.19.5 BIGTOP 兼容包（commit `d690137`），静态校验/16 个新增测试/116 个全量测试/两次构建一致；状态改为 IMPLEMENTED，待主控审查合并与 live acceptance。Etcd、Seata、Milvus、Nebula 仍在运行。
- 2026-12-14 22:45：`etcd-agent` 完成 `mpacks/etcd`（commit `4f8d8f5`，30 新测试/130 全量测试），`seata-agent` 完成 `mpacks/seata`（commit `6c19d70`，21 新测试/121 全量测试）；两者状态改为 IMPLEMENTED，待主控集成与 live acceptance。Milvus、Nebula 仍在运行。
- 2026-12-14 22:45：Elasticsearch 定义已 IMPORT（22:37）并 ENABLE 到集群 2（22:43，operation `ab1b7e4c-888e-4aa0-8ada-3cb57594c7b7`）；集群中尚无 ELASTICSEARCH 服务，正在准备 ADD_SERVICE。
- 2026-12-14 22:54：Elasticsearch ADD_SERVICE 请求 96（node3，task 263 INSTALL）COMPLETED；START 请求 99（task 264）COMPLETED；SERVICE_CHECK 请求 100（task 265）COMPLETED，observation APPLIED，版本 8.19.5、green、1 node、index cleanup=true；服务状态 STARTED。源码分支尚未并入主仓库。
- 2026-12-14 22:54：`milvus-agent` 完成 `mpacks/milvus`（commit `b995daa`，48 新测试/148 全量测试）；状态改为 IMPLEMENTED，待主控集成与 live acceptance。Nebula 仍在运行。
- 2026-12-14 22:58：`nebula-agent` 完成 `mpacks/nebula`（commit `f7b9473`，27 新测试/127 全量测试，本地三组件探针通过）；状态改为 IMPLEMENTED，待主控集成与 live acceptance。Wave 1 五个 Agent（Etcd/Seata/Milvus/Nebula/Elasticsearch）均已完成实现，Elasticsearch 已部署。
- 2026-12-14 23:06：主控把 etcd/seata/milvus/nebula/elasticsearch-bigtop 合入主仓库工作区（未 commit/push），保留 openldap/kerberos/cloudeon 等未提交改动；更新 release.json、README/README.zh-CN、ES accept doc、Seata 1.0.0.1 accept doc。集成后五个包静态校验通过，142 个聚焦测试通过，主仓库全量 **262 tests OK (skipped=1)**，五个集成构建均成功。Etcd/Seata/Milvus/Nebula 标为 INTEGRATED，ES 标为 DEPLOYED/INTEGRATED。
- 2026-12-14 23:03：`seata-agent` 又提交 `249b10f`，将 Seata 包升级到 1.0.0.1 并修复 launcher 日志路径校验；主控已采用 1.0.0.1，并同步 release.json/验收记录。
- 2026-12-14 23:10：创建 Wave 2 四个 worktree（doris/tidb/juicefs/onlyoffice）并认领；登记 K8s（worktree commit 491ecc6/c440acf）、Cloudeon（主仓库 1.0.0.2，服务已启动）、RustFS（worktree `rustfs`）为其他会话进行中，不碰。
- 2026-12-14 23:30：`seata-agent` 自行完成 live 部署（SEATA STARTED，1.0.0.1，`b9709f9` 验收记录），主控已把 `docs/seata-acceptance.md` 合入主仓库。`doris-agent` 完成 1.0.2.0（`48cbd08`），主控已合入并更新 registry/README。`juicefs-agent`、`tidb-agent`、`onlyoffice-agent` 三个 Agent 中途失败：JuiceFS 已有完整实现与 32 个测试，主控补齐验收记录/构建/提交（`a6794e3`）并合入；TiDB 与 OnlyOffice 无任何提交，已用新 Agent（`tidb-agent-2`、`onlyoffice-agent-2`）重试。
- 2026-12-14 23:40：主控开始 ETCD 上线：ETCD 已 IMPORT、ENABLE、ADD_SERVICE（请求 133，3 节点 INSTALL 成功），START 请求 140 失败（etcd 要求 URL 用 IP）。node2 缺 `python3-pyyaml` 已手工安装（BIGTOP 那个 yum 源已 404，需 `--disablerepo`）。
- 2026-12-14 23:46：因多次 Agent 零交付，把 TiDB/OnlyOffice 重跑为第 3 棒并迁到新 worktree（`tidb2`/`onlyoffice2`），改用最新模型驱动；etcd 缺陷修复交给 `etcd-fix-agent`。
- 2026-12-15 00:35：`tidb-agent-3` 完成 `mpacks/tidb`（`dd4ac94`，29 测试）；主控复核并合入主仓库，另修一个**测试隔离缺陷**（`tests/test_tidb.py` 以裸名 `import runtime` 与其他包的 `runtime.py` 冲突，导致 discover 下 17 个错误 → 改为唯一模块名 `tidb_runtime`，分支提交 `b413a7a`）。主仓库全量 **357 tests OK (skipped=1)**。
- 2026-12-15 12:10：按用户要求把**全部 23 个服务包**发布到 Nexus `http://192.168.100.103:8081/repository/raw/ambari-env/<pack>/`。此前已有 4 个（cloudeon、kerberos、minio-bigtop、openldap），本轮新上传 19 个（airflow、celeborn、dolphinscheduler、doris、elasticsearch、elasticsearch-bigtop、etcd、generic-base、juicefs、kyuubi、milvus、minio、nebula、nginx、onlyoffice、postgresql、seata、tidb、trino）。每个目录含 mpack tar.gz、bundle、README/INSTALL、验收记录、SHA256SUMS；已校验 19/19 与本地 SHA256SUMS 一致、23/23 可下载且摘要匹配。**未上传上游源码/RPM 归档**（由 source.json 的官方 URL 在安装时拉取）；`rustfs-bigtop` 已有发布但不在 release.json 列表内。
- 2026-12-15 11:55：ONLYOFFICE 完成 node2 单节点 live 验收（1.0.0.3，`eb4777d`）；按用户要求显示名改为 `OnlyOffice`。修了 3 个包缺陷（拓扑键、权限/用户、显示名）。主控已合入主仓库（全量 **379 tests OK**）并更新 README。
- 2026-12-15 10:15：已派 `onlyoffice-deploy-agent` 在 node2 部署 ONLYOFFICE Docs 9.0.2（含 nginx/PG/Redis/RabbitMQ 依赖与 JWT 配置）。
- 2026-12-15 05:25：JUICEFS 完成单客户端 live 验收（1.0.0.3，`8388818`）：node1 FUSE 挂载 `/mnt/juicefs`、SQLite 元数据 + 复用 MinIO bucket、SERVICE_CHECK/VERSION_CHECK `APPLIED`。主控已合入主仓库（全量 **375 tests OK**）并更新 README。过程中因 Ambari 组件模型迁移限制，删过 JUICEFS 服务并重新 ADD_SERVICE（保留 volume/SQLite/MinIO 数据），期间重启过一次 Ambari Server 清缓存。
- 2026-12-15 04:15：已派 `juicefs-deploy-agent` 做 JUICEFS live 部署与验收（依赖用已有 MinIO/TiDB；FUSE 可能受阻）。
- 2026-12-15 04:10：DORIS 现场验收通过（1.0.2.0，FE=node3、BE=node2，BE HTTP 8041 避让 YARN；SERVICE_CHECK/VERSION_CHECK `APPLIED`）；主控已把 `docs/doris-acceptance.md` 合入主仓库并更新 README。
- 2026-12-15 02:50：已派 `doris-deploy-agent` 对 DORIS 1.0.2.0 做 live 部署与验收。
- 2026-12-15 02:45：NEBULA 完成 live 验收（1.0.0.1，`ee41b8b`）：三组件 STARTED、`SHOW HOSTS` 全 ONLINE、leader=node1、SERVICE_CHECK 220 `APPLIED`、VERSION_CHECK 221/222/223 `APPLIED`。主控已合入主仓库（全量 **373 tests OK**），构建摘要与 Agent 一致。
- 2026-12-15 02:35：NEBULA 三组件已 `STARTED`（metad=node1、storaged=node2、graphd=node3）；`nebula-deploy-agent` 仍在做 SERVICE_CHECK、提交 1.0.0.1 修复与验收文档。
- 2026-12-15 02:16：NEBULA 首次 INSTALL 失败，根因是 glibc 检测误判（节点实际 2.28，`platform.libc_ver()` 取不到版本）；已通知 `nebula-deploy-agent` 改为 `os.confstr("CS_GNU_LIBC_VERSION")` 并发布 1.0.0.1。
- 2026-12-15 02:05：`milvus-defaults-agent` 发布 1.0.0.5（`b24305b`）并完成 IMPORT/UPDATE/SERVICE_CHECK（请求 203 `APPLIED`），MILVUS 保持 STARTED 未重启；主控已合入主仓库，全量 **371 tests OK**，构建摘要一致。NEBULA 当前 `INSTALLING`（`nebula-deploy-agent` 进行中）。
- 2026-12-15 01:55：已派 `nebula-deploy-agent` 对 NEBULA 做 live 部署与验收（3 组件）；`milvus-defaults-agent` 正在处理 1.0.0.5 默认值/依赖修复。均未完成。
- 2026-12-15 01:52：MILVUS 上线成功（1.0.0.4，`8734114`）。三次修复：shell 骨架文件误判 → `d103be2`；内嵌 etcd 端口可配 → `b3d1d5e`（默认 12379）；`ETCD_DATA_DIR` 与 `embedEtcd.yaml` 数据目录 → `0e16659`/`395b4c7`。线上因 12379 被 TiDB PD 占用改用 **12479**，`listen_address` 设为 `192.168.48.3`。主控已把 1.0.0.4 合入主仓库并更新 README；全量 **365 tests OK (skipped=1)**，构建 `milvus-1.0.0.4.tar.gz` SHA-256 `02e08b9b…`、bundle `7290744c…`。遗留默认值/依赖问题已派 `milvus-defaults-agent` 发 1.0.0.5。
- 2026-12-15 01:25：`tidb-agent-3` 自行完成 TiDB 单实例 live 验收（1.0.0.3，`50e9578`，请求 167/171/173/174/175/183/188/189/192）；主控合入主仓库并重放测试隔离修复（`495f79d`），全量 **358 tests OK (skipped=1)**。
- 2026-12-15 00:50：`milvus-port-agent` 已提交 1.0.0.2（`b3d1d5e`）并构建，但集群 `MILVUS` 仍为 `INSTALL_FAILED`，待其报告根因。另：另一个并发会话已把 `TIDB` 1.0.0.1 部署到集群（`TIDB` 处于 STARTING），`K8S` 在该会话为 `INSTALL_FAILED` —— 均不属本轮操作。
- 2026-12-15 00:35：MILVUS 两次安装失败：先“未托管数据目录”误判（1.0.0.0），修好后 1.0.0.1 又因**内嵌 etcd 与 ETCD 服务抢 2379** 失败。已删除失败服务（DELETE 服务成功），改由 `milvus-port-agent` 让 `embedded_etcd_port` 可配置（默认 12379）并发布 1.0.0.2 重装。
- 2026-12-15 00:12：检查全部子智能体。`onlyoffice-agent-3` 已完成 → 主控复核（validate/18 测试/构建摘要一致）并合入主仓库，主仓库全量 **328 tests OK (skipped=1)**，README 计数 20→21。`milvus-agent` 在 1.0.0.1 修复中途失败 → 已重启为 `milvus-fix-agent`（提交→构建→IMPORT/UPDATE→重试安装/启动/检查）。`tidb-agent-3` 经核实**正在产出**（worktree 已有未提交 `mpacks/tidb`、`tests/test_tidb.py`），保持运行不重启。`etcd-fix-agent` 已完成（ETCD 三成员上线）。
- 2026-12-14 23:59：ETCD 完成上线（最终：leader=node3，请求 156/157，快照 `31bd6bc2`）。`etcd-fix-agent` 提交 `57b1683`（URL 改 IPv4）、升 1.0.0.1、IMPORT+UPDATE（maintenance）；三节点 `STARTED`，`etcdctl` 三成员 started 且有 leader，SERVICE_CHECK（请求 158）`APPLIED`（quorum 可用、healthy=3）。主仓库已合入 1.0.0.1 与 live 验收记录，全量 **310 tests OK (skipped=1)**。集群另有其他会话推进的 RUSTFS/K8S/CLOUDEON/MILVUS（MILVUS 仍 `INSTALL_FAILED`）。
- 2026-12-14 23:30：主仓库集成后全量测试 **309 tests OK (skipped=1)**；已集成包：etcd、seata、milvus、nebula、elasticsearch-bigtop、doris（1.0.2.0）、juicefs。注意：集群中 `MILVUS` 服务处于 `INSTALL_FAILED`（请求 119 ABORTED、122 FAILED），由其他会话发起，主控未介入。
- 2026-12-15 11:52：新增 KDC 参考实现对齐提示词 `2026-12-15-kdc-reference-alignment-prompt.md`（额外任务，NOT_STARTED）：调研 Redoop dataops 分支 `stacks/XIAOMATECH/1.0/services/KDC`，确认参考实现采用 OpenLDAP `kldap` 后端、`KRB5_MASTER` cardinality `3+`、Nginx 81 代理并含弱加密/明文口令/覆盖全局 Nginx/缺服务检查等缺陷；提示词要求在现有 `mpacks/kerberos` v1.0.0.0 本地 KDB 模式上增量增加可选 LDAP 后端，多 KDC/Nginx 81/OpenLDAP 插件改动待确认，不修改现有 KRB5/OPENLDAP 数据与配置。

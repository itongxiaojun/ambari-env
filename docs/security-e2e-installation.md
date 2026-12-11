# Ambari 安全体系端到端安装手册

## 1. 目标集群与安装顺序

### 现场基线

2026-12-08 通过 SSH、Docker 和 Ambari API 只读核对了 `fireflyer-0003` 上的 `community330_ranger24`。当前运行 **Ambari Community 3.1.0.0 / BIGTOP 3.3.0 / Ranger 2.4.0**，集群安全模式为 `NONE`。

| Docker 容器 | Ambari 主机及角色 |
| --- | --- |
| `ambari-community330-ranger24-c8ff793a-controller-1` | `worker1.bigtop.apache.org`，Ambari Server、Ranger Admin、NameNode、ResourceManager；宿主机 `28083` 映射到容器 `8080` |
| `ambari-community330-ranger24-c8ff793a-worker2-1` | `worker2.bigtop.apache.org`，Ranger Usersync、NameNode、ResourceManager |
| `ambari-community330-ranger24-c8ff793a-worker3-1` | `worker3.bigtop.apache.org`，工作节点 |

三台 Agent 均为 HEALTHY。HDFS、YARN、Hive、HBase、MapReduce2、Ranger、ZooKeeper 和 VictoriaMetrics 为 STARTED，Tez 为 INSTALLED。Ranger Admin 和 Usersync 均为 STARTED，[Ranger 登录入口](http://192.168.100.103:26081/login.jsp) 已返回 HTTP 200。HDFS、YARN、HBase、Hive 插件 RPM 已在相关节点发现，策略是否已生效仍需业务验证。三台容器均有 Kerberos RPM，现场进程检查未见 KDC、kadmin 或 slapd。BIGTOP 3.3.0 stack 包含 KERBEROS 定义，未见 OPENLDAP 服务定义。

Docker Compose 工作目录为 `/opt/ambari-community/run-ranger24/.ambari-deploy/deployments/community330-ranger24/runtime`，文件为 `docker-compose.yml`。备份时从该文件和容器挂载清单确认数据位置，使用现有部署机制持久化认证配置与 keytab，验证容器重建后仍可恢复。

### 安装拓扑

本手册用于将现有 Ambari 测试集群接入 **OpenLDAP + FreeIPA/Kerberos + Ranger**。OpenLDAP 管理 Ambari 登录用户和业务授权组，FreeIPA KDC 签发 Kerberos 票据并管理服务身份，Ranger 负责数据授权与审计。为每个测试用户建立 OpenLDAP UID 与 FreeIPA principal 的显式对应关系，先以单个用户跑通全链路。

| 对象 | 现场值 |
| --- | --- |
| Ambari | [测试平台](http://192.168.100.103:28083/)，使用现有管理员账号登录，口令从受控渠道获取 |
| Jenkins | [Ambari-3.1.0-rpm](http://192.168.100.103:8089/job/Ambari-3.1.0-rpm/)，在实施记录中固定构建号 |
| 运维入口 | `ssh fireflyer@192.168.100.103`，登录后确认实际的服务节点或容器 |
| OpenLDAP | 登记 LDAP FQDN、TLS 模式、CA、Base DN、用户和组搜索基准、只读 Bind DN |
| FreeIPA | 登记服务器 FQDN、域、realm、认证及管理入口、服务身份维护方 |
| Ranger | 登记 Admin FQDN、数据库、审计后端、插件仓库及各服务的策略名称 |

实施顺序为 **基线和备份 → 单独部署 OpenLDAP 和 FreeIPA → 验证 Community 接入方式 → 启用 Kerberos → 改接现有 Ranger Usersync 并复验插件 → 验证及交接**。OpenLDAP 和 FreeIPA 使用独立服务节点或独立持久化部署，三台 Agent 容器均须能解析并访问其稳定 FQDN。实施依据见 [Ambari Plus 权限与安全总览](https://doc.janettr.com/ambari-plus/security/)。

## 2. 基线、软件与备份

1. 在 Ambari 记录集群名、Server/Agent 版本、stack、已安装服务、主机角色及健康状态。跑通 HDFS 读写和 YARN 短作业，保存基线结果。
2. 固定 Jenkins 构建与源码提交，下载二进制 RPM 并保存 SHA-256 清单。使用仓库的交付流程生成带元数据的测试仓，逐节点核对实际安装包和候选包来源。现场 Server RPM 为 `ambari-server-3.1.0.0-SNAPSHOT.x86_64`。仅凭版本号无法证明对应 Jenkins 构建，也不能从 Jenkins 默认 stack 推定现场 stack。继续使用现场 BIGTOP 3.3.0，若需更换 RPM，先验证其对该 stack 和现有 Ranger 2.4.0 的兼容性。Ambari RPM 与 Ranger、Solr 等业务组件包分别核对来源及 stack 兼容性。见 [构建与发布](build-and-release.md)。
3. 从 Server、Agent、Usersync 和业务客户端核对 FQDN 的正反向解析、时钟同步和所需网络路径。确认 LDAP、FreeIPA Web/API 与 KDC 的访问名和端口，按实际配置验证 TLS CA 和 SAN。
4. 保存 Ambari 数据库、集群配置版本、RPM 仓快照、Ranger 策略及数据库备份。记录现有认证模式、服务运行状态及本地应急管理员入口，并确认可用的恢复点和维护窗口。

## 3. 确认 FreeIPA 接入方式

在同构 Docker 副本的 Community 集群管理界面核对启用 Kerberos 的实际入口、KDC 类型及凭据管理方式。现场仅确认 stack 有 KERBEROS 定义。下文引用的 Ambari Plus 菜单是产品参考，现场没有验证该菜单或其托管能力。Ambari Plus 的「外置 MIT KDC」指南将 FreeIPA 列为需要独立确认的实现。验证所选模式能配置客户端 realm、维护或导入凭据、分发 keytab 并启用 HDFS/YARN。若平台支持由外部系统管理身份，则由 FreeIPA 管理员预建服务 principal，并按平台支持的方式交付 keytab。只有向导的管理接口与权限经过验证后，才使用平台代管方式。两种方式均不可用时，五组件安装停在预检阶段，记录缺失能力。 [外置 MIT KDC 接入指南](https://doc.janettr.com/ambari-plus/security/kerberos/external-mit-kdc/)

## 4. 安装 OpenLDAP 并接入 Ambari

1. 在独立节点部署 OpenLDAP 并启用 LDAPS 或 StartTLS。创建 Base DN、用户和组容器、测试用户、管理员组及只读 Bind 账号。现场 stack 未见 OPENLDAP 服务定义，按外置目录接入。
2. 确认 Community Server 提供 LDAP 配置及同步入口。在控制器容器中检查 `ambari-server setup-ldap --help` 和 `ambari-server sync-ldap --help`，按当前版本支持的参数交互配置 TLS、Bind DN、搜索范围和属性。若工具要求重启 Server，在维护窗口按该 Docker 部署的服务管理方式执行。先同步限定测试用户与组，验证客户端登录、平台角色和本地应急账号。
3. 从实际消费者节点验证 TLS 和 LDAP 查询。下列值均为示例，使用时替换为现场配置。

```bash
ldapsearch -LLL -x -H ldaps://ldap.example.test:636 \
  -D 'cn=svc-bind,ou=services,dc=example,dc=test' -W \
  -b 'dc=example,dc=test' '(uid=sec-test)' dn uid
```

按实际组对象 schema 核对测试组的成员值。托管向导的参数和检查见 [托管 OpenLDAP 接入与验证](https://doc.janettr.com/ambari-plus/security/ldap/877ca6af-f717-4757-9e1b-9ea72d71eebc/)。

## 5. 部署 FreeIPA 与 Kerberos 身份

1. 已有 FreeIPA 时登记 realm、访问节点、管理权限及备份归属。新建实验环境可使用仓库的 [FreeIPA Compose](../plugin/freeipa-server-docker/docker-compose.yaml)。在独立 Linux 测试宿主机固定镜像，准备 FQDN、realm、域、DNS、持久化数据目录及镜像所需的 cgroup 挂载。Compose 使用宿主机网络并初始化 DNS，启动前检查端口与 DNS 管辖范围。将变量放在仓库外的受控环境文件，限制读取权限。Compose 将部分初始化密码交给容器参数，该方式限隔离实验环境。
2. 从仓库根目录启动新实验实例，检查服务状态。初始化失败先查 DNS、时间、容器和持久数据状态，保留数据目录供诊断。

```bash
docker compose --env-file /secure/freeipa-test.env \
  -f plugin/freeipa-server-docker/docker-compose.yaml up -d
docker compose --env-file /secure/freeipa-test.env \
  -f plugin/freeipa-server-docker/docker-compose.yaml ps
```

3. 通过 FreeIPA 管理入口开通对应的测试用户。使用独立客户端和独立票据缓存验证 `kinit` 和 `klist`。依据实际 stack 的 Kerberos 描述符列出所有目标主机、服务 principal、运行账号、keytab 路径和共享关系。先在 FreeIPA 注册相关主机，再按选定方式创建服务身份。外部预置方式由授权管理员生成并安全部署 keytab，按服务账号设置最小读取权限和正确的 SELinux 上下文。
4. 从受控客户端对具体服务 principal 执行 `kvno`。在目标节点用 `klist -kte` 核对 keytab 元数据，并以运行账号在独立缓存用 `kinit -k -t` 验证。已在用的服务密钥按轮换计划处理。需要复用当前密钥时走 FreeIPA 授权的现有 keytab 提取方式，避免重复生成导致其他实例持有过期密钥。 [FreeIPA 服务身份与 keytab](https://freeipa.readthedocs.io/en/latest/workshop/5-web-app-authnz.html) · [获取现有 keytab 的权限](https://freeipa.readthedocs.io/en/latest/api/service_allow_retrieve_keytab.html)

## 6. 在 Ambari 启用 Kerberos

1. 在已验证的模式下配置 FreeIPA realm、KDC、域名映射和客户端配置归属。若使用外部预置身份，确认每个服务已绑定对应 principal 和 keytab。目录用户与 principal 先按人工受控开通流程关联，自动同步按已验证能力另行配置。
2. 审核只读预检结果及影响范围，在维护窗口执行。盯住 Ambari 请求和失败任务，逐节点核对配置实际生效。待服务恢复至原有运行状态，再执行 HDFS 和 YARN 基线操作。
3. 从目标客户端确认业务使用 Kerberos。核对组件将 FreeIPA principal 映射为预期 OpenLDAP UID，并能按配置取得 OpenLDAP 授权组。HDFS 可由有权限的运维账号使用 `hdfs groups sec-test` 辅助验证服务端组解析。其他插件按各自的有效身份及组解析链路核对。

## 7. 改接现有 Ranger 并复验插件

1. 保留已运行的 Ranger 2.4.0 Admin 和 Usersync。先导出策略与配置，确认实际数据库和审计后端、用户组名称及现有服务定义。验证测试用户接入后能看到真实审计记录。除重建副本外，沿用现有服务和数据库。新装副本可参阅 [Ranger 安装指南](https://doc.janettr.com/ambari-plus/components/ranger/753496f4-1e2d-4794-a719-62b278856472/)。
2. 配置 Usersync 指向 OpenLDAP，填写 TLS 信任、只读 Bind DN、用户和组搜索基准及属性映射。核对源组与 Ranger 用户组同步结果，并核对业务组件实时使用的组解释一致。
3. 从 HDFS 开始，核对插件配置与现有 Ranger 服务同名。复用现有服务，只启用尚未启用的目标插件，并按 Ambari 指示重启受影响组件。核对策略下载、插件日志与审计投递，再逐个启用发布范围内的其他插件。
4. 为测试组配置仅覆盖独立测试路径的读取策略。使用管理员创建测试文件并登记底层 HDFS 权限，确保撤组验证时文件系统默认权限或其他 Ranger 策略无法给测试用户额外授权。

## 8. 安装验收与回退

1. 用普通 OpenLDAP 测试用户登录 Ambari，再以对应 FreeIPA principal 从独立客户端取票。确认 HDFS 成功读取受控路径并产生匹配的 Ranger 审计，提交 YARN 短作业核对提交者与最终状态。
2. 对同一身份和路径测试显式拒绝，再恢复允许并从 OpenLDAP 撤销组成员资格。等同步及组件组缓存收敛后，用有效票据的新会话确认读取被拒绝并可查审计。另以空缓存的新进程确认认证失败。
3. 归档构建号、配置版本、任务 ID、插件状态、策略版本和脱敏客户端日志。按 [安全体系端到端测试需求](security-e2e-test-requirements.md) 完成轮换、故障恢复及发布门禁。
4. 若启动、身份映射或授权验收失败，先保存任务及日志，按变更记录回退本轮 Ranger 插件和策略。若需撤销 Kerberos，通过受支持的停用向导或一致性备份恢复原认证配置。回退目录设置前验证本地应急管理员可用。外置 FreeIPA 和目录对象由各自维护方按清单处理。回退后复测 Ambari 登录、HDFS 及 YARN。 [Kerberos 停用与回退](https://doc.janettr.com/ambari-plus/security/kerberos/disable/)

## 9. 现场接入记录与脚本

- 在目标控制器验证了 `ambari-server setup-ldap --help` 和 `sync-ldap --help`。三台节点均有 `kinit`，现场未发现 `ldapsearch`，可由 OpenLDAP 容器或独立管理客户端执行 Bind 与查询。目标网络为 `ambari-community330-ranger24-c8ff793a-net`，子网 `192.168.32.0/20`。
- 实验 OpenLDAP 使用独立目录 `/opt/ambari-community/run-ranger24/security-ldap-lab`、内部 DNS 名 `ldap.security.lab.test`，仅接入 Ambari Docker 网络。实验 CA、证书和运行凭据已在服务器生成，凭据未提交仓库。客户端仍需信任该 CA。实验 CA 有效期 30 天。
- 仓库的 FreeIPA Compose 使用宿主机网络。当前服务器的 TCP 80、443 已被其他服务占用，53 也有在用监听。应在独立主机运行此 Compose，或在经过验证的隔离网络中部署 FreeIPA，再验证所有 Agent 的 DNS、路由与 Kerberos 连通性。
- [接入脚本](../scripts/ops/security-onboard.sh) 提供现场预检、实验 LDAP 初始化及启动、LDAPS 检查、Ambari 交互配置与限定同步，以及独立票据缓存验证。FreeIPA 启动子命令使用宿主机联网模板并检查端口冲突。集群 Kerberos 启用仍需通过已验证的 Ambari 流程执行。

从本地仓库运行下列验证命令，脚本通过标准输入在宿主机执行。LDAP 镜像启动后才进行 TLS 验证。交互配置与用户同步应在 Bind、证书信任和应急账号已验证后执行。

```bash
ssh -o BatchMode=yes fireflyer@192.168.100.103 'bash -s -- preflight' \
  < scripts/ops/security-onboard.sh

ssh -o BatchMode=yes fireflyer@192.168.100.103 \
  'LDAP_FQDN=ldap.security.lab.test LDAP_CA_FILE=/opt/ambari-community/run-ranger24/security-ldap-lab/tls/ca.crt bash -s -- check-ldap' \
  < scripts/ops/security-onboard.sh
```

同机 FreeIPA 实验可使用脚本的 `start-freeipa-lab` 在现有 Docker bridge 内试运行。该路径使用容器网络别名和独立 `/data`，不发布宿主机端口，也不启用集成 DNS。FreeIPA 容器通过 `ambarisecurity.slice` 获得专用可写 cgroup，避免默认只读挂载导致 systemd 退出。实验安装需要 SSH 用户可非交互启动该 slice，共享 Docker 守护进程配置无需变更。 [FreeIPA 容器运行文档](https://github.com/freeipa/freeipa-container#running-freeipa-server-container)

本地 [Terraform 部署入口](../terraform/README.md) 封装了 OpenLDAP 与 FreeIPA 实验服务的启动和就绪检查。完成基础设施部署后，继续执行本手册中的目录接入、Kerberos 启用和 Ranger 验收。

### Terraform 现场结果

- OpenLDAP 已由 Terraform 复用并通过就绪检查。三台节点可解析 `ldap.security.lab.test`，根 DSE 返回 `dc=security,dc=lab,dc=test`，LDAPS 证书链及 DNS 名校验通过。该检查覆盖目录传输，目录账号、组、Ambari Bind 和 Ranger Usersync 仍需联验。
- 初始 `security-freeipa` 以退出码 255 停止，同镜像 systemd 探针复现默认 cgroup 只读问题。Terraform 使用专用可写 slice 启动，并保留原失败容器和数据。修复 systemd 后，安装器曾以 123 退出，诊断为容器内存探测失败；核对宿主内存后，以 `--skip-mem-check` 重试。可通过 Terraform 的外部 FreeIPA 参数验证三台 Agent 到可用 KDC 的连通性，之后再执行真实取票和 keytab 检查。

- FreeIPA 修复后已在 `ipa.security.lab.test` 就绪，realm 为 `SECURITY.LAB.TEST`。最终 Terraform 双服务 `apply` 成功，三台 Agent 的 DNS 与 TCP 88 检查通过。FreeIPA 主机 keytab 在独立缓存中取得 TGT 和服务票据，测试后清除缓存。旧失败容器和数据保留用于诊断。当前仅完成安全服务部署，Ambari LDAP 配置、集群 Kerberos 启用及 Ranger Usersync 切换仍按本手册后续步骤实施。

### LDAP 与 Ranger 接入实测

- 已在 OpenLDAP 建立 `security-reader`、`security-smoke` 与 `security-hdfs-read`。初次同步返回 LDAP 32。原因是默认 ACL 只允许普通绑定身份读取自身，已为目录读取账号配置作用域内只读 ACL。Ambari 限定同步创建了 1 个用户、1 个组和 1 条成员关系。测试用户的 Ambari API 请求返回 HTTP 200。
- 当前 Community CLI 的首次 `setup-ldap` 会遇到可选备用地址为空的输入异常。实验脚本使用同一 LDAPS 地址填充备用字段；这仍是单节点部署。使用独立 JKS 校验证书和端点名称。通过 Ambari Server 重启使配置生效，执行前已备份 Ambari、Ranger 数据库和原始 Ambari 属性。
- Ranger Usersync 配置由 `ranger24-initial` 更新到 `security-ldap-20261208154504`，仅同步测试用户和组。Ambari 请求 43 已完成，Ranger 数据库核对到 `security-smoke → security-hdfs-read` 成员关系。对应脚本为 [LDAP 初始化](../scripts/ops/security-seed-ldap.sh)、[Ambari LDAP](../scripts/ops/security-configure-ambari-ldap.sh) 和 [Ranger Usersync](../scripts/ops/security-configure-ranger-ldap.sh)。
- 已创建 FreeIPA 主体 `security-smoke@SECURITY.LAB.TEST`，并在三个 Agent 容器中使用临时配置和独立缓存取得 TGT 及 FreeIPA 主机服务票据。复验入口为 [FreeIPA 身份检查](../scripts/ops/security-check-ipa-identity.sh)。该票据验证覆盖 FreeIPA，HDFS 服务票据须待集群启用 Kerberos 后另验。

交互脚本从标准输入读取 Ambari 管理口令。将脚本复制到受控运维目录后，在服务器上以 `read -rs ambari_password; printf '%s\\n' "$ambari_password" | bash ./security-configure-ambari-ldap.sh; unset ambari_password` 执行。Ranger 脚本使用同样的传参方法。两个脚本适用于本实验拓扑，执行前核对配置与备份。

- 集群 Kerberos 切换暂缓。初步阻塞为控制器缺少 `ipa` 和 `ipa-getkeytab`：`IPAKerberosOperationHandler` 调用这两个命令，现有四个软件仓库无法解析 `ipa-client`，Rocky 8 签名包事务预演需安装 98 个包并升级 `glibc`、`glibc-common`、`glibc-minimal-langpack`，排除 glibc 后依赖不满足。该阻塞只存在于 FreeIPA 路线，未执行 RPM 安装。
- 复核运行中的 `MITKerberosOperationHandler`：只调用 `kadmin -c <cache> -s <admin_server> -r <realm> -q <query>`、`kinit` 和 `klist`，keytab 由 `kadmin xst` 导出。控制器与三台 Agent 已装 `krb5-workstation`/`krb5-server`，`kadmin`、`kadmin.local`、`kdb5_util`、`kadmind`、`krb5kdc`、`ktutil` 均在默认搜索路径内。因此 `mit-kdc` 路线不需要新增软件包，也不需要升级 glibc。
- 该路线的 Kerberos 参数取自 3.2.0 的 `kerberos-env.xml`：`kdc_type=mit-kdc`、`kadmin_principal_name` 默认 `kadmin/<admin_server_host>`、加密类型为 AES256/AES128、`executable_search_paths` 含 `/usr/sbin`、`install_packages` 默认 true（现场应设 false）。
- 启用前需先解决构建差异：BIGTOP 3.2.0 的 KERBEROS 服务带 `configuration/kerberos-env.xml` 和 `krb5-conf.xml`，3.3.0 只有 `metainfo.xml`，没有 configuration 目录；集群库中也不存在 `kerberos-env`/`krb5-conf` 配置类型。需补齐服务定义，或先确认服务端接受动态创建的配置类型。
- 启用入口已从运行中的前端代码和 JAR 核对，未执行：`PUT /api/v1/clusters/{c}` 以 `Clusters.desired_config` 写入 `kerberos-env`/`krb5-conf`；`PUT /api/v1/clusters/{c}/credentials/kdc.admin.credentials` 保存 KDC 管理员凭据；`PUT /api/v1/clusters/{c}` 提交 `{"Clusters":{"security_type":"KERBEROS"}}` 触发 `KERBERIZE_CLUSTER`。集群当前 `security_type=NONE`。
- 结论：Kerberos 基础设施（realm、KDC、主机与服务身份）改由 [Terraform 组件](../terraform/README.md) 承接，待该组件支持后再调用，本轮不另写部署脚本。本轮预演产生的临时镜像、容器和状态目录已清理，未改动 RPM、集群配置或安全模式。
- HDFS 的现场组解析是 `JniBasedUnixGroupsMappingWithFallback`，安全认证仍为 `simple`。切换前需验证 LDAP 授权组能被实际的 HDFS/Ranger 授权链路使用。全链路验收以 HDFS 使用 Kerberos 服务身份并通过允许、拒绝、撤组和审计用例为准。Ambari API 的集群安全类型当前为 `NONE`。参考 [Apache Ambari Kerberos 既有 IPA 启用流程](https://ambari.apache.org/docs/3.0.0/ambari-design/kerberos/enabling_kerberos/)。

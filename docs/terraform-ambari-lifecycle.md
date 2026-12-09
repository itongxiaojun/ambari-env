# 用 Terraform 管理 Ambari 完整生命周期

本文给出把 Ambari 环境从「主机资源申请 → 基础依赖 → 安装 → 集群部署 → 测试 → 运维 → 升级」整体交给 Terraform 管理的方案。现状盘点基于 2026-12-09 的仓库与现场，实施路线与 [安装手册](security-e2e-installation.md)、[Terraform 部署入口](../terraform/README.md)、[Provider 规划](../terraform/provider-ambari/ROADMAP.md) 保持一致。

## 1. 目标与边界

**目标**：任一环境（`lab`、`ci`、将来的生产）可以用一套 Terraform 配置完成创建、重建、扩容、日常变更和销毁；环境之间只差变量，不差流程。所有手工步骤最终都要么进入 Terraform，要么明确记录为不可纳管的外部操作。

**分层原则**：

| 层 | 归属 | 理由 |
| --- | --- | --- |
| 主机、网络、卷、端口 | Terraform（基础设施 provider） | 生命周期与 destroy 一致 |
| 操作系统基线与软件源 | Terraform（模块 + 脚本） | 可重建、可校验摘要 |
| Ambari Server/Agent 安装 | Terraform 编排（provisioner） | 一次性安装，非 API 状态 |
| 集群、服务、配置、权限 | `provider-ambari` 资源 | 需要读回真实状态与漂移检测 |
| 组件进程运行时 | Ambari 自己 | 重复管理会互相覆盖 |
| 一次性数据迁移、人工审批窗口 | 外部流程 | 不适合声明式管理 |

**反模式**（明确不做）：用 `terraform_data` 包住整条部署命令而不读回状态；让同一对象同时被 Terraform 和 `ambari_deploy` Python 工具拥有；在共享集群上使用 `-target` 绕过依赖。

## 2. 现状盘点

| 资产 | 位置 | 当前能力 | 缺口 |
| --- | --- | --- | --- |
| 安全组件基础设施 | [terraform/](../terraform/README.md) | `terraform_data` + `deploy.sh` 经 SSH 启动 OpenLDAP、FreeIPA，带就绪检查与失败诊断 | 只有容器编排，没有主机/依赖/集群层；状态靠脚本自检 |
| Ambari Provider | [provider-ambari/](../terraform/provider-ambari/README.md) | P0/P1 已验收：`ambari_cluster`、`ambari_privilege` 与 6 个数据源 | P2 Blueprint、P3 配置/服务、P4 升级未实现 |
| 部署编排 | 镜像内 `ambari_deploy` | 13 个阶段：`docker_environment`→`apply_blueprint`→`post_install`，单次约 11 分钟 | 声明式外衣下的过程式工具，不可增量、不可漂移检测 |
| 制品与仓库 | Jenkins `Ambari-3.1.0-rpm`、`scripts/build/*` | 构建 15 个 RPM、createrepo、发布 Nexus、安装验证 | Terraform 侧未锁定构建号与摘要 |
| 现场环境 | `community330_ranger24` | BIGTOP-3.3.0、3 主机、9 服务、`security_type=NONE`；已于 2026-12-10 退役 | 当前主线为 `ambari-cluster`；Provider 验收环境需重建后重新导入 |

## 3. 分层设计

### L0 主机、网络与卷

同一组变量对应两种实现，输出统一为主机清单（名称、IP、SSH 目标、角色）：

- `impl = "docker"`：现场与 CI 使用。管理自定义 bridge 网络、固定子网、容器规格（CPU/内存上限、privileged）、数据卷、端口映射、`/etc/hosts` 与网络别名。
- `impl = "vm"`：将来的真实主机。由 `vsphere`/`openstack`/`libvirt` 之一提供，接口保持 `hosts` 输出不变，上层模块无需改动。

要点：

- 容器/主机是**可替换**对象，数据卷必须独立声明并设置 `prevent_destroy`。
- 主机名、网络别名、IP 由变量决定，重建后保持一致；这是 Ambari 与 FreeIPA 依赖 FQDN 的前提。
- 端口映射集中声明（现场 `28083 → 8080`），避免与宿主机其他服务冲突。

验收：`apply` 后主机可达、FQDN 正反向解析、卷挂载正确；`destroy` 后网络与卷按策略回收；重建后 Ambari Agent 主机名不变。

### L1 基础依赖与软件源

由 `modules/base-deps` 管理，输入为制品清单，输出为「节点已就绪」：

- OS 基线：Rocky 8.9、`chrony` 时间同步、`sudo`/`ssh`、`ulimit`、`/etc/hosts`、SELinux 与防火墙策略。
- JDK 与运行时：Ambari 用 JDK 8、组件用 JDK 17 并存，路径写入变量而非镜像默认值。
- 软件源：本地 `file://` 仓库（`/opt/ambari/packages`、`/opt/ambari/development-packages`）或 Nexus raw 仓库；生成 `.repo` 文件（priority、gpgcheck、exclude）。
- 制品固定：以 Jenkins 构建号 + `artifacts-manifest.txt` 的 SHA-256 为输入，安装前校验摘要，不一致即失败。
- 前置检查：`dnf makecache` 与 `dnf install --assumeno` 事务预演、磁盘/内存/CPU 配额校验（FreeIPA 的 mem probe 教训已证明容器内资源探测会误判）。

验收：目标包可解析且来源可核对；摘要匹配；`dnf` 事务不引入未登记的 glibc/JDK 变更。

### L2 Ambari Server 与 Agent 安装

把现有 `prepare_nodes`、`install_ambari`、`configure_ambari` 三个阶段收敛为一个幂等模块：

- 安装 Ambari Server/Agent/Metrics（来自 L1 的仓库），写入 `ambari.properties` 与 JDBC 配置，初始化数据库。
- 输出 `api_url`、版本、Agent 注册状态；用 `postcondition` 校验 HTTP 200 与 Agent `HEALTHY`。
- 安装脚本保留在 `scripts/`，Terraform 只负责编排与断言；脚本哈希进入 `triggers_replace`，变更即重建。
- 不使用 `-target`；健康检查失败时保留现场而不是重试覆盖。

验收：`plan` 二次执行为空；Server 版本与构建号可追溯到清单；重启后 Agent 自动恢复。

### L3 集群声明（Provider）

这是「安装」与「运维」的分界线，由 `provider-ambari` 承担：

| 资源 | 语义 | 阶段 |
| --- | --- | --- |
| `ambari_cluster` | 空集群创建/导入/删除 | P0 已交付 |
| `ambari_privilege` | 集群级权限绑定 | P1 已交付 |
| `ambari_repository_version` | 注册/关联 Stack 仓库版本 | P2 前置 |
| `ambari_blueprint` | Blueprint 定义（服务与配置模板） | P2 |
| `ambari_cluster_deployment` | 主机组映射、提交部署、跟踪请求 ID 到终态 | P2 |
| `ambari_service` | 服务安装/启停，区分期望态与运行态 | P3 |
| `ambari_config` | 按配置类型管理版本，不覆盖其他类型 | P3 |
| `ambari_host` | 主机维护模式、组件分配 | P3 |
| `ambari_kerberos` | 安全模式启用与停用（复用已验证的 API 流程） | P3 |
| `ambari_user` / `ambari_group` | 与目录源衔接的本地身份（可选） | P3 |

设计约束：

- **异步统一**：所有返回 `request_id` 的操作共用一套跟踪器，超时保留请求 ID，重试前先读取现有对象与请求状态。
- **所有权单一**：`ambari_cluster`（空集群）与 `ambari_cluster_deployment`（Blueprint 部署）不能同时管理同一集群；由变量或 `lifecycle` 校验互斥。
- **导入优先**：现场 `community330_ranger24` 走 `terraform import` + `prevent_destroy`，先做到「导入后无差异」，再改任何东西。
- **漂移可见**：资源 `Read` 必须回读服务状态、配置标签与权限，使手工变更在 `plan` 中显现。

### L4 测试与验收

三层，全部可重复执行：

1. **单元/契约**：`go test ./...`，用 `httptest` 覆盖 406 协商、空响应体、404、冲突与异步失败。
2. **CLI 层**：`terraform fmt -check`、`validate`、`plan` 空变更；Provider 通过 `dev_overrides` 或文件系统镜像加载指定版本。
3. **真实环境**：在 `ci` 环境 `apply → 断言 → destroy`，断言项直接复用 [Kerberos 测试需求](kerberos-e2e-test-requirements.md) 与 [Ranger 测试需求](ranger-e2e-test-requirements.md) 的用例编号（ENABLE-01、HDFS-01、JOIN-03、COEX-02 等），结果写入机器可读报告。

工具选型：本机 Terraform 为 1.5.7，`terraform test` 需 1.6+，建议与 Provider 一起升级到 1.7+ 并用 `*.tftest.hcl` + `check` 块；跨资源的长流程断言仍用 Terratest。`check` 块只报警不阻断，适合「巡检类」断言；发布门禁用 `postcondition`。

### L5 运维与升级

- **日常变更**：服务启停、配置修改、加节点、维护模式，全部走资源更新；禁止在 UI 改动 Terraform 管理的对象。
- **安全**：Kerberos 启用/停用、LDAP 与 Ranger Usersync 切换作为 `ambari_kerberos`、`ambari_config` 的组合，先在 `ci` 演练，再在维护窗口应用到 `lab`。
- **备份**：Ambari/Ranger 数据库备份作为独立流程（脚本 + 定时），Terraform 只记录备份策略与位置，不把备份内容放进状态。
- **升级**：P4 先查询升级资格、可用路径与预检查结果，再执行升级；升级失败可回退到记录的一致性备份。
- **销毁安全**：共享集群 `prevent_destroy`；`destroy` 前输出影响清单（主机、服务、卷、权限）。

## 4. 仓库结构

```text
terraform/
├── modules/
│   ├── host-network/       # L0：网络、主机/容器、卷、端口（docker | vm 两种实现）
│   ├── base-deps/          # L1：OS 基线、JDK、chrony、软件源、制品校验
│   ├── ambari-server/      # L2：安装、初始化、健康断言
│   ├── cluster/            # L3：provider 资源的组合（Blueprint + 服务 + 配置）
│   └── security-infra/     # 现有 OpenLDAP/FreeIPA 编排，迁入模块
├── envs/
│   ├── lab/                # community330_ranger24（导入后纳管）
│   └── ci/                 # 一次性验证集群
├── modules 外的共享：versions.tf、providers.tf、backend 配置
└── provider-ambari/        # 自定义 Provider（独立 go module）
```

约定：模块只通过变量和输出交互；环境目录只做组合；Provider 版本在 `versions.tf` 中锁定，CI 与本地一致。

## 5. 状态、密钥与安全

- **后端**：每个环境一个 state。优先 S3 兼容存储（MinIO）并开启锁；没有对象存储时用 PostgreSQL 后端（现场已有 postgres），禁用本地 state 入库。
- **密钥**：Ambari 口令、KDC 管理员口令、LDAP Bind 口令通过环境变量注入 `sensitive` 变量，不写入仓库、不进入日志；state 中仍会存 Provider 口令，因此 state 必须加密并限制读取。
- **凭据轮换**：轮换只改外部凭据并重新 `apply`，不把历史口令留在变量文件里。
- **Provider 分发**：CI 用文件系统镜像或内部 registry，产物带版本号与校验和（P4 的发布产物一并管理）。

## 6. 与构建发布链路的衔接

- Jenkins 产出 RPM 与 `artifacts-manifest.txt`；Terraform 以「构建号 + 摘要」为输入，不在 Terraform 里跑编译。
- 仓库地址、priority、gpg 策略由 L1 模块生成，与 `scripts/build/host/build-all.sh` 的 `repo/publish/verify` 阶段保持同一套路径约定。
- 升级类变更必须能回答：目标构建号、来源仓库、SHA-256、回退镜像/备份。

## 7. 迁移路线

| 阶段 | 内容 | 退出条件 |
| --- | --- | --- |
| A · 固化 | 拆分模块骨架、远程 state、把现有 `deploy.sh` 逻辑原样迁入 `security-infra` | `plan` 与现状一致，无行为变化 |
| B · 主机与依赖 | `host-network`、`base-deps` 接管网络、主机、仓库与基线；`ambari_deploy` 冻结为只读 | 重建环境不依赖 `ambari_deploy`；摘要校验通过 |
| C · 集群声明 | Provider P2：仓库版本、Blueprint、部署与异步跟踪；先在 `ci` 部署小型拓扑 | `ci` 全流程 apply/destroy 成功；`lab` 导入后 `plan` 无差异 |
| D · day-2 与安全 | Provider P3：服务、配置、主机、Kerberos；Ranger/LDAP 切换 | 允许/拒绝/撤组/审计用例通过，配置漂移可检出 |
| E · 升级与门禁 | Provider P4 + Jenkins 门禁接入 | 升级预检查、执行、回退在 `ci` 跑通并被 Jenkins 阻断/放行 |

风险与对策：

- **所有权冲突**：切换期间同一对象只能有一个 owner；以阶段表为准，旧工具冻结而不是并行。
- **不可导入对象**：容器/网络可导入，但重建会换 ID；用「先建新、再切流量、最后删旧」替代原地导入。
- **状态泄漏**：口令进入 state 不可避免，靠后端加密与访问控制；高风险环境考虑 Provider 只读凭据 + 外部执行。
- **版本漂移**：Terraform 1.5.7 与 Provider SDK v2 需同步升级；CI 锁定版本，升级单独立项。

## 8. 待确认

1. 真实主机的目标平台（vSphere / OpenStack / 裸机 + libvirt），决定 L0 的 `vm` 实现。
2. 状态后端选型：MinIO 是否可用，否则用 PostgreSQL。
3. 是否把 `lab` 现有集群转为 Terraform 纳管，或保留为手工基线、只在 `ci` 用 Terraform 重建。
4. Terraform 版本升级到 1.7+ 以启用 `terraform test` 的时间点。

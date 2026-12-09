# 容器集群启动链路重构 —— 需求文档

| 项 | 内容 |
| --- | --- |
| 文档版本 | v1.0（需求基线，待确认） |
| 日期 | 2026-12-09 |
| 对象 | 现场启动方式 `docker run jialiangcai/ambari-community:latest ... up --nodes 3 --memory 8g` → Terraform + 仓库内 Ansible + 官方 Linux 镜像 |
| 原始诉求 | 见第 2 节复述 |
| 状态 | M1–M5 已完成；追加实现服务部署（`apply_blueprint` 等价：ZOOKEEPER/HDFS/YARN/MAPREDUCE2） |
| 关联文档 | [Terraform 全生命周期方案](terraform-ambari-lifecycle.md)、[集群部署现场记录](../analysis/2026-12-07-ambari-rpm-install-test.md) |

---

## 1. 一句话目标

把「启动一套容器化 Ambari 集群」从**一个 10 GB 胖镜像里的 `up` 命令**，改成**官方 Linux 基础镜像 + Nexus 两个 repo + 仓库内 Ansible 关键代码 + Terraform 编排**，使启动过程可复现、可审计、可移植、可维护。

## 2. 需求复述（用户原话拆条）

| 编号 | 需求 | 我的理解（可验收的含义） |
| --- | --- | --- |
| N1 | 分析这种启动方式背后的原理 | 说清 `docker run ... up --nodes 3 --memory 8g` 到底做了什么：谁建网络、谁建容器、谁装包、谁调 Ambari API；输出一份原理与阶段映射文档 |
| N2 | Ansible 全量提炼出来，作为关键代码保存到当前仓库 | 从镜像里把 Ansible 相关的**全部**文件原样入库（playbook、role、模板、平台变量、requirements、ansible.cfg），保留许可头与字节一致，并纳入版本管理与评审，不再只存在于镜像 |
| N3 | 把核心启动过程提炼成 Terraform 配置和脚本 | 用 Terraform 表达网络、节点、顺序、参数；安装/配置动作由仓库内代码执行，可重跑、可销毁 |
| N4 | 启动过程不依赖任何"带有安装包过程的镜像" | 不允许 `jialiangcai/ambari-community` 这类预装镜像参与启动；节点只用公开官方 Linux 镜像（如 `rockylinux/rockylinux:8.10`） |
| N5 | 依赖官方 Linux 镜像 + 两个 repo | 所有软件只从 `ambari310.repo` 与 `bigtop330.repo`（Nexus raw）安装，节点上必须能证明包来源 |
| N6 | 在 `fireflyer@192.168.100.103` 上分析测试 | 所有容器创建、安装、验证都在该主机执行；不在 mac 本地跑 docker |
| N7 | 最小输入 | 输入面收敛为 5 项：登录信息、两个 repo、OS 镜像、节点数、组件 |

## 3. 现状基线（2026-12-09 实测，可复核）

| 维度 | 事实 | 证据 |
| --- | --- | --- |
| 启动镜像 | `jialiangcai/ambari-community@sha256:997c8088…f3e1db`，13 层 / 4.06 GiB，展开约 10 GB | 现场 `docker image inspect`、`analysis/2026-12-07-ambari-rpm-install-test.md` |
| `:latest` 标签 | **不存在**；`--pull=always` 直接被镜像站白名单拦截 | 现场回显：`这镜像不在白名单. this image is not in the allowlist.` |
| 镜像内软件源 | `/etc/yum.repos.d/ambari-runtime.repo` → `file:///opt/ambari/packages`（16 个 ambari 系列包） | 镜像内文件 |
| 部署执行体 | 镜像内 `ambari_deploy`（Python venv；ansible-core 2.16.19；4 个 collection 锁定版本） | 镜像内 `/opt/ambari-deploy` |
| Ansible 资产 | 5 个 playbook、9 个 role、7 个平台变量文件、52 个文件、约 4k 行（yml/py/j2） | 镜像内 `ambari_deploy/resources/ansible` |
| 变量来源 | `platforms.yml` + `conf/platforms.yml` + `group_vars/*`，由 `ambari_deploy` 的 configuration 渲染器生成 | 源码 `deployment/deployment.py`、`common/platform_catalog.py` |
| 一次部署耗时 | 约 11 分 36 秒（`install_ambari` 89.1 s） | 现场部署日志 |
| 现场已有服务源 | Nexus raw `ambari-env/3.1.0-bigtop-3.3.0/{ambari310,bigtop330}`，可被容器直接访问 | `curl` 200；容器内 `/dev/tcp` 探测通过 |

启动链路现状（N1 的分析结论，v1）：

`docker run`（挂 docker.sock 与 `$PWD:/workspace`，`up` 入口）→ 解析自身镜像为不可变 digest → 生成 `community-deployment.yml` → 生成 docker-compose（controller + worker，privileged、`/sbin/init`、`/etc/hosts` 挂载、固定 hostname/domainname）→ `docker compose up` → 容器内 bootstrap（ssh 密钥、known_hosts）→ 容器内 Ansible：`prepare_nodes` → `install_ambari` → `configure_ambari` → `apply_blueprint` → `post_install` → Ambari API 部署服务。

## 4. 目标与非目标

**目标**

1. **可复现**：同一套 Terraform + 仓库内代码，在任意装了 Docker 的 Linux 主机上重建同构集群。
2. **可审计**：每个软件包的来源可查（Nexus 两个 repo），Ansible 逻辑可读、可评审、可 diff。
3. **可移植**：换 OS 只换镜像变量，换版本只换 repo URL，不重造镜像。
4. **可维护**：Ansible 全量入仓，成为启动链路的**唯一安装逻辑来源**，避免"镜像里一份、仓库里一份"漂移。

**非目标（本期不做）**

- 不改 Nexus 仓库布局与 Jenkins 发布链路。
- 不重写 `ambari_deploy` 的 configuration 渲染器（变量契约按需重建，见 R3）。
- 不做 Kerberos / Ranger / 升级 / 多集群并行等 day-2 能力。
- 不要求删除历史胖镜像（仅要求启动链路不再依赖它）。

## 5. 范围

| 类别 | 内容 |
| --- | --- |
| In | Ansible 全量归档与校验；原理分析文档；Terraform 编排（网络、节点、仓库、安装阶段）；目标机验证与记录 |
| Out | Ambari 服务/Bigtop 组件的 Blueprint 部署策略设计（只做"能装、能起、能注册"，是否部署服务见 Q4）；CI 集成；生产化加固 |

## 6. 需求条目

### R1 Ansible 全量入库（硬需求）

- **范围**：镜像内 `ambari_deploy/resources/` 下 `ansible/**`（52 个文件）+ `platforms.yml`（平台目录与包清单契约）+ `ansible.cfg`，共 **54 个文件**；包括 5 个 playbook、9 个 role（含 tasks/handlers/templates/files/defaults）、7 个平台变量、`requirements.yml`、`inventory/.gitignore`。
- **位置**：`deployer/ambari-community/ambari_deploy/resources/…`，镜像内相对布局，保证 playbook 里的相对引用（如 `playbooks/../../platforms.yml`）保持有效。
- **要求**：
  - 字节一致，不做任何"顺手修改"；需要适配的改动另开 commit 并在 README 记录。
  - 附 `MANIFEST.sha256`（54 行）与 README（来源镜像 digest、镜像内路径、提取日期、提取命令、文件数、行数）。
  - 保留 Apache-2.0 许可头；仓库整体 Apache-2.0，无新增许可冲突。
  - 纳入日常评审与 diff；新增 `make verify-ansible`（或等价脚本）执行 `sha256sum -c MANIFEST.sha256`。
  - 明确**不**参与镜像构建，**不**作为只读参考样例——它是启动链路的关键代码。
- **验收**：`sha256sum -c MANIFEST.sha256` 全绿；`find … -type f | wc -l` = 54；`ansible-playbook --syntax-check`（如宿主机具备运行时）通过。

### R2 原理分析文档

- 输出 `docs/…-analysis.md`：启动序列图（文字版）、每个阶段的输入/输出、镜像耦合点清单（`ambari-runtime`、`file:///opt/ambari/packages`、`/opt/ambari-community`、artifacts 目录、`self_contained_image` 分支）。
- 给定性结论：哪些步骤可以原样保留、哪些必须替换为 Nexus 来源、哪些依赖文件系统路径需要重写。

### R3 Terraform 启动链路

**输入（5 项，N7）**

| 输入 | 示例 | 说明 |
| --- | --- | --- |
| `ssh_target` | `fireflyer@192.168.100.103` | 宿主机登录信息，需免密钥且可执行 docker |
| `repos` | `{ambari=…/ambari310.repo, bigtop=…/bigtop330.repo}` | 唯一软件来源 |
| `image` | `rockylinux/rockylinux:8.10` | 官方基础镜像，自带 systemd + dnf |
| `node_count` | `3` | 节点数；第 1 台为 Ambari Server |
| `components` | `["bigtop-utils", …]` | 需要预装的 Bigtop 包（按需） |
| `ha_enabled` | `false` | HDFS/YARN 高可用开关（true 需 node_count >= 3） |

**执行阶段（与 playbook 对齐）**

| 阶段 | Playbook | Terraform/脚本动作 |
| --- | --- | --- |
| 环境 | — | 建 bridge 网络；按序建节点容器（官方镜像、`/sbin/init`、privileged、固定 hostname/IP、`/etc/hosts`）；注入两个 `.repo` |
| 仓库 | `common` | `dnf makecache` 仅针对两个 repo；用 `dnf repolist` 断言来源 |
| 节点准备 | `prepare_nodes` | sysctl、limits、时区、`chrony`、目录、用户等 |
| 安装 Ambari | `install_ambari` | controller 装 `ambari-server`/JDBC/`postgresql-server`，初始化 DB 与 schema，`ambari-server setup --silent`；全节点装 `ambari-agent` |
| 配置 | `configure_ambari` | agent 指向 controller，下发 `ca.crt` 与 `AMBARI_PASSPHRASE`，启动并等待注册 |
| 服务部署 | `apply_blueprint` | 注册 Nexus 仓库版本、导入 3 节点蓝图、创建集群并轮询到完成（默认 ZOOKEEPER/HDFS/YARN/MAPREDUCE2/VICTORIAMETRICS） |

**执行方式（二选一，Q2 决策）**

- **3a 仓库内 Ansible 执行（推荐）**：Terraform 负责建节点/网络/仓库与变量契约（inventory、`platforms.yml`、`group_vars`），Ansible 在**宿主机**运行（非节点、非胖镜像）。优点：Ansible 成为唯一逻辑来源，与 R1 一致；风险：宿主机需具备 ansible-core 2.16.19 + 4 个 collection（离线获取方案需确认）。
- **3b 等价脚本执行**：把 playbook 逐一映射为幂等 bash，由 Terraform 通过 `docker exec` 执行。优点：零 Ansible 运行时依赖；风险：与 playbook 双份逻辑，需要对照表防漂移。

**硬性约束**：节点上禁止出现 `file:///opt/ambari/packages` 之类的镜像内仓库；只允许 `ambari310` / `bigtop330`（以及 OS 自带 baseos/appstream）。

### R4 目标机验证

- 全部操作在 `fireflyer@192.168.100.103` 执行，禁止在 mac 本地创建容器。
- 验证覆盖：节点系统就绪、仓库来源、Ambari Server 起来、UI 可访问、全部 agent 注册。
- 保留可复核记录（命令与输出摘要、时间、镜像/包版本）。

### R5 幂等与销毁

- `terraform apply` 可重复执行；第二次 `plan` 无变更。
- `terraform destroy` 清理本次创建的容器与网络，不触碰宿主机既有集群与数据卷。

### R6 安全与凭据

- 口令经环境变量注入，不落命令行、不进 Terraform state（`sensitive`）。
- SSH 使用 `BatchMode=yes` + 已核对主机密钥；不修改宿主机 Docker daemon 配置。

### R7 文档

- 原理分析、需求（本文件）、实施记录、与既有 [Terraform 全生命周期方案](terraform-ambari-lifecycle.md) 的分层对应关系。

## 7. 验收标准

| 编号 | 检查 | 命令/方式 | 期望 |
| --- | --- | --- | --- |
| A1 | Ansible 归档完整性 | `sha256sum -c MANIFEST.sha256` | 54/54 OK |
| A2 | 启动不依赖胖镜像 | `docker ps --format '{{.Image}}'`（本次容器） | 全部为官方镜像 |
| A3 | 仓库来源正确 | 节点内 `dnf repolist --enabled` / `rpm -qi ambari-server` | 命中 ambari310、bigtop330；无 `file:///opt/ambari/*` |
| A4 | 集群可用 | `curl -u admin:admin http://<host>:<port>/api/v1/hosts` | 3 台主机，状态 HEALTHY |
| A5 | UI 可达 | `curl -s -o /dev/null -w '%{http_code}' http://<host>:<port>/` | 200 |
| A6 | 幂等 | 再次 `terraform plan -detailed-exitcode` | 退出码 0 |
| A7 | 可销毁 | `terraform destroy` 后 `docker ps -a` / `docker network ls` | 无本次创建的对象 |

## 8. 交付物

1. `deployer/ambari-community/…`：Ansible 全量代码 + `MANIFEST.sha256` + README。
2. `docs/…-analysis.md`：原理分析。
3. `docs/docker-cluster-bootstrap-requirements.md`：本需求文档。
4. `terraform/lab/docker-cluster/`：Terraform 配置、脚本、`README.md`、示例 tfvars。
5. 目标机验证记录（命令 + 输出摘要）。

## 9. 里程碑

| 阶段 | 内容 | 退出条件 |
| --- | --- | --- |
| M1 | Ansible 全量入库 + 校验 | A1 通过，提交入库 |
| M2 | 原理分析文档 | 阶段映射表与耦合点清单评审通过 |
| M3 | Terraform 启动链路（3 节点） | apply 成功，A2/A3 通过 |
| M4 | Ambari 起来并注册 | A4/A5 通过 |
| M5 | 幂等/销毁/收尾 | A6/A7 通过，文档补齐 |

## 10. 风险与依赖

| 风险 | 影响 | 应对 |
| --- | --- | --- |
| 宿主机无法离线获取 ansible-core/collections | 3a 不可用 | 退回 3b；或把 wheel/collection 包纳入 Nexus |
| Ambari 3.1.0 与 Java 17 / PostgreSQL 版本适配 | 安装失败 | 以 playbook 的平台变量与已验证的 rocky-8 清单为准 |
| 官方基础镜像差异（systemd、python39） | 启动脚本失配 | `image` 作为输入，按 OS 分支处理，默认 rocky-8 |
| 共享主机资源（内存/端口/镜像空间） | 干扰既有环境 | 独立集群名、独立子网、独立端口、destroy 清理 |
| 变量契约（platforms/group_vars）重建量大 | 工期 | 先覆盖 rocky-8 单平台、单 topology，逐项扩展 |

## 11. 待确认（进入实施前需拍板）

1. **Q1 目录与命名**：`deployer/ambari-community/…` 是否符合习惯？备选 `ansible/`。
2. **Q2 执行方式**：3a（运行时用仓库内 Ansible，推荐）还是 3b（等价脚本）？
3. **Q3 变量契约**：`platforms.yml`/`group_vars` 由 Terraform 生成（本期手写最小集合），还是把渲染器一并提炼（工作量显著增加）？
4. **Q4 边界**：本期只到"Ambari Server + 全部 Agent 注册"，还是要继续 `apply_blueprint` 把 Hadoop 服务也部署起来？
   - 已决：继续。默认部署 `ZOOKEEPER`、`HDFS`、`YARN`、`MAPREDUCE2`、`VICTORIAMETRICS`（single 模式）、`HBASE`；`HIVE`/`RANGER` 受栈约束（`hive_database` 不可覆盖 → 必须由 Ambari 托管 `MYSQL_SERVER`），见验证记录 3.1 节，留待后续；Kerberos 需证书体系，未纳入。
5. **Q5 组件输入**：`components` 是"预装 RPM 包"，还是"待部署服务清单"（或两者都支持）？

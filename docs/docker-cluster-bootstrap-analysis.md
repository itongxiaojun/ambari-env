# 容器集群启动链路：原理分析与新方案映射

| 项 | 内容 |
| --- | --- |
| 日期 | 2026-12-09 |
| 对象 | `docker run … jialiangcai/ambari-community:latest up --nodes 3 --memory 8g` → 官方镜像 + Nexus repo + Terraform |
| 关联 | [需求文档](docker-cluster-bootstrap-requirements.md)、[Ansible 归档](../deployer/ambari-community/README.md) |
| 证据来源 | 镜像内 `ambari_deploy` 源码（29,793 行）、归档 playbook、目标机实测 |

---

## 1. 结论摘要

旧方式是「**一个自包含镜像 + 挂载 docker.sock + 镜像内 Python/Ansible 部署器**」：镜像里同时装着操作系统、Ambari/Bigtop 的 RPM 本地仓库（`file:///opt/ambari/packages`）、JDK、Python venv 与 Ansible，`up` 命令只负责**用同一个镜像**拉起 controller/worker 容器，再在容器内用 Ansible 安装与配置。

新方式把同一件事拆成三层：**Terraform 管拓扑与顺序、脚本管节点内动作、Nexus 两个 repo 管软件来源**。镜像退化为纯 OS（`rockylinux/rockylinux:8.10`），Ansible 代码全量入库作为关键代码与规格来源（见 [deployer/ambari-community](../deployer/ambari-community/README.md)）。

## 2. 旧方式实测

```bash
mkdir -p ambari-community && cd ambari-community
docker run --rm -it --pull=always \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v "$PWD:/workspace" -w /workspace \
  jialiangcai/ambari-community:latest \
  up --nodes 3 --memory 8g
```

在 `fireflyer@192.168.100.103` 上的实测结果：

| 检查 | 结果 |
| --- | --- |
| `:latest` 标签 | Docker Hub 上不存在（实际 tag：`3.1-amd64`、`3.1-arm64`、`3.1.0-preview-*`） |
| `--pull=always` | 失败：`这镜像不在白名单. this image is not in the allowlist.` |
| 可用镜像 | `jialiangcai/ambari-community@sha256:997c8088…f3e1db`，13 层 / 4.06 GiB，展开约 10 GB |
| 镜像内软件源 | `/etc/yum.repos.d/ambari-runtime.repo` → `file:///opt/ambari/packages`（16 个 ambari 系列包） |
| 镜像内部署器 | `/opt/ambari-deploy/.venv`（ansible-core 2.16.19 + 4 个 collection） |
| 一次部署耗时 | 约 11 分 36 秒（`install_ambari` 89.1 s） |

## 3. 旧方式做了什么

### 3.1 入口（`community_entrypoint.py`）

1. 校验 `/var/run/docker.sock` 已挂载、工作目录在宿主 bind mount 内（用于把容器路径映射回宿主路径）；
2. 把自身镜像解析成**不可变 digest**（`RepoDigests`），保证节点与部署器用同一份镜像；
3. 生成 `community-deployment.yml`（集群名、服务列表、provider=docker、镜像、节点数、内存、端口）；
4. 调 `ambari_deploy.cli quickstart`。

### 3.2 Docker 阶段（`docker_cluster_manager.py`）

| 阶段 | 动作 |
| --- | --- |
| `docker_environment` | 校验 docker、目录、镜像；准备 runtime/artifacts/shared 目录 |
| `docker_compose` | 生成 compose：controller + worker1..N，**同一镜像**、`/sbin/init`、`privileged`、固定 hostname/domainname、`/etc/hosts` 由宿主文件 bind mount、可选端口映射 |
| `docker_discover` | `docker compose up` 后按 label 找到容器 |
| `docker_controller` / `docker_workers` | 容器内 bootstrap 脚本：写 `/etc/hosts`、生成 SSH 密钥、安装 worker 公钥 |
| `docker_known_hosts` | `ssh-keyscan` 各节点，写共享 `known_hosts` 供 Ansible 使用 |

### 3.3 Ansible 阶段（5 个 playbook、9 个 role）

| 阶段 | Playbook | 关键动作 |
| --- | --- | --- |
| 节点准备 | `prepare_nodes.yml` | 写 `ambari_auto_deploy`/`ambari-runtime` 仓库；装平台包（chrony、python39、java-1.8/17、postgresql…）；sysctl、limits、用户、sudoers、时区 |
| 安装 Ambari | `install_ambari.yml` | controller：`ambari-server` + `postgresql-jdbc`；本地 PostgreSQL 建库建角色、加载 `Ambari-DDL-Postgres-CREATE.sql`；`ambari-server setup --silent`（JDBC、DB、Java 17）；启动。全部节点：`ambari-agent`，写 `hostname`、下发 `ca.crt` 与 `AMBARI_PASSPHRASE`，启动 |
| 配置 | `configure_ambari.yml` | `ambari-config` role：按配置类型下发集群配置 |
| 服务部署 | `apply_blueprint.yml` | 注册仓库版本、提交 blueprint、跟踪部署请求 |
| 收尾 | `post_install.yml` | 后置检查与状态写回 |

## 4. 镜像耦合点（新方案必须替换）

| 耦合点 | 位置 | 处理 |
| --- | --- | --- |
| `ambari-runtime` 本地仓库 | `common/tasks/main.yml`（docker provider 分支）、`install_ambari` | 删除；改用 `ambari310`/`bigtop330`（Nexus） |
| `/opt/ambari/packages`、`/opt/ambari/development-packages` | 常量与挂载 | 不再挂载 |
| `/opt/ambari-community` 工程目录 | controller 挂载 | 不需要 |
| artifacts/runtime/shared 目录 | compose 挂载 | 不需要（Terraform 无中间产物） |
| `self_contained_image` 分支 | compose 生成 | 不需要 |
| Ansible venv + collections | 镜像内 | 运行时不再依赖（本期）；归档入库供评审/后续启用 |

## 5. 新方案

### 5.1 分层

| 层 | 职责 | 位置 |
| --- | --- | --- |
| 拓扑 | 网络、N 个节点、固定 IP/hostname、`/etc/hosts`、端口 | `terraform/lab/docker-cluster/main.tf` + `cluster-init.sh` |
| 节点动作 | 仓库、OS 基线、Ambari 包、DB/schema、server 启动、agent 入网 | `scripts/node-prepare.sh`、`scripts/ambari-server.sh`、`scripts/ambari-agent.sh` |
| 软件来源 | 两个 `.repo`（Nexus raw） | 输入 `repos` |
| 规格 | 归档 playbook（唯一逻辑参照） | `deployer/ambari-community` |

### 5.2 阶段映射

| 旧（playbook） | 新（脚本/步骤） | 说明 |
| --- | --- | --- |
| compose 生成 + `/etc/hosts` + known_hosts | `cluster-init.sh: create_nodes` | 固定 IP + `--add-host` 短名与 FQDN；不再需要 SSH/known_hosts（Ansible 不在容器内跑） |
| `prepare_nodes`（common） | `node-prepare.sh` | 两个 `.repo`、python39、JDK17、sysctl、limits、ambari-agent |
| `install_ambari`（ambari-server） | `ambari-server.sh` | PostgreSQL 初始化 + pg_hba、角色/库、DDL、`ambari-server setup --silent`、启动等待 |
| `install_ambari`（ambari-agent） | `ambari-agent.sh` + `enroll_agents` | ini hostname、`ca.crt`、`AMBARI_PASSPHRASE`、启动 |
| `configure_ambari` | 本期边界外 | 见需求文档 Q4 |
| `apply_blueprint` | `scripts/ambari-cluster.py` | 注册仓库版本（Nexus）、导入 3 节点蓝图、创建集群、轮询请求到完成；默认 ZOOKEEPER/HDFS/YARN/MAPREDUCE2 |

### 5.3 关键实现细节（与旧方式对齐）

- **systemd 作为 PID 1**：`docker run --entrypoint '' <image> /sbin/init`，`--privileged`；等待 `systemctl is-system-running` 进入 `running/degraded`。
- **FQDN**：`--hostname nodeN --domainname <cluster>.local`，`/etc/hosts` 同时写短名与 FQDN，保证 `hostname -f` 稳定。
- **schema 判定**：与 playbook 相同，`to_regclass('public.clusters')` 非空即视为已初始化。
- **setup 幂等**：参数指纹写入 `/var/lib/ambari-server/.bootstrap-fingerprint`，指纹不变则跳过 setup。
- **入网材料**：`ca.crt` 与 `AMBARI_PASSPHRASE` 由 controller 读出后写入各节点，再启动 agent（agent 启动时读取）。
- **来源断言**：`dnf repolist --enabled` 必须包含 `ambari310`/`bigtop330`，且 `/etc/yum.repos.d/` 不得出现 `file:///opt/ambari`。
- **仓库版本命名**：Ambari 用 `repository_version` 拼包名后缀（`hadoop` + `_3_3_0`），因此必须注册为数字形式 `3.3.0`；写成 `3.3.0-nexus` 会让 Ambari 去装 `hadoop_3_3_0_nexus`，在 Nexus 仓库里不存在，部署会卡在 INSTALL。
- **VictoriaMetrics**：栈默认 single 模式（`VICTORIAMETRICS_SERVER` + 每节点 `VMAGENT`）；它的路径类配置在栈里标了 `require-input`，栈默认值不会被沿用，蓝图必须显式给出 `victoriametrics` / `victoriametrics-scrape` / `victoriametrics-env` 三组目录配置，否则创建集群报 400 `Missing required properties`。
- **HA 的两个坑**：① `dfs.ha.fencing.methods` 必须显式配置（如 `shell(/bin/true)`），否则 ZKFC 报 `Fencing is not configured for NameNode` 并拒绝启动，NameNode 也就起不来；② Ambari 建集群时仍把 `core-site.fs.defaultFS` 写成 `hdfs://localhost:8020`，需要在创建后改成 `hdfs://<nameservice>`，否则 YARN 的 `/ats` 目录检查（DFS directory '/ats/done/' does not exist）会让 ResourceManager 启动失败。
- **服务部署顺序**：注册仓库版本（ambari310 + bigtop330 两个 base_url）→ 导入蓝图（master×1、worker×N-1，ZK 全节点）→ `POST /clusters` 带 host_groups → 轮询 request 到 `COMPLETED`；创建前要等 Agent 全部注册（`/api/v1/hosts`），否则请求会停在 PENDING。

### 5.4 执行方式的选择（3a / 3b）

需求文档 Q2 的两个选项，本期采用 **3b（等价脚本）**，原因：

1. 归档 playbook 的变量契约由 `ambari_deploy` 的 `DynamicVariableGenerator` 生成（inventory、`group_vars/all.yml`、`conf/platforms.yml`），镜像内**没有**这些文件；要跑 3a 必须先重建这套契约（Q3），工作量远大于启动链路本身。
2. 3a 还需要在宿主机准备 ansible-core 2.16.19 与 4 个 collection（离线/内网可达性未验证）。
3. 3b 的每一步都能指回归档 playbook 的具体 task，逻辑没有丢失；等 Q3 的契约落地后，把 `scripts/*.sh` 换成 `ansible-playbook` 调用即可，拓扑层不变。

## 6. 风险与后续

| 风险 | 说明 | 应对 |
| --- | --- | --- |
| Ambari 3.1.0 + Java 17 / PostgreSQL 版本 | 以归档 `platforms/rocky-8.yml` 的包清单与已验证部署为准 | 先用 rocky-8 + 默认模块流验证 |
| `ambari-server setup` 非交互 | 依赖 `--databasepassword` 参数（fork 支持） | 已加 600 s 超时，失败即报错不挂死 |
| 变量契约缺失 | 无法直接跑归档 playbook | 3b 已覆盖启动链路；3a 作为后续工作 |
| 共享主机资源 | 与既有集群共用 docker | 独立集群名/子网/端口，destroy 只清理本次对象 |

---

## 7. 实测结果（2026-12-09）

新方案已在 `fireflyer@192.168.100.103` 上跑通 3 节点：官方 `rockylinux/rockylinux:8.10` 镜像、只从 `ambari310`/`bigtop330` 安装，Ambari UI 返回 200，3 台 Agent 全部注册；全量 apply 耗时 **6 分 59 秒**（旧方式 11 分 36 秒），二次 `plan` 无变更，`destroy` 清理干净。细节、证据与过程中修复的 5 个问题见 [验证记录](docker-cluster-bootstrap-validation.md)。

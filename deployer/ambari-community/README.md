# Ambari Community 部署器 —— Ansible 关键代码归档

本目录是从运行时镜像 `jialiangcai/ambari-community` 中**全量提取**的 Ansible 启动代码与平台契约，作为仓库的关键代码保存，用于：

- 让「集群启动到底做了哪些事」可评审、可 diff、可追溯；
- 作为 Terraform 启动链路的安装逻辑来源（见 [需求文档](../../docs/docker-cluster-bootstrap-requirements.md) R1/R3）；
- 替换掉「逻辑只存在于 10 GB 镜像里」的现状。

## 来源

| 项 | 值 |
| --- | --- |
| 镜像 | `jialiangcai/ambari-community@sha256:997c8088659c0d81cbef153de9b9cc4e5eb5e2ced9ec14b9805ef07f63f3e1db` |
| 镜像内路径 | `/opt/ambari-community/ambari_deploy/resources/{ansible,platforms.yml,ansible.cfg}` |
| 提取日期 | 2026-12-09 |
| 提取方式 | `docker run --rm --entrypoint /bin/sh <image> -c 'cd /opt/ambari-community && tar czf - ambari_deploy/resources'` |
| 文件数 | 54（`MANIFEST.sha256` 第 1 行起，逐文件校验） |
| 修改 | **无**，字节一致；需要适配的改动另开 commit 并在本文件记录 |

## 目录结构

```text
deployer/ambari-community/
├── MANIFEST.sha256                  # 54 个文件的 sha256，相对本目录
├── README.md
└── ambari_deploy/
    └── resources/
        ├── ansible.cfg              # forks/ssh pipelining 等运行参数
        ├── platforms.yml            # 平台目录：OS → 包清单/服务名/JDBC 路径
        └── ansible/
            ├── requirements.yml     # ansible.posix 1.6.2、community.mysql 3.15.0
            │                        # community.postgresql 3.14.3、community.general 8.6.10
            ├── inventory/           # 仅 .gitignore；inventory 由执行层生成
            └── playbooks/
                ├── prepare_nodes.yml    # 仓库、OS 基线、sysctl、limits、chrony、目录
                ├── install_ambari.yml   # ambari-server + JDBC + DB；ambari-agent
                ├── configure_ambari.yml # ambari-config
                ├── apply_blueprint.yml  # 服务部署（本期边界见需求文档 Q4）
                ├── post_install.yml
                ├── set_variables.yml    # 变量装载与平台事实归一化
                ├── group_vars/          # 仅 .gitignore；变量由执行层生成
                ├── platforms/           # 7 个 OS 变量：rocky-8/9、redhat-8、ubuntu-22…
                └── roles/               # 9 个 role：common、database、ambari-server、
                                         # ambari-agent、ambari-config、ambari-blueprint、
                                         # post-install、krb5-client、mit-kdc
```

## 变量契约（不在镜像内）

`set_variables.yml` 会读取两个**部署时生成**的变量文件：

- `ambari_deploy/resources/platforms.yml`（已归档，平台目录与包清单）；
- `ambari_deploy/conf/platforms.yml` 与 `group_vars/*`（**镜像内不存在**，由 `ambari_deploy` 的 configuration 渲染器按部署配置生成）。

也就是说：Ansible 代码可以全量入库，但 inventory、`conf/platforms.yml`、`group_vars` 必须由新的执行层（Terraform + 脚本）生成，否则 playbook 无法独立运行。这一点是需求文档 R3 中「变量契约」工作的依据。

## 运行时依赖

- ansible-core **2.16.19**（镜像内 venv 版本）；
- `requirements.yml` 中锁定的 4 个 collection；
- 目标节点：systemd、dnf、Python 3.9+（由 `ambari-server`/`ambari-agent` 的 RPM 依赖带入）。

## 校验

```bash
cd deployer/ambari-community
sha256sum -c MANIFEST.sha256      # Linux
shasum -a 256 -c MANIFEST.sha256  # macOS
```

任何文件被修改都应先更新 `MANIFEST.sha256` 并在本文件「修改」一栏记录原因。

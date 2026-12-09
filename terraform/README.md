# Ambari 安全组件 Terraform 部署

本目录封装 [安全体系安装手册](../docs/security-e2e-installation.md) 中已脚本化的基础设施阶段。Terraform 从本地通过 SSH 连接 `fireflyer@192.168.100.103`，复用 [接入脚本](../scripts/ops/security-onboard.sh)，在现有 Ambari Docker 网络内启动实验 OpenLDAP 和 FreeIPA。两者不发布宿主机端口。

本目录目前只覆盖安全组件的基础设施阶段。把主机资源、基础依赖、Ambari 安装、集群声明、测试、运维和升级整体纳入 Terraform 的方案见 [用 Terraform 管理 Ambari 完整生命周期](../docs/terraform-ambari-lifecycle.md)。


## 执行方式

需要 Terraform 1.4+、本地 Bash、已核对的 SSH 主机密钥和支持非交互登录的 SSH 密钥。目标账户须能运行 Docker、写入实验状态目录。当前配置针对 `community330_ranger24` 及其已有的容器名和 Docker 网络；该环境已于 2026-12-10 退役，配置保留为参考。

```bash
cd terraform
terraform init
terraform plan -out=security.tfplan
terraform apply security.tfplan
```

可使用 `-var='freeipa_enabled=false'` 单独部署或验证 OpenLDAP。首次执行前可通过 `openldap_image` 和 `freeipa_image` 指定已验证的镜像摘要。已存在的同镜像、同数据路径容器会复用；镜像或路径变化需要单独迁移。同机 FreeIPA 路径需要 systemd、cgroup v2，以及 SSH 用户可非交互执行 `sudo systemctl start ambarisecurity.slice`。FreeIPA 容器只挂载该实验 slice 为可写。

实验凭据和 CA 私钥留在 SSH 目标上的持久化目录，Terraform 状态只保存部署参数和脚本哈希。内置 `terraform_data` 负责调用脚本与记录执行，Docker 对象和数据由宿主机保存。 `terraform destroy` 仅清理本地 Terraform 记录；删除容器、备份或数据需按安装手册显式执行。

## Ambari 接入

`apply` 的完成条件是 OpenLDAP 可经 TLS 查询、FreeIPA 服务就绪且控制器可解析其名称。之后按 [安装手册](../docs/security-e2e-installation.md) 验证 Bind、用户组、KDC 取票及 keytab 生命周期，使用接入脚本的 `setup-ldap`、`sync-ldap` 和 `check-kerberos`。Ambari 安全模式启用、Ranger Usersync 切换和 HDFS/YARN 验收属于后续集群变更窗口内的操作。

## 实测与外部 FreeIPA

目标服务器已通过 OpenLDAP 单独部署的 `apply`。三台 Ambari 节点均可解析目录地址，LDAP 根 DSE 返回 `dc=security,dc=lab,dc=test`，证书链和主机名校验通过。初始 FreeIPA 容器以退出码 255 停止，同镜像的 systemd 探针复现了问题。修订后使用专用可写 cgroup slice，保留旧失败容器及数据并重新部署。FreeIPA 安装器在容器内无法读取可用内存，核对宿主机内存后使用 `--skip-mem-check`。共享 Docker 守护进程配置未改动。

已有可用的外部 FreeIPA 时，在 `plan` 中同时设置 `external_freeipa_fqdn` 和 `external_freeipa_realm`。该路径只检查三台 Agent 到外部 KDC 的 DNS 和 TCP 88 连通性。实际取票、服务票据及 keytab 验证仍按安装手册执行。仅需管理当前已通过验证的 OpenLDAP 时，继续使用 `-var='freeipa_enabled=false'`。

现场已完成双服务 `apply`。首次 FreeIPA 初始化耗时约七分钟。最终验证覆盖 OpenLDAP LDAPS、FreeIPA 服务状态、三台 Agent 到 KDC 的 DNS 和 TCP 88，以及使用 FreeIPA 主机 keytab 获取 TGT 和服务票据。再次执行 `plan` 可检查部署记录是否需要变更；已有容器的就绪状态可通过重新运行相应 Terraform 部署入口复验。

## 待开发的 MIT KDC 组件

集群 Kerberos 计划走 `mit-kdc` 路线：Ambari 的 `MITKerberosOperationHandler` 只调用 `kadmin`，控制器已具备 `krb5-workstation`，因此不需要 `ipa-client`，也不需要升级 glibc。KDC 的创建、realm 与管理员身份、持久化目录和就绪检查应作为 Terraform 资源加入本目录，而不是用一次性 shell 脚本部署；接入后由 [安装手册](../docs/security-e2e-installation.md) 第 6 节通过 Ambari 流程启用 Kerberos。

已核对的约束：

- Ambari 默认 `kdc_type=mit-kdc`，管理员 principal 默认 `kadmin/<admin_server_host>`，`kerberos-env` 的 `install_packages` 需设为 false，加密类型用 AES256/AES128。
- KDC 需对控制器与三台 Agent 暴露 88/TCP 与 749/TCP，并保证其名称可解析。
- 3.3.0 stack 只有 KERBEROS `metainfo.xml`，缺 `kerberos-env.xml`/`krb5-conf.xml`，集群库中也没有对应配置类型，启用前需补齐。


## 容器集群启动链路（官方镜像 + Nexus repo）

[`lab/docker-cluster`](lab/docker-cluster/README.md) 用 5 个输入在目标主机上启动 N 节点 Ambari 集群：官方 `rockylinux/rockylinux:8.10` + `ambari310`/`bigtop330` 两个 Nexus 仓库，不依赖任何预装安装包的镜像。旧方式（`jialiangcai/ambari-community up`）的原理对照见 [启动链路分析](../docs/docker-cluster-bootstrap-analysis.md)，实测结果见 [验证记录](../docs/docker-cluster-bootstrap-validation.md)，Ansible 关键代码归档在 [deployer/ambari-community](../deployer/ambari-community/README.md)。

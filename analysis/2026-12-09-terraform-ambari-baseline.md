# Terraform Ambari 环境基线快照（2026-12-09 23:58）

本文件记录 `terraform/lab/docker-cluster` 当前现场状态，供后续验收与回归对比。
相关清单：[计划进度对照](../docs/terraform-ambari-progress-checklist.md)、[交付检查清单](../docs/terraform-ambari-deployment-checklist.md)。

## 1. 环境与 Terraform

| 项 | 值 |
| --- | --- |
| 宿主机 | `fireflyer@192.168.100.103` |
| 集群 | `ambari-cluster`，BIGTOP-3.3.0，HA 拓扑 |
| Terraform | 1.5.7，state serial **136**，本地 state；最近提交 `6c4d8a4` |
| 资源 | `terraform_data.topology`、`terraform_data.cluster`、`terraform_data.recover_hive_install` |
| plan | `terraform plan -detailed-exitcode` = **0** |
| 脚本哈希 | state `87045d4b…` vs 工作树 `b0453d1f…`（不一致，但脚本不再触发替换） |

## 2. 集群状态

- 3 台主机全部 `HEALTHY`，56 个 host component；`stale_configs` = 0。
- 9 个服务：ZOOKEEPER、HDFS、YARN、MAPREDUCE2、VICTORIAMETRICS、HBASE、HIVE、RANGER `STARTED`；TEZ `INSTALLED`（客户端，正常）。
- HA：NAMENODE×2、ZKFC×2、JOURNALNODE×3、RESOURCEMANAGER×2；`nn1=standby / nn2=active`、`rm1=standby / rm2=active`。
- 入口：28080（Ambari）、28088（YARN）、28070（HDFS）、28098（JobHistory）、28428（VM）、28016（HBase）、28060（Ranger）；28010 为 HiveServer2 thrift。

## 3. 功能验收（本轮）

| 检查 | 结果 |
| --- | --- |
| Hive 完整冒烟 | `verify-hive.sh` → `Hive smoke test passed`（`-n hive`） |
| Ranger 登录 | `/login` 返回 `Login Successful`；`/service/plugins/policies` 200；RANGER_ADMIN/USERSYNC STARTED |
| MapReduce wordcount | 成功，输出 `bigtop 1 / hadoop 1 / hello 4 / world 1 / yarn 1` |
| HBase | `1 active master, 2 servers` |
| Tez service check | Ambari 请求 #73 `COMPLETED`（Java 8 配置下） |
| HA active/standby | `nn1=standby / nn2=active`、`rm1=standby / rm2=active` |

## 4. 请求与告警

| 指标 | 值 |
| --- | --- |
| Ambari 请求 | 66：44 COMPLETED / 19 FAILED / 3 ABORTED |
| 告警 | 79 OK / 3 CRITICAL / 1 WARNING / 3 UNKNOWN |
| CRITICAL | DataNode 侧 84%（149G 可用），超默认 critical 80% / warning 75%；按 EX-01 豁免 |
| WARNING | VMAGENT / VICTORIAMETRICS_SERVER 版本 `UNKNOWN` |
| UNKNOWN | 3 台 `ambari_agent_disk_usage`（缺 `cluster-env` 键，噪声） |

## 5. 本轮关键修复

- Terraform 触发器：删除失效的 `ignore_changes = [triggers_replace["scripts"]]`，改用 `terraform_data.topology` + `replace_triggered_by`；脚本改动不重建，参数改动会重建。
- `ha_enabled` 默认改为 `true`，裸 `plan` 与现场一致。
- Tez 运行时切到 Java 8：清理 `tez-site` / `hive-site` 的 `-Xlog` / `--add-opens`，修复 `hive.tez.java.opts`，配置变更后重装 `TEZ_CLIENT`。
- Ranger 登录：清理 `x_auth_sess` 失败/锁定记录，通过 `/login` 验证并重启 RANGER 服务（未修改口令）。
- `endpoints` 去重；`services` 输出修正为 9 个；新增 `converge.sh`。

## 6. 环境退役

- Provider 验收环境 `community330_ranger24` 已于 2026-12-10 退役：3 个容器、`ranger24-ui-proxy`、`ranger-ui-proxy` 已删除；本地 state 重命名为 `terraform.tfstate.retired-20261210`。

## 7. 未闭环

- 磁盘 84%（149G 可用）；DataNode 阈值 80% 导致 3 个 CRITICAL 仍存在，按 [EX-01](../docs/terraform-ambari-alert-exemptions.md) 书面豁免（2027-01-10 复核）。
- 相关代码/文档已提交；`converge.sh` 已于 2026-12-10 00:35 实跑成功；clean-room 首轮尝试停在 HA YARN `/ats/done`，临时集群已清理。
- Kerberos、Ranger 授权插件、FreeIPA（容器 `Exited (137)`）未处理。

## 8. 复核命令

```bash
cd terraform/lab/docker-cluster
terraform plan -detailed-exitcode
terraform output
curl -s -u admin:admin 'http://192.168.100.103:28080/api/v1/clusters/ambari-cluster/services?fields=ServiceInfo/service_name,ServiceInfo/state'
curl -s -u admin:admin 'http://192.168.100.103:28080/api/v1/clusters/ambari-cluster/alerts?fields=Alert/state'
ssh fireflyer@192.168.100.103 'df -h /; docker system df'
```

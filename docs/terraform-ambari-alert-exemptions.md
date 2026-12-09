# Terraform Ambari 告警豁免记录

| 项 | 内容 |
| --- | --- |
| 日期 | 2026-12-10 |
| 环境 | `fireflyer@192.168.100.103` / `ambari-cluster` |
| 关联 | [交付检查清单](terraform-ambari-deployment-checklist.md)、[进度 checklist](terraform-ambari-progress-checklist.md) |

## 豁免项

### EX-01 DataNode storage（3 个 CRITICAL）

| 项 | 内容 |
| --- | --- |
| 告警定义 | `datanode_storage`、`datanode_storage_percent` |
| 当前状态 | 84% used（宿主机 741G/938G，149G 可用）；warning 阈值 75%，critical 阈值 80% |
| 根因 | 宿主机是共享 Docker 实验机，磁盘主要被其他项目/镜像占用；HDFS 自身使用率约 0.15%，不是 HDFS 容量问题 |
| 已采取措施 | 清理 2026-12-07 旧 Ambari 测试容器、`community330_ranger24`、未用镜像和 build cache；累计释放约 78G |
| 豁免理由 | 可用空间 ≥100G；HDFS 数据量很小；继续清理会删除其他项目仍可能使用的镜像/容器 |
| 复核条件 | 可用空间 <100G，或 HDFS 使用率 >20%，或宿主机新增数据盘 |
| 复核日期 | 2027-01-10 |
| 负责人 | lab owner |

### EX-02 ambari_agent_disk_usage / VMAGENT 版本

| 项 | 内容 |
| --- | --- |
| 告警定义 | `ambari_agent_disk_usage`（3 台 UNKNOWN）、`ambari_server_component_version`（WARNING） |
| 根因 | BIGTOP 栈缺少 `cluster-env/stack_name`、`stack_root`；VMAGENT/VICTORIAMETRICS_SERVER 未在栈元数据声明版本 |
| 影响 | 仅监控展示，不影响服务运行 |
| 处理 | 保留为已知噪声；后续随栈定义或告警定义修复 |

## 不在豁免范围

- `ranger_admin_password_check`：已于 2026-12-09 随 Ranger 登录修复转 OK，不豁免。
- 新增的 DataNode 容量告警、服务进程告警、Ranger/Hive/HDFS 健康告警：仍需正常处理。

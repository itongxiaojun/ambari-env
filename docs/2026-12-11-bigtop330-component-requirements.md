# Bigtop 3.3.0 组件需求对照说明

> 整理时间：2026-12-11
> 需求来源：平台/产品提供的服务与版本清单（22 项，见下）
> 评估对象：Apache Bigtop 3.3.0 发布件（2024-07 GA）
> 结论速览：**22 项需求中 4 项精确命中，4 项 Bigtop 有组件但版本偏低，2 项由操作系统提供，12 项 Bigtop 不包含。**

## 1. 背景

平台侧给出了一套包含 22 个服务的目标版本清单，覆盖 Hadoop 生态、安全、检索、消息、数据库与办公类组件。本文档用于回答三个问题：

1. 直接采用 Bigtop 3.3.0 时，哪些需求项可以原样满足；
2. 不满足的部分，是"版本低"还是"根本没有"，分别需要什么代价；
3. 是否存在通过更换 Bigtop 版本一次性收敛的可能。

## 2. 需求清单（22 项）

| # | 服务 | 要求版本 | 类别 | 预期部署形态 |
| --- | --- | --- | --- | --- |
| 1 | Kerberos | 1.19.2 | 安全 | OS 包 + Ambari KERBEROS 服务纳管 |
| 2 | OpenLDAP | 2.4.57 | 安全 | OS 包，作为 LDAP 认证源 |
| 3 | ZooKeeper | 3.8.4 | 协调 | Bigtop 组件 |
| 4 | ElasticSearch | 8.19.5 | 检索 | 独立集群 |
| 5 | Ranger | 2.4.0 | 安全 | Bigtop 组件 + Ambari 插件 |
| 6 | MinIO | 20210422 | 对象存储 | 独立服务 |
| 7 | HDFS | 3.3.6 | 存储 | Bigtop 组件（hadoop） |
| 8 | TiDB/TiKV | 8.5.0 | 数据库 | 独立集群 |
| 9 | JuiceFS | 1.4.2 | 文件系统 | FUSE 挂载，独立服务 |
| 10 | YARN | 3.3.6 | 调度 | Bigtop 组件（hadoop） |
| 11 | Iceberg | 1.6.1 | 表格式 | jar 级依赖，注入 Spark/Hive |
| 12 | Hive | 3.1.3 | 计算/数仓 | Bigtop 组件 |
| 13 | Spark | 3.5.5 | 计算 | Bigtop 组件 |
| 14 | Flink | 1.20.3 | 计算 | Bigtop 组件 |
| 15 | Kafka | 3.2.0 | 消息 | Bigtop 组件 |
| 16 | Doris | 4.1.5 | OLAP | 独立集群 |
| 17 | Etcd | 3.5.18 | 协调/元数据 | 独立服务 |
| 18 | Milvus | 2.6.3 | 向量数据库 | 独立集群 |
| 19 | SandBox | 1.0.0 | 待确认 | **语义未明确，见第 7 节** |
| 20 | Seata | 2.5.0 | 分布式事务 | 独立中间件 |
| 21 | OnlyOffice | 9.0.2 | 办公套件 | 独立服务 |
| 22 | Nebula | 3.8.0 | 图数据库 | 独立集群 |

## 3. 基线：Bigtop 3.3.0 BOM

Bigtop 3.3.0 官方 BOM（[Release 页](https://cwiki.apache.org/confluence/spaces/BIGTOP/pages/311626799/Bigtop+3.3.0+Release)、
[`rel/3.3.0` bigtop.bom](https://raw.githubusercontent.com/apache/bigtop/rel/3.3.0/bigtop.bom)）共 18 个条目：

| 组件 | 版本 | 组件 | 版本 |
| --- | --- | --- | --- |
| zookeeper | 3.7.2 | spark | 3.3.4 |
| hadoop | 3.3.6 | flink | 1.16.2 |
| hbase | 2.4.17 | kafka | 2.8.2 |
| hive | 3.1.3 | alluxio | 2.9.3 |
| tez | 0.10.2 | zeppelin | 0.11.0 |
| solr | 8.11.2 | livy | 0.8.0 |
| phoenix | 5.1.3 | ranger | 2.4.0 |
| bigtop-groovy | 2.5.4 | bigtop-utils | 3.3.0 |
| bigtop-select | 3.3.0 | bigtop-jsvc | 1.2.4 |

其中 `bigtop-utils / bigtop-select` 是 Bigtop 自身元数据与 Ambari 对接包，不承载业务能力；`bigtop-groovy / bigtop-jsvc` 是运行时依赖。

## 4. 对照结论

| # | 服务 | 要求版本 | Bigtop 3.3.0 | 判定 |
| --- | --- | --- | --- | --- |
| 7 | HDFS | 3.3.6 | hadoop 3.3.6 | ✅ 精确命中 |
| 10 | YARN | 3.3.6 | hadoop 3.3.6 | ✅ 精确命中 |
| 12 | Hive | 3.1.3 | 3.1.3 | ✅ 精确命中 |
| 5 | Ranger | 2.4.0 | 2.4.0 | ✅ 精确命中 |
| 3 | ZooKeeper | 3.8.4 | 3.7.2 | ⚠️ 低 1 个 minor |
| 13 | Spark | 3.5.5 | 3.3.4 | ⚠️ 低 2 个 minor |
| 14 | Flink | 1.20.3 | 1.16.2 | ⚠️ 低 4 个 minor |
| 15 | Kafka | 3.2.0 | 2.8.2 | ⚠️ 低 1 个 major |
| 1 | Kerberos | 1.19.2 | 不打包（系统 krb5） | 🖥 Ubuntu 22.04 自带 1.19.2 |
| 2 | OpenLDAP | 2.4.57 | 不打包（系统 slapd） | 🖥 仅 Debian 11 为 2.4.57 |
| 4 | ElasticSearch | 8.19.5 | 无 | ❌ 未包含 |
| 6 | MinIO | 20210422 | 无 | ❌ 未包含 |
| 8 | TiDB/TiKV | 8.5.0 | 无 | ❌ 未包含 |
| 9 | JuiceFS | 1.4.2 | 无 | ❌ 未包含 |
| 11 | Iceberg | 1.6.1 | 无 | ❌ 未包含（jar 级可注入） |
| 16 | Doris | 4.1.5 | 无 | ❌ 未包含 |
| 17 | Etcd | 3.5.18 | 无 | ❌ 未包含 |
| 18 | Milvus | 2.6.3 | 无 | ❌ 未包含 |
| 19 | SandBox | 1.0.0 | 无同名组件 | ❌ 未包含（语义待确认） |
| 20 | Seata | 2.5.0 | 无 | ❌ 未包含 |
| 21 | OnlyOffice | 9.0.2 | 无 | ❌ 未包含 |
| 22 | Nebula | 3.8.0 | 无 | ❌ 未包含 |

统计：**✅ 4 / ⚠️ 4 / 🖥 2 / ❌ 12**。

## 5. 关键分析

### 5.1 需求锁死了 Bigtop 3.3.0

需求同时要求 `Hadoop 3.3.6` 与 `Hive 3.1.3`，这一组合在 Bigtop 各发布中**只有 3.3.0 同时成立**：

| 版本 | hadoop | hive | zookeeper | spark | flink | kafka | ranger |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 3.3.0 | 3.3.6 | 3.1.3 | 3.7.2 | 3.3.4 | 1.16.2 | 2.8.2 | 2.4.0 |
| 3.6.0 | 3.4.3 | 4.0.1 | 3.8.4 | 3.5.8 | 1.20.1 | 3.4.1 | 2.8.0 |

即：**升级到 3.6.0 会用 4 项 ✅ 中的 2 项（Hadoop、Hive）去换 ⚠️ 中的 3 项，而且 Hive 3.1.3 → 4.0.1 是大版本跨越**，Ambari stack 的 service 定义、metainfo 与 smoke test 都要重做，收益为负。除非需求本身接受 Hive 4 / Hadoop 3.4，否则不应以"换 Bigtop 版本"作为收敛手段。

### 5.2 ⚠️ 组的实际代价

- **ZooKeeper 3.7.2 → 3.8.4**：3.8 相对 3.7 主要是持久化格式与 TTL 节点增强，升级路径平滑，`bigtop.bom` 改版本号即可，风险低。
- **Spark 3.3.4 → 3.5.5**：3.4/3.5 有 AQE、连接器与 Java 17 支持变化，需要回归 Hive ACID、Ranger 插件、Iceberg 1.6.1 三者兼容性；同时 Spark 3.5 对 Hive 3.1.3 metastore 仍兼容，可行但需测试。
- **Flink 1.16.2 → 1.20.3**：跨度最大（4 个 minor），API 与 connector 版本需整体上调，属于"重打包"而非"改版本号"。
- **Kafka 2.8.2 → 3.2.0**：跨大版本，ZK 模式的 ACL/版本兼容要验证；若走 KRaft，则需求中的 ZooKeeper 3.8.4 就只剩其他组件在用。

### 5.3 版本时间线不自洽

Bigtop 3.3.0 于 2024-07 GA，而需求中的 `Elasticsearch 8.19.5`、`Spark 3.5.5`、`Flink 1.20.3` 均在 2025 年才发布。这说明清单是"平台目标态"而非"某个 Bigtop 版本的抄录"，**不可能由单一 Bigtop 发行版全量覆盖**，必须以"Bigtop 基线 + 版本替换 + 外部组件"的混合栈落地。

### 5.4 非 Bigtop 组件的三条落地路径

| 路径 | 适用组件 | 说明 |
| --- | --- | --- |
| A. 自建 spec + Ambari service（与 Bigtop 同构） | JuiceFS、Nebula、Milvus、Iceberg | 需在 `bigtop.bom` 增组件、写 spec、补 Ambari service 目录；Iceberg 更建议走 jar 注入（`spark.sql.extensions`）而非打包 |
| B. 独立集群 / Helm / Compose，Ambari 仅登记 | TiDB/TiKV、Doris、Etcd、MinIO、Elasticsearch、Seata | 版本节奏与 Bigtop 解耦，升级互不影响 |
| C. 不纳入大数据栈 | OnlyOffice、SandBox（若为办公/沙箱类） | 属于平台门户/办公能力，塞进 Bigtop 只会增加维护面 |

### 5.5 安全两件套的真实归属

`Kerberos 1.19.2` 是 Ubuntu 22.04 的 krb5 版本，`OpenLDAP 2.4.57` 是 Debian 11 的 slapd 版本——**两者来自不同发行版基线**。Bigtop 不打包这两个组件，Ambari 的 KERBEROS 服务只是调用系统 krb5 建 KDC。因此：

- 基线选 Ubuntu 22.04：Kerberos 天然 1.19.2 ✅，但 OpenLDAP 是 2.5.x ❌；
- 基线选 Debian 11：OpenLDAP 2.4.57 ✅，但 Kerberos 是 1.18.3 ❌；
- 二者不可兼得，必须明确优先级，或对 OpenLDAP 采用源码编译/第三方源。

## 6. 建议方案

| 方案 | 做法 | 满足度 | 风险 |
| --- | --- | --- | --- |
| **A（推荐）** | 保留 Bigtop 3.3.0 底座，4 项 ✅ 不动；ZooKeeper/Kafka 直接改版本号重打包；Spark/Flink 从 3.5.x、1.20.x 重打包；12 项非 Bigtop 组件按 5.4 分三条路径落地 | ✅4 + ⚠️4 可收敛 + ❌12 独立解决 | 需维护 fork 的 BOM 与 Ambari service，Spark/Flink 需回归 |
| B | 整体切 Bigtop 3.6.0 | ZooKeeper/Spark/Kafka 满足，Hadoop/Hive/Ranger 偏离，Flink 仍差 1.20.3 | Hive 4.0.1 回归成本高，Ambari stack 需重建 |
| C | 需求侧重新定版，按 Bigtop 3.3.0 现有版本对齐 | 无需改造 | 需产品侧让步，Spark/Flink/Kafka 版本回退 |

若目标是"尽量贴近需求且改动可控"，选 A；若目标是"少维护 fork"，选 C 并只对 12 项外部组件做独立交付。

## 7. 待确认事项

1. **`SandBox 1.0.0` 指什么**：Bigtop/Ambari 均无同名服务，也无对应的 Apache 项目版本号；需确认是平台自研沙箱、Doris 相关组件还是笔误。
2. **Hive 3.1.3 是否硬约束**：若是，方案 B 直接出局；若可放宽到 4.0.1，则 3.6.0 值得重新评估。
3. **Elasticsearch 8.19.5 的许可与 JDK**：8.x 为 Elastic License/SSPL，且需 JDK 17 运行时，与 Bigtop 默认 JDK 8 栈并存需单独规划。
4. **MinIO `20210422` 是否必须**：该版本已停止维护，建议重定为当前 RELEASE 版本。
5. **Kerberos / OpenLDAP 基线发行版取舍**：见 5.5，二者无法在同一发行版原生满足。

## 8. 参考

- [Bigtop 3.3.0 Release（BOM 与发布说明）](https://cwiki.apache.org/confluence/spaces/BIGTOP/pages/311626799/Bigtop+3.3.0+Release)
- [`rel/3.3.0` bigtop.bom](https://raw.githubusercontent.com/apache/bigtop/rel/3.3.0/bigtop.bom)
- [`rel/3.6.0` bigtop.bom](https://raw.githubusercontent.com/apache/bigtop/rel/3.6.0/bigtop.bom)
- 本地相关分析：[analysis/new-version-3.1.0-3.6.0.md](../analysis/new-version-3.1.0-3.6.0.md)

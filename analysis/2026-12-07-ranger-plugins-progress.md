# Ranger 插件启用进展（community330_latest）

日期：2026-12-07

## 已完成

| 项 | 状态 |
| --- | --- |
| 插件兼容包 ranger_3_3_0-{hdfs,hive,hbase,yarn}-plugin（Ranger 2.8.0 jar，3.3.0 路径） | 已构建，3 台节点已安装 |
| Ranger 管理口令 | 改为 Ranger12345（API 更新 x_portal_user），与 ranger-env 一致 |
| HDFS 插件 | **已启用并生效**：/etc/hadoop/conf/ranger-hdfs-{security,audit}.xml、/etc/ranger/community330_latest_hadoop/policycache，Ranger 里已建 repository community330_latest_hadoop |
| 集群恢复 | HDFS/HIVE/HBASE/YARN/ZOOKEEPER 组件均 STARTED，告警 0 |

## 未完成 / 已回退

| 服务 | 结果 | 原因 |
| --- | --- | --- |
| HIVE | 已回退（hive_security_authorization=sql-std） | 启用 ranger 后 HIVE_METASTORE 启动触发 `schemaTool doInit` 失败（Schema script failed），Hive DB 配置被覆盖过；已按原始配置恢复（Existing PostgreSQL Database + sql-std） |
| YARN | 已回退（ranger-yarn-plugin-enabled=No） | 启动卡在 TIMELINE_READER（HBase-backed TimelineSchemaCreator 300s 超时），当时 HBASE 处于停止状态；HBASE 恢复后 YARN 已能启动 |
| HBASE | 已回退（ranger-hbase-plugin-enabled=No） | 尚未验证启用后的启动（先保证服务可用） |

## 关键经验（下次继续）

1. 开关位置与直觉不同：HDFS/HBASE/YARN 读的是各自 `ranger-<svc>-plugin-properties/ranger-<svc>-plugin-enabled`，HIVE 读的是 `hive-env/hive_security_authorization=ranger`。
2. 配置里 `{{policymgr_mgr_url}}` / `{{repo_name}}` 宏不会自动解析（我们是手工推送配置），必须把 `ranger-<svc>-security` 的 `policy.rest.url`、`service.name`、`policy.cache.dir` 写成具体值。
3. 每次整份覆盖某 config type 时，务必带齐原有键（例如 `hive_security_authorization` 缺失会让 params 直接报错；`hive_database` 被重置会触发 schema 初始化）。
4. 插件仓库（Ranger service）由 HDFS 启动脚本自动创建，前提是 `ranger-env` 的 `ranger_admin_username/password` 与 Ranger 实际口令一致，且口令满足 >=8 位含字母数字。
5. 重启服务前先确认依赖服务在跑：YARN 的 TimelineReader 依赖 HBase，HBase 停止会导致 YARN 启动卡 5 分钟。

## 下一步

1. 恢复 HIVE：单独验证 `hive_security_authorization=ranger` 时的 metastore 启动（需要先确认 Hive schema 是否被破坏，必要时重新 `schematool -initSchema`）。
2. 启用 HBASE 插件并重启 HBASE。
3. 在 HBASE 正常后再启用 YARN 插件并重启 YARN。
4. 结束后检查 Ambari 服务状态（RANGER/YARN/ZOOKEEPER 目前显示 UNKNOWN，组件实际都是 STARTED，属于状态簿记问题）。

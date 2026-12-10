# [Ambari] BIGTOP Stack heap 参数缺少 JVM 单位，导致 NameNode/DataNode 无法启动

## JIRA 字段

| 字段 | 内容 |
| --- | --- |
| 项目 | Ambari |
| 类型 | Bug |
| 优先级 | Critical |
| 影响版本 | 3.1.0、trunk |
| 组件 | stacks/BIGTOP、ambari-web |
| 标签 | bigtop, hdfs, hbase, heap, startup, configuration |
| 关联 | AMBARI-4933、AMBARI-15068 |

## 问题描述

Ambari 3.1.0 + BIGTOP 3.2.0/3.6.0 中，通过新版 UI 将 NameNode Java heap 设置为 6 GB 后，Ambari 保存为：

```text
hadoop-env/namenode_heapsize = 6144
```

BIGTOP 的 `hadoop-env.xml` 模板直接拼接：

```text
export HADOOP_NAMENODE_INIT_HEAPSIZE="-Xms{{namenode_heapsize}}"
-Xms{{namenode_heapsize}} -Xmx{{namenode_heapsize}}
```

最终生成：

```bash
-Xms6144 -Xmx6144
```

JVM 将 `6144` 按字节解释，NameNode 启动报：

```text
Error occurred during initialization of VM
Too small maximum heap
```

DataNode、HBase Master/RegionServer 的 heap 属性存在同样风险。

## 复现步骤

1. 部署 Ambari 3.1.0 + BIGTOP 3.2.0/3.6.0。
2. 打开 HDFS > Configs > Settings。
3. 将 NameNode Java heap size 改为 6 GB。
4. 保存并重启 HDFS。
5. 检查：

```bash
tail -20 /var/log/hadoop/hdfs/hadoop-hdfs-namenode-*.out
grep -n 'Xms\|Xmx' /etc/hadoop/conf/hadoop-env.sh
```

实际结果：生成 `-Xms6144 -Xmx6144`，NameNode 启动失败。  
将配置改为 `6144m` 后恢复正常。

## 根因

1. **Stack 模板缺少单位**：模板直接拼接 MB 整数，没有补 `m`。
2. **新旧 UI 行为不一致**：新版 `addM()` 有 `typeof value === "string"` 限制，数字值绕过单位转换；经典 UI 会补 `m`。
3. **REST 配置更新没有归一化**：直接 `PUT /clusters/...` 原样落库，不经过 Blueprint 的 `UnitUpdater`。
4. **Blueprint 仅部分覆盖**：`UnitUpdater` 只在 Blueprint 创建集群时，对 `UnitValidatedProperty.ALL` 中列出的属性补单位；保存 Blueprint 或直接改配置不生效。
5. **Stack 默认值不可靠**：BIGTOP 默认 `1024` 也可能被当成 1024 字节，与 HDP 2.3 的 AMBARI-15068 同类。

## 解决方案

### P0：修复 Stack 模板（根因）

修改：

```text
ambari-server/src/main/resources/stacks/BIGTOP/3.2.0/services/HDFS/configuration/hadoop-env.xml
ambari-server/src/main/resources/stacks/BIGTOP/3.6.0/services/HDFS/configuration/hadoop-env.xml
ambari-server/src/main/resources/stacks/BIGTOP/3.2.0/services/HBASE/configuration/hbase-env.xml
```

HDFS：

```diff
- HADOOP_NAMENODE_INIT_HEAPSIZE="-Xms{{namenode_heapsize}}"
+ HADOOP_NAMENODE_INIT_HEAPSIZE="-Xms{{namenode_heapsize}}m"

- -Xms{{namenode_heapsize}} -Xmx{{namenode_heapsize}}
+ -Xms{{namenode_heapsize}}m -Xmx{{namenode_heapsize}}m

- ${HADOOP_NAMENODE_INIT_HEAPSIZE} -Xmx{{namenode_heapsize}}
+ ${HADOOP_NAMENODE_INIT_HEAPSIZE} -Xmx{{namenode_heapsize}}m

- -Xmx{{dtnode_heapsize}}
+ -Xmx{{dtnode_heapsize}}m
```

HBase：

```diff
- -Xmx{{master_heapsize}}
+ -Xmx{{master_heapsize}}m

- -Xms{{regionserver_heapsize}} -Xmx{{regionserver_heapsize}}
+ -Xms{{regionserver_heapsize}}m -Xmx{{regionserver_heapsize}}m
```

同时把所有 heap 配置统一为整数 MB，避免模板补 `m` 后出现 `6144mm`：

```text
namenode_heapsize = 6144
dtnode_heapsize = 1024
hbase_master_heapsize = 4096
hbase_regionserver_heapsize = 4096
```

### P1：统一入口行为

- **REST**：在 `ConfigurationResourceProvider` / 配置更新入口做单位校验或归一化，禁止裸数字直接落库。
- **新版 UI**：`addM()` 支持 `string | number`，数字也补 `m`。
- **Blueprint**：保留 `UnitUpdater` 兼容旧 Blueprint，并补齐 Bigtop 的属性清单。
- **Stack 默认值**：默认值直接使用 `1024m`/`4096m`，避免新装集群就踩坑。

### P2：回归测试

```bash
# 生成文件中不允许出现裸 -Xmx数字
grep -E 'Xmx[0-9]+([^m]|$)' /etc/hadoop/conf/hadoop-env.sh && exit 1
```

验收：

- UI 设置 6 GB 后生成 `-Xmx6144m`；
- REST/Blueprint 写入 `6144` 也能正常启动；
- NameNode HA 一 active 一 standby；
- DataNode、HBase 同样通过；
- 已存在的 `6144m` 不会变成 `6144mm`。

## 临时规避

- 通过 REST/API 写入 `6144m` 或 `6g`；
- Stack 模板修复前不要使用新版 UI 的 heap 滑块；
- 已故障集群改回 `6144m` 并重启 HDFS。

## 参考

- AMBARI-4933: Some default stack configuration values need to have “m” appended to them
- AMBARI-15068: [HDP 2.3] hadoop-env advance config has Java Heap size bug
- `UnitUpdater` / `UnitValidatedProperty` / `BlueprintConfigurationProcessor`
- BIGTOP 3.2.0/3.6.0 `hadoop-env.xml`、`hbase-env.xml`

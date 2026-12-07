# 2026-12-07 目标机实测：用 `verify-rpms` 验证编译产物

## 环境

| 项 | 值 |
| --- | --- |
| 主机 | `fireflyer@192.168.100.103`（Ubuntu 22.04，x86_64） |
| docker | 27.5.1，可用；根分区 **98%（剩 21G）** |
| 外网 | 不可用：LAN 代理 `192.168.100.107:7890` 与直连镜像源均超时 |
| 待测 rpm | `out310/` 15 个 Ambari + `DROP_DIR` 31 个 Bigtop（bigtop-utils / select / groovy / jsvc / zookeeper / hadoop） |
| 基线镜像 | `ambari310-rpm-builder:el8`（自带 JDK、python3.9；**缺** postgresql-server / initscripts / nc / psmisc） |

## 方法

```bash
# 目标机
cd ~/redoop-test/scripts/test
PYTHONPATH=. python3 -m ambari_test verify-rpms \
  --repo /opt/ci-cache/redoop-test/rpms \
  --base-image ambari310-rpm-builder:el8
```

容器内先尝试 `dnf install /rpms/bigtop/*.rpm`；离线缺系统包时**自动降级**为
`rpm -ivh --nodeps`，并在报告里标 `degraded_deps=true`，不把「绕过依赖」算作「完整安装」。

## 结果（76.5 秒，44 个包安装成功）

| 检查 | 结果 | 输出 |
| --- | --- | --- |
| `ambari-server.version` | ✅ PASS | `3.1.0.0-SNAPSHOT` |
| `ambari.stack.bigtop360` | ✅ PASS | `stacks/BIGTOP/3.6.0` 存在（含 `metainfo.xml`/`services`） |
| `zookeeper.version` | ✅ PASS | `Apache ZooKeeper, version 3.8.4 2026-12-06 02:20 UTC` |
| `hadoop.version` | ❌ FAIL | `ClassNotFoundException: org.apache.hadoop.util.VersionInfo` |
| `hdfs.binary` | ❌ FAIL | 同上 |
| `yarn.binary` | ❌ FAIL | 同上 |
| `hdfs.format`（原生冒烟） | ✅ PASS | `format=OK` |
| `hdfs.put-get`（原生冒烟） | ✅ PASS | `cat=redoop-e2e` |
| `hdfs.listing`（原生冒烟） | ✅ PASS | `-rw-r--r-- 1 root supergroup 11 ... /redoop-test/probe.txt` |

ZooKeeper 通过、Hadoop 失败，说明**工具链本身没有误报**：失败来自 Bigtop rpm 的布局。

### 关键补充：jar 是好的，坏的是启动脚本

用显式 classpath 绕过 launcher（`--hdfs-smoke`，743 个 jar）后，HDFS **完整跑通**：

```text
===REDOOP-HDFS=== jars=743
===REDOOP-HDFS=== format=OK
===REDOOP-HDFS=== cat=redoop-e2e
===REDOOP-HDFS=== ls=-rw-r--r--   1 root supergroup   11 ... /redoop-test/probe.txt
```

即：format → 起 NameNode/DataNode → put → cat → ls 全部成功。
因此缺陷范围可收窄为「launcher 的 classpath 布局假设」，**不是编译产物损坏**。

## 缺陷 1：Hadoop 启动脚本与 jar 布局不匹配（确认）

证据：

```text
# jar 平铺
$ ls /usr/bigtop/3.6.0/usr/lib/hadoop/ | head
bin  client  etc  hadoop-common-3.4.3.jar  hadoop-common.jar ...

# 启动脚本按上游 share/hadoop 布局取 classpath
$ grep -nE "share/hadoop" .../libexec/hadoop-functions.sh | head
590: HADOOP_COMMON_DIR=${HADOOP_COMMON_DIR:-"share/hadoop/common"}
593: HDFS_DIR=${HDFS_DIR:-"share/hadoop/hdfs"}
595: YARN_DIR=${YARN_DIR:-"share/hadoop/yarn"}
```

而 `/usr/bigtop/3.6.0/usr/lib/hadoop/share/` 不存在，因此 classpath 为空。

补充证据：直接指定 jar 目录时类能被加载，只是缺 `lib/` 下的 slf4j：

```text
$ java -cp "/usr/bigtop/3.6.0/usr/lib/hadoop/*" org.apache.hadoop.util.VersionInfo
Exception in thread "main" java.lang.NoClassDefFoundError: org/slf4j/LoggerFactory
```

即：jar 本身是好的，坏的是「布局 + 启动脚本假设」这一对。

修复方向（二选一）：

- 打包侧：把 jar 安装到 `${prefix}/usr/lib/hadoop/share/hadoop/{common,hdfs,yarn}`（对齐上游 launcher）；
- 启动侧：在 `bigtop-packages` 里给 launcher 注入 `HADOOP_COMMON_DIR=.` 等环境变量，或安装 `libexec/hadoop-layout.sh` 覆盖默认值。

## 缺陷 2：组件目录少一层，与 Ambari stack 引用不一致（高度可疑）

```text
$ ls /usr/bigtop/3.6.0/
etc  usr  var          # 没有 hadoop/、zookeeper/
```

Ambari BIGTOP/3.6.0 stack 里的引用：

```text
HIVE/package/scripts/hive_service.py:78   hadoop_home = format("{stack_root}/{version}/hadoop")
HIVE/package/scripts/params.py:138        zk_home = format("{stack_root}/{version}/usr/lib/zookeeper")
```

`usr/lib/zookeeper` 这一支与我们的布局一致（ZooKeeper 检查也通过），
但 `{stack_root}/{version}/hadoop` 这一支指向不存在的目录。
影响：Ambari 启动 HDFS / Hive 时若走该分支，`HADOOP_HOME` 会指向空目录。

未验证部分：需要真正跑一次 Ambari 集群安装才能确认是「必然失败」还是「有分支兜底」。

## 未完成的集群级验证，以及阻塞点

`ambari-test up`（建集群 + 组件功能检查）**没有执行**，阻塞原因均可复现：

| 阻塞 | 证据 |
| --- | --- |
| 系统依赖装不上 | `dnf` 报 `nothing provides /sbin/service needed by hadoop_3_6_0`、`nc`、`psmisc`；主机无外网 |
| Ambari 需要数据库 | `ambari-server` Requires `postgresql-server`，基线镜像没有该包 |
| 磁盘不足 | 根分区 21G，三节点 + 镜像层不够跑完整集群 |

## 复现命令

```bash
# 1) 组暂存仓库（硬链接，不占空间）
R=/opt/ci-cache/redoop-test/rpms; mkdir -p "$R/ambari" "$R/bigtop"
ln -f ~/work/ambari-env-build/out310/*.rpm "$R/ambari/"
ln -f /opt/ci-cache/artifacts/bigtop360/{bigtop-utils,bigtop-select,bigtop-groovy,bigtop-jsvc,zookeeper_3_6_0,hadoop_3_6_0}*.rpm "$R/bigtop/"

# 2) 跑离线验证
cd ~/redoop-test/scripts/test
PYTHONPATH=. python3 -m ambari_test verify-rpms --repo "$R" --base-image ambari310-rpm-builder:el8

# 3) 保留容器排查
PYTHONPATH=. python3 -m ambari_test verify-rpms --repo "$R" --base-image ambari310-rpm-builder:el8 --keep
```

## 追加：离线 payload 已就位（2026-12-07 01:10）

`/opt/ci-cache/redoop-test/base-rpms/` 已放入 4 个 el8 包（从 Rocky 8 镜像抓取，1.6MB）：

```text
initscripts-10.00.19-1.el8_10.x86_64.rpm      # /sbin/service
iproute-6.2.0-6.el8_10.x86_64.rpm             # ip
nmap-ncat-7.92-2.el8_10.x86_64.rpm            # nc
psmisc-23.1-5.el8.x86_64.rpm                  # killall/pstree
```

工具链已支持 `--offline --base-rpms`（提交 `0f3fab2`），但这轮**没有继续跑 `up`**，原因是有两个
新发现的硬阻塞：

1. **Ambari 的 Python 依赖不能绕过**：直接用 `rpm -ivh --nodeps` 装 `ambari-server` 后，
   `ambari-server setup --help` 直接抛
   `ModuleNotFoundError: No module named 'ambari_pyaes'`。
   说明 `--nodeps` 只能验证包落盘，不能证明服务端可运行；集群测试必须让 dnf 正常解析
   Ambari 的 Python 依赖（也就需要可用的 yum 源）。
2. **launcher 缺陷会先挡住 HDFS**：即使集群建起来，`hadoop version` 仍然失败（缺陷 1），
   Ambari 启动 HDFS 时同样会踩到。必须先修打包布局，否则 `up` 不可能通过。

结论：`up` 的前提不是磁盘、也不只是 4 个系统包，而是「可解析依赖的 yum 源」+「修复 launcher 布局」。

## 修复进展（2026-12-07 01:30）

### C：已提交到 fork

| 项 | 值 |
| --- | --- |
| 仓库 | `itongxiaojun/bigtop` |
| 分支 | `bigtop-3.6.0` |
| 提交 | `3d18357` `hadoop: honour parent_dir in hadoop-layout.sh and wrapper LIBEXEC_DIR` |
| 改动 | `bigtop-packages/src/common/hadoop/install_hadoop.sh`（+17 / −4） |

改动内容：

1. 安装 `hadoop-layout.sh` 后，按构建时的 `--hadoop-dir/--hdfs-dir/--mapreduce-dir/--yarn-dir`
   重写 `HADOOP_*_HOME` 默认值；`parent_dir` 为空时取值不变，行为向后兼容。
2. 生成 wrapper 时去掉多余的前导斜杠：`HADOOP_LIBEXEC_DIR=/$HADOOP_DIR/libexec`
   → `${HADOOP_DIR}/libexec`（4 处）。

验证方式（在已安装 rpm 的容器里应用同样的 sed，不设任何环境变量）：

```text
修前: Error: Could not find or load main class org.apache.hadoop.util.VersionInfo
修后: Hadoop 3.4.3
      Source code repository https://github.com/itongxiaojun/bigtop.git -r 37f11d4
      hdfs version → Hadoop 3.4.3
```

### A：重编进行中

| 项 | 值 |
| --- | --- |
| 源码 | `/opt/ci-cache/src/bigtop`（已 `git apply` 同一补丁） |
| 容器 | `redoop-hadoop-rebuild` |
| 日志 | `/opt/ci-cache/hadoop-rebuild-20261207-0130.log` |
| 参数 | `gradle --no-daemon -PparentDir=/usr/bigtop -PpkgSuffix -Dbuildwithdeps=false hadoop-rpm` |
| 依赖 | 源码包来自本地 Nexus `apache-archive`；m2 用 `/opt/ci-cache/m2/repository`（5.0G 缓存） |
| 当前进度 | `hadoop-hdfs` 编译中，`Tests are skipped`，无网络错误 |

构建完成后待办：产物投放到 `/opt/ci-cache/artifacts/bigtop360`，再用
`verify-rpms --hdfs-smoke` 回归，确认「不设环境变量也能 `hadoop version` / `hdfs version`」。

## A 完成：修复已通过重编产物验证（2026-12-07 12:31）

### 构建

| 项 | 值 |
| --- | --- |
| Jenkins | `Bigtop-3.6.0-hadoop #7` |
| 结果 | **SUCCESS**，59m54s |
| 产物 | 33 个 rpm，投放 `/opt/ci-cache/artifacts/bigtop360`（hadoop 主包 12:14 更新） |

期间三次失败与修复（均为构建环境/打包差异，与 launcher 补丁无关）：

| 构建 | 失败点 | 根因 | 处理 |
| --- | --- | --- | --- |
| #3 | 5m9s native | 工作区残留旧 SRPM，spec 仍指 `/opt/gtest` | 清 `WORKSPACE/build` |
| #4 | 5m8s native | `SOURCE_CACHE/build` 里的旧树被 tar 进工作区 | 清 `SOURCE_CACHE/build` + `WORKSPACE/build` |
| #5 | 60m43s `%install` | 去掉 `-Pyarn-ui` 后 `yarn/webapps` 不存在 | 构建脚本内建空目录 |
| #6 | 10s spec 解析 | 在 `%install` 插裸行触发 `%package debuginfo` 冲突 | 改为不动 spec |

### 产物验证（不设任何环境变量）

```text
$ grep HADOOP_COMMON_HOME .../hadoop-layout.sh
export HADOOP_COMMON_HOME=${HADOOP_COMMON_HOME:-"/usr/bigtop/3.6.0/usr/lib/hadoop"}
export HADOOP_HDFS_HOME=${HADOOP_HDFS_HOME:-"/usr/bigtop/3.6.0/usr/lib/hadoop-hdfs"}
export HADOOP_YARN_HOME=${HADOOP_YARN_HOME:-"/usr/bigtop/3.6.0/usr/lib/hadoop-yarn"}

$ hadoop version  → Hadoop 3.4.3
$ hdfs version    → Hadoop 3.4.3
$ yarn version    → Hadoop 3.4.3
```

`verify-rpms --hdfs-smoke` 全绿：

| 检查 | 修前 | 修后 |
| --- | --- | --- |
| ambari-server.version | PASS | PASS |
| ambari.stack.bigtop360 | PASS | PASS |
| hadoop.version | **FAIL** ClassNotFoundException | **PASS** Hadoop 3.4.3 |
| hdfs.binary | **FAIL** 同上 | **PASS** |
| yarn.binary | **FAIL** 同上 | **PASS** |
| zookeeper.version | PASS | PASS |
| hdfs.format | PASS（绕过 launcher） | PASS |
| hdfs.put-get | PASS | PASS（`redoop-e2e`） |
| hdfs.listing | PASS | PASS（11 字节） |

### 构建机上的三处临时补丁（不属于 fork 提交，勿上游）

1. `hadoop.spec` `%prep`：googletest URL 重定向到 `file:///bigtop/dl/googletest-1.10.0.zip`（无外网）
2. `do-component-build`：去掉 `-Pyarn-ui`（yarn registry 不可达）
3. `do-component-build`：mvn 后 `mkdir` 空 `yarn/webapps`、`hdfs/webapps`（补齐上一条的副作用）
   另加 `-Dmaven.javadoc.skip=true` 缩短构建

备份文件：`do-component-build.orig-yarnui`、`hadoop.spec.orig-nogtest`。

# patch3_6_0：Bigtop 3.6.0 打包修复补丁

本目录的补丁用于**源码树里还没有对应修复**的场景（例如直接用 `apache/bigtop` 的
`rel/3.6.0` 编包，或用旧缓存的 fork 分支）。修复本身已提交到 fork，正常情况下不需要
再打补丁——`scripts/util/apply_patch.sh` 会先做 `git apply --reverse --check` 判定，已应用
则自动跳过（幂等）。

## patch0-HADOOP-PARENT-DIR-LAYOUT.diff

**问题**：`bigtop-packages/src/common/hadoop/hadoop-layout.sh` 把
`HADOOP_COMMON_HOME` / `HDFS_HOME` / `MAPRED_HOME` / `YARN_HOME` 的默认值写死成
`/usr/lib/hadoop*`、`/etc/hadoop/conf`。用 `-PparentDir=/usr/bigtop` 编包后，
`hadoop-layout.sh` 仍指向 `/usr/lib/...`，launcher 拼出的 classpath 为空：

```text
$ /usr/bigtop/3.6.0/usr/bin/hadoop version
Error: Could not find or load main class org.apache.hadoop.util.VersionInfo
```

同一批 rpm，只要按前缀显式导出 `HADOOP_*_HOME` 就恢复正常，说明 jar 与依赖都没问题，
缺陷在默认路径不跟随 `parent_dir`。

**修复**：安装 `hadoop-layout.sh` 时，用构建期已有的
`--hadoop-dir/--hdfs-dir/--mapreduce-dir/--yarn-dir` 重写默认值；
`parent_dir` 为空时取值与原来完全一致，对默认安装零行为变化。
顺带去掉 wrapper 里 `HADOOP_LIBEXEC_DIR=/$HADOOP_DIR/libexec` 的前导斜杠
（绝对路径会产出 `//usr/...`），共 4 处。

**验证**（Rocky 8.10，rpm 由 `-PparentDir=/usr/bigtop` 编出）：

| 项 | 修前 | 修后 |
| --- | --- | --- |
| `hadoop version` | `ClassNotFoundException` | `Hadoop 3.4.3` |
| `hdfs version` | 同上 | `Hadoop 3.4.3` |
| `yarn version` | 同上 | `Hadoop 3.4.3` |
| `hadoop-layout.sh` 内容 | `/usr/lib/hadoop` | `/usr/bigtop/3.6.0/usr/lib/hadoop` |

**应用**：

```bash
./scripts/util/apply_patch.sh <bigtop 源码目录> \
  "$PWD/scripts/build/bigtop3/common/patch3_6_0/patch0-HADOOP-PARENT-DIR-LAYOUT.diff"
```

或手工：`git -C <源码目录> apply -p1 <补丁>`。

**回退**：`git -C <源码目录> apply -R -p1 <补丁>`。

**上游状态**：已提交到 `itongxiaojun/bigtop` 的 `bigtop-3.6.0` 分支（`3d18357`），
待提交 `apache/bigtop`。

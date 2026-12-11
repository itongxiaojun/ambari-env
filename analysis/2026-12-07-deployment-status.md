# Ambari 部署状态总览（2026-12-07）

主机：`fireflyer@192.168.100.103`（fireflyer-0003，80C / 125GiB / 938G 盘，Docker 29.7.2，live-restore=false）
Jenkins：<http://192.168.100.103:8089>

## 1. 当前在跑的两套集群

| 集群 | 端口 / 入口 | Ambari 包来自 | Bigtop stack | 状态 |
| --- | --- | --- | --- | --- |
| `community330_latest` | <http://192.168.100.103:28082/latest/> | **`Ambari-3.1.0-rpm` #6**（最新，SUCCESS） | 3.3.0（镜像自带） | 8 服务 STARTED，3 主机 HEALTHY |
| `community_cluster` | <http://192.168.100.103:28080/latest/> | `Ambari-3.1.0-rpm` #5 | 3.3.0（镜像自带） | 同上（上一轮验证用，可销毁） |

登录：`admin` / `admin`；每个集群 3 节点 × 8GiB 内存上限，privileged。

已销毁：`community360_cluster`（28081，build #5 + **Bigtop 3.6.0** 实验，卡在 Ambari 建集群，见 §7.1）。

## 2. Jenkins 构建

| Job | 构建 | 结果 | 耗时 | 产物 |
| --- | --- | --- | --- | --- |
| `Ambari-3.1.0-rpm` | #6 | SUCCESS | 15m58s | 15 个 rpm（含 ambari-server/agent） |
| `Ambari-Metrics-3.1.0-rpm` | #1 | SUCCESS | 5h02m | `ambari-metrics-3.1.0.0-1.x86_64.rpm` |

> `Ambari-3.1.0-rpm` 的健康度显示 "3 out of the last 5 builds failed"（#2/#3/#4 是 12-07 之前的 yarn 网络失败），#5 修好后 #6 复现成功。

## 3. 三次部署对照

| 部署 | 目录 | 镜像 | Ambari 包 | stack | 结果 | 耗时 |
| --- | --- | --- | --- | --- | --- | --- |
| #1 community_cluster | `/opt/ambari-community/run1` | community `@sha256:997c8088…` | build #5 | BIGTOP 3.3.0 | 成功 | 11m36s |
| #2 community360_cluster | `/opt/ambari-community/run360` | bigtop360 `@sha256:9f20c609…` | build #5 | BIGTOP 3.6.0 | **失败**（已销毁） | — |
| #3 community330_latest | `/opt/ambari-community/run330` | community `@sha256:997c8088…` | **build #6** | BIGTOP 3.3.0 | 成功 | 11m25s |

#3 的阶段耗时（#1 基本一致）：

| 阶段 | 耗时 |
| --- | --- |
| docker_environment / compose / discover / controller / workers / known_hosts | ~7s |
| render_artifacts + setup_repository | ~3.6s |
| prepare_nodes | 31s |
| install_ambari | 89s |
| configure_ambari | 11s |
| **apply_blueprint**（Ambari 装/起 53 个组件） | **8m49s** |
| post_install | 12s |

## 4. 安装的包与来源（#3，与 #1 同名不同构建）

```text
ambari-server  3.1.0.0-SNAPSHOT  built=e641fc980b0b  2026-12-07 08:04:53Z   ← Ambari-3.1.0-rpm #6
ambari-agent   3.1.0.0-SNAPSHOT  built=e641fc980b0b  2026-12-07 08:10:28Z
ambari-metrics 3.1.0.0-1         built=d5ba10f6c725  2026-12-06 07:01:39Z   ← Ambari-Metrics #1
```

来源全部是本地仓库（不是镜像自带的官方 repack 包）：

```text
tx 5  Install ambari-server-3.1.0.0-SNAPSHOT.x86_64  @ambari_auto_deploy
tx 6  Install ambari-agent-3.1.0.0-SNAPSHOT.x86_64   @ambari_auto_deploy
tx 12 Install ambari-metrics-3.1.0.0-1.x86_64        @ambari_auto_deploy
```

控制器 `/etc/yum.repos.d/ambari_auto_deploy.repo`：

```ini
[ambari_auto_deploy]
baseurl = file:///opt/ambari/development-packages   # = 宿主 RPM 目录，priority=1
priority = 1
```

## 5. 服务与健康（两套集群一致）

| 服务 | 状态 |
| --- | --- |
| HDFS / YARN / HIVE / HBASE / ZOOKEEPER / MAPREDUCE2 / VICTORIAMETRICS | STARTED |
| TEZ | INSTALLED（纯客户端组件） |

- 主机：3 / 3 HEALTHY，UNHEALTHY 0，host 级 ALERT 0
- HDFS：双 NameNode，安全模式 OFF
- Metrics：VictoriaMetrics provider 运行中（二进制来自我们的 `ambari-metrics` 包）
- 告警：79 条中 74 OK，非 OK 的 5 条全是**环境类**，不是部署失败：
  - CRITICAL `datanode_storage` ×2、`datanode_storage_percent`、`ambari_agent_disk_usage` —— 宿主 `/usr` 已用 **80.8%**（938G 盘用了 758G），DataNode 84% 占用；
  - WARNING `ambari_server_component_version` —— 我们的包版本是 `3.1.0.0-SNAPSHOT`，告警认为与预期版本字符串不一致。

## 6. 镜像与磁盘资产

| 资产 | 说明 | 大小 |
| --- | --- | --- |
| `jialiangcai/ambari-community:3.1-amd64`（`@sha256:997c8088…`） | Bigtop 3.3.0 运行镜像（经 LAN 代理取回后 docker load） | 9.98GB |
| `ambari-community-bigtop360:local`（`@sha256:9f20c609…`） | 派生镜像：Bigtop 3.6.0 包 + label 3.6.0 | 15.7GB |
| `/opt/ambari-community/image.tar` | 上述社区镜像的 docker-archive | 4.1G |
| `/opt/ambari-community/blobs/` | 镜像层缓存（registry API 下载） | 4.1G |
| `/opt/ambari-community/img360/` | 3.6.0 派生镜像构建上下文（51 个 rpm） | 1.1G |
| `/opt/ambari-community/rpms/` | build #5 + metrics（#1 集群用） | 613M |
| `/opt/ambari-community/rpms-latest/` | **build #6** + metrics（#3 集群用） | 613M |
| `/opt/ci-cache/artifacts/bigtop360/` | Bigtop 3.6.0 全组件产物 | 91 个 rpm |

磁盘：`/` 938G，已用 758G（86%），剩余 133G —— 主要被两个集群的容器层（各 ~10G）和上面的镜像/缓存占用。

## 7. 已知问题与待办

### 7.1 Bigtop 3.6.0 部署未打通（阻塞）

镜像与 stack 都做出来了（Ambari 已识别 `BIGTOP 3.6.0`、19 个服务、repo version 也注册成功），但集群创建阶段失败：

```text
AmbariException: Configuration with tag 'INITIAL' exists for 'yarn-env'
```

同一请求里 `yarn-env` 被创建两次；删集群重建三次均复现。另有两个上游缺陷已定位：

1. **fork 的 `stacks/BIGTOP/3.6.0/repos/repoinfo.xml` 只有 redhat9、缺 redhat8**（本次是临时打在 controller 上，永久修法要改 fork 并重编 `Ambari-3.1.0-rpm`）；
2. **自部署工具 `doctor.py` 的镜像契约校验没传 `stack_version`**（默认 3.3.0，已在派生镜像里补丁）。

下一步：fork 里补全 `BIGTOP/3.6.0/configuration/cluster-env.xml`（现有只有 `stack_packages` 一个 property），并排查 `yarn-env` 重复创建。详见 [2026-12-07-bigtop360-community-image.md](2026-12-07-bigtop360-community-image.md)。

### 7.2 其它

- 宿主磁盘 86%，DataNode 相关 CRITICAL 告警由此而来；清理镜像缓存后应回落。
- `ambari_server_component_version` WARNING：构建产物版本是 `3.1.0.0-SNAPSHOT`，如要消掉需要给 rpm 一个非 SNAPSHOT 的 release 或调整告警阈值。

## 8. 生命周期与清理

```bash
IMG=jialiangcai/ambari-community@sha256:997c8088659c0d81cbef153de9b9cc4e5eb5e2ced9ec14b9805ef07f63f3e1db
RUN=/opt/ambari-community/run330            # 或 run1

# 查看状态
docker run --rm --entrypoint /opt/ambari-deploy/.venv/bin/python \
  -v /var/run/docker.sock:/var/run/docker.sock -v "$RUN":"$RUN" -w "$RUN" "$IMG" \
  -m ambari_deploy.cli status --deployment-id community330-latest --state-dir "$RUN/.ambari-deploy"

# 销毁（run1 的 deployment-id 是 community-cluster）
docker run --rm --entrypoint /opt/ambari-deploy/.venv/bin/python \
  -v /var/run/docker.sock:/var/run/docker.sock -v "$RUN":"$RUN" -w "$RUN" "$IMG" \
  -m ambari_deploy.cli destroy --deployment-id community330-latest --state-dir "$RUN/.ambari-deploy"
```

可回收空间（按优先级）：`/opt/ambari-community/image.tar`（4.1G）、`blobs/`（4.1G）、`img360/`（1.1G）、旧集群 run1（~10G 容器层）、`rpms/`（613M）。合计可腾出 ~20G。

## 9. 相关文件

| 文件 | 内容 |
| --- | --- |
| [2026-12-07-ambari-310-rpm-ci-fix.md](2026-12-07-ambari-310-rpm-ci-fix.md) | Ambari-3.1.0-rpm 构建失败（yarn 网络）的修复记录 |
| [2026-12-07-ambari-rpm-install-test.md](2026-12-07-ambari-rpm-install-test.md) | 首次安装验证（build #5 + Bigtop 3.3.0） |
| [2026-12-07-bigtop360-community-image.md](2026-12-07-bigtop360-community-image.md) | Bigtop 3.6.0 运行镜像与 stack 打通记录 |
| [../scripts/test/ambari-community-smoke.sh](../scripts/test/ambari-community-smoke.sh) | 可复用的安装冒烟脚本 |
| [../scripts/test/bigtop360-image/Dockerfile](../scripts/test/bigtop360-image/Dockerfile) | 3.6.0 派生镜像 Dockerfile |

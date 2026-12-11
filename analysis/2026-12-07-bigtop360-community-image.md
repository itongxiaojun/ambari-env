# 2026-12-07 Bigtop 3.6.0 运行镜像 + BIGTOP/3.6.0 stack 打通记录

目标：把 `bigtop360-rpm-builder` 编出的 **Bigtop 3.6.0** rpm（/usr/bigtop/3.6.0 前缀那套）
灌进 `jialiangcai/ambari-community:3.1-amd64` 的 `/opt/ambari/packages`，并把 blueprint 的
stack 指到 **BIGTOP/3.6.0**，再用同一套自部署链路起集群。

## 1. 结果概览

| 步骤 | 状态 |
| --- | --- |
| 3.6.0 rpm 灌进镜像、重建 repodata / SHA256SUMS | 完成 |
| 镜像 label 改为 `stack-version=3.6.0`，`ambari-image-verify` 通过 | 完成（digest `ambari-community-bigtop360@sha256:9f20c609…`，7.2GB，54 个 rpm） |
| 部署配置带 `cluster.stack_version: 3.6.0`，preflight 通过 | 完成 |
| Ambari 识别 stack = BIGTOP 3.6.0（19 个服务，含 MAPREDUCE2 / VICTORIAMETRICS） | 完成 |
| install_ambari（装 Jenkins #5 的 ambari-server） | 完成 |
| configure_ambari（注册 BIGTOP 3.6.0 repository version） | 完成（修了 repoinfo 缺 redhat8，见 3.1） |
| apply_blueprint：创建集群 | **阻塞**：Ambari 侧 `Configuration with tag INITIAL exists for yarn-env`（见 4） |

## 2. 实现方式

### 2.1 派生镜像（可复现文件：`scripts/test/bigtop360-image/Dockerfile`）

```dockerfile
FROM jialiangcai/ambari-community:3.1-amd64
RUN rm -rf /opt/ambari/packages/{hadoop,hive,hbase,tez,zookeeper,bigtop-utils,bigtop-select,bigtop-groovy,bigtop-jsvc,repodata}
COPY packages/ /opt/ambari/packages/
RUN find /opt/ambari/packages -mindepth 2 -name "*.rpm" -exec mv {} /opt/ambari/packages/ \; ; \
    find /opt/ambari/packages -mindepth 1 -maxdepth 1 -type d -empty -delete || true; \
    createrepo_c -q --database /opt/ambari/packages; \
    cd /opt/ambari && find packages -type f -name "*.rpm" | sort | xargs sha256sum > SHA256SUMS; \
    sha256sum -c SHA256SUMS > /dev/null
LABEL org.apache.ambari-deploy.stack-version="3.6.0" ...
```

关键点：

1. **createrepo_c 0.17 没有递归索引**（`-r/--recursive` 已移除），而镜像 repo 的 baseurl 是
   `file:///opt/ambari/packages`、rpm 又按组件放在子目录，所以必须把 rpm 扁平化到根目录再建索引，
   否则 `dnf` 看不到任何 3.6.0 包。
2. **`/opt/ambari/SHA256SUMS` 必须重算**：preflight 的 `ambari-image-verify` 会 `sha256sum -c`。
3. 只换 `packages/` 不够，**镜像 label 也是契约**：`validate_runtime_image_labels` 要求
   `org.apache.ambari-deploy.stack-version` 与部署配置的 `stack_version` 一致。

灌进去的 3.6.0 组件（51 个 rpm，1.1GB）：

```text
hadoop_3_6_0-3.4.3     hive_3_6_0-4.0.1     hbase_3_6_0-2.6.5    tez_3_6_0-0.10.5
zookeeper_3_6_0-3.8.4  bigtop-utils/select 3.6.0  bigtop-groovy 3.0.25  bigtop-jsvc 1.4.0
```

镜像内 `dnf list available` 能列出 47 个 `*_3_6_0` 包；`ambari-image-verify` 退出码 0。

### 2.2 部署配置（`scripts/test/bigtop360-image/community360-deployment.yml`）

与 quickstart 生成的公开配置同构，只是多了 `cluster.stack_version: 3.6.0`（默认 3.3.0）：

```yaml
cluster: {name: community360_cluster, stack_version: 3.6.0}
services: [ambari, zookeeper, hdfs, yarn, hive, hbase, metrics]
repository: {directory: /opt/ambari-community/rpms}   # Jenkins #5 的 ambari-* + #1 的 metrics
provider:
  type: docker
  image: ambari-community-bigtop360@sha256:9f20c609…
  nodes: 3
  memory: 8g
  ports: {AMBARI_SERVER: 28081}
```

启动方式不变（同镜像、干净目录、`--rm` launcher）：

```bash
docker run --rm --name ambari-community-360 \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v $RUN:$RUN -v /opt/ambari-community/rpms:/opt/ambari-community/rpms:ro -w $RUN \
  -e AMBARI_DEPLOY_PASSWORD=admin \
  --entrypoint /opt/ambari-deploy/.venv/bin/python \
  "ambari-community-bigtop360@sha256:9f20c609…" \
  -m ambari_deploy.cli up --config $RUN/community360-deployment.yml \
    --deployment-id community360-cluster --state-dir $RUN/.ambari-deploy
```

## 3. 过程中修掉的两个真实缺陷

### 3.1 BIGTOP/3.6.0 stack 的 repoinfo 没有 redhat8（fork 的 bug）

`stacks/BIGTOP/3.6.0/repos/repoinfo.xml` 只有 `redhat9`（3.3.0 有 redhat8/redhat9/openeuler22/ubuntu22），
在 Rocky 8 主机上 Ambari 的 repository-version 更新（os_type=redhat8）直接失败：

```text
TASK [ambari-config : Update repo_version model to set ambari_managed_repositories]
fatal: [worker1.bigtop.apache.org]: FAILED! => {"censored": "the output has been hidden ... no_log: true"}
```

临时修法（本次在 controller 上打的补丁，重启 ambari-server 生效）：

```xml
<os family="redhat8">
  <repo>
    <baseurl>file:///opt/ambari/packages</baseurl>
    <repoid>BIGTOP-3.6.0</repoid>
    <reponame>bigtop</reponame>
  </repo>
</os>
```

**永久修法**：改 fork 的 `ambari-server/src/main/resources/stacks/BIGTOP/3.6.0/repos/repoinfo.xml`
并重编 `Ambari-3.1.0-rpm`。这是"Ambari 3.1.0 的 rpm 能不能在 el8 上部署 BIGTOP/3.6.0"的硬门槛。

### 3.2 自部署工具 preflight 把 stack_version 写死成 3.3.0

`ambari_deploy/deployment/doctor.py` 调 `validate_runtime_image_labels(...)` 时没传 `stack_version`，
默认 "3.3.0"，于是 3.6.0 镜像在 preflight 被判 "Docker image contains a different BIGTOP stack version"
（真正部署路径 `docker_cluster_manager.env_check` 是传了的）。已在派生镜像里补了一行
`stack_version=self.config.stack_version`。

## 4. 当前阻塞点（未解决）

集群创建 POST 失败：

```text
ERROR AmbariContext -- Failed to set configurations on cluster:
org.apache.ambari.server.AmbariException: Configuration with tag 'INITIAL' exists for 'yarn-env'
```

现场证据：

- 同一次请求里 `yarn-env` 只被记录创建一次（08:44:20.415），随后再次创建时抛"已存在"；
- 干净重试（删集群 + 删提交收据 + 重建 state）三次，**每次都在同一处失败**，不是脏数据；
- 参考组（BIGTOP 3.3.0 的 community_cluster）的 ambari-server.out 里同类错误出现 **16 次却最终成功**，
  说明 Ambari 对重复配置有重试空间，但 3.6.0 这条路径被 `RetryHelper` 判死；
- 建集群前 Ambari 还打印 `Unable to find stack configuration cluster-env in ambari configs!`：
  3.3.0 栈的 cluster-env 来自 3.2.0 的完整定义，3.6.0 栈自带的 `configuration/cluster-env.xml`
  只有 `stack_packages` 一个 property。

下一步怀疑方向：

1. fork 的 `BIGTOP/3.6.0` 服务定义里 `yarn-env` 同时出现在 YARN 的 configuration-dependencies
   和工具渲染的 blueprint configs 里，导致 Ambari 在同一请求里创建两次；
2. 3.6.0 的 `cluster-env.xml` 过薄（只有 stack_packages），建议在 fork 里继承 3.2.0 的
   `security_enabled / smokeuser / recovery_*` 等 property。

## 5. 现场资产（fireflyer-0003）

| 路径 | 说明 |
| --- | --- |
| `ambari-community-bigtop360:local` / `@sha256:9f20c609…` | 7.2GB 镜像（Bigtop 3.6.0 版 runtime） |
| `/opt/ambari-community/img360/` | 构建上下文（Dockerfile + packages/ 51 个 rpm） |
| `/opt/ambari-community/run360/` | 3.6.0 部署目录（配置、run.log、失败日志） |
| `/opt/ambari-community/run360/.ambari-deploy/…/logs/ansible_playbook.log` | 各阶段 ansible 日志（root 0700，需 sudo） |
| `http://192.168.100.103:28081/latest/` | 3.6.0 集群 Ambari（当前为失败残留，可 destroy） |

清理：

```bash
IMG=ambari-community-bigtop360@sha256:9f20c609…
RUN=/opt/ambari-community/run360
docker run --rm --entrypoint /opt/ambari-deploy/.venv/bin/python \
  -v /var/run/docker.sock:/var/run/docker.sock -v "$RUN":"$RUN" -w "$RUN" "$IMG" \
  -m ambari_deploy.cli destroy --deployment-id community360-cluster --state-dir "$RUN/.ambari-deploy"
```

# 2026-12-07 Ambari 3.1.0 / Metrics rpm 安装测试（fireflyer-0003）

被测产物：

| Jenkins Job | 构建 | 产物 |
| --- | --- | --- |
| `Ambari-3.1.0-rpm` | #5（SUCCESS） | 15 个 rpm，关键件 `ambari-server-3.1.0.0-SNAPSHOT.x86_64.rpm`、`ambari-agent-3.1.0.0-SNAPSHOT.x86_64.rpm` |
| `Ambari-Metrics-3.1.0-rpm` | #1（SUCCESS） | `ambari-metrics-3.1.0.0-1.x86_64.rpm` |

主机：`fireflyer@192.168.100.103`（80C / 125GiB，Docker 29.7.2，live-restore=false）
测试入口：`jialiangcai/ambari-community` 自部署镜像，干净目录 + `--rm` 启动容器，3 节点 × 8GiB。

## 1. 结论

**两个 Job 的 rpm 都在干净的 3 节点集群里完成安装，并通过了整套服务部署：**

- `ambari-server / ambari-agent / ambari-metrics` 三个包全部来自我们的本地仓库
  （`dnf history` 记的是 `@ambari_auto_deploy`，不是镜像自带的 `ambari-runtime`）；
- 13 个部署阶段全部 `completed`，`failed_phase: null`，总耗时 **11m36s**；
- 8 个服务 `STARTED`（含 Metrics 的 VictoriaMetrics provider），53 个 host component
  中 29 个 RUNNING/STARTED、24 个为客户端类 `INSTALLED`，**告警 0 条**，3 个主机 `HEALTHY`；
- Ambari Web 正常：<http://192.168.100.103:28080/latest/>，`admin/admin`。

## 2. 环境准备（两个坑）

### 2.1 镜像没有 `latest` tag

文档里的 `jialiangcai/ambari-community:latest` 在 Docker Hub 上**不存在**，实际 tag 只有
`3.1-amd64` / `3.1-arm64` / `3.1.0-preview-2562aea8-amd64`。

### 2.2 宿主机 docker 无法直连外网，也不能重启 daemon

- 容器/宿主直连外网 TLS 被重置；daemon 里配的两个镜像站（`docker.m.daocloud.io`、`docker.1ms.run`）也不可达；
- `daemon.json` 里 `live-restore=false`，重启 dockerd 会连带杀掉 Jenkins 等既有容器，**不能动**；
- 只有 LAN 代理 `192.168.100.107:7890` 可用（`registry-1.docker.io` 经它可达）。

因此没有用 `docker pull`，而是用 registry v2 API 经代理把 OCI 镜像（13 层、4.06GiB）拉到本地，
组装成 docker-archive 后 `docker load`：

```bash
# /opt/ambari-community/fetch_image2.py（6 线程并发下载 + 组装）
python3 fetch_image2.py 3.1-amd64        # -> /opt/ambari-community/image.tar (4.06 GiB)
docker load -i /opt/ambari-community/image.tar
# Loaded image: jialiangcai/ambari-community:3.1-amd64
```

结果：`image id sha256:997c8088659c...`，`RepoDigests = jialiangcai/ambari-community@sha256:997c8088...`，
镜像展开后 9.98GB。因为 `docker load` 会写入 RepoDigest，工具要求的"immutable digest"引用可以直接用：

```
jialiangcai/ambari-community@sha256:997c8088659c0d81cbef153de9b9cc4e5eb5e2ced9ec14b9805ef07f63f3e1db
```

## 3. 测试方式

镜像的 `up` 入口（`community_entrypoint`）只暴露 `--nodes/--memory/--port/--services`，
**没有** `--ambari-rpms`；而镜像里的底层 CLI 的 `quickstart` 恰好有
`--ambari-rpms <目录>`（"Directory containing replacement ambari-server, ambari-agent, and
ambari-metrics RPMs"）——它就是为"用自己编译的包跑集群"准备的。

所以测试用**同一个镜像、同一条部署链路**，只是把入口换成 `python -m ambari_deploy.cli quickstart`，
并在干净的运行目录里执行（`--rm`，无历史 state）：

```bash
# 现场脚本：/opt/ambari-community/run1/start.sh（仓库版：scripts/test/ambari-community-smoke.sh）
docker run --rm --name ambari-community-test \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v /opt/ambari-community/run1:/opt/ambari-community/run1 \
  -v /opt/ambari-community/rpms:/opt/ambari-community/rpms:ro \
  -w /opt/ambari-community/run1 \
  -e AMBARI_DEPLOY_PASSWORD=admin \
  --entrypoint /opt/ambari-deploy/.venv/bin/python \
  "jialiangcai/ambari-community@sha256:997c8088..." \
  -m ambari_deploy.cli quickstart \
    --config /opt/ambari-community/run1/community-deployment.yml \
    --image    "jialiangcai/ambari-community@sha256:997c8088..." \
    --nodes 3 --memory 8g --port 28080 \
    --services ambari,zookeeper,hdfs,yarn,hive,hbase,metrics \
    --ambari-rpms /opt/ambari-community/rpms \
    --state-dir  /opt/ambari-community/run1/.ambari-deploy
```

生成的部署配置（节选，`community-deployment.yml`）：

```yaml
cluster: {name: community_cluster}
services: [ambari, zookeeper, hdfs, yarn, hive, hbase, metrics]
repository: {directory: /opt/ambari-community/rpms}
provider:
  type: docker
  image: jialiangcai/ambari-community@sha256:997c8088...
  nodes: 3
  memory: 8g
  ports: {AMBARI_SERVER: 28080}
```

rpm 目录（`/opt/ambari-community/rpms`）里放了 `Ambari-3.1.0-rpm #5` 的 15 个包 +
`Ambari-Metrics-3.1.0-rpm #1` 的 1 个包。工具会 `createrepo_c --update` 该目录，并在节点上写
`/etc/yum.repos.d/ambari_auto_deploy.repo`：

```ini
[ambari_auto_deploy]
baseurl = file:///opt/ambari/development-packages
priority = 1
```

镜像自带的 `ambari-runtime`（`file:///opt/ambari/packages`，含官方 repack 版 ambari）仍在，
但 `priority=1` 让我们的包胜出。

## 4. 部署结果

阶段（`run.log` 里的状态机）：

| 阶段 | 耗时 |
| --- | --- |
| docker_environment / compose / discover / controller / workers / known_hosts | 0.3 / 1.6 / 0.0 / 2.0 / 2.0 / 1.5 s |
| render_artifacts | 0.5 s |
| setup_repository | 3.2 s |
| prepare_nodes | 31.5 s |
| **install_ambari** | **89.1 s** |
| configure_ambari | 10.5 s |
| **apply_blueprint** | **538.9 s** |
| post_install | 11.9 s |
| 合计 | 2026-12-07 07:21:13Z → 07:32:49Z（11m36s），`failed_phase: null` |

节点（3 × 8GiB，privileged）：

| 容器 | 角色 | 内存上限 |
| --- | --- | --- |
| `ambari-community-cluster-d55710fe-controller-1` | Ambari Server / Metrics（`0.0.0.0:28080->8080`） | 8589934592 |
| `...-worker2-1` | worker2 `192.168.0.3` | 8589934592 |
| `...-worker3-1` | worker3 `192.168.0.2` | 8589934592 |

## 5. 包安装验证

| 容器 | 安装的包 |
| --- | --- |
| controller | `ambari-server-3.1.0.0-SNAPSHOT.x86_64`、`ambari-agent-3.1.0.0-SNAPSHOT.x86_64`、`ambari-metrics-3.1.0.0-1.x86_64` |
| worker2 / worker3 | `ambari-agent-3.1.0.0-SNAPSHOT.x86_64` |

来源（`dnf history`，全部来自我们的仓库 `@ambari_auto_deploy`）：

```text
tx 5  Install ambari-server-3.1.0.0-SNAPSHOT.x86_64   @ambari_auto_deploy
tx 6  Install ambari-agent-3.1.0.0-SNAPSHOT.x86_64    @ambari_auto_deploy
tx 12 Install ambari-metrics-3.1.0.0-1.x86_64         @ambari_auto_deploy
```

构建时间戳与 Jenkins 对得上（`rpm -q --qf BUILDHOST/BUILDTIME`）：

```text
ambari-server  3.1.0.0-SNAPSHOT  built=723662fe43eb  2026-12-07 06:30:25Z
ambari-agent   3.1.0.0-SNAPSHOT  built=723662fe43eb  2026-12-07 06:35:41Z
ambari-metrics 3.1.0.0-1         built=d5ba10f6c725  2026-12-06 07:01:39Z
```

`ambari-server --version` → `3.1.0.0-SNAPSHOT`。
Metrics 侧：集群里的 `VICTORIAMETRICS` 服务实际用的就是**我们这个 metrics 包**里的二进制
（`rpm -qf /usr/lib/ambari-metrics/providers/victoriametrics/bin/victoria-metrics-prod`
→ `ambari-metrics-3.1.0.0-1.x86_64`），`victoria-metrics-prod` / `vmagent-prod` / `vmauth-prod` 均在运行，
`curl 127.0.0.1:8428/health` → `OK`。

## 6. 服务验证

| 项 | 结果 |
| --- | --- |
| Ambari Web `/latest/` | 200（`<title>Ambari</title>`），`admin/admin` 认证 200 |
| 服务状态 | HBASE / HDFS / HIVE / MAPREDUCE2 / VICTORIAMETRICS / YARN / ZOOKEEPER = `STARTED`；TEZ = `INSTALLED`（纯客户端组件，正常） |
| host components | 53 个：29 `STARTED` + 24 `INSTALLED`（客户端组件） |
| 主机健康 | 3 `HEALTHY`，0 `UNHEALTHY` |
| 告警 | 0 条 |
| HDFS | NameNode 安全模式 `OFF`（worker1/worker2 双 NN） |
| Metrics | VictoriaMetrics provider `STARTED`，`/health = OK` |

## 7. 复现与清理

仓库脚本：[scripts/test/ambari-community-smoke.sh](../scripts/test/ambari-community-smoke.sh)

```bash
# 重跑（换目录/端口即可，注意先 docker rm 旧集群容器）
ssh fireflyer-0003 '/opt/ambari-community/run1/start.sh'

# 查看 / 继续 / 销毁（生命周期命令同样用镜像 + 固定 digest）
IMG=jialiangcai/ambari-community@sha256:997c8088659c0d81cbef153de9b9cc4e5eb5e2ced9ec14b9805ef07f63f3e1db
RUN=/opt/ambari-community/run1
docker run --rm --entrypoint /opt/ambari-deploy/.venv/bin/python \
  -v /var/run/docker.sock:/var/run/docker.sock -v "$RUN":"$RUN" -w "$RUN" "$IMG" \
  -m ambari_deploy.cli status --deployment-id community-cluster --state-dir "$RUN/.ambari-deploy"

docker run --rm --entrypoint /opt/ambari-deploy/.venv/bin/python \
  -v /var/run/docker.sock:/var/run/docker.sock -v "$RUN":"$RUN" -w "$RUN" "$IMG" \
  -m ambari_deploy.cli destroy --deployment-id community-cluster --state-dir "$RUN/.ambari-deploy"
```

## 8. 备注

- 本次集群**保留运行中**（<http://192.168.100.103:28080/latest/>），方便继续点开 UI 验证；不用时按上面的 `destroy` 清掉。
- 工具生成的 `community-deployment.yml`、`.ambari-deploy/` 都是 `root:root 0700`（容器内 root 写的），宿主机上 `fireflyer` 读不到，需要 `sudo`。
- `setup_repository` 会对 `--ambari-rpms` 目录执行 `createrepo_c --update`，所以 `/opt/ambari-community/rpms` 里会多出 `repodata/`（幂等，可保留）。
- 宿主机的 `/etc/docker/daemon.json` 两个 registry mirror 都不可达，且没有 daemon 级代理；以后要拉公共镜像，仍建议沿用"经 LAN 代理走 registry API + docker load"的方式。

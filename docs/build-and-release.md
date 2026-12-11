# 编译生产说明（Ambari 3.1.0 + Bigtop 3.6.0）

> 适用对象：需要在 CI 或生产构建机上产出 **Ambari Plus 3.1.0 / Apache Ambari 3.1.0 + Apache Bigtop 3.6.0**
> 的 el8 RPM，并发布到 Nexus、完成安装验证的工程师。
>
> 本文只描述"怎么编、编出什么、怎么发、怎么验、出错怎么查"；组件内部细节见
> `analysis/new-version-3.1.0-3.6.0.md`，CI 故障记录见 `analysis/2026-12-06-ci-fix.md`。

---

## 1. 版本与产物

| 项 | 值 |
| --- | --- |
| Ambari | 3.1.0（pom revision `3.1.0.0-SNAPSHOT`，RPM 版本号 `3.1.0.0`） |
| Ambari Plus 分支 | `itongxiaojun/ambari` : `ambari-3.1.0-bigtop-3.6.0` |
| Bigtop | 3.6.0（`itongxiaojun/bigtop` : `bigtop-3.6.0`） |
| Ambari stack 目录 | `stacks/BIGTOP/3.6.0` |
| 目标发行版 | Rocky Linux 8.10（el8） |
| 安装前缀 | Bigtop：`/usr/bigtop/3.6.0/...`（`-PparentDir=/usr/bigtop`） |
| 版本清单 | `scripts/build/versions/ambari-3.1.0_bigtop-3.6.0.env` |

**产物形态**

```
out310/     ambari-*.rpm、ambari-server、ambari-agent、ambari-metrics-* 等（约 15 个）
out360rpm/  <component>_3_6_0-*.rpm（组件名带版本后缀，可多版本共装）
repo/
  ambari310/repodata/    createrepo_c 生成的 yum 仓库
  bigtop360/repodata/
```

Nexus 发布路径：`http://<nexus>/repository/raw/ambari-env/3.1.0-bigtop-3.6.0/{ambari310,bigtop360}/`

---

## 2. 总体架构

两条入口，编的是同一套东西：

```
                          ┌── Jenkins Job：Bigtop-3.6.0-<component>（推荐，生产用）
镜像 + 源码缓存 ──────────┤
                          └── 主机脚本：scripts/build/host/build-all.sh（一次性/离线复现）
```

Jenkins 主流水线（根 `Jenkinsfile`）的阶段与 `build-all.sh` 一一对应：

```
images ──► sources ──┬─► ambari ──► metrics ──┐
                     ├─► bigtop ──────────────┤
                     └──────────────────────► repo ──► publish ──► verify
```

- `ambari` 与 `bigtop` 可并行；`metrics` 依赖 `ambari` 的同一份源码树，必须串行；
- `repo → publish → verify` 串行。

---

## 3. 环境准备

### 3.1 构建主机

| 项 | 要求 | 说明 |
| --- | --- | --- |
| OS | Ubuntu 22.04 / Rocky 8 | 只需能跑 docker；编包在容器内完成 |
| CPU / 内存 | ≥ 16C / 64G（建议 32C+ / 128G） | Spark、Hive、Alluxio 单容器会吃 4–16G 内存 |
| 磁盘 | ≥ 100G 可用 | 单个 Spark build 目录可达 10–20G；镜像约 4G |
| docker | 20.10+ | Jenkins 需能访问 docker daemon |
| 其他 | git、curl、python3 | Jenkins 侧还需 java |

> 磁盘是常见瓶颈：`docker system df` 与 `du -sh /opt/jenkins_home/workspace/*` 定期清理。
> 建议给 `/var/lib/docker` 和 Jenkins workspace 单独规划空间。

### 3.2 网络出口（关键）

构建容器的依赖来自三处，**优先级从高到低**：

1. **内网 Nexus** `http://192.168.100.103:8081`：命中缓存最快；但它*自身没有外网出口*，
   未缓存的 GAV 会返回 404；
2. **LAN HTTP 代理**（默认 `http://192.168.100.107:7890`）：Nexus 缺件时回退上游仓库；
3. 若两者都不可用，构建会失败（典型报错见第 10 节）。

> 2026-12-06 的故障就是因为主机直连外网被内网 DNS 解析到 Clash fake-ip（`198.18.x.x`）而 TLS 中断，
> 同时所有外部仓库策略默认只指向 Nexus、没有回退路径。

### 3.3 镜像

```bash
cd scripts/build/docker
./build-images.sh                # 构建 ambari310-rpm-builder:el8 / bigtop360-rpm-builder:el8
./build-images.sh ambari310      # 只构建 Ambari 镜像
```

| 镜像 | 用途 |
| --- | --- |
| `ambari310-rpm-builder:el8` | Ambari 3.1.0 / Ambari Plus 的 mvn + rpm:rpm |
| `bigtop360-rpm-builder:el8` | Bigtop 3.6.0 的 gradle + rpmbuild（含 JDK8、Gradle 5.6.4、Maven 3.9.9、Boost 1.83、R、yetus） |
| `bigtop360-rpm-builder:el8-py311` | 仅 airflow 用：在基础镜像上加 python3.11（airflow 2.11 要求 Python ≥ 3.8） |

派生镜像构建（无外网时需带代理构建参数）：

```bash
cd scripts/build/docker
docker build -f bigtop360-rpm-builder-py311.Dockerfile \
  --build-arg http_proxy=http://192.168.100.107:7890 \
  --build-arg https_proxy=http://192.168.100.107:7890 \
  -t bigtop360-rpm-builder:el8-py311 .
```

### 3.4 源码

```bash
# 目录：$WORK_ROOT/{ambari,bigtop}，默认 WORK_ROOT=$HOME/work/ambari-env-build
git clone -b ambari-3.1.0-bigtop-3.6.0 https://github.com/itongxiaojun/ambari.git
git clone -b bigtop-3.6.0                  https://github.com/itongxiaojun/bigtop.git
```

Jenkins 侧不直接 clone：`Bigtop-3.6.0-sync-source` 维护 `/opt/ci-cache/src/bigtop`，
各组件 Job 从缓存 tar 到 workspace（不访问 GitHub）。同步源需要 git 能访问 GitHub（见 4.2）。

### 3.5 Nexus 仓库

| 仓库 | 用途 |
| --- | --- |
| `maven-public`（maven2 group） | Maven / Ivy / Gradle 依赖 |
| `apache-archive`（raw proxy） | Bigtop 各组件 tarball（`BIGTOP_APACHE_MIRROR`） |
| `raw`（raw hosted） | 发布 ambari310 / bigtop360 的 rpm 仓库 |
| `ambari310-el8` / `bigtop360-el8`（yum hosted） | 可选：把 rpm 再发布成 yum 仓库 |

补齐仓库配置（幂等）：`./scripts/build/host/nexus-repos.py --url http://192.168.100.103:8081`

---

## 4. Jenkins 一次性初始化

> Jenkins 地址以实际为准（示例：`http://192.168.100.103:8089`）。
> 管理员口令在主机 `/opt/bigtop-ci/jenkins-admin-password`。

### 4.1 部署 CI 构建配置（必做）

```bash
# 在仓库根目录执行；目标目录与 Jenkins 容器内路径一致
./scripts/build/jenkins/deploy-ci-config.sh --ssh fireflyer-0003 \
  --proxy http://192.168.100.107:7890
```

部署内容（`/opt/ci-cache/ci-config`）：

| 文件 | 作用 |
| --- | --- |
| `maven-settings.xml` | 仓库顺序 Nexus → Central；覆盖 Maven 3.8+ 的 `maven-default-http-blocker`；`<proxies>` 只对非内网地址生效 |
| `ivysettings.xml` | Ivy 链：`ci-seed` → `ci-nexus` → `central` |
| `zz-ci-gradle-mirror.gradle` | Gradle 插件/依赖：本地插件仓库 → Nexus → Central |
| `docker-ci.sh` | `docker_ci()` 包装：注入代理与 `JAVA_TOOL_OPTIONS`、挂载配置与持久 m2 缓存 |
| `m2-seed/` | 预置 Nexus 缺件（groovy-all、spatial4j 含 tests jar、livy disclaimer bundle） |
| `patches/` | 构建前应用到源码的补丁（airflow python3.11） |

### 4.2 Jenkins 容器访问 GitHub

Jenkins 容器同样没有外网直连，走 `checkout scm` 的 Job（如 publish-nexus）需要 git 代理：

```bash
docker exec -u jenkins bigtop-jenkins git config --global http.proxy  http://192.168.100.107:7890
docker exec -u jenkins bigtop-jenkins git config --global https.proxy http://192.168.100.107:7890
docker exec -u jenkins bigtop-jenkins git ls-remote https://github.com/itongxiaojun/ambari-env.git HEAD
```

### 4.3 发布 Job

```bash
cd scripts/build/jenkins
JENKINS_URL=http://192.168.100.103:8089 \
JENKINS_USER=admin \
JENKINS_PASS="$(ssh fireflyer-0003 cat /opt/bigtop-ci/jenkins-admin-password)" \
./publish-jobs.sh            # 全部；或 ./publish-jobs.sh component 只发组件 Job
```

### 4.4 凭据

| 凭据 | 用途 |
| --- | --- |
| `nexus-ambari-env`（Username/Password） | 发布 Nexus raw 仓库 |
| git 代理（4.2） | checkout scm 类 Job |

---

## 5. 方式一：Jenkins 组件流水线（推荐）

### 5.1 Job 清单

| Job | 说明 |
| --- | --- |
| `Bigtop-3.6.0-sync-source` | 同步 `/opt/ci-cache/src/bigtop`（唯一访问 GitHub 的 Job） |
| `Bigtop-3.6.0-<component>` | 19 个组件：hadoop hive hbase phoenix tez spark ranger solr flink alluxio zeppelin livy airflow zookeeper kafka bigtop-utils bigtop-select bigtop-groovy bigtop-jsvc |
| `Bigtop-3.6.0-publish-nexus` | 把 `/opt/ci-cache/artifacts/bigtop360` 发布到 Nexus |
| `Ambari-3.1.0-rpm` | Ambari 3.1.0 + `BIGTOP/3.6.0` stack 的 rpm（含 ambari-web 前端编译） |
| `Ambari-Metrics-3.1.0-rpm` | ambari-metrics rpm |
| `Bigtop-3.6.0-rpm` / `-rpm-all` | 临时验证用（指定组件/批量） |

依赖顺序（与 `bigtop.bom` 一致）：

```
bigtop-utils → bigtop-groovy / bigtop-jsvc → zookeeper → hadoop → hbase → hive → phoenix
                                        └→ spark → livy / zeppelin
hadoop → {tez, ranger, solr, alluxio, kafka}
```

> 组件 Job 会自己"确保依赖已编译"：`DROP_DIR` 里已有同前缀 rpm 的依赖直接跳过，
> 缺失或前缀不一致（`/usr/hdp` vs `/usr/bigtop`）才补编。

### 5.2 关键参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `PARENT_DIR` | `/usr/bigtop` | 安装前缀，必须与已编依赖一致 |
| `WITH_DEPS` | `true` | 先确保依赖已编译 |
| `FORCE_DEPS` | `false` | 依赖强制重编 |
| `SOURCE_CACHE` | `/opt/ci-cache/src/bigtop` | 源码缓存 |
| `DROP_DIR` | `/opt/ci-cache/artifacts/bigtop360` | 产物投放目录 |
| `IMAGE` | `bigtop360-rpm-builder:el8`（airflow 为 `:el8-py311`） | 构建镜像 |
| `CI_CONFIG` | `/opt/ci-cache/ci-config` | CI 构建配置目录 |
| `CI_PROXY` | `http://192.168.100.107:7890` | 构建容器外网出口 |
| `PUBLISH_NEXUS` | `true` | 成功后自动触发发布 Job |

### 5.3 推荐执行顺序（首次 / 版本升级）

```bash
# 0) 同步源码缓存
# 1) 基础链
bigtop-utils → bigtop-groovy → bigtop-jsvc → zookeeper → hadoop
# 2) 按需组件（可并行，注意磁盘与内存）
hbase → hive → phoenix
spark → livy / zeppelin
tez / ranger / solr / alluxio / kafka / flink
# 3) 独立组件
airflow（IMAGE 必须 el8-py311）
# 4) 发布与验证
publish-nexus
```

触发示例：

```bash
curl -sS -u "admin:$JENKINS_PASS" -X POST \
  "http://192.168.100.103:8089/job/Bigtop-3.6.0-hadoop/buildWithParameters?WITH_DEPS=true"
```

### 5.4 并发与资源建议

- Jenkins 执行器建议 ≥ 4，但**同时跑 2–3 个重组件**即可（Spark/Hive/Alluxio 很吃 CPU/磁盘 IO）；
- 每个 Job 结束后 workspace 不自动清（源码 tar 会覆盖），需定期清理旧 workspace；
- 发布 Job 在组件成功后自动触发，日志与产物见 Job 页面 `output/` 归档。

---

## 6. 方式二：主机脚本 `build-all.sh`

适合一次性复现、或没有 Jenkins 的环境。

```bash
./scripts/build/host/build-all.sh                       # 全流程
./scripts/build/host/build-all.sh --only sources,ambari # 指定阶段
./scripts/build/host/build-all.sh --skip verify         # 跳过阶段
./scripts/build/host/build-all.sh --list                # 列出阶段
FORCE=1 ./scripts/build/host/build-all.sh               # 强制重建镜像/重编
```

阶段：

| 阶段 | 实际动作 | 产物 |
| --- | --- | --- |
| `images` | `scripts/build/docker/build-images.sh` | 两个构建镜像 |
| `sources` | clone/更新 ambari、bigtop fork | `$WORK_ROOT/{ambari,bigtop}` |
| `ambari` | `mvn -B clean install package rpm:rpm -pl '!contrib/views/ambari-views-package'` | `out310/` |
| `metrics` | `mvn -Pmetrics-rpm -pl ambari-metrics …` | `out310/ambari-metrics-*` |
| `bigtop` | `gradle -PparentDir=… -PpkgSuffix <comp>-rpm` | `out360rpm/` |
| `repo` | 容器内 `createrepo_c` | `repo/{ambari310,bigtop360}` |
| `publish` | `publish-to-nexus.sh` | Nexus raw |
| `verify` | `verify-repo-install.sh`（干净 el8 容器 dnf install） | 验证日志 |

常用环境变量（均可覆盖）：`WORK_ROOT`、`AMBARI_GIT_REF`、`BIGTOP_GIT_REF`、`BIGTOP_COMPONENTS`、
`BIGTOP_PARENT_DIR`、`NEXUS_URL/USER/PASS/ROOT_PATH`、`FORCE`。

> 注意：`build-all.sh` 的 `docker run` 不注入代理与 CI 配置。在**无外网**环境直接用它会在
> Maven/Gradle 解析阶段失败；生产编排请用 Jenkins（第 5 节），或先给 docker daemon 配代理。

---

## 7. 各阶段执行细节

### 7.1 Ambari（约 20–30 分钟）

```bash
mvn -B clean install package rpm:rpm \
  -pl '!contrib/views/ambari-views-package' \
  -DskipTests -Drat.skip=true -Dcheckstyle.skip=true \
  -Dspotbugs.skip=true -Dmaven.javadoc.skip=true
```

- `-Pstatic-web` 与 `rpm:rpm` 不能同时用（`ambari-views-package` 会缺 `views-jars`）；
- 产物 15 个左右，`ambari-server` 内含 `stacks/BIGTOP/3.6.0`（60 项左右）。

### 7.2 Ambari Metrics（约 1–5 分钟）

```bash
mvn -B -Pmetrics-rpm -pl ambari-metrics \
  -Dbuild.os_arch=x86_64 -Dmetrics.package.version=3.1.0.0 package
```

### 7.3 Bigtop 组件

```bash
gradle --no-daemon -PparentDir=/usr/bigtop -PpkgSuffix -Dbuildwithdeps=false <component>-rpm
```

- `-PpkgSuffix` 让包名带版本（`kafka_3_6_0-...`），便于多版本共装；
- 组件 tarball 走 `BIGTOP_APACHE_MIRROR=http://<nexus>/repository/apache-archive`；
- 参考耗时（受网络影响）：bigtop-utils/zookeeper/flink 数分钟；hive/hbase 20–40 分钟；
  spark 30–60 分钟；alluxio 30–60 分钟（含 maven 构建）。

### 7.4 仓库与发布

```bash
# 本地仓库
createrepo_c --update repo/ambari310
createrepo_c --update repo/bigtop360

# 发布（自动逐文件上传 + 校验 repomd.xml）
NEXUS_URL=http://192.168.100.103:8081 NEXUS_USER=admin NEXUS_PASS=*** \
  ./scripts/build/docker/publish-to-nexus.sh
```

### 7.5 安装验证

```bash
NEXUS_HOST=192.168.100.103:8081 ./scripts/build/docker/verify-repo-install.sh
```

脚本会起一个干净的 `rockylinux/rockylinux:8.10` 容器，写入 yum 仓库地址后依次
`dnf install ambari-server ambari-agent`、`ambari-metrics`、`kafka_3_6_0 zookeeper_3_6_0`，
全部成功才判定仓库可用。

---

## 8. 产物校验

```bash
# rpm 清单
ls out310/*.rpm | wc -l
ls out360rpm/*.rpm | wc -l

# 包内容 / 落盘前缀（确认与 PARENT_DIR 一致）
rpm -qp --qf '%{NAME} %{VERSION}\n' out360rpm/*.rpm
rpm -qpl out360rpm/kafka_3_6_0-*.rpm | head

# 仓库元数据
curl -sI http://192.168.100.103:8081/repository/raw/ambari-env/3.1.0-bigtop-3.6.0/ambari310/repodata/repomd.xml
```

校验项：

- [ ] `ambari-server` 内存在 `stacks/BIGTOP/3.6.0`
- [ ] Bigtop 包路径为 `/usr/bigtop/3.6.0/...`（不是 `/usr/hdp`）
- [ ] `rpm -qpR` 自动依赖没有指向不可用的库（airflow 需 `python3.11`）
- [ ] Nexus 上 `repomd.xml` 可访问、rpm 数量与本地一致

---

## 9. 生产发布流程

1. **冻结版本**：确认 `scripts/build/versions/ambari-3.1.0_bigtop-3.6.0.env` 里的分支与版本号；
2. **全量构建**：Jenkins 按 5.3 顺序跑，`DROP_DIR` 作为产物汇总点；
3. **生成仓库**：`repo` 阶段生成 repodata（或由组件发布 Job 汇总）；
4. **发布 Nexus**：`publish-nexus`（raw 路径带版本：`ambari-env/3.1.0-bigtop-3.6.0/`）；
5. **安装验证**：`verify-repo-install.sh` 在干净容器验证；
6. **交付**：客户侧配置 yum 仓库地址，`dnf install` 即可；如需固定版本，用 `dnf versionlock`。

回滚：Nexus raw 路径按版本隔离，保留上一版本目录即可回退 baseurl。

---

## 10. 故障排查 SOP

### 10.1 先看三处

| 位置 | 内容 |
| --- | --- |
| Jenkins Job → Console | 阶段日志（`CI patches` / `Ensure dependencies` / `Build …`） |
| 构建主机 `/opt/ci-cache/artifacts/bigtop360` | 已产出 rpm（判断依赖是否已编） |
| 构建主机 `docker ps -a` / `docker logs` | 容器被杀、OOM、卡在下载 |

### 10.2 典型故障与判定命令

| 现象 | 根因 | 判定 / 处理 |
| --- | --- | --- |
| `Non-resolvable parent POM … Remote host terminated the handshake` | 容器无外网出口，settings 仍指向公网 | `docker run --rm -e https_proxy=… <img> curl -sI https://repo.maven.apache.org/maven2/`；确认 `CI_CONFIG/maven-settings.xml` 已挂载 |
| 构建 `SUCCESS` 但 Nexus 命中 0 次、全走 central | `maven-default-http-blocker` 屏蔽了 http Nexus | 日志出现 `Downloading from ci-nexus` 才正常；检查 settings 里 blocker override |
| `unrecognized arguments: --upgrade-deps` / python 3.6 报错 | airflow 用了基础镜像的 python3.6 | 确认 airflow Job 的 `IMAGE=bigtop360-rpm-builder:el8-py311` |
| `%post` 里 `MultiFernet … is_encrypted` | 未 pin cryptography | 确认 `patches/airflow-python311.patch` 已应用、`cryptography<45` |
| `module not found: org.codehaus.groovy#groovy-all` | Ivy 解析不到（Nexus 404、无回退） | 检查 `/opt/ci-cache/ci-config/ivysettings.xml` 与 `m2-seed` |
| `[NOT FOUND ] …!xxx.jar(test)`（spatial4j 等） | Nexus 有模块缺 classifier artifact，Ivy 不回退 | 把该 GAV 放进 `m2-seed`（`ci-seed` resolver 命中） |
| `Error fetching remote repo 'origin'` | Jenkins 容器无 git 代理 | 按 4.2 配 `http.proxy/https.proxy` |
| 构建 `exit 137` | 进程被 SIGKILL（资源/人工中止） | 看是否有人 `docker kill`、是否 OOM、是否超时 |
| 磁盘占满 | workspace/build 目录堆积 | `du -sh /opt/jenkins_home/workspace/*`、`docker system prune` |

### 10.3 网络自检

```bash
# 内网 Nexus
curl -sI http://192.168.100.103:8081/repository/maven-public/org/apache/apache/23/apache-23.pom

# LAN 代理
curl -sI -x http://192.168.100.107:7890 https://repo.maven.apache.org/maven2/

# 容器内（模拟构建）
ssh build-host 'source /opt/ci-cache/ci-config/docker-ci.sh; ci_env_summary'
```

### 10.4 Jenkins 侧常用命令

```bash
# 触发
curl -sS -u "admin:$PW" -X POST "http://192.168.100.103:8089/job/Bigtop-3.6.0-<comp>/buildWithParameters?WITH_DEPS=true"

# 看状态
curl -sS -u "admin:$PW" 'http://192.168.100.103:8089/api/json?tree=jobs%5Bname,color,lastBuild%5Bnumber,result%5D%5D'

# 取日志尾部
curl -sS -u "admin:$PW" "http://192.168.100.103:8089/job/<job>/<n>/consoleText" | tail -50
```

---

## 11. 参数速查

### 11.1 Jenkins 组件 Job

`PARENT_DIR` `WITH_DEPS` `FORCE_DEPS` `SOURCE_CACHE` `DROP_DIR` `IMAGE` `CI_CONFIG` `CI_PROXY` `PUBLISH_NEXUS`

### 11.2 主机脚本

| 变量 | 默认 |
| --- | --- |
| `WORK_ROOT` | `$HOME/work/ambari-env-build` |
| `AMBARI_GIT_URL/REF` | `itongxiaojun/ambari` / `ambari-3.1.0-bigtop-3.6.0` |
| `BIGTOP_GIT_URL/REF` | `itongxiaojun/bigtop` / `bigtop-3.6.0` |
| `BIGTOP_COMPONENTS` | `bigtop-utils bigtop-select zookeeper` |
| `BIGTOP_PARENT_DIR` | `/usr/bigtop` |
| `NEXUS_URL/USER/PASS` | `http://127.0.0.1:8081` / `admin` / `admin123` |
| `NEXUS_ROOT_PATH` | `ambari-env/3.1.0-bigtop-3.6.0` |
| `FORCE` | `0` |

### 11.3 CI 配置

| 变量 | 默认 |
| --- | --- |
| `CI_CONFIG` | `/opt/ci-cache/ci-config` |
| `CI_PROXY` | `http://192.168.100.107:7890` |
| `CI_M2_CACHE` | `/opt/ci-cache/m2/repository`（持久 m2，跨构建复用） |

---

## 12. 已知限制与建议

1. **外网出口是单点**：`CI_PROXY` 依赖 LAN 代理；代理不可用时，未命中 Nexus 的依赖会失败。
   长期建议把关键 artifact 批量导入 Nexus（`scripts/build/docker/publish-to-nexus.sh` 或 Nexus 侧离线导入）。
2. **Nexus 只服务缓存**：未缓存 GAV 会 404 且有数秒延迟，首轮构建偏慢属正常。
3. **磁盘**：单个 Spark/Alluxio 构建 10–20G，务必监控磁盘水位。
4. **Ivy 与 Maven 的 resolver 语义不同**：Ivy 不会为单个 artifact 回退，缺 classifier 的件必须 seed。
5. **Zeppelin 依赖 Hive**：本地没有 hive rpm 时会先编 hive（耗时长），建议先跑 `Bigtop-3.6.0-hive`。
6. **airflow 运行时依赖 python3.11**：rpm 的 `%post` 会执行 `airflow db init`，目标机需安装 `python3.11`（spec 已加 `Requires`）。

---

## 13. 变更记录

| 日期 | 变更 |
| --- | --- |
| 2026-12-06 | 首版：整理 Ambari 3.1.0 + Bigtop 3.6.0 的编译生产流程；补充 CI 外网出口、Maven blocker、Ivy seed、airflow python3.11 等排障项（详见 `analysis/2026-12-06-ci-fix.md`） |

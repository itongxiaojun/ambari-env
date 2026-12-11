# 2026-12-07 Ambari-3.1.0-rpm 构建失败排查与修复

Job：<http://192.168.100.103:8089/job/Ambari-3.1.0-rpm/>（构建 #2 / #3 / #4 连续失败）
镜像：`ambari310-rpm-builder:el8`　源码：`itongxiaojun/ambari` 分支 `ambari-3.1.0-bigtop-3.6.0`

## 1. 现象

构建停在 stage **Build rpm**，Maven reactor 在 `Ambari Web` 模块失败，前后只有
`Ambari Main` / `Apache Ambari Project POM` 两个 pom 模块（含 `rpm:rpm`）成功：

```text
[INFO] Running 'yarn install --ignore-engines --ignore-optional --frozen-lockfile --non-interactive'
        in /workspace/ambari/ambari-web/classic
[INFO] yarn install v1.22.22
[INFO] [2/4] Fetching packages...
[INFO] info There appears to be trouble with your network connection. Retrying...   （×4）
[INFO] error Error: Client network socket disconnected before secure TLS connection was established
[ERROR] Failed to execute goal com.github.eirslett:frontend-maven-plugin:1.11.0:yarn (yarn install)
        on project ambari-web: Failed to run task: ... Process exited with an error: 1
```

## 2. 根因：构建容器没有外网直连

与 2026-12-06 那批 Bigtop 组件 Job 同源：内网 DNS 把外网域名解析到 Clash fake-ip，
容器直连外网在 TLS 握手阶段被重置；唯一可用出口是 LAN 代理 `192.168.100.107:7890`
（内网 Nexus 直连，且 Nexus 自身没有外网出口、也没有 npm 仓库）。

容器内实测：

| 探测 | 直连 | 经 LAN 代理 |
| --- | --- | --- |
| `https://registry.yarnpkg.com` | `000` | `200` |
| `https://registry.npmjs.org` | `000` | `200`（HEAD 返回 405，可访问） |
| `https://registry.bower.io` | `000` | `200` |
| `https://nodejs.org/dist/v4.5.0/...` | `000` | `200` |
| `git ls-remote https://github.com/...` | 失败 | 加 `http.proxy` 后成功 |

而 Ambari 的 rpm 流水线当时用的是**裸 docker run**（只挂 workspace 和 `~/.m2`），
既没有代理环境变量，也没有 Maven settings / gitconfig 挂载。Ambari 前端链路一共有 5 处需要外网：

1. `ambari-web/classic`：`yarn install`（yarn.lock 里的 `resolved` 是 `registry.yarnpkg.com` 绝对 URL，
   换 npm 镜像无效，必须给代理）；
2. `ambari-web/latest`：`npm ci`（React UI）；
3. `ambari-admin/.../ui/admin-web`：`npm install`（node 4.5.0 / npm 2.15.0 还要先从 nodejs.org 下载）；
4. `ambari-admin/.../ui/admin-web`：`bower install`（registry.bower.io + 用 git 拉 GitHub 包）；
5. `ambari-admin/.../ui/ambari-admin`、`contrib/views/{files,capacity-scheduler}`：`npm ci`。

历史构建 #1（12-06 06:34）能成功，是因为当时容器还有外网直连。同一个坑在 Bigtop 组件 Job
已经用 `docker_ci()` 修过（见 `analysis/2026-12-06-ci-fix.md`），Ambari 流水线当时没跟着改。

## 3. 修复内容

### 3.1 CI 配置（`scripts/build/docker/assets/ci/`）

| 文件 | 改动 |
| --- | --- |
| `docker-ci.sh` | 新增持久化 **yarn/npm 缓存**（`CI_YARN_CACHE=/opt/ci-cache/yarn`、`CI_NPM_CACHE=/opt/ci-cache/npm`，`YARN_CACHE_FOLDER=/root/.cache/yarn`、`npm_config_cache=/root/.npm`）；gitconfig 存在时挂载到 `/root/.gitconfig` |
| `gitconfig`（新增） | `safe.directory = *` + `http.proxy = __CI_PROXY__`：**git 不读 http_proxy 环境变量**，bower 拉 GitHub 包只能靠它 |
| `deploy-ci-config.sh` | 部署时渲染 `__CI_PROXY__`，自检加一条 "gitconfig 代理已注入" |

### 3.2 流水线

- `pipelines/ambari-plus-310-rpm.groovy` → `pipelines/ambari-310-rpm.groovy`
  （Jenkins 侧 Job 已改名为 `Ambari-3.1.0-rpm`，文件与 `publish-jobs.sh` 的 key 一并对齐）。
- Build rpm stage 由裸 `docker run` 改为
  `. "${CI_CONFIG}/docker-ci.sh"` + `docker_ci`，同时新增参数
  `IMAGE` / `CI_CONFIG` / `CI_PROXY` / `M2_CACHE`（默认 `/opt/jenkins_home/.m2/repository`，
  沿用历史 1.9G 缓存，不重新下依赖）。
- `publish-jobs.sh`、`trigger.sh`、README / `docs/build-and-release.md` /
  `analysis/new-version-3.1.0-3.6.0.md` 同步改名与参数。

## 4. 验证

| 用例 | 结果 |
| --- | --- |
| 容器内单跑 `yarn install --frozen-lockfile`（代理 + 持久缓存） | 成功，冷缓存 2m22s，`node_modules` 446 项，yarn 缓存 99MB |
| **Ambari-3.1.0-rpm #5** | **SUCCESS**，18m53s |
| 前端链路 | `yarn install` 命中缓存 `Done in 2.93s`；`npm ci`（latest / admin / views）与 `bower install` + `gulp build` 全部通过 |
| 产物（Archive） | 15 个 rpm：`ambari-server`、`ambari-agent`（x86_64）、`ambari-web`、`ambari-admin`、`ambari-views*`、`files`、`capacity-scheduler` 等 |

Reactor（#5）：

```text
Ambari Web ............... SUCCESS [04:01 min]
Ambari Admin View ........ SUCCESS [04:17 min]
Files .................... SUCCESS [01:03 min]
Capacity Scheduler ....... SUCCESS [00:37 min]
Ambari Server ............ SUCCESS [06:11 min]
Ambari Agent ............. SUCCESS [02:16 min]
BUILD SUCCESS   Total time: 18:53 min
```

## 5. 经验

1. **新增任何走 npm / yarn / bower / git 的 Job，一律用 `docker_ci`，不要裸 `docker run`**：
   代理、Maven settings、持久缓存、git 代理是一次性统一注入的。
2. `yarn.lock` / `package-lock.json` 里的 `resolved` 是绝对 URL，换 npm 镜像不生效，只能给代理。
3. `frontend-maven-plugin` 的 `npmInheritsProxyConfigFromMaven` 默认行为因执行而异：
   Maven settings 有 `<proxies>` 时 yarn 执行会带上 `--proxy/--https-proxy`（#5 日志可见），
   但 npm 执行显式打印 "npm not inheriting proxy config from Maven" —— 所以**环境变量代理是主力**，
   `--proxy` 只是兜底，两者都要有。
4. `mvn clean` 会删掉 `node_modules`，前端依赖每轮都要重装：持久化 yarn/npm 缓存是必要项
   （#5 的 `yarn install` 2.93s 就是缓存命中）。
5. 换 Job 名会让 Jenkins 用新 workspace 重新 clone，旧 workspace
   （`/opt/jenkins_home/workspace/Ambari-Plus-3.1.0-rpm`）可择机清理。

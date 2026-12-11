# ambari-env 构建/CI 代码重构 —— 核心需求文档

| 项 | 内容 |
| --- | --- |
| 文档版本 | v1.0（需求基线，待确认） |
| 日期 | 2026-12-07 |
| 对象 | `ambari-env` 仓库全部构建/CI 代码：`scripts/**`、`no_docker_scripts/**`、`Jenkinsfile`、`jenkins/**` |
| 原始诉求 | ①性能×100 ②删一半代码保功能 ③穷举边界与逻辑漏洞 ④无限时间重审方案 ⑤顶级工程师标准打磨 |
| 状态 | 需求已收敛，**代码未改动**；待确认第 10 节 3 个问题后进入 M1 |

---

## 1. 背景与问题陈述

`ambari-env` 不是大数据平台本体，而是 **Ambari Plus 3.1.0 + Apache Bigtop 3.6.0** 的
「el8 rpm 构建 → Nexus 发布 → 干净容器安装验证」工程。它的价值不在代码量，而在**可重复性**：
同一条链路要能在 Jenkins 上跑、在裸机上跑、在历史版本上回看。

当前代码是**按版本迭代堆出来的**，形成了三类结构性问题：

1. **复制式演进**：每加一个版本/一个发行版，就整目录复制一份脚本再改几行。
   结果是 69.7% 的非平凡代码行是重复的，改一处 bug 要改 7～14 个文件。
2. **性能靠运气**：缓存、幂等、并发都是零散的、靠人肉记住的（`docker-ci.sh` 的注释里
   记着 "spark 冷仓 8.5min"、"solr ivy 48min" 这类血泪数字），没有统一机制，也没有基线。
3. **失败不可见**：多处 `cmd && echo OK || { ... }`、`|| true`、只计数不退出，
   导致**验证阶段永远绿**、**发布失败仍成功**。这类问题比性能问题严重一个数量级。

因此本项目的真实目标是：**在保住全部对外功能契约的前提下，把"能跑"变成"可验证、可增量、可维护"**。

---

## 2. 现状基线（可复核）

### 2.1 代码规模

| 维度 | 数值 | 口径 |
| --- | --- | --- |
| 代码文件 | 130 个 | `*.sh` / `*.groovy` / `Jenkinsfile` / `*.template`，排除 `.agents/`、`.git/`、`.tmp/` |
| 代码行数 | 20,034 行 | 含 `scripts/` 15,969、`no_docker_scripts/` 2,629、`jenkins/` 558 |
| 最大单文件 | 1,610 行 | `scripts/system/init-no-docker/init_kylin10_sp3_x86_no_docker.sh` |
| 非平凡行重复率 | **69.7%**（7,741 / 11,107） | 去空行/注释/纯语法符后按行精确匹配 |
| 近似重复簇 | **12 簇 / 49 文件 / 8,250 行** | 相似度 ≥0.85（difflib） |
| 字节级完全相同文件 | 5 组 / 12 文件 | 例：`bigtop3/{el7,el8,ky10-x86}/*/build2_0_0.sh` 三份一模一样 |

### 2.2 重复热点（重构主战场）

| 簇 | 规模 | 文件 |
| --- | --- | --- |
| A. 裸机初始化三件套 | 4,534 行 / 3 文件 | `scripts/system/init-no-docker/init_{kylin10_sp3_x86,rocky8,ubuntu22}_no_docker.sh`，两两差异仅 217 / 439 行 |
| B. Bigtop 版本脚本 | 1,848 行 / 14 文件 | `scripts/build/bigtop/build1_0_{1..7}.sh` + `bigtop3/*/build2_{0,1}_0.sh`，差异基本只有 patch 清单数组 |
| C. Ambari 版本脚本 | 589 行 / 8 文件 | `scripts/build/ambari/build.sh` + `build1_0_{1..7}.sh` |
| D. `build_*_all.sh` | 551 行 / 4 文件 | `scripts/build/{bigtop,bigtop3/el8,bigtop3/el7,bigtop3/ky10-x86}/build_bigtop_all.sh` |
| E. 流水线双份 | 509 行 / 2 文件 | `pipelines/bigtop-360-rpm.groovy` 与 `bigtop-component-rpm.template` 仅差 `@@COMPONENT@@` |
| F. 容器入口 | 273 行 / 5 文件 | `scripts/master*.sh`，只有 `source` 清单不同 |
| G. 每发行版 init 目录 | ≈1,180 行 / 11 文件 | `scripts/system/init/{kylin10,kylin10-arm,...}/setup_*.sh`，其中 5 组字节完全相同 |

> 结论：**只要把 A～F 六件事参数化，就能达成"删掉一半代码"且不谈任何功能取舍。**

### 2.3 关键链路与已知耗时（仓库内记录，未经本次复测）

| 环节 | 记录值 | 出处 |
| --- | --- | --- |
| Ambari 全量编译 | 20–30 min | `docs/build-and-release.md`、`Jenkinsfile` 注释 |
| spark 冷 Maven 仓 `help:evaluate` | 8.5 min | `scripts/build/docker/assets/ci/docker-ci.sh:28` |
| solr Ant+Ivy 依赖解析 | 48 min | `docker-ci.sh:30` |
| ambari-web yarn（1300+ 包，冷） | 10 min+ | `docker-ci.sh:33` |
| Bigtop 单组件 rpm | 未记录 | — |

> 这些数字说明：**构建时间的大头是"重复下载/重复解析"，不是编译本身**——这正是 100× 的着力点。

### 2.4 已确认缺陷（静态阅读确认，尚未运行验证；完整穷举属 R3）

| # | 位置 | 问题 | 级别 |
| --- | --- | --- | --- |
| D1 | `scripts/build/docker/verify-repo-install.sh:35-41` | `dnf install ... && echo OK \|\| { echo FAIL; }`，失败被 `\|\|` 吞掉，`set -e` 永不触发 → **验证永远绿** | P0 |
| D2 | `scripts/build/docker/publish-to-nexus.sh:58-72` | 上传失败只累加 `fail` 计数，脚本无最终判定 → **发布失败仍成功**；且无幂等跳过、`/tmp/upload.out` 固定路径并发冲突 | P0 |
| D3 | `scripts/build/jenkins/publish-jobs.sh:300,334,339` | `curl -u user:pass` 使凭据进入进程列表；`createItem` 非 200 时无条件走更新，403/500 也被当成"更新成功" | P0（安全/正确性） |
| D4 | `scripts/build/jenkins/trigger.sh:40-45` | `for c in $1` 未加引号；无参调用在 `set -u` 下直接崩；`$1` 空时错误信息不可读 | P1 |
| D5 | `scripts/build/host/build-all.sh:phase_bigtop` | 用 `ls $BIGTOP_OUT/zookeeper_*.rpm` 判断"整个 bigtop 阶段已完成" → 改 `BIGTOP_COMPONENTS` 后仍静默跳过，产出陈旧包 | P1 |
| D6 | `scripts/build/host/build-all.sh:phase_ambari/metrics` | 跳过判据只看"有 rpm"，不看源码 revision / 参数 → 改了分支仍复用旧包 | P1 |
| D7 | `scripts/build/docker/assets/ci/docker-ci.sh:61` | `-v ${CI_CONFIG}/gitconfig:...` 未加引号；`_ci_gitconfig` 字符串拼接传参，路径含空格即崩 | P1 |
| D8 | `docker-ci.sh:39-48` | `http.nonProxyHosts` 硬编码 `192.168.100.*`；无 `.gradle` 缓存挂载；多 Job 并行共用 `$CI_M2_CACHE` 无锁 | P1 |
| D9 | `scripts/system/init/init_env.sh:189-222` | `passwd` 强制 `root:root`、`PermitRootLogin yes`；`grep -oP` 依赖 PCRE（部分发行版不可用）；`set -ex` 明文回显 | P1（安全） |
| D10 | `scripts/build/docker/verify-artifacts.sh:38,42` | `for f in $(find ...)` 未加引号，文件名含空格即崩；`set -u` 但无 `-e` | P2 |
| D11 | `scripts/build/host/build-components.sh:52,69` | `CLEAN_BUILD=1` 删掉 `build/<c>`，热重跑无法增量；`cp -f` 不校验产物 | P2 |
| D12 | `scripts/build/host/nexus-repos.py` | 仓库补齐/连通性探测全串行 HTTP；`admin123` 作为默认口令硬编码 | P2 |

---

## 3. 目标与非目标

### 3.1 总体目标

| 原始诉求 | 工程化目标 | 度量 |
| --- | --- | --- |
| 性能 ×100 | **消除重复劳动**：热重跑成本趋近增量成本 | 关键路径 5 项基线，热跑 ≥5×，特定环节 ≥20×（见 R1） |
| 删一半代码 | 可执行代码行 −50%，**功能契约 100% 保留** | 20,034 → ≤10,000 行；契约测试全绿 |
| 找漏洞 | 边界条件与逻辑漏洞**穷举成清单**并修复 P0/P1 | 清单 ≥ 代码量级覆盖；P0 清零 |
| 重审方案 | 产出 ADR：为什么这样分工，备选方案为何落选 | ADR ≥5 篇，每篇含取舍与反证 |
| 顶级打磨 | 门禁、入口、文档、可观测性 | `make check` 一条命令通过 |

### 3.2 非目标（明确不做）

- **不改** Ambari / Bigtop 上游源码、`patch*/**.diff` 内容、rpm 包内容与包名。
- **不改** Jenkins 服务器本身配置、Nexus 远端仓库数据。
- **不引入**需要外网或新增中间件的方案（Bazel、K8s、自建缓存服务）。
- **不重写**为别的语言（Python 只用于确实更合适的工具脚本，不做整体迁移）。
- **不追求**冷构建总时长的线性缩短——编译本身是 CPU 密集，200% 就是物理上限（见 R1.0）。

---

## 4. 核心需求

### R1 性能：先测量，再优化，最后才谈倍数

**R1.0 口径澄清（重要）**
"100 倍"不可能指冷构建墙钟时间：该链路 90% 的耗时是 Maven/Gradle/前端编译，任何重构都无法
把 `hadoop-rpm` 从 40 分钟降到 24 秒。**100× 只对"重复劳动"成立**。因此 R1 定义为：
> 同一份输入、第二次及以后的执行，其耗时应接近"增量成本"而非"全量成本"。

**R1.1 建立基线（没有基线就没有优化）**
- 提供 `scripts/dev/bench.sh`：对 6 条关键路径做可重复计时（镜像、依赖解析、ambari 编译、
  bigtop 单组件、publish、verify），输出 JSON。
- 基线必须能在 CI 上跑，且区分 **cold / warm** 两种状态。

**R1.2 幂等 + 缓存（最大收益）**

| 环节 | 现状 | 目标手段 |
| --- | --- | --- |
| 裸机初始化 | 每次全量 dnf install + 重复下载 JDK/Maven/Gradle/Miniconda/doris 三方包 | 状态快照 + `--skip-if-present` + 校验和比对，二次执行 ≤1 min |
| Gradle | **无缓存挂载** | 挂 `$CI_GRADLE_CACHE` 到 `/root/.gradle`（对齐 m2/ivy/yarn/npm 已有做法） |
| Maven/Ivy/npm/yarn | 已缓存但无并发保护 | 加 `flock`，防多 Job 并行写坏缓存 |
| 镜像构建 | `docker build` 无 BuildKit inline cache | `--cache-from` + 分层收敛（boost 编译、R、pandoc 各一层独立） |
| publish | 逐文件无条件重传 | 内容哈希比对，已存在则跳过；并发 8 上传 |

**R1.3 并行化**

| 位置 | 现状 | 目标 |
| --- | --- | --- |
| `nexus-repos.py` 建仓/探测 | 串行 ~30 次 HTTP | `ThreadPoolExecutor(8)` |
| `publish-to-nexus.sh` 上传 | 串行 N 个文件 | 有界并发 + 失败快速返回 |
| Bigtop 多组件 | 手工逐 Job 触发 | `build-components.sh` 支持 `--jobs N` 依赖拓扑并行 |
| Ambari Maven | 单线程 | `-T 1C`（需先验证 reactor 顺序安全） |

**R1.4 消除"假跳过"**
跳过判据从"文件存在"升级为"输入指纹匹配"：`git rev-parse HEAD` + 参数 + 镜像 digest 的
哈希写入 `*.stamp`；不匹配则重编。这条同时解决 D5/D6。

**R1 验收**：`bench.sh` 输出对照表，warm 状态 6 条路径全部 ≥5×，其中依赖解析与 publish ≥20×；
任一指标不达标需在报告中写明物理原因，不得调参造假。

---

### R2 精简：删除 50% 代码，功能零损失

**R2.1 功能契约（必须先冻结，否则"保留功能"无从判断）**

| 契约面 | 内容 |
| --- | --- |
| 命令入口 | `scripts/build/host/build-all.sh --only/--skip/--list`、`scripts/build/docker/*.sh`、`scripts/build/jenkins/{publish-jobs,trigger}.sh`、容器入口 `scripts/master*.sh` |
| 环境变量 | 各脚本头部已声明的全部变量名与默认值（`WORK_ROOT`、`BIGTOP_COMPONENTS`、`FORCE`、`CI_*`、`NEXUS_*`…） |
| Jenkins Job | `publish-jobs.sh` 生成的 Job 名与参数名/默认值集合（下游会有脚本按名调用） |
| 产物 | rpm 文件名、安装路径（`/usr/bigtop/3.6.0/...`）、repo 目录结构、Nexus 上传路径 |
| 退出码 | 0=成功；非 0=失败（当前多处违反，属 R3 修复范围） |

**R2.2 去重方案（对应 2.2 的 A～G）**

| 簇 | 方案 | 预计行数 |
| --- | --- | --- |
| A 裸机初始化 | 抽 `lib/`（log/die/retry/download/幂等）+ 单入口 `init-no-docker/init.sh --distro=<rocky8\|kylin10\|ubuntu22>`，发行版差异降为数据文件 | 4,534 → ~1,400 |
| B/C 版本脚本 | 单 runner + `manifests/<product>-<version>.conf`（patch 列表、参数、产物名），历史版本变成 5 行配置 | 2,437 → ~350 |
| D `build_*_all.sh` | 并入 runner | 551 → ~80 |
| E 流水线双份 | 模板 + `COMPONENT` 参数化，删除 `bigtop-360-rpm.groovy` 副本 | 509 → ~253 |
| F 容器入口 | 单 `entrypoint.sh <role>`，role ∈ {master,slave} | 273 → ~90 |
| G init 目录 | 同 A 的 lib + distro 数据 | 1,180 → ~200 |

**A～G 合计 8,074 行 → ~2,643 行，直接减少 5,431 行**（占 20,034 行的 27%），剩余 14,603 行。
要跨过 −50%（≤10,000 行），只剩两块增量，且**第二块必须由 Q1 决定**：

| 增量来源 | 实测规模 | 处理后残留 | 净减少 | 前置条件 |
| --- | --- | --- | --- | --- |
| `no_docker_scripts/`（17 文件）并入 A 的 lib | 2,629 行 | ~600 | ~2,000 | 无 |
| 历史线（`build1_0_*.sh` 1,444 + `ambari3/` 643 + `bigtop3/` 1,592） | 3,679 行 | 0（tag 归档） | ~3,300 | **Q1 选 A** |
| R3 修复中消失的重复错误处理、`\|\| true` 包装 | — | — | ~500 | 随 M4 |

| 场景 | 计算 | 结果 |
| --- | --- | --- |
| **A（Q1=打 tag 归档历史线）** | 20,034 − 5,431 − 2,000 − 3,300 − 500 | **≈8,800 行，−56%** ✅ |
| **B（Q1=保留历史线）** | 20,034 − 5,431 − 2,000 − 500 | **≈12,100 行，−40%** ❌ |

结论：**−50% 不是"努努力就能到"，它完全取决于历史线是否允许归档。** 这是 Q1 必须先拍板的真正原因。

**R2.3 等价性证明（这是 R2 的验收核心）**
1. **静态**：`bash -n` 全通过；`shellcheck -S warning` 零新增告警。
2. **契约测试**：对每个入口做 `--help` / `--list` / 参数非法 三类黑盒断言，输出比对重构前后。
3. **差异审计**：每个被删文件在 `analysis/` 留一行"能力迁移去向"（旧文件 → 新位置），可 `git log` 追溯。
4. **历史版本**：`ambari 1.0.x` / `bigtop 1.0.x` / `ambari3` 旧发行版目录若归档，必须先打 tag，
   并在 README「历史版本」提供 `git checkout <tag> -- <path>` 的取回命令。

**R2 验收**：代码行 ≤10,000（**仅 Q1 选 A 时可达**，预期 ≈8,800；若 Q1 选 B，目标下调为 ≈12,100 / −40% 并需重新确认）；契约测试 100% 通过；差异审计表完整；无功能删减。

---

### R3 健壮性：穷举边界条件与逻辑漏洞

**R3.1 输出物**：`analysis/2026-12-XX-edge-cases.md`，每条含：`file:line`、触发条件、当前行为、
期望行为、严重级（P0–P3）、修复 PR 编号、回归用例。

**R3.2 穷举维度（按清单逐项扫，不许"看感觉"）**

| 维度 | 检查点举例 |
| --- | --- |
| 错误传播 | `cmd && ok \|\| log`、`\|\| true`、只在 `if` 里用 `$?`、`set -e` 在函数/管道/子 shell 中的失效（D1/D2） |
| 空值与未定义 | `set -u` 下的 `$1`、空数组 `"${arr[@]}"`、`${VAR:-}` vs `${VAR}`（D4） |
| 引号与空格 | 未加引号的 `-v $PATH:/x`、`for f in $(find …)`、`IFS` 修改（D7/D10） |
| 幂等性 | 重复执行、并发执行、上次中断留下的半成品（D5/D6/D11） |
| 路径与权限 | root 写的产物、`rm -rf ${VAR:?}` 是否都有 `:?`、跨机器路径映射（`/var/jenkins_home` ↔ `/opt/jenkins_home`） |
| 版本/发行版分支 | `case` 未命中时是否静默继续、`grep -oP` 可移植性（D9） |
| 网络 | 无代理/代理挂/超时/重试、`curl` 未加 `--fail`、HTTP 200 但内容错误 |
| 凭据 | 进程列表可见、日志回显、`set -x`（D3/D9） |
| 资源 | 磁盘不足、并发抢同一缓存目录、容器残留（`--name` 冲突） |
| 时序 | 建仓后立即读（Nexus 索引延迟）、repodata 与 rpm 不同步 |

**R3.3 修复优先级**：P0 立即修（D1/D2/D3）；P1 随重构一并修（D4–D9）；P2 记入 backlog。
**P0 定义**：会导致"失败的构建被报告为成功"或凭据泄漏。

**R3 验收**：清单覆盖上表 10 个维度且每维度 ≥2 条真实发现；P0 清零；每条修复有对应回归用例。

---

### R4 方案重审：把"为什么"写下来

在无限时间假设下，重新回答 5 个架构问题，产出 `docs/adr/`：

| ADR | 问题 | 需要给出的取舍 |
| --- | --- | --- |
| ADR-1 | 编排层用什么？bash + Jenkinsfile / Python CLI / Makefile / Taskfile | 为什么保留 bash 为主、Python 只做工具 |
| ADR-2 | Jenkins 用 Pipeline 脚本还是 Shared Library | 20+ Job 的参数与逻辑是否该收敛到 `vars/` |
| ADR-3 | 构建环境是"镜像"还是"裸机脚本"两套并存 | 两套并行维护成本 vs 离线场景刚需 |
| ADR-4 | 缓存放宿主目录还是 Nexus 代理 | 一致性、并发、可清理性 |
| ADR-5 | 版本演进用"目录复制"还是"manifest + 参数" | 本项目的核心决策，需给出反例 |
| ADR-6 | 失败语义统一（何时 fail-fast，何时 collect-all） | 编译 19 个组件时"一个失败是否停" |

**R4 验收**：每篇 ADR 含「背景 / 备选方案 / 决策 / 后果 / 何时应推翻」，且至少一篇的结论是
"维持现状，理由如下"（防止为改而改）。

---

### R5 工程化打磨

| 项 | 要求 |
| --- | --- |
| 统一入口 | `Makefile`：`make check`（语法+lint+契约测试）、`make bench`、`make images`、`make all` |
| 门禁 | `scripts/dev/lint.sh`：`bash -n` + shellcheck + 危险模式静态扫描（`rm -rf $`、`|| true`、未引号变量）接入 CI |
| 测试 | `tests/` 用 bats（或纯 bash 断言）覆盖纯函数：参数解析、跳过判据、repodata 收集、指纹计算 |
| 可观测性 | 统一日志格式 `[时间][级别][阶段] msg`；每次运行产出 `run-summary.json`（阶段/耗时/产物/失败原因） |
| 安全 | 凭据只走环境变量/凭据文件，禁止命令行 `-u`；`set -x` 默认关闭，`DEBUG=1` 开启 |
| 文档 | 每个入口 `--help` 自解释；README 只留 3 条主路径；决策进 ADR |
| 依赖 | 明确列出宿主依赖（bash≥4.4、docker、python3、jq、curl）并在 preflight 校验 |

**R5 验收**：`make check` 一条命令本地全绿；README 主路径 3 条且均实测可跑；无脚本依赖 `set -x` 才能调试。

---

## 5. 验收标准汇总（Definition of Done）

- [ ] R1：`bench.sh` 基线 + 优化后对照表；warm ≥5×，依赖解析/publish ≥20×
- [ ] R2：代码 ≤10,000 行（Q1=A；Q1=B 则为 ≈12,100 并重新确认）；契约测试全绿；差异审计表完整
- [ ] R3：边界清单覆盖 10 维度；P0 清零；每条有回归用例
- [ ] R4：≥5 篇 ADR，含至少 1 篇"维持现状"
- [ ] R5：`make check` 全绿；README 三主路径实测通过
- [ ] 全程无 `git push --force`、无删除未打 tag 的历史线

---

## 6. 范围与影响面

**改动**：`scripts/lib/`（新增）、`scripts/system/init-no-docker/`（收敛）、
`scripts/build/{ambari,bigtop,ambari3,bigtop3}/`（收敛）、`scripts/build/docker/`（修复+缓存）、
`scripts/build/jenkins/`（修复+去重）、`Jenkinsfile`、`jenkins/`（去重）、`tests/`、`docs/adr/`。

**不动**：`patch*/**/*.diff`、`assets/`（jar/二进制）、`plugin/`、`.docs/` 图片、`docker-compose.yaml`。

**影响下游**：Jenkins Job 参数（保持兼容）、README 中给出的命令（保持兼容）、
`analysis/` 里历史排查记录的引用路径（迁移后在旧路径留 stub 或在审计表说明）。

---

## 7. 约束、风险与回滚

| 项 | 说明 | 应对 |
| --- | --- | --- |
| 无法本地验证 | 本机为 macOS，链路目标是 el8 / Kylin / Ubuntu；`docker` 27.5.1 可用但无内网 Nexus | 静态验证 + 契约测试 + CI 实跑；验收表标注"待 CI 验证" |
| 内网依赖 | Nexus `192.168.100.103:8081`、代理 `192.168.100.107:7890` 在本机不可达 | 不改默认值，仅参数化；文档标注"生产值" |
| 历史线删除 | README 明确"历史版本入口保留" | 归档前必须打 tag，见 Q1 |
| 大改动风险 | 一次改 8,000 行不可审 | 按 M2 分 6 个 PR，每 PR ≤1 个簇，独立可回滚 |
| 回滚 | 每个 PR 只做"迁移+等价"或"修复"，不混合 | `git revert` 单 PR 即可恢复 |

---

## 8. 交付物清单

1. 本文档（需求基线）
2. `analysis/2026-12-XX-edge-cases.md`（R3 清单）
3. `docs/adr/ADR-{1..6}.md`（R4）
4. `scripts/lib/*.sh`、`tests/`、`scripts/dev/{lint,bench}.sh`、`Makefile`（R2/R5）
5. 6 个重构 PR + 修复 PR（R1/R2/R3）
6. `analysis/2026-12-XX-refactor-report.md`（前后对照：行数、重复率、基线耗时、缺陷数）

---

## 9. 里程碑与执行顺序

| 里程碑 | 内容 | 出口条件 |
| --- | --- | --- |
| M0 | 需求确认（本文档） | 第 10 节 3 问有答复 |
| M1 | 护栏：契约清单 + `lint.sh` + `bench.sh` + 基线数据 | `make check` 可跑，基线 JSON 落盘 |
| M2 | 去重：A→B/C→D→E→F→G 六个 PR | 代码 ≤10,000 行（含 Q1=A 的归档），契约测试全绿 |
| M3 | 性能：幂等/缓存/并行 + 复测 | R1 验收表达标 |
| M4 | 健壮性：P0/P1 修复 + 回归 | 清单 P0 清零 |
| M5 | 打磨：ADR、README、run-summary | DoD 全绿 |

> 顺序不可颠倒：**先 M1 建护栏，再 M2 删代码**。没有契约测试就删代码 = 制造不可见回归。

---

## 10. 待确认问题（影响方案，不确认不开工）

**Q1｜历史版本代码能否归档？**
`scripts/build/{ambari,bigtop}/build1_0_*.sh`、`scripts/build/{ambari3,bigtop3}/` 旧发行版目录
（实测 3,679 shell 行）是"删一半代码"的最后一块拼图，但 README 写的是"历史版本构建入口保留"。
- 选项 A：打 tag 后归档到 `archive/`（推荐，行数达标且可取回）
- 选项 B：只做参数化保留在原位（总量 ≈12,100 行，−40%，达不到 −50%）
- 选项 C：直接删除（不推荐，破坏 README 承诺）

**Q2｜Jenkins Job 参数集能否收敛？**
目前 20+ 个 Job、每个 9 个参数、4 处 XML 各写一遍。收敛为"1 套参数模板 + 差异化覆盖"会改变
Job 的 `config.xml`。若下游有系统按参数名硬编码调用，需要保留兼容层。是否允许？

**Q3｜性能验收在哪跑？**
本机无法复现 el8 构建与 Nexus。R1 的基线必须在内网 CI 上跑。
是否授权我在 M1 阶段提交 `bench.sh` 并在 Jenkins 上执行一轮采集（需要能访问 8089/8081）？

---

## 附：与现有文档的关系

| 文档 | 关系 |
| --- | --- |
| `README.md` | 对外使用说明；本次只改「主路径」与「历史版本」两节 |
| `docs/build-and-release.md` | 构建生产说明；重构后需同步入口与参数 |
| `analysis/2026-12-06-ci-fix.md`、`2026-12-07-ambari-310-rpm-ci-fix.md` | 历史排查记录，**不改**；其结论（代理注入、缓存复用）是 R1.2 的输入 |

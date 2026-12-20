# SkyWalking 1.1.0.0 UI 组件开发与测试记录

> 日期：2026-12-19（Asia/Shanghai）  
> 目标主机：`fireflyer@192.168.100.103`；测试主机/node1：`ambari-cluster`（Rocky Linux 8 x86_64）  
> 状态：**1.1.0.0 开发、单元测试、静态校验、确定构建和本地集成冒烟已完成**（第 1–6 节为开发阶段记录）。
> 后续用户批准方案 B 迁移：1.1.0.0 用于首次部署，其 live 模板检查缺陷由修正版 **1.1.0.1** 解决并完成最终验收；见第 7 节与
> [skywalking-ui-acceptance.md](skywalking-ui-acceptance.md)。  
> 设计提示词：[2026-12-19-skywalking-ui-mpack-prompt.md](../../docs/2026-12-19-skywalking-ui-mpack-prompt.md)  
> 包：[mpacks/skywalking](../mpacks/skywalking/)（本记录对应源码 `1.1.0.0`；最终包 `1.1.0.1`）

## 1. 范围

新增 `SKYWALKING_UI` 独立组件，使用 Apache SkyWalking Horizon UI 1.1.0 和
Node.js 24.24.0 LTS；它与 `SKYWALKING_SERVER` 同属 `SKYWALKING` 服务，新增独立 systemd
单元、配置、登录认证、服务检查和版本检查。OAP 软件仍为 11.1.0，不改变 OAP 的存储配置。

当前实际部署仍为 `ambari-cluster` node1 上的 **1.0.0.1**；1.1.0.0 源码已同步到
`/home/fireflyer/work/ambari-mpacks`，但没有导入该集群、没有部署。

## 2. 实现文件

- 新组件定义：`SKYWALKING_UI`，MASTER，cardinality 1；新增 `VERSION_CHECK` 自定义命令。
- `package/scripts/ui.py`：UI 组件生命周期入口，拓扑字段为 `ui_host` 和 `server_host`。
- `package/scripts/ui_runtime.py`：UI 配置、Node/Horizon 软件校验、systemd 配置、启动/停止、
  健康检查、版本检查、配置 marker 和 OAP query/admin 连通性检查。
- `package/scripts/skywalking_ui_archive.py`：UI 归档解包；见第 5 节的符号链接例外。
- `package/scripts/skywalking_errors.py`：OAP/UI 共用的结构化 `CheckFailure`。
- `package/scripts/runtime.py`、`service_check.py`：按主机执行 OAP 或 UI 本地检查，并检查
  UI 配置指向的 OAP query/admin 端点。
- `quicklinks/quicklinks.json`：`SkyWalking UI` → `SKYWALKING_UI`，端口属性 `ui_port`。
- `configuration/skywalking-env.xml`：新增 `ui_*` 基本配置；不新增配置类型，不改变 OAP 配置名。
- `source.json` / `mpack.json`：版本、组件、软件来源、Node/UI 摘要、归档注意项。
- `tests/test_skywalking.py`：由 15 项扩展到 24 项。
- `README.md`：组件安装、配置、拓扑限制和 1.1.0.0 开发状态。

## 3. 配置与安全边界

- `ui_port` 默认 8081；不得与 OAP `rest_port`、`grpc_port`、admin `17128`/`17129` 冲突。
  本集群 node1 的 8081 当前由 Pinpoint collector 占用，后续部署必须使用空闲端口（预研用
  18082）。
- `ui_oap_query_url` 默认空，推导 `http://<SKYWALKING_SERVER host>:<rest_port>`；
  `ui_oap_admin_url` 默认空，推导 `http://<SKYWALKING_SERVER host>:17128`。
- 管理员认证使用 `ui_admin_username` 和 `ui_admin_password_hash`。hash 是由 Horizon UI
  自带 `argon2` 生成的 Argon2id hash；Ambari 配置保存的是 hash，不是明文密码。
- `ui_templates_mode` 默认 `live`；本地测试使用 `readonly`，未向现有 OAP 写入模板。
- OAP query/admin URL 只接受无 userinfo/query/fragment/子路径的 http(s) base URL。
- `ui_source_url`、`ui_node_source_url` 只接受 HTTPS 镜像；默认源和归档摘要固定在 `source.json`。
- 运行期配置 `/etc/skywalking-ui/horizon.yaml` 为 0600、属主 `skywalking`；runtime.json
  不含管理员 hash。`horizon.yaml` 使用 JSON 语法，是合法 YAML。
- 启动前检查 OAP query `/healthcheck`，`live` 模式还检查 admin
  `/ui-management/templates`；UI 启动等待 `/api/health`。
- 服务检查在 OAP 主机执行完整 OAP 本地检查，在 UI 主机执行完整 UI 本地检查，并验证 UI 指向
  的 OAP query/admin 端点。未分配 UI 时只做 OAP 检查。
- UI 的 `VERSION_CHECK` 报告 UI/Node 版本、systemd 状态、配置 marker 和 health。
- 单 UI 实例、本地会话；LDAP/SSO、AI、MCP 管理、登录审计、debug wire log、多实例会话共享和
  UI HA 不在本次实现范围。

## 4. 验证结果

| 检查 | 结果 |
| --- | --- |
| 静态校验 | `ambari-mpack --json validate mpacks/skywalking`：20 个文件，`STATIC`，版本 `1.1.0.0` |
| 本包单元测试（本机） | 24 tests，Python 3.14.3：`OK` |
| 本包单元测试（目标） | 24 tests，Python 3.6.8：`OK` |
| 全仓库回归 | **874 tests**，`FAILED (failures=9, errors=6)`；失败/错误计数与 850-test 基线相同，SkyWalking 的 24 项全部通过；其余为既有包/环境问题 |
| 构建 | 两次独立构建一致；`skywalking-1.1.0.0.tar.gz` 28 个文件，SHA-256 `fac6ff154cf9b67f757338a31323c914a2609136aa20f48fb3cb17a8380e2116`；bundle SHA-256 `3fb25f60a72330949281544c9d32d308b5730b11f2eacc21adc23906f49a9532` |
| 构建卫生 | 归档中无 `__pycache__`、`.pyc`、`.DS_Store`；包含 Node/UI 组件脚本和元数据 |

### 4.1 真实软件和配置集成冒烟

在 node1 上用临时根目录（路径加 `verified_archive.ROOT/CACHE` 补丁，不写 `/opt`、`/etc`、
systemd 或 Ambari 元数据）完成：

- 使用共享 `verified_archive` 安装 Node 24.24.0 和 Horizon UI 1.1.0，receipt 身份分别为
  `nodejs` 和 `skywalking-ui`；`installed_software()` 验证 Node `v24.24.0`、UI 包名为
  `@skywalking-horizon-ui/bff`、版本 `1.1.0`。
- 使用 `ui_runtime.configure()` 生成临时 `horizon.yaml`、`runtime.json` 和 systemd 调用参数；
  配置以 `readonly` 模式生成，runtime.json 不含管理员 hash。配置捕获到的 systemd 调用为
  `User=skywalking`、`HORIZON_CONFIG=<临时 horizon.yaml>`、`NODE_ENV=production`、
  `ExecStart=<node> <ui-home>/server.js`。
- 以 `skywalking` 用户使用上述生成配置启动 Horizon UI，`/api/health` 返回 HTTP 200 和
  `{"status":"ok","version":"1.1.0"}`；根路径返回 200；`ui_runtime.ui_health()` helper 返回
  status 200、version 1.1.0。日志仅有 `session.cookieSecure` 为 false 的提示。
- 用生成配置检查 OAP：`http://node1.ambari-cluster.local:12800/healthcheck` 和
  `http://node1.ambari-cluster.local:17128/ui-management/templates` 均返回 200。
- 预研阶段（在正式组件代码前）另外验证了本目录之外的临时 Horizon UI 实例使用 Node 24.24.0
  与真实 Argon2id hash 时 `/api/auth/login` 返回 200；测试口令未保存、未写入仓库。
- 冒烟使用的临时进程、目录和归档均已在 node1 和宿主清理；没有写入 OAP 模板存储，没有启动
  systemd 单元，没有导入或修改 Ambari。

### 4.2 归档符号链接例外

官方 Horizon UI 1.1.0 二进制归档包含一个指向发行根目录之外的 pnpm 工作区链接：

```
node_modules/.pnpm/node_modules/@skywalking-horizon-ui/bff -> ../../../../../apps/bff
```

共享 `verified_archive` 的有意安全策略会拒绝任何离开发行根目录的链接。1.1.0.0 的
`skywalking_ui_archive.py` 在**先校验官方 SHA-512、仍由共享 installer 执行下载/缓存/receipt/
锁**的前提下，仅跳过这个确切的 member（路径和目标都必须匹配）；任何其他越界链接继续拒绝。
单元测试同时验证了已知链接被跳过、未知链接仍失败；真实归档解包、安装和启动在 node1 上通过。

## 5. 尚未执行

- 未把 1.1.0.0 导入 `ambari-cluster` 的 Ambari 管理包目录，未执行 IMPORT/UPDATE/ENABLE。
- 未向现有 `SKYWALKING` 服务添加 `SKYWALKING_UI` 组件，未配置 `ui_port` 或管理员 hash，
  未启动真实 systemd 单元；正式 systemd 启动/停止、Ambari 服务检查和版本检查、集群服务检查
  仍需部署验收。
- 未刷新 HAProxy、未修改 `portal.json`/`proxy-manifest.json`，未验证真实 Quick Link 替换；
  设计目标仍是同一个 SkyWalking 路由组、不新增门户端口顺延。
- 未发布 1.1.0.0 到 Nexus；已构建产物目前只在目标机临时构建目录
  `/tmp/skywalking-work/dist-1.1.0.0/`。源码、测试、文档和 `release.json` 已同步到
  `/home/fireflyer/work/ambari-mpacks`，但未导入、未部署。
- 未执行浏览器页面点击验收；未测试 live 模板写入（只验证了 OAP admin 模板 API 和生成配置
  的只读启动）。

## 6. 后续部署前需要确认

以下为开发结束时列出的部署前计划；后续已由用户批准按方案 B 执行，最终结果见第 7 节和验收记录。

1. 选择后续部署主机与空闲 UI 端口（当前 node1 的 8081 冲突；预研使用 18082）。
2. 生成并设置管理员 Argon2id hash；按期望明确选择 `live` 或 `readonly` 模板模式。
3. 在维护窗口中完成 1.1.0.0 导入、定义更新、把 `SKYWALKING_UI` 组件添加到服务并启动，
   然后刷新 HAProxy、执行双组件 SERVICE_CHECK/VERSION_CHECK 和应用登录验收。
4. 决定是否把 1.1.0.0 构建产物发布到 Nexus `ambari-env`（源码已同步到
   `/home/fireflyer/work/ambari-mpacks`，但未导入/部署）。

## 7. 1.1.0.1 修正与最终部署

- 用户批准方案 B。直接 1.0.0.1 → 1.1.0.0 的 UPDATE 规划被 Ambari mpack planner 以
  `Changing an in-use component set requires an explicit migration` 拒绝；随后备份、停止并删除
  原 `SKYWALKING` 服务（Ambari 元数据），重新 `ADD_SERVICE` OAP+UI，安装、配置、启动并刷新
  HAProxy。ES 数据和 OAP 安装/配置未删除。
- 1.1.0.0 首次启动后，UI 的 health/登录正常，但 SERVICE_CHECK 请求 1227 失败：live 模式向
  OAP 写入了 420 个默认模板，`/ui-management/templates` 响应约 1,519,756 bytes，超过 1 MiB
  的小健康响应上限。1.1.0.1 将 `oap_admin_health` 改为按完整响应读取，新增回归测试
  `test_oap_admin_health_accepts_large_live_template_response`。
- 1.1.0.1 验证：静态 20 文件、25 项本包测试（Python 3.14.3/3.6.8）、全仓 875 tests
  （9 failures/6 errors，SkyWalking 25 项全部通过）；两次构建一致：
  `skywalking-1.1.0.1.tar.gz` SHA-256
  `68269585a467c201bf8264a9bc586b34f1faf2b3134d751faa6d186d1ed63338`，bundle
  `mpackstore.bundle.tar.gz` SHA-256
  `0797644dcd3293a1104d19be4b9fb2e7a3f3f4b1afdff5f7ea64af3047e78aae`。
- 1.1.0.1 IMPORT operation `d9673067-7720-4b55-9c59-75b9ec060b94`，UPDATE operation
  `81584a7f-ccd9-4014-ac6f-9903fa8d0192`，最终 effective snapshot
  `eace2cc89699d721f21732bd5f2b8d701cbbe97c9adc6710c9966c040a50f69b`；服务与两个组件均
  `STARTED`。最终 SERVICE_CHECK（请求 1229）、两个 VERSION_CHECK（1230/1231）、HAProxy 刷新
  （1232）和 HAProxy 服务检查（1233）均通过；经门户登录与
  `/api/auth/me`、`/api/cluster/state` 实测 200。
- 最终门户链接为 <http://192.168.100.103:18123/>；1.1.0.1 尚未上传 Nexus，浏览器点击式验收
  未执行。完整操作/请求 ID 和观察见 [skywalking-ui-acceptance.md](skywalking-ui-acceptance.md)。

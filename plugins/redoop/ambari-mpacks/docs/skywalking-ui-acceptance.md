# SkyWalking Horizon UI 组件部署与验收记录

> 日期：2026-12-19（Asia/Shanghai）  
> 状态：**已部署并完成验收**。最终运行包 **`skywalking` 1.1.0.1**（Horizon UI 1.1.0 + Node.js 24.24.0 LTS）；服务 `SKYWALKING` 位于 `ambari-cluster` node1，组件 `SKYWALKING_SERVER`、`SKYWALKING_UI` 均 `STARTED`。  
> 设计提示词：[2026-12-19-skywalking-ui-mpack-prompt.md](../../docs/2026-12-19-skywalking-ui-mpack-prompt.md)  
> 开发测试记录：[skywalking-ui-development.md](skywalking-ui-development.md)  
> 安装与配置说明：[skywalking-ui-install.md](skywalking-ui-install.md)  
> 结构化证据：[skywalking-ui-evidence.json](skywalking-ui-evidence.json)  
> 当前包路径：`mpacks/skywalking`（源码版本 `1.1.0.1`）

## 1. 访问方式与凭据

- 服务门户：<http://192.168.100.103:18080/>，其中 **SkyWalking UI** 入口当前为
  <http://192.168.100.103:18123/>。该端口在本迁移之前已由既有 33-link 门户分配；
  本次只替换了 SkyWalking 的服务链接，未新增或改变其他服务的端口。
- 管理员用户名：`admin`。
- 管理员口令**不写入仓库、文档、日志或报告**。目标机上的 0600 文件为
  `/home/fireflyer/.config/skywalking-ui-admin.pw`；对应的 Argon2id hash 文件为
  `/home/fireflyer/.config/skywalking-ui-admin.hash`。
- UI 使用本地认证；`ui_cookie_secure=false` 仅适用于当前 HTTP 门户。修改管理员口令需要
  用 Horizon UI 自带 `argon2` 重新生成 hash，并更新 Ambari 的 `ui_admin_password_hash`。

## 2. 部署约束与迁移路径

用户确认采用**方案 B**，以保留“同一 `SKYWALKING` 服务内独立 `SKYWALKING_UI` 组件”的
架构。直接对已部署的 `SKYWALKING` 服务做 1.0.0.1 → 1.1.0.0 原地 UPDATE 的规划请求被拒绝：

```json
{
  "code": "UNSUPPORTED_OPERATION",
  "message": "Changing an in-use component set requires an explicit migration",
  "service": "SKYWALKING"
}
```

执行路径为：备份 → 停止原服务 → 删除 Ambari 服务 → 启用 1.1.0.0 定义 → 重新
`ADD_SERVICE`（OAP + UI，node1）→ 安装 → 配置管理员 hash → 启动 → 刷新 HAProxy → 验收。
原 Elasticsearch 服务、OAP 软件安装、OAP 配置/运行目录未删除；1.1.0.1 的最终服务检查确认
OAP `storage_authenticated=true`。

迁移前备份位于目标机
`/home/fireflyer/skywalking-ui-migration-backup-20261219`（0700）。其中包含当前服务/配置 JSON、
OAP `/etc/skywalking` 与 unit 打包、完整 Ambari 数据库 dump（约 394 MB）、SHA256SUMS 和本次
migration helper/请求文件；该目录受保护，不应纳入仓库或公开共享。

## 3. 包与构建验证

### 3.1 1.1.0.1 最终包

- 静态校验：20 个文件，`STATIC`，版本 `1.1.0.1`。
- 本包测试：**25 tests**，Python 3.14.3 与 3.6.8 均 `OK`。
- 全仓库回归：**875 tests**，`FAILED (failures=9, errors=6)`；失败/错误为既有的其他包/
  测试环境问题，SkyWalking 的 25 项全部通过。
- 两次独立构建一致：
  - `skywalking-1.1.0.1.tar.gz`：SHA-256
    `68269585a467c201bf8264a9bc586b34f1faf2b3134d751faa6d186d1ed63338`
  - `mpackstore.bundle.tar.gz`：SHA-256
    `0797644dcd3293a1104d19be4b9fb2e7a3f3f4b1afdff5f7ea64af3047e78aae`
- 1.1.0.1 归档共 28 个文件，无 `__pycache__`、`.pyc` 或 `.DS_Store`。

1.1.0.0 的构建为 `skywalking-1.1.0.0.tar.gz`
`fac6ff154cf9b67f757338a31323c914a2609136aa20f48fb3cb17a8380e2116`，bundle
`3fb25f60a72330949281544c9d32d308b5730b11f2eacc21adc23906f49a9532`；它在迁移中先被部署，
后由 1.1.0.1 取代。

### 3.2 1.1.0.0 首次部署暴露的缺陷与 1.1.0.1 修正

1.1.0.0 启动后，UI 已正常服务 `/api/health`、根页面和本地管理员登录，但服务检查
（请求 **1227** / task **3328**）失败：

```text
SkyWalking UI verification failed on node1.ambari-cluster.local:
SkyWalking OAP admin template API returned an invalid response
```

根因：`ui_templates_mode=live` 启动后，OAP
`/ui-management/templates` 返回 **420** 个模板、约 **1,519,756 bytes**；1.1.0.0 的
`oap_admin_health` 使用全局 1 MiB 的 `MAX_RESPONSE` 上限，因而把正常的模板响应判为无效。
该问题同时会影响之后带 live 模板的 UI 启动/重启检查。

1.1.0.1 将 `_http_get` 的响应上限改为可选参数，保留 1 MiB 用于普通小健康响应，但让
`oap_admin_health` 以 `max_bytes=None` 读取完整的模板响应；新增回归测试
`test_oap_admin_health_accepts_large_live_template_response`。修正后服务检查和两个组件的
版本检查均通过。

## 4. 迁移与操作证据

| 步骤 | 证据 |
| --- | --- |
| 停止原 SKYWALKING | 请求 **1222** / task **3323** `COMPLETED`；OAP `ambari-skywalking-oap.service` 为 `inactive`，服务为 `INSTALLED` |
| 删除原 Ambari 服务 | `DELETE .../services/SKYWALKING` HTTP **200**；随后 GET 为 **404** |
| IMPORT 1.1.0.0 | operation `331507b6-b492-4503-8782-73dd9fd47cb5`，`SUCCEEDED`，generation **292**；plan `64f095e4-fb1b-4d06-b649-1a18a6edffa0`；effective snapshot `94ac747d...`（未变） |
| UPDATE 1.0.0.1 → 1.1.0.0 | operation `627ee93a-3834-4eeb-9e3c-6387957d3d93`，`SUCCEEDED`，generation **293**；plan `9e7a969c-b1e0-4c5b-83e2-40ef52c32e5f`；effective snapshot `274d01ceba591250847e4a3367f5257db46498a0fb6179da7fc916736ad2316b` |
| ADD_SERVICE（OAP+UI） | 请求 **1223** `COMPLETED`；tasks **3324**（`SKYWALKING_SERVER`）/ **3325**（`SKYWALKING_UI`）均 `APPLIED` |
| 1.1.0.0 START | 请求 **1226** `COMPLETED`；tasks **3326**/**3327** 均 `APPLIED`；UI `configuration_applied=true`、`oap_ready=true`、port **18082** |
| 1.1.0.0 SERVICE_CHECK | 请求 **1227** / task **3328** `FAILED`；原因见第 3.2 节 |
| 1.1.0.0 后首次刷新 HAProxy | 请求 **1228** / task **3329** `COMPLETED`；开始显示 `SkyWalking UI` |
| IMPORT 1.1.0.1（修正版） | operation `d9673067-7720-4b55-9c59-75b9ec060b94`，`SUCCEEDED`，generation **294**；plan `152f09a3-4e2f-4d48-8c97-8b5576d60401`；effective snapshot `274d01ce...`（未变） |
| UPDATE 1.1.0.0 → 1.1.0.1 | operation `81584a7f-ccd9-4014-ac6f-9903fa8d0192`，`SUCCEEDED`，generation **295**；plan `3994a8cd-77d1-40c8-a138-3250394698d0`；effective snapshot **`eace2cc89699d721f21732bd5f2b8d701cbbe97c9adc6710c9966c040a50f69b`** |
| 最终 SERVICE_CHECK | 请求 **1229** / task **3330** `COMPLETED`、`APPLIED`；OAP `configuration_applied=true`、`storage_authenticated=true`、admin/query 端点 200；UI `templates_mode=live`、Node `v24.24.0`、UI `1.1.0`、health 200 |
| 最终 VERSION_CHECK | 请求 **1230** / task **3331**（`SKYWALKING_SERVER`）`COMPLETED`；请求 **1231** / task **3332**（`SKYWALKING_UI`）`COMPLETED` |
| 最终 HAProxy 刷新 | 请求 **1232** / task **3333** `COMPLETED`；definition snapshot `eace2cc8...`，`proxy_links=33`，`reloaded=true`，config SHA-256 `1fd41cb6...`，manifest SHA-256 `38047529...` |
| HAProxy 服务检查 | 请求 **1233** / task **3334** `COMPLETED`；listeners 18080、18100–18132 已检查，`portal_checked=true` |

控制记录 `control/global` 的 active release 为 **`skywalking/1.1.0.1`**，当前无挂起操作。

## 5. 最终运行状态与路由验收

- Ambari 服务 `SKYWALKING` 为 `STARTED`；`SKYWALKING_SERVER` 与 `SKYWALKING_UI` 均为
  `STARTED`；两个 host component 在 node1 均为 `STARTED`。
- OAP：unit active；REST/GraphQL **12800**、gRPC **11800**、admin **17128**；直接
  `/healthcheck` 与 `/ui-management/templates` 为 200。UI：unit active；监听
  `0.0.0.0:18082`；Node **v24.24.0**、Horizon UI **1.1.0**；`/api/health` 返回
  `{"status":"ok","version":"1.1.0"}`，根页面 200。
- 当前 `skywalking-env` 配置标签为 `SKYWALKING_UI_DEPLOY_1797645936`（version 4），
  `ui_port=18082`、`ui_templates_mode=live`、`ui_admin_username=admin`；管理员 hash 以
  PASSWORD 类型保存，UI 运行时已成功解密并验证登录。`skywalking-jvm`/`skywalking-oap-env`
  沿用重新添加服务时保存的 JKS truststore 和 ES 超时/副本配置。
- HAProxy 门户刷新前后均为 **33** 个链接；仅 SkyWalking 的 link id/
  component/label 从 `skywalking-skywalking-server`/`SkyWalking OAP Health` 变为
  `skywalking-skywalking-ui`/`SkyWalking UI`。其余链接 URL 未改变；`portal.json`
  中 SkyWalking UI 为 <http://192.168.100.103:18123/>。
- 经 HAProxy 门户（端口 18123）实测：`/api/health` 返回 200/版本 1.1.0；根页面 200；
  `POST /api/auth/login` 返回 **200**，本地认证、用户 `admin`、角色 `admin`、landing route
  `/operate/cluster`；`/api/auth/me`、`/api/cluster/state` 和 `/` 均返回 200。工作区本机也可
  访问 <http://192.168.100.103:18123/> 并得到 200。

## 6. 尚未执行与限制

- **浏览器点击式 UI 验收未执行**；已执行 HTTP 根页面、经门户的管理员登录、
  `/api/auth/me`、`/api/cluster/state` 和路由检查。
- 1.1.0.1 是一次定义/控制脚本修正，更新时没有额外重启 OAP/UI，服务保持 `STARTED`；
  修复后的 live-template 检查路径已由最终 SERVICE_CHECK/VERSION_CHECK 使用最终快照实测。
- 本次未将 1.1.0.1 上传 Nexus；未修改其他服务或 HAProxy 端口分配。没有实现
  UI HA、多实例会话共享、LDAP/SSO、AI/MCP 管理、登录审计或 debug wire log。
- 迁移期间 OAP/UI 有维护窗口停机；外部 Elasticsearch 数据和 OAP 安装目录未删除。
  迁移备份保留，便于后续审计或回滚核对。

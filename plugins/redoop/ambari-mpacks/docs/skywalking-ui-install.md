# SkyWalking Horizon UI 组件安装与配置说明

> 适用于 `skywalking` **1.1.0.1**（Horizon UI 1.1.0、Node.js 24.24.0 LTS）。  
> 状态：**已于 2026-12-19 在 `ambari-cluster` node1 部署并验收**；最终生效版本为
> `skywalking/1.1.0.1`。1.1.0.0 的 live 模板响应上限问题由 1.1.0.1 修正，详见
> [skywalking-ui-acceptance.md](skywalking-ui-acceptance.md)。历史版本 1.0.0.1 未含 UI。  
> 设计提示词：[2026-12-19-skywalking-ui-mpack-prompt.md](../../docs/2026-12-19-skywalking-ui-mpack-prompt.md)

## 1. 组件与前置条件

`SKYWALKING_UI` 是 `SKYWALKING` 服务中的独立组件，不是独立 Ambari 服务，也不安装进
`SKYWALKING_SERVER` 进程：

- OAP 仍为 **11.1.0**，已配置并运行，query/REST 和 admin 端口可被 UI 主机访问。
- UI 软件来自官方 `apache-skywalking-horizon-ui-1.1.0-bin.tar.gz`（SHA-512 见 `source.json`）。
- Node.js 使用固定版本 **24.24.0 LTS** 的 linux-x64 归档；不使用系统旧 Node，不执行
  `npm install`/`pnpm install`。
- UI 与 OAP 可在同一主机或不同主机；UI 组件要求先分配 `SKYWALKING_SERVER`。
- UI 默认端口 8081。本集群 node1 当前 8081 由 Pinpoint collector 占用，部署时必须选择空闲
  `ui_port`（本次部署使用的是 18082）。
- 预留磁盘：UI 解压约 244 MB、Node 解压约 208 MB；`/var/cache/ambari-mpacks` 还会缓存
  两个归档（约 100 MB）。
- 如果使用 `ui_templates_mode=live`，OAP admin `17128`（或 `ui_oap_admin_url` 指向的地址）
  必须可达；Horizon UI 会向 OAP 的 ui-management 模板存储写入默认模板。`readonly` 不写入。

## 2. UI 配置项

配置继续放在已有 `skywalking-env` 中，属性名如下：

| 属性 | 默认 | 建议/说明 |
| --- | --- | --- |
| `ui_port` | `8081` | UI HTTP 监听端口；与 `rest_port`、`grpc_port`、admin `17128`/`17129` 冲突会被拒绝 |
| `ui_oap_query_url` | 空 | 可选 OAP query/GraphQL base URL；留空由 OAP 主机和 `rest_port` 推导 |
| `ui_oap_admin_url` | 空 | 可选 OAP admin base URL；留空由 OAP 主机和 17128 推导 |
| `ui_admin_username` | `admin` | 本地管理员用户名 |
| `ui_admin_password_hash` | 空 | 初始化 UI 前必填；Argon2id password hash，类型 PASSWORD |
| `ui_templates_mode` | `live` | `live` 使用 OAP 模板 API；`readonly` 只用内置模板 |
| `ui_session_ttl_minutes` | `60` | 会话 TTL，1–10080 分钟 |
| `ui_cookie_secure` | `false` | 经 HTTPS 提供 UI 时设为 `true` |
| `ui_source_url` | 空 | 可选 HTTPS 镜像；摘要必须仍匹配固定 Horizon UI SHA-512 |
| `ui_node_source_url` | 空 | 可选 HTTPS 镜像；摘要必须仍匹配固定 Node SHA-512 |

`ui_oap_query_url`/`ui_oap_admin_url` 只接受无 userinfo、query、fragment 和子路径的
http/https base URL。

## 3. 生成管理员密码 Argon2id hash

Horizon UI 没有默认账号。先通过安装流程让 UI 软件落到 UI 主机，再在 UI 主机用 Horizon UI
自带的 `argon2` 模块生成 hash；也可以使用其他可信的 Argon2id 工具生成同样格式的 hash。

```bash
read -r -s -p "SkyWalking UI admin password: " SW_UI_PASSWORD; echo
SW_UI_PASSWORD="$SW_UI_PASSWORD" \
NODE_PATH=/opt/ambari-mpacks/skywalking-ui/1.1.0/node_modules \
/opt/ambari-mpacks/nodejs/24.24.0/bin/node -e \
'const a=require("argon2");a.hash(process.env.SW_UI_PASSWORD,{type:a.argon2id}).then(h=>console.log(h)).catch(()=>{console.error("hash generation failed");process.exit(1)})'
unset SW_UI_PASSWORD
```

将输出的完整 `$argon2id$...` 字符串填入 Ambari 的 `ui_admin_password_hash`。不要在配置、
命令历史、仓库或日志中填写明文口令；不要复用其他部署的 hash。该属性的值为密码 hash，
Ambari 以 PASSWORD 类型保存，运行时渲染到受保护的 `horizon.yaml`，不写入 runtime.json 或
观察结果。

## 4. 安装与运行时行为

- 组件安装会安装 Node.js 24.24.0 到 `/opt/ambari-mpacks/nodejs/24.24.0`，Horizon UI 1.1.0 到
  `/opt/ambari-mpacks/skywalking-ui/1.1.0`，并使用共享 `verified_archive` 的 SHA-512、缓存、
  锁和 receipt 校验。
- Horizon UI 官方归档包含一个指向发行根目录外的 pnpm 工作区链接
  （`node_modules/.pnpm/node_modules/@skywalking-horizon-ui/bff -> ../../../../../apps/bff`）。
  该包先校验官方 SHA-512，仅跳过这个确切的悬空链接，其他离开发行根目录的成员/链接仍被拒绝。
- 配置写入 `/etc/skywalking-ui/horizon.yaml`（0600），运行元数据在
  `/etc/skywalking-ui/ambari/`，systemd 单元为 `ambari-skywalking-ui.service`。
- 启动前检查 OAP query `/healthcheck` 和（`live` 模式的）admin
  `/ui-management/templates`，启动后等待 UI `/api/health` 返回 `{"status":"ok"}`。
- 服务检查在 OAP 主机验证 OAP 本地状态，在 UI 主机验证 UI 本地状态，并检查 UI 配置指向的
  OAP query/admin 端点。`VERSION_CHECK` 同时报告 UI 版本、Node 版本和 health。
- 从 1.1.0.1 起，OAP admin 模板探针不再套用 1 MiB 的小健康响应上限；live 模式向 OAP
  模板存储写入大量模板后，服务检查和 UI 启动/重启检查仍能读取完整响应。

## 5. Quick Link 与 HAProxy

1.1.0.x 把原 `SkyWalking OAP Health` Quick Link 替换为 **SkyWalking UI**，组件
`SKYWALKING_UI`，路径 `/`，端口属性 `skywalking-env/ui_port`。OAP `/healthcheck` 保留为
内部检查探针。HAProxy `ambari_source=local` 会在刷新后自动读取新 Quick Link。本次部署已执行
`REFRESH_PROXY_CONFIG`，门户 33 个链接中 SkyWalking 由健康入口变为
<http://192.168.100.103:18123/> 的 `SkyWalking UI`；其他链接 URL 未改变。

## 6. 部署与验收状态

2026-12-19 在用户批准的方案 B 下完成迁移：备份 → 停止原 `SKYWALKING` 服务 → 删除 Ambari
服务 → 启用 1.1.0.0 → 用两个组件重新 `ADD_SERVICE` → 安装、配置管理员 hash、启动 →
刷新 HAProxy。1.1.0.0 的 live 模板服务检查发现 OAP 模板响应超过 1 MiB，修复后的
**1.1.0.1** 于同日导入并激活；当前服务/组件均 `STARTED`，active release
`skywalking/1.1.0.1`，effective snapshot
`eace2cc89699d721f21732bd5f2b8d701cbbe97c9adc6710c9966c040a50f69b`。

最终值：OAP 11.1.0，UI 1.1.0，Node 24.24.0；UI 端口 18082，门户链接 18123；OAP
`storage_authenticated=true`；SERVICE_CHECK、两个组件的 VERSION_CHECK、HAProxy 刷新与
HAProxy 服务检查均通过；经 HAProxy 的管理员登录/会话 API 均返回 200。细节、操作 ID 和失败
记录见 [skywalking-ui-acceptance.md](skywalking-ui-acceptance.md)。

本次未发布 1.1.0.1 到 Nexus，未执行浏览器点击式验收；未改变其他服务的门户端口。

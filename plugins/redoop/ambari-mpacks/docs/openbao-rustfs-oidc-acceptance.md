# OpenBao OIDC 管理 RustFS 权限：实现与验收记录（2026-12-19）

## 1. 目标与结论

将 OpenBao 2.7.4 作为 OIDC 身份提供方接入 RustFS 1.0.7，使 **RustFS Console SSO** 与
**STS AssumeRoleWithWebIdentity** 都由 OpenBao 的身份、用户密码/组和 claims 驱动；
RustFS 侧继续按自身 IAM 策略执行 S3 权限。

已实现并通过现场验收：

- OpenBao OIDC 提供方 `default` 对外 issuer：
  `http://192.168.100.103:18115/v1/identity/oidc/provider/default`。
- OpenBao 用户组 `readonly`、`readwrite` 直接映射 RustFS 内置策略
  `readonly`、`readwrite`（`groups` claim）。
- RustFS Console 登录页出现 `使用 OpenBao 登录`；OIDC 授权码流程可完成并返回
  Console 会话（程序化验证，见证据）。
- STS 下发 15 分钟 ID token → `AssumeRoleWithWebIdentity` 换取短期 S3 凭据；
  `readonly` 可读对象但不可写/列桶，`readwrite` 可读/写/列桶。
- 在 OpenBao 中把 `rustfs-readonly` 实体临时加入 `readwrite` 组后，新 token
  立即获得写/列权限；移出后新 token 恢复只读。证明权限由 OpenBao 身份组控制。
- 验收测试桶与临时对象均已清理；OpenBao 组已恢复。

> 截图中的 `加密与密钥 → KMS 配置` 是 **SSE-KMS 加密**页面（OpenBao Transit），
> 不是权限页面。本次权限集成使用 `身份与权限 → OIDC 配置` / OpenBao 身份组；
> KMS/Transit 未在本次配置。

## 2. 正确入口

| 用途 | 地址 |
| --- | --- |
| RustFS Console（OpenBao SSO 建议入口，固定到 node1） | <http://192.168.100.103:18134/rustfs/console/> |
| RustFS Console（HAProxy 门户，root 密码登录） | <http://192.168.100.103:18122/rustfs/console/> |
| OpenBao UI | <http://192.168.100.103:18115/ui/> |

注意：

- 用户给出的 `18117` 端口在 OpenBao UI 插入 HAProxy 门户后已顺延，当前返回 HTTP 400；
  应使用门户中的 `RustFS Console`（`18122`）或 SSO 固定入口 `18134`。
- RustFS 的 OIDC 进行中状态保存在单个节点本地。HAProxy 的 `18122` Console /`18121`
  API 会在 4 个节点间轮询，因此 **OpenBao SSO 必须使用固定 node1 的 `18134`**。
  为此在宿主新增 `/etc/nginx/conf.d/rustfs-openbao-18134.conf`：`/rustfs/console/`
  转发 node1:19001，其余（Admin API、callback、S3/STS）转发 node1:19000。
- 直接 root 密码登录 `18122` 不依赖 OIDC；截图中的登录状态即该方式。

## 3. 登录与使用方法

### 3.1 用 OpenBao 账号登录 RustFS Console

1. 打开 <http://192.168.100.103:18134/rustfs/console/>。
2. 点击 `使用 OpenBao 登录`，浏览器跳到 OpenBao 登录页。
3. 使用 OpenBao `userpass` 账号登录（不是 OpenBao root token）：
   - `rustfs-readonly`：映射 RustFS `readonly` 策略；
   - `rustfs-readwrite`：映射 RustFS `readwrite` 策略。

密码由初始化脚本随机生成，仅保存在 node1 的 root-only 文件：

```sh
# 在 192.168.100.103 上执行；不要把输出发到聊天/日志
sudo docker exec -it ambari-cluster-node1 python3 -c \
  'import json; d=json.load(open("/etc/ambari-openbao/secrets/rustfs-oidc-users.json")); print("rustfs-readonly", d["rustfs-readonly"]["password"]); print("rustfs-readwrite", d["rustfs-readwrite"]["password"])'
```

OpenBao OIDC 客户端配置保存在 `/etc/ambari-openbao/secrets/rustfs-oidc-client.json`
（root `0600`）；文档和证据 JSON 不包含任何密码、client_secret 或 token。

### 3.2 调整 RustFS 权限（通过 OpenBao 组）

RustFS 内置策略名为：`readonly`、`writeonly`、`readwrite`、`diagnostics`、`consoleAdmin`。
OpenBao identity group 名称与 RustFS 策略名一致；OpenBao ID token 的 `groups` claim
内容是实体的组名列表，RustFS 将其映射为策略。

- 加权限：在 OpenBao UI 的 Identity/Groups（或 API）将实体加入对应组，例如把
  `rustfs-readonly` 加入 `readwrite` 组。
- 减权限：从组中移除实体。
- 生效时间：新发起的 Console SSO 或新 ID token/STS 会话立即生效；已签发的短期 S3
  session 在过期前不会被撤销（当前 STS `DurationSeconds=900`）。

管理员可在 <http://192.168.100.103:18115/ui/> 用 OpenBao root token 登录后操作
`Access → Authentication → userpass`、`Identity → Entities/Groups`。不要把 root token
交给普通用户；日常用户只持有自己的 userpass 账号。

### 3.3 S3 客户端使用 STS（程序化）

1. 用户通过 OpenBao OIDC 授权码流程获得 ID token（`aud` 为 RustFS OIDC client ID，
   `groups` 为 OpenBao 组名）。
2. 将 ID token 交给 RustFS STS：

```sh
curl -sS -X POST http://192.168.100.103:18134/ \
  -d Action=AssumeRoleWithWebIdentity \
  -d Version=2011-06-15 \
  -d DurationSeconds=900 \
  --data-urlencode "WebIdentityToken=$OPENBAO_ID_TOKEN"
```

返回的临时 `AccessKeyId` / `SecretAccessKey` / `SessionToken` 用于 S3 API；
权限由 ID token 的 `groups` 映射出的 RustFS 策略决定。完整自动化示例见
[scripts/rustfs_openbao_oidc_test.py](support/openbao-rustfs-oidc/rustfs_openbao_oidc_test.py)
（在目标机运行需读取 node1 root-only secrets）。

## 4. 现场变更

### 4.1 OpenBao（2.7.4）

- 启用 `userpass/` auth，创建实体与组 `readonly`、`readwrite`。
- 创建 OIDC scopes：`profile`、`email`、`groups`；provider `default` 支持
  `scopes_supported=[email,groups,profile]`（`openid` 为内置 scope）。
- 创建 confidential client `rustfs-console`：
  - `client_id=5maWu12nK0RWFEGq5xzot3akn9QqBS9a`
  - redirect URI `http://192.168.100.103:18134/rustfs/admin/v3/oidc/callback/default`
  - `assignments=[allow_all]`，`key=default`，`id_token_ttl/access_token_ttl=15m`
- provider issuer 配置为公网入口 `http://192.168.100.103:18115`（OpenBao 会自动补
  `/v1/identity/oidc/provider/default`；直接写带路径的 issuer 会被 API 拒绝）。
- 创建 OIDC 身份令牌角色 `rustfs`（可选；实际 Console/STS 验收使用 provider 授权码流程的 ID token）。
- 客户端密钥/密码仅保存在 node1 `/etc/ambari-openbao/secrets/rustfs-oidc-client.json` 与
  `rustfs-oidc-users.json`（`root:root 0600`）。

### 4.2 RustFS（1.0.7，4 节点）

通过 Ambari `rustfs-environment/content` 追加 OIDC 变量（保留原有
`RUSTFS_REGION`、`RUSTFS_CHECK_UPDATE`、`RUSTFS_BUFFER_PROFILE`）：

- `RUSTFS_BROWSER_REDIRECT_URL=http://192.168.100.103:18134`
- `RUSTFS_OUTBOUND_ALLOW_ORIGINS=http://192.168.100.103:18115`
- `RUSTFS_IDENTITY_OPENID_ENABLE=on`
- `RUSTFS_IDENTITY_OPENID_CONFIG_URL=http://192.168.100.103:18115/v1/identity/oidc/provider/default`
- `RUSTFS_IDENTITY_OPENID_CLIENT_ID=<client_id>`
- `RUSTFS_IDENTITY_OPENID_CLIENT_SECRET=<secret>`（不写入本文档）
- `RUSTFS_IDENTITY_OPENID_SCOPES=openid,profile,email,groups`
- `RUSTFS_IDENTITY_OPENID_REDIRECT_URI=http://192.168.100.103:18134/rustfs/admin/v3/oidc/callback/default`
- `RUSTFS_IDENTITY_OPENID_REDIRECT_URI_DYNAMIC=off`
- `RUSTFS_IDENTITY_OPENID_DISPLAY_NAME=OpenBao`
- `RUSTFS_IDENTITY_OPENID_GROUPS_CLAIM=groups`
- `RUSTFS_IDENTITY_OPENID_ROLES_CLAIM=roles`
- `RUSTFS_IDENTITY_OPENID_EMAIL_CLAIM=email`
- `RUSTFS_IDENTITY_OPENID_USERNAME_CLAIM=preferred_username`

配置已保存为 Ambari service config version **3**，`rustfs-environment` tag
`RUSTFS_OPENBAO_OIDC_20261219_044933`（version 7）。变更前配置备份在目标机
`/home/fireflyer/work/rustfs-openbao-oidc-config-before.json`。

滚动重启记录：

- STOP 请求 **1274** / tasks 3379–3381：`COMPLETED`（node2–4）。
- START 请求 **1275** / tasks 3382–3384：`COMPLETED`（node2–4）。
- 发现 Ambari 服务级 START 未包含 `node1`（其组件状态为 `UNKNOWN`）：直接对
  node1 提交 START 请求 **1276** / task **3385**，结果为 `COMPLETED`、
  `outcome=APPLIED`、`configuration_applied=true`。
- 复核：node1–node4 四个 `ambari-rustfs` 均为 active，四节点均加载
  `RUSTFS_IDENTITY_OPENID_ENABLE='on'`；RustFS `/rustfs/admin/v3/oidc/providers`
  返回 `[{"provider_id":"default","display_name":"OpenBao"}]`。

### 4.3 宿主 nginx

新增 `/etc/nginx/conf.d/rustfs-openbao-18134.conf`，`nginx -t` 成功并 reload；
`http://192.168.100.103:18134/rustfs/console/` 返回 200（`<title>RustFS</title>`）。

## 5. 现场验收结果

证据汇总见 [openbao-rustfs-oidc-evidence.json](openbao-rustfs-oidc-evidence.json)；
原始 live/SSO 证据保存在目标机 `/home/fireflyer/work/openbao-rustfs-oidc-evidence.json`
和 `openbao-rustfs-console-sso-evidence.json`。

### 5.1 OIDC + STS + S3 权限

测试桶由 root 创建后清理；每个用户通过 OpenBao 授权码（PKCE S256）拿到 ID token，
再通过 RustFS STS 换取临时凭据：

| OpenBao 用户 | ID token groups | GET 已存在对象 | 列表 | PUT 新对象 |
| --- | --- | --- | --- | --- |
| `rustfs-readonly` | `["readonly"]` | 200 | 403 AccessDenied | 403 AccessDenied |
| `rustfs-readwrite` | `["readwrite"]` | 200 | 200 | 200 |

动态权限验证：

1. 将 `rustfs-readonly` 实体加入 OpenBao `readwrite` 组，新 ID token
   `groups=["readwrite","readonly"]`，PUT/列表变为 200。
2. 从 `readwrite` 组移除该实体，新 ID token `groups=["readonly"]`，PUT/列表恢复 403。
3. 测试后组已恢复；测试桶和对象均已清理（DELETE 均返回 204）。

### 5.2 Console SSO

- 以 `rustfs-readonly` 通过 OpenBao 授权码流程验证：RustFS
  `/rustfs/admin/v3/oidc/authorize/default` 返回 302 指向 OpenBao 公共地址；
  OpenBao authorize API 返回 200 且 state 匹配；RustFS callback 返回 302 到
  `/rustfs/console/` 且带临时 STS 会话 fragment，无 error。
- 无头 Chrome 渲染 RustFS 登录页可看到 `使用 OpenBao 登录`。
- **未执行真实浏览器点击式登录演练**；已通过程序化授权码流程和页面渲染验证。

## 6. 回滚与限制

- 回滚 OIDC：将 `rustfs-environment/content` 恢复为备份
  `/home/fireflyer/work/rustfs-openbao-oidc-config-before.json`（tag
  `ADD_SERVICE_1797352784324` 的原始内容），重启 RustFS；移除宿主
  `/etc/nginx/conf.d/rustfs-openbao-18134.conf` 并 reload nginx。
- OpenBao 侧可禁用/删除 `userpass`、OIDC client `rustfs-console` 与 scopes；
  删除前先确认没有其他依赖。
- 当前仅为 HTTP 实验室环境；未配置 TLS、HTTPS Console、KMS/Transit SSE-KMS、
  多节点 OIDC 会话共享（必须使用 18134 固定入口）。
- RustFS 的 S3 策略文档仍由 RustFS 管理；OpenBao 管理身份、认证和 **组到策略的映射**。
- 用户提供的 RustFS Console root 凭据仅用于现场核对与登录，未写入文档/证据文件；
  如共享环境建议按需轮换。

## 7. 复现脚本

已保存在本仓库（目标机同名脚本位于 `/home/fireflyer/work/`）：

- [rustfs_oidc_provision.py](support/openbao-rustfs-oidc/rustfs_oidc_provision.py)
- [rustfs_openbao_oidc_config.py](support/openbao-rustfs-oidc/rustfs_openbao_oidc_config.py)
- [rustfs_openbao_oidc_test.py](support/openbao-rustfs-oidc/rustfs_openbao_oidc_test.py)
- [rustfs_openbao_console_sso_test.py](support/openbao-rustfs-oidc/rustfs_openbao_console_sso_test.py)
- [rustfs_node1_start.py](support/openbao-rustfs-oidc/rustfs_node1_start.py)

脚本不包含密码、client_secret 或 token；运行时会从目标机 root-only secret 文件读取。

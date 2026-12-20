<!--
Licensed to the Apache Software Foundation (ASF) under one or more
contributor license agreements. See the NOTICE file distributed with
this work for additional information regarding copyright ownership.
The ASF licenses this file to You under the Apache License, Version 2.0
(the "License"); you may not use this file except in compliance with
the License. You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
-->

# Install `gravitino` 1.0.0.3

> 说明（2026-12-19）：本文记录 `gravitino` 1.0.0.3 的初始部署步骤；当前包版本为
> **1.0.0.5**，并新增 Ambari 可配置的 Pinpoint/SkyWalking Java Agent 监控。监控
> 字段、前置条件和迁移步骤见
> [gravitino-monitoring-install.md](gravitino-monitoring-install.md)，1.0.0.5
> 本次验收见 [gravitino-monitoring-acceptance.md](gravitino-monitoring-acceptance.md)。
> 本次 1.0.0.5 只完成本地与目标主机构建，未发布到本文所列 Nexus raw 路径。

Target: Ambari 3.1.0, `BIGTOP/3.3.0`, Rocky Linux 8 x86_64, one
`GRAVITINO_SERVER` on a host with JDK 17 and a free port 8090.

## Published files

Base: `http://192.168.100.103:8081/repository/raw/ambari-env/gravitino/`

```text
1.3.0/gravitino-1.3.0-bin.tar.gz        # program distribution
1.0.0.3/gravitino-1.0.0.3.tar.gz        # management pack
1.0.0.3/gravitino-bundle.bundle.tar.gz  # bundle
1.0.0.3/README.md
1.0.0.3/INSTALL.md
1.0.0.3/gravitino-acceptance.md
1.0.0.3/LICENSE
1.0.0.3/NOTICE
1.0.0.3/SHA256SUMS
```

The program archive is verified at install time against SHA-512
`96f53b7dbbc95a80e29d6878be145f8de6d76c84f037f00668d24074a932f1e7bafcf9d147733743de38359b1da2af32e5ed259b1819b5c0f6bde8164cd9fe6e`.
If the node cannot reach GitHub, pre-seed the verified archive as
`/var/cache/ambari-mpacks/gravitino-1.3.0.tar.gz` on the assigned host.

## Commands

```sh
export AMBARI_SERVER_URL=http://127.0.0.1:28080
export AMBARI_USERNAME=admin
# export AMBARI_PASSWORD from the protected environment; never write it here.

ambari-mpack --json --server "$AMBARI_SERVER_URL" \
  import gravitino-1.0.0.3.tar.gz --stack BIGTOP/3.3.0

# The catalog service id is the SHA-256 of the canonical JSON
# {"archive": "<archive digest>", "release": "gravitino/1.0.0.3",
#  "service": "GRAVITINO", "stack": "BIGTOP", "version": "3.3.0"}.
ambari-mpack --json --server "$AMBARI_SERVER_URL" \
  enable <service-id> --cluster-id 2
```

If the catalog view hangs in `MpackArchiveStore.forceFile`, submit the
equivalent ENABLE mutation directly (this is what was done for acceptance):

```json
{"schema_version":1,"action":"ENABLE","activate":true,"archive_digests":[],
 "bindings":[{"extension_name":"GRAVITINO","extension_version":"1.0",
              "stack_name":"BIGTOP","stack_version":"3.3.0"}],
 "maintenance":false,"release_ids":["gravitino/1.0.0.3"]}
```

Then add the service:

```json
{"operation_type":"ADD_SERVICE","stack_name":"BIGTOP","stack_version":"3.3.0",
 "services":[{"name":"GRAVITINO","provision_action":"INSTALL_ONLY"}],
 "components":[{"name":"GRAVITINO_SERVER","hosts":[{"fqdn":"node1.ambari-cluster.local"}]}],
 "provision_action":"INSTALL_ONLY",
 "configurations":[{"gravitino-env":{"properties":{
   "server_host":"node1.ambari-cluster.local","server_port":"8090",
   "data_directory":"/var/lib/gravitino","log_directory":"/var/log/gravitino",
   "heap_size":"2048m","metaspace_size":"512m"}}}]}
```

After INSTALL, set the service state to `STARTED`, then run
`GRAVITINO_SERVICE_CHECK` and the `VERSION_CHECK` custom command.

## Managed Paths

| Path | Purpose |
| --- | --- |
| `/opt/ambari-mpacks/gravitino/1.3.0` | Verified program installation |
| `/etc/gravitino/ambari` | `gravitino.conf`, `gravitino-env.sh`, `log4j2.properties`, runtime and launcher |
| `/var/lib/gravitino` | Persistent H2 data (`data/jdbc`) |
| `/var/log/gravitino` | Server logs |
| `/var/cache/ambari-mpacks/gravitino-1.3.0.tar.gz` | Optional pre-seeded verified archive |

Stop and uninstall do not delete `/var/lib/gravitino`.

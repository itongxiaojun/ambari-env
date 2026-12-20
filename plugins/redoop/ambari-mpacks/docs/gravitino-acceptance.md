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

# Apache Gravitino 1.3.0 Ambari Service Extension Acceptance

> 2026-12-19：**1.0.0.5** 在 1.0.0.4 基础上新增 Ambari 前端的
> Pinpoint/SkyWalking Java Agent 配置。本页仍是 1.0.0.4 基线验收；1.0.0.5 的
> 字段、部署、问题处理和监控验证见
> [gravitino-monitoring-acceptance.md](gravitino-monitoring-acceptance.md)。

- Baseline package for this acceptance: `gravitino` **1.0.0.4**
- Service definition: `GRAVITINO/1.0`
- Target: `BIGTOP/3.3.0`, Rocky Linux 8.10 x86_64, Ambari 3.1.0, `ambari-cluster` (cluster id 2)
- Deployed component: `GRAVITINO_SERVER` on `node1.ambari-cluster.local`
- Status: **DEPLOYED AND ACCEPTED WITH RECORDED LIMITATIONS**
- Browser UI acceptance: **not executed**

## Scope

This management pack installs and manages one Apache Gravitino 1.3.0 metadata
lake server with JDK 17, the native web UI and REST API on port 8090, and the
embedded H2 entity store under `/var/lib/gravitino/data/jdbc`. Optional
external JDBC settings are implemented but were not exercised on the cluster.
Iceberg REST, Lance REST, authentication, authorization, TLS, Kerberos and
lineage are not part of this release.

## Published Artifacts

Nexus raw repository, external base
`http://192.168.100.103:8081/repository/raw/ambari-env/gravitino/`:

| Artifact | Location | Digest |
| --- | --- | --- |
| Program distribution | `.../1.3.0/gravitino-1.3.0-bin.tar.gz` | SHA-512 `96f53b7dbbc95a80e29d6878be145f8de6d76c84f037f00668d24074a932f1e7bafcf9d147733743de38359b1da2af32e5ed259b1819b5c0f6bde8164cd9fe6e` |
| Final management pack | `.../1.0.0.4/gravitino-1.0.0.4.tar.gz` | SHA-256 `eb3bf78cd67dffad0ae47532190f25a8c33ddc0781ae78a01e2e5da28fb2209a` |
| Final bundle | `.../1.0.0.4/gravitino-bundle.bundle.tar.gz` | SHA-256 `0730025eda9473ac4ed02878399b0aab1c3ac158348fe4de3875a4a2c3b6d2c0` |

Both plugin artifacts were downloaded again anonymously from Nexus and their
SHA-256 values matched the build outputs. The published `README.md`,
`INSTALL.md`, this acceptance record, `LICENSE`, `NOTICE` and `SHA256SUMS`
were also downloaded anonymously, and `sha256sum -c SHA256SUMS` passed for all
seven listed files. The program archive's Nexus asset
metadata reports SHA-512
`96f53b7dbbc95a80e29d6878be145f8de6d76c84f037f00668d24074a932f1e7bafcf9d147733743de38359b1da2af32e5ed259b1819b5c0f6bde8164cd9fe6e`
and size 960043165 bytes.

## Environment

- Ambari: `http://127.0.0.1:28080` inside the host, `http://192.168.100.103:28080` externally.
- Cluster `ambari-cluster`, id 2, stack `BIGTOP-3.3.0`, security type `NONE`.
- Container node `ambari-cluster-node1` had JDK 17 and a free port 8090.
- The host nginx already listens on host port 8090; the Gravitino service
  listens inside the container network on `192.168.48.3:8090`. This does not
  create a port conflict, but external access through the host port is not part
  of this acceptance.
- `chrony` was installed and `chronyd` started in node1 because Ambari's host
  health check marked the host unhealthy without a time daemon. This is an
  environment prerequisite, not a Gravitino package change.

## Version History

The shared Ambari catalog was not overwritten in place; each correction was
published as a new mpack version.

| Version | Outcome |
| --- | --- |
| `1.0.0.0` | Imported (operation `8c869874-dff2-4e57-b29c-51eed07858e3`), never enabled. Superseded. |
| `1.0.0.1` | First enabled and deployed. `SERVICE_CHECK` 1077/task 2804 and `VERSION_CHECK` 1078/task 2805 were `APPLIED`. It did not manage `log4j2.properties` in the protected configuration directory. |
| `1.0.0.2` | Added the managed log4j2 configuration. UPDATE operation `fc8f6c2f-d686-4eae-a277-19471494259a` produced effective snapshot `d355e90f8b8cf11b7c2b75a3d0a0b34bb5771028aeb64f15f9abdd95472de852`. `SERVICE_CHECK` 1085/task 2811 failed with `NameError: name 'log_config' is not defined`. Superseded. |
| `1.0.0.3` | Fixed the check variable and passed service/version checks. UPDATE operation `175f810c-f60f-4cfc-a099-e8df93703017` produced effective snapshot `e40653867f989b9fd5add9ef500165fe1bd7a7bdf55f02367b9bf7f46458a4dd`, generation 249. Superseded because the Ambari Quick Links panel was empty: the service metainfo did not declare `quickLinksConfigurations`. |
| `1.0.0.4` | Final. Declared `quickLinksConfigurations` in the service metainfo and changed the UI URL to `/ui/`. UPDATE operation `12fe7fd4-6162-4f35-bfc4-b69574f39da0` produced effective snapshot `0add49288688aa04069ee5040cf6daf3391fee84ea747a50fd0fd29d366f0856`, generation 251. Final service check 1097/task 2904 and version check 1098/task 2905 were `APPLIED`. |

## Static, Unit and Build Validation

On the target host, in `/home/fireflyer/work/gravitino-deploy-20261218`:

```sh
ambari-mpack --json validate mpacks/gravitino
# {"files":16,"name":"gravitino","schema_version":1,"validation":"STATIC","version":"1.0.0.4"}

python3 -m unittest tests.test_gravitino -v
# Ran 14 tests ... OK
```

Two independent builds of 1.0.0.4 were byte-identical. The final build outputs were:

- `gravitino-1.0.0.4.tar.gz`
  `eb3bf78cd67dffad0ae47532190f25a8c33ddc0781ae78a01e2e5da28fb2209a`
- `gravitino-bundle.bundle.tar.gz`
  `0730025eda9473ac4ed02878399b0aab1c3ac158348fe4de3875a4a2c3b6d2c0`

The full repository suite on the target host ran 854 tests with one
pre-existing, unrelated DBX connection-catalog failure and one skip; the 14
Gravitino tests passed. That failure was not changed by this work.

## Catalog and Enablement

The `mpack_services`/service-plan catalog path hung in
`MpackArchiveStore.forceFile` while materializing and fsyncing snapshot data,
a known issue in this Ambari build. The equivalent ENABLE/UPDATE mutations were
submitted directly through `POST /api/v1/mpack_plans` and
`POST /api/v1/mpack_operations`; the mutation contents matched what the CLI
would generate.

- ENABLE for `gravitino/1.0.0.1`: plan `96768122-c2c2-4026-bbe2-c2e376947b03`,
  operation `9059cdfb-edfc-456c-88b2-96f11490af4d`, effective snapshot
  `940935ebc9c25757bae3e861e091c6b93375a4d602cd582e608b00ddb240b218`,
  generation 245.
- UPDATE to `1.0.0.2`: plan `69fd5c4a-1b73-472d-ae13-4f17c6202649`,
  operation `fc8f6c2f-d686-4eae-a277-19471494259a`.
- UPDATE to `1.0.0.3`: plan `81d1bac5-4427-40ca-b263-87bc94cb5d4b`,
  operation `175f810c-f60f-4cfc-a099-e8df93703017`.
- UPDATE to `1.0.0.4`: plan `2956421c-19e8-4b43-b250-4446c1a5c4b2`,
  operation `12fe7fd4-6162-4f35-bfc4-b69574f39da0`.

## Live Cluster Acceptance

| Action | Request / task | Result |
| --- | --- | --- |
| ADD_SERVICE | request 1072, task 2752 | `COMPLETED`; INSTALL on node1 completed |
| First START | request 1074 | `ABORTED`; agent action expired under heavy host load, no service change |
| START retry | request 1075 | `COMPLETED` |
| SERVICE_CHECK (1.0.0.1) | request 1077, task 2804 | `APPLIED`; host node1, port 8090, JDK 17.0.21.1, API 1.3.0, unit active |
| VERSION_CHECK (1.0.0.1) | request 1078, task 2805 | `APPLIED`; archive SHA-512 verified, 5 required files, API 1.3.0 |
| STOP attempt | request 1079 | `ABORTED`; agent action expired under load |
| CONFIGURE (1.0.0.2) | request 1081 | `COMPLETED` |
| STOP | request 1082 | `COMPLETED` |
| SERVICE_CHECK while stopped | request 1083 | `FAILED` as expected |
| START | request 1084 | `COMPLETED` |
| SERVICE_CHECK (1.0.0.2) | request 1085, task 2811 | `FAILED`; package bug `NameError` |
| CONFIGURE (1.0.0.3) | request 1086 | `COMPLETED` |
| STOP | request 1087 | `COMPLETED` |
| START | request 1088 | `COMPLETED` |
| SERVICE_CHECK (1.0.0.3) | request 1089, task 2815 | `APPLIED`; definition snapshot `e4065386...`, host node1, port 8090, H2 store, unit active, API 1.3.0 |
| VERSION_CHECK (1.0.0.3) | request 1090, task 2816 | `APPLIED`; JDK 17.0.21.1, archive SHA-512 verified, API 1.3.0 |
| CONFIGURE (1.0.0.4) | request 1093 | `COMPLETED` |
| STOP | request 1095 | `COMPLETED` |
| START | request 1096 | `COMPLETED` |
| Final SERVICE_CHECK (1.0.0.4) | request 1097, task 2904 | `APPLIED`; definition snapshot `0add4928...`, host node1, port 8090, H2 store, unit active, API 1.3.0 |
| Final VERSION_CHECK (1.0.0.4) | request 1098, task 2905 | `APPLIED`; JDK 17.0.21.1, archive SHA-512 verified, API 1.3.0 |

Final Ambari state: service `GRAVITINO` is `STARTED`, maintenance `OFF`;
`GRAVITINO_SERVER` on node1 is `STARTED`.

## HAProxy UI Integration

Apache Gravitino 1.3.0 serves its web UI from the same HTTP server as the REST
API (`/` returns the UI index and assets live under `/ui/`). The package's
`quicklinks/quicklinks.json` exposes the `GRAVITINO_SERVER` UI on
`server_port`, so HAProxy discovers it from the enabled mpack snapshot.

`REFRESH_PROXY_CONFIG` request **1099** on `HAPROXY_SERVER` completed. The
HAProxy portal now contains:

```json
{"component":"GRAVITINO_SERVER","embed":"iframe","id":"gravitino-gravitino-server",
 "label":"Gravitino UI","name":"gravitino","paths":["/ui/"],
 "service":"GRAVITINO","url":"http://192.168.100.103:18105/ui/"}
```

Anonymous requests through HAProxy returned HTTP 200:

| URL | Result |
| --- | --- |
| `http://192.168.100.103:18105/ui/` | 200, 11041-byte Gravitino UI HTML |
| `http://192.168.100.103:18105/api/version` | 200, JSON version 1.3.0 |

This verifies the HTTP UI delivery and HAProxy route. A real browser click-through
was still not performed.

## Data Retention

A real metalake, `ambari_acceptance`, was created through the Gravitino REST
API at 2026-12-18T14:11:16Z. It was read back after the 1.0.0.4 stop/start
cycle:

```json
{"code":0,"metalakes":[{"name":"ambari_acceptance","comment":"GRAVITINO Ambari acceptance metalake","properties":{"in-use":"true"}}]}
```

This demonstrates that the embedded H2 entity store survived service restarts.
The metalake was intentionally left in place as evidence.

## Known Limitations and Follow-ups

- Single `GRAVITINO_SERVER`; no HA, load balancing or multi-server topology.
- Embedded H2 is a laboratory metadata store. External JDBC support exists in
  the package but has no live acceptance; the database schema must be
  initialized by the operator.
- No TLS, authentication, authorization, Kerberos or Ranger integration. The
  service is reachable only inside the trusted cluster network for this test.
- Iceberg REST and Lance REST auxiliary services are disabled.
- Browser UI acceptance was not performed; REST/API and Ambari CLI evidence
  only.
- The final `SERVICE_CHECK` observation reports `api.metalakes: 0` because it
  counts the `identifiers` field while Gravitino 1.3.0 returns `metalakes`.
  The direct API read above shows the metalake exists. This is a cosmetic
  observation defect, not a service failure, and should be fixed in a later
  mpack version.
- The target host was heavily loaded by unrelated builds during acceptance,
  which caused two Ambari agent actions to expire. The retries succeeded and
  no unrelated service was stopped by this work.
- `source.json` and the package `README.md` retain the pre-deployment
  `IMPLEMENTED_PENDING_ACCEPTANCE` marker because the accepted `1.0.0.4`
  artifact cannot be rebuilt without changing its digest. This acceptance
  record and the repository README supersede that marker.

# OceanBase Community Edition 4.4.2.3 Three-Node Ambari Service Acceptance Record

**Status: `DEPLOYED / ACCEPTED_WITH_LIMITATIONS`.** The final management pack is
**`oceanbase/1.0.0.2`** (extension `OCEANBASE/1.0`, service `OCEANBASE`,
component `OCEANBASE_SERVER`, cardinality `1+`). It is active in Ambari and
deployed on `node2`, `node3` and `node4` of `ambari-cluster` as three observers
in three zones. Service and all three host components are `STARTED`; final
`SERVICE_CHECK` and per-host `VERSION_CHECK` requests completed with
`outcome=APPLIED`.

- Date: 2026-12-16 (Asia/Shanghai)
- Target host: `fireflyer@192.168.100.103`
- Ambari: `http://127.0.0.1:28080` / external `http://192.168.100.103:28080`
- Cluster: `ambari-cluster` (cluster ID `2`), `BIGTOP/3.3.0`, `security_type=NONE`
- Deployment hosts: `node2.ambari-cluster.local` (`192.168.48.4`, zone1, bootstrap coordinator/rootserver), `node3.ambari-cluster.local` (`192.168.48.5`, zone2, follower), `node4.ambari-cluster.local` (`192.168.48.6`, zone3, follower)
- Runtime platform: Rocky Linux 8.10 x86_64 containers with systemd
- Software: OceanBase Database Community Edition 4.4.2.3 LTS (`v4.4.2_CE_BP3`)
- Ports: MySQL protocol `2881`, RPC `2882` on every assigned host
- Data: `/var/lib/ambari-oceanbase/data/store`; software home:
  `/var/lib/ambari-oceanbase/oceanbase`; runtime config:
  `/etc/ambari-oceanbase`; unit: `ambari-oceanbase.service`
- Protected credential file: `~/.config/oceanbase.env` (0600) and Ambari's
  encrypted PASSWORD property; no credential is recorded in this document
- Final service config version: `3`; final service config tags
  `OCEANBASE_ACCEPTANCE_DRIFT_1797394917` (saved drift, superseded) and
  `OCEANBASE_ACCEPTANCE_RESTORE_1797395059` (restored current)
- Final effective definition snapshot: `fc75ada1921fe82a3624dfaf0c5edc2b2c93286ace63a81e21c3146fbb52f40d`
  (release `oceanbase/1.0.0.2`, generation 196)
- Source requirements: [2026-12-16-oceanbase-mpack-prompt.md](../../docs/2026-12-16-oceanbase-mpack-prompt.md)
- Package source: [mpacks/oceanbase](../mpacks/oceanbase/README.md)

## Scope and reference notes

The requested `redoop/redoop-services` branch `dataops` (HEAD
`3d3dfcf6bde4adefa0603ddd7f251945215e747b`) contains no OceanBase service
definition. The implementation follows the repository's Ambari management-pack
conventions and the official OceanBase Community Edition documentation/mirror.

Included: pinned EL8 x86_64 RPM install, native observer `-o` content editor,
sys tenant bootstrap, single/multi-zone observer bootstrap, root password
initialization, systemd lifecycle, real per-assigned-host SQL service check,
live `GV$OB_PARAMETERS` drift check, version check, stop/restart and data
retention.

Excluded and **not claimed**: OBProxy, OBAgent, OCP/OCP Express, ODC,
business-tenant/Unit management, backup, TLS, CDC/Binlog, scale-out/scale-in,
rolling upgrade, node-failure/failover testing, production HA guarantees, and
browser UI acceptance.

## Validation and packaging

| Check | Result |
| --- | --- |
| Static validation | `ambari-mpack --json validate mpacks/oceanbase`: `files=14`, version `1.0.0.2`, `STATIC` |
| Package tests | `python3 -m unittest tests.test_oceanbase`: 15 tests, OK |
| Full repository tests | `python3 -m unittest discover -s tests`: 628 tests, OK (skipped=1) |
| Final build, mpack archive | `oceanbase-1.0.0.2.tar.gz`, SHA-256 `4dc01eb8925fa1f8a69fb114e045b465bf589f5b158ba4de850ba33b162daab2` |
| Final build, bundle | `oceanbase.bundle.tar.gz`, SHA-256 `355045b2940b765d20dad5c0e9f3115185ba6364b72f8271b3eb2f80d48dd0ca` |
| Build determinism | Two independent builds produced identical archive and bundle digests |
| 1.0.0.1 build digests (installed intermediate) | archive `617c6c09964ad40cafb8aea038d5a1d0c2da6746c134ca877dbba460b5a45cca`; bundle `476605d570618b61c547425d83ebea2a824cb56637dcc4c340655667787a7550` |
| Archive cleanliness | Clean staging without `._*`, `__pycache__` or `.pyc`; README/mpack metadata included |

The release history and failures are retained rather than rewritten:

| Release | Purpose / outcome |
| --- | --- |
| `oceanbase/1.0.0.0` | Initial implementation. Imported (operation `caa5d868-e289-4dee-8495-25c042ee479f`, plan `71e29037-97d2-4de2-822e-a86e50b7e70d`, generation 191). Enabled with direct ENABLE plan `ceb447d2-82a9-4fbc-ad7a-0b4534418157`, operation `ab0ca887-d81c-42f1-832c-570cab149177`, generation 192, snapshot `528b1c1d20622c3c431606e9f4c5eaadbb74ffa916a2d3d3559fab72089a75a9`, binding `OCEANBASE/1.0` to `BIGTOP/3.3.0`. ADD_SERVICE request 612 / tasks 1134–1136 installed on node2/node3/node4. First START request **615 FAILED**: node2 task 1137 reported `OperationalError: (2013, 'Lost connection to MySQL server during query (timed out)')` because the bootstrap DDL connection had a 60-second PyMySQL read timeout; node4 task 1139 failed after 300 seconds waiting for the password, and node3 task 1138 was aborted. The 3-node bootstrap had actually completed server-side, but root password was still empty. This release is not the active provider. |
| `oceanbase/1.0.0.1` | Fixed bootstrap query I/O timeout (300 seconds), handled transient/lost bootstrap connection by waiting for the bootstrapped cluster, and completed the root-password initialization. Imported as operation `bd0f844d-17f4-4ef2-a071-5c108cf4746f` (plan `a197d765-ee9a-47be-a22d-361a59d93f85`, generation 193). Updated the active `oceanbase/1.0.0.0` release with plan `e10a5930-9f33-4583-8793-d5ff1408b610` / operation `7274bd4a-288e-4888-8634-a35da4be75a4`, generation 194, snapshot `c2b4c9099b52ee83a51a64756c5b434ad3a4961c3f34d7abfecd71e4e7d67277`, `maintenance=true`. STOP request 616 (tasks 1140–1142) and START request 617 (tasks 1143–1145) then restored the three-node service with root password set; SERVICE_CHECK 618 (task 1146) and VERSION_CHECK 619 (tasks 1147–1149) passed. |
| `oceanbase/1.0.0.2` | Final release: package documentation/status and default verified Nexus mirror path updated; runtime behavior unchanged from 1.0.0.1. Imported as operation `bf2befc0-5078-49e0-b395-4e0be334aa21` (plan `b9d979ec-5381-4f1a-bb1c-2aa76d58bcb9`, generation 195). Updated active `oceanbase/1.0.0.1` with plan `e19f7ecb-afea-42c5-9ec9-7bccd88a64de` / operation `01acdeb4-d990-42c6-a304-6b032cdef26e`, generation 196, snapshot `fc75ada1921fe82a3624dfaf0c5edc2b2c93286ace63a81e21c3146fbb52f40d`, `maintenance=true`. Final SERVICE_CHECK request 630/task 1170 and VERSION_CHECK request 631/tasks 1171–1173 passed under this snapshot. |

## Live Ambari operations

### Import, binding and ADD_SERVICE

- Imported the 1.0.0.0 archive, then activated the `OCEANBASE/1.0` extension on
  `BIGTOP/3.3.0` through the equivalent `mpack_plans` ENABLE mutation
  (`release_ids=["oceanbase/1.0.0.0"]`, `activate=true`). The stack service
  endpoint `GET /api/v1/stacks/BIGTOP/versions/3.3.0/services/OCEANBASE`
  returns HTTP 200 and exposes `OCEANBASE_SERVER` cardinality `1+`.
- The catalog listing endpoint (`GET /api/v1/mpack_services`) was slow during
  this lab session, so the direct ENABLE plan was used; later imports and
  updates used the normal `ambari-mpack import/update` CLI.
- `POST /api/v1/clusters/ambari-cluster/services` with
  `operation_type=ADD_SERVICE`, `provision_action=INSTALL_ONLY`, and
  `OCEANBASE_SERVER` hosts `node2`, `node3`, `node4` returned request **612**.
  Tasks **1134** (node2), **1135** (node3), **1136** (node4) completed
  `INSTALL` with HTTP `202` acceptance. The service was `INSTALLED` after
  installation.

### Failure and recovery of the first START

- START request **615** failed under 1.0.0.0 as described in the release
  history. All three observers were nevertheless running and the cluster
  metadata showed three servers:
  `192.168.48.4:2882 zone1 ACTIVE rootserver=YES`,
  `192.168.48.5:2882 zone2 ACTIVE rootserver=NO`,
  `192.168.48.6:2882 zone3 ACTIVE rootserver=NO`; root authentication still
  required the empty bootstrap password.
- After updating to 1.0.0.1, STOP request **616** completed tasks 1140–1142
  (service `INSTALLED`, all units inactive, ports closed). START request
  **617** completed tasks 1143–1145 with `outcome=APPLIED`:
  - node2: `role=bootstrap_coordinator`, `zone=zone1`,
    `config_sha256=2e86e7e651c180be896b3c85e467127d77a1038761241956cc55b3bf661448b7`;
  - node3: `role=follower`, `zone=zone2`, same config digest;
  - node4: `role=follower`, `zone=zone3`, same config digest.
  Empty-password login was rejected (`1045`) and the configured root
  password authenticated after bootstrap. The SQL version was
  `5.7.25-OceanBase_CE-v4.4.2.3`.

### SERVICE_CHECK and VERSION_CHECK evidence

| Request / task | Snapshot | Result |
| --- | --- | --- |
| 618 / 1146 (SERVICE_CHECK, node2) | 1.0.0.1 `c2b4c9…` | `COMPLETED` / `APPLIED`; all 3 assigned hosts reached, all `ACTIVE`, one rootserver, `parameters_checked=33`, `local_verification=true`, config digest `2e86e7…` |
| 619 / 1147–1149 (VERSION_CHECK) | 1.0.0.1 `c2b4c9…` | all 3 tasks `COMPLETED` / `APPLIED`; installed binary SHA-256 `626ee6…91fb`, SQL version `5.7.25-OceanBase_CE-v4.4.2.3`, `service_active=true` |
| 630 / 1170 (final SERVICE_CHECK, node2) | 1.0.0.2 `fc75ad…` | `COMPLETED` / `APPLIED`; 3 hosts, 33 live parameters, digest `2e86e7…` |
| 631 / 1171–1173 (final VERSION_CHECK) | 1.0.0.2 `fc75ad…` | all 3 tasks `COMPLETED` / `APPLIED`; binary and 4.4.2.3 SQL version confirmed on node2, node3 and node4 |

### Saved configuration drift, stop/start and data retention

The `oceanbase-observer-conf/content` was changed from
`enable_syslog_recycle=true` to `enable_syslog_recycle=false` using the
standard Ambari desired-config API and saved without restart:

- **Service config version 2**, tag `OCEANBASE_ACCEPTANCE_DRIFT_1797394917`,
  note `OceanBase acceptance: save changed observer content without restart`.
- SERVICE_CHECK request **620** / task **1150** (node3) **FAILED** with:
  `OceanBase on node3.ambari-cluster.local has saved configuration that has not been applied; restart the service`.
- STOP request **621** / tasks **1151–1153** completed; service `INSTALLED`,
  all three units inactive and ports closed.
- SERVICE_CHECK request **622** / task **1154** (node3) **FAILED** with:
  `OceanBase systemd unit is not active on assigned host node3.ambari-cluster.local`.
- START request **623** / tasks **1155–1157** completed `APPLIED` with config
  digest `aa3940159f071897758c262ae5617576af06c52d910a2a8775f46ffac52075f9`;
  live `GV$OB_PARAMETERS` showed `enable_syslog_recycle=False`.
- SERVICE_CHECK request **624** / task **1158** **COMPLETED** / `APPLIED` with
  3 hosts, 33 parameters and the new digest.
- Original content was restored using the same API (service config version 3,
  tag `OCEANBASE_ACCEPTANCE_RESTORE_1797395059`, note
  `OceanBase acceptance: restore original observer content`). Before restart,
  SERVICE_CHECK request **625** / task **1159** (node4) failed with the
  saved-configuration-not-applied error as expected.
- STOP request **626** / tasks **1160–1162** and START request **627** / tasks
  **1163–1165** completed `APPLIED`; digest returned to
  `2e86e7e651c180be896b3c85e467127d77a1038761241956cc55b3bf661448b7`, live
  `enable_syslog_recycle=True`.
- SERVICE_CHECK request **628** / task **1166** passed with 3 hosts and 33
  parameters; final VERSION_CHECK request **629** / tasks **1167–1169** passed.
- A probe database `ambari_oceanbase_acceptance` with table
  `retention_probe` and row note `oceanbase-multi-node-acceptance-1797394949`
  was created before the stop/start cycle. The row survived both restart
  cycles and was queried after the final start (`row=[1, note]`); the probe
  database was then dropped. The service check reported `cluster_counts`
  `(3, ACTIVE=3, rootserver=1)` and live parameters included
  `memory_limit=4G`, `cluster=ambari_oceanbase`, `cluster_id=1`.

### Final state

- Service `OCEANBASE`: `STARTED`.
- Component `OCEANBASE_SERVER`: `STARTED`, `started_count=3`, `total_count=3`.
- Hosts: node2/node3/node4 units active, listening on 2881 and 2882; root
  server is node2 (`zone1`), followers node3 (`zone2`) and node4 (`zone3`).
- Active provider release: `oceanbase/1.0.0.2` (effective snapshot
  `fc75ada1…`); final current service config version `3`.
- Existing services and cluster security mode were not modified.

## Nexus publication

The final plugin and program artifacts are published under the Nexus raw
repository path:

```text
http://192.168.100.103:8081/repository/raw/ambari-env/oceanbase/1.0.0.2/
```

Files: `oceanbase-1.0.0.2.tar.gz`, `oceanbase.bundle.tar.gz`,
`oceanbase-ce-4.4.2.3-103000052026090811.el8.x86_64.rpm`, `README.md`,
`LICENSE`, `NOTICE`, `oceanbase-acceptance.md`, `SHA256SUMS`. Upload used the
Nexus raw component API with existing-asset preflight and was verified by
anonymous HTTP GET and SHA-256 against the staged files. The program RPM is
also available at the earlier lab staging paths under `ambari-env/oceanbase/`
(`1.0.0.0`/`1.0.0.1`); all copies have the same pinned size and SHA-256
`bbdb9d3887fee13a8d93da8b6c588babebfa5c9a44a814e3a6d51c27be59161e`.
The deployed service's saved `source_url` is the equivalent
`1.0.0.0` mirror path from its original ADD_SERVICE; the final package default
is the `1.0.0.2` path. Every download still verifies the fixed size and digest
before extraction.

## Limitations and not executed

- Browser UI acceptance: **not executed**; all service, config and check
  operations were performed through Ambari REST/CLI and agent structured
  results.
- OBProxy/OBAgent/OCP/ODC, business tenants, backup, TLS, CDC, scale-out and
  rolling upgrade: not implemented.
- Production HA/failover and node-loss testing: not executed. The three-node
  topology has one rootserver replica (`node2`) and three active observer
  servers; a single observer remains non-redundant for lab use.
- The pack's original `oceanbase_config.py`/runtime were not changed between
  1.0.0.1 and 1.0.0.2; 1.0.0.2 updates documentation/registration and the
  default mirror path only. The earlier live checks under 1.0.0.1 and final
  checks under 1.0.0.2 are both recorded above.
- Background `mpack_services` catalog listing was slow during this work; the
  direct ENABLE mutation and stack service endpoint were used instead. No
  browser/UI or catalog listing is claimed as verified.

The source tree in this repository is under `plugins/ambari-mpacks/`; the final
archive and bundle are built from that tree and published as listed above.

# Trino 483 multi-node Ambari service acceptance

Date: 2026-12-17 (Asia/Shanghai). Target host: `fireflyer@192.168.100.103`.
Cluster: `ambari-cluster` (ID 2, `BIGTOP/3.3.0`, `security_type=NONE`), hosts
`node2`, `node3` and `node4.ambari-cluster.local`, Rocky Linux 8.10 x86_64
containers with systemd. Final active management pack: **`trino` 1.0.2.0**
(`TRINO/1.0`, service `TRINO`, components `TRINO_COORDINATOR` and
`TRINO_WORKER`). Source requirements are in
`plugins/docs/2026-12-17-trino-mpack-prompt.md`; the package source and its
README are in the `trino-1.0.2.0.tar.gz` archive and the published
`README.md`.

**Current status: `DEPLOYED / ACCEPTED_WITH_LIMITATIONS`.**

> Historical note: this acceptance record covers releases through
> `1.0.2.2`, where `TRINO_WORKER` had cardinality `0+`. Release `1.0.2.3`
> requires at least one worker (`1+`); coordinator-only is no longer supported.

The final topology is **one coordinator on node4 and two workers on node2 and
node3**, all `STARTED`. At the time of this acceptance record the worker
cardinality was `0+`; release `1.0.2.3` now requires `1+`. This run deploys
and accepts the multi-node form with two workers.

The Trino UI is also published through the existing HAProxy portal as `Trino UI`
at `http://192.168.100.103:18123/ui/` (HTTP 200). Enabling that route required
the live Trino configuration property `http-server.process-forwarded=true`
because the HAProxy/nginx path sends `X-Forwarded-*` headers; see section 7.1.
The route was originally 18122 with 27 links; a separate Presto deployment later
took 18114 and shifted it to 18123, and the portal now has 28 links. The
component and uninstall/re-add checks are recorded in section 10.

## 1. Final result

| Item | Value |
| --- | --- |
| Active release | `trino/1.0.2.0` |
| Extension binding | `TRINO/1.0` → `BIGTOP/3.3.0` |
| Effective definition snapshot | `78da73ba4d9b957bade5b6e8ea492a49995d30ad4fae45116c0f48c7a7c91608` (current; earlier snapshots are historical) |
| Service / component state | `TRINO` = `STARTED`; `TRINO_COORDINATOR` on node4 = `STARTED` (1/1); `TRINO_WORKER` on node2/node3 = `STARTED` (2/2) |
| Service configuration | service config version **1**, current after the uninstall/re-add test; `node_environment=production`, `http_port=8086`, `heap_size=2G`, `java_home=/usr/lib/jvm/temurin-25`, `binary_url` = Nexus mirror, `http-server.process-forwarded=true` (the earlier version 4 was removed with the service) |
| Runtime ports | HTTP `8086` on all three nodes |
| JDK | Eclipse Temurin **25.0.5.1+2**, installed at `/usr/lib/jvm/temurin-25` on node2/node3/node4; system default Java remains unchanged |
| Latest service check | request **974** / task **2226**, `COMPLETED` / `APPLIED` (DBX onboarding re-test); earlier checks **948/2188**, **887/894/895** also passed |
| Latest version checks | requests **962/963/964**, tasks **2208/2209/2210**, `COMPLETED` / `APPLIED`; earlier checks **888–890** and **896–898** also passed |
| Trino UI / native info | direct coordinator `GET http://192.168.48.6:8086/ui/` = 200; `/v1/info` state `ACTIVE`, version `483`, environment `production`, coordinator true |
| DBX connection | `ambari-dbx-trino` (DBX 0.6.81, `db_type=trino`, agent 0.1.99) at `node4.ambari-cluster.local:8086`; connection test, catalog browsing and SQL through DBX passed; see section 11 |
| HAProxy route | portal link `Trino UI` → `http://192.168.100.103:18123/ui/` = 200; portal has **28 links** (the additional link is the separate Presto service) |
| Browser UI | **not executed**; API/CLI, native HTTP, SQL, proxied HTTP and portal JSON checks were executed |
| Source completion | target worktree has uncommitted Trino changes; the supplied source is the imported `trino-1.0.2.0.tar.gz` |

## 2. Software, artifacts and prerequisites

| Item | Value |
| --- | --- |
| Software | Trino 483, Apache-2.0, official GitHub release archive |
| Official archive | `trino-server-483.tar.gz`, 851,844,304 bytes, SHA-512 `5b6920dcb807608e13bb0f2d6d062233ffafe627d035ac37c37da28dbfd0933f10a37871505247ef65e1f973f503b341f9038d0a52773e0ceb0dcf6d037fb6ee` |
| Program artifact | `http://192.168.100.103:8081/repository/raw/ambari-env/trino/483/trino-server-483.tar.gz` (anonymous GET/HEAD 200; SHA-512 verified by all three installs) |
| JDK prerequisite | Eclipse Temurin `OpenJDK25U-jdk_x64_linux_hotspot_25.0.5.1_2.tar.gz`, 141,362,230 bytes, SHA-256 `760f91b22c3efc9bd1b64ff950598231be82928cc807e30691a0e7a2995a62c0`; installed at `/usr/lib/jvm/temurin-25` |
| JDK artifact | `http://192.168.100.103:8081/repository/raw/ambari-env/trino/483/jdk/OpenJDK25U-jdk_x64_linux_hotspot_25.0.5.1_2.tar.gz` (anonymous GET 200) |
| JDK checksum file | `http://192.168.100.103:8081/repository/raw/ambari-env/trino/483/jdk/OpenJDK25U-jdk_x64_linux_hotspot_25.0.5.1_2.tar.gz.sha256` |
| Final mpack archive | `/home/fireflyer/work/ambari-mpacks/` build output `/tmp/trino-build-final-a/trino-1.0.2.0.tar.gz`, 30,792 bytes, SHA-256 `1adb3401f8b6b88cfececd783c22e4454d2f49da930dc0340f1015250883c24d` |
| Final bundle | `/tmp/trino-build-final-a/trino.bundle.tar.gz`, 31,130 bytes, SHA-256 `a6aba645f2be4865b1c7296bae7ce566366b5c5f05bd77041011b0a2783e4103` |
| Reproducible build | a second build `/tmp/trino-build-final-b` produced the identical mpack and bundle SHA-256 |
| Archive hygiene | build archive has no `._*`, `__pycache__`, `.pyc` or local temporary paths |

The plugin does not install Java. It requires a preinstalled Java 25 at
`java_home`. The target nodes originally had Java 8, 17 and 21 but no Java 25;
Temurin 25.0.5.1+2 was installed separately and verified before starting the
service. The system default `java` was not changed.

## 3. What changed in 1.0.2.0

- The 1.0.1.0 package was ARM64-only: the shared
  `verified_archive.require_platform()` rejected x86_64 and its required-file
  list named only `bin/linux-arm64/launcher`. The current cluster is x86_64.
- New `trino_archive.py` validates Linux x86_64/amd64 and aarch64/arm64,
  chooses `bin/linux-amd64/launcher` or `bin/linux-arm64/launcher`, and
  temporarily lifts the shared ARM64 platform gate for the install call,
  restoring it in `finally`. `verify_install` checks the same platform.
- Added an HTTP(S) mirror download path with a pinned SHA-512, bounded reads,
  redirect checks and rejection of credentials/query/fragments. The default
  `binary_url` is now the internal Nexus raw copy; clearing it uses the
  official HTTPS release.
- INSTALL creates/validates the non-root `trino` service account and group
  idempotently. The systemd unit runs as `trino`.
- Added multi-node check coverage: the service check validates every assigned
  worker, not only the coordinator. The final deployment used one coordinator
  and two workers.
- Version bumped from 1.0.1.0 to 1.0.2.0; `source.json` declares x86_64 and
  aarch64, and the package README documents the mirror and platform support.
- Added HTTP mirror, account, architecture and two-worker tests. Final focused
  tests: **12 passed**.

## 4. Control-plane operations

The catalog `GET /api/v1/mpack_services` request remained unusable during the
test: it hung while rebuilding the large service catalog and did not return
within the observed timeouts. The equivalent direct ENABLE plan was used. The
catalog service ID computed from the Ambari catalog formula for this release is
`1d7d11a498b2a7bdc16c82ba953cf6c8cd0230d977f258f97861fd72a4f505d4`.

| Operation | Result |
| --- | --- |
| IMPORT `trino/1.0.2.0` | plan `de891949-1923-4c03-85c7-b2393da7cd6c`, digest `6dffb2e47a6e7840892100abac54de9e33b4bcf6d30284e7336ee1ea3802cf2e`; operation `b29302a8-3ed8-4edc-bdb6-6364f3c8b689`, `SUCCEEDED`, generation 229; effective snapshot `9a75365169350212e611a594829ab53537537fece6743a52f00cffdb0cd13324` |
| ENABLE / bind `TRINO/1.0` | direct `mpack_plans` id `5258fd8a-0a87-45fa-9d06-239b25a54471`, digest `4589df5d980b15b4fb042d6403dae10a105056f8f42dbed6d1a6fa808e3f46e7`; operation `36e1265e-904a-4c28-b661-e68236abae6b`, `SUCCEEDED`, generation 230, effective snapshot `2bf6724c78bb0b71dbc524a6d440af28100c57813ccafec1089efd6bb1de34a4` |
| ADD_SERVICE | request **868**; tasks **2059/2060/2061** (TRINO_WORKER node2, TRINO_WORKER node3, TRINO_COORDINATOR node4), all `COMPLETED` / install observation `APPLIED`; all three report archive SHA-512 and account uid/gid |
| First START | request **871**; tasks **2062/2063/2064**, all `COMPLETED`; workers start after the coordinator |
| First SERVICE_CHECK | request **872**, task **2065**, `COMPLETED` / `APPLIED` |
| First VERSION_CHECK | requests **873/874/875**, tasks **2066/2067/2068**, all `COMPLETED` / `APPLIED` |
| Stop / restart | stop request **876** tasks **2069/2070/2071**; start request **878** tasks **2073/2074/2075**; all `COMPLETED` |
| Config drift | service config version **2**, tag `TRINO_ENV_ACCEPTANCE_1797503408`, `node_environment=acceptance`; SERVICE_CHECK request **880** task **2077** failed as expected with `ValueError` before restart |
| Apply drift | stop request **881** tasks **2078/2079/2080**; start request **882** tasks **2081/2082/2083**; SERVICE_CHECK request **883** task **2084** `APPLIED` with environment `acceptance` |
| Rollback | service config version **3**, rollback to version 1, note "Restore production after acceptance drift test"; SERVICE_CHECK request **884** task **2085** failed before restart |
| Final restart | stop request **885** tasks **2086/2087/2088**; start request **886** tasks **2089/2090/2091**; all `COMPLETED` |
| Final SERVICE_CHECK | request **887**, task **2092**, `COMPLETED` / `APPLIED`, all three nodes `ACTIVE`, TPCH nation count 25 |
| Final VERSION_CHECK | requests **888/889/890**, tasks **2093/2094/2095**, all `COMPLETED` / `APPLIED` |
| HAProxy discovery refresh | request **891**, task **2096**, `COMPLETED`; `outcome=APPLIED`, `reloaded=true`, `proxy_links=27` |
| HAProxy UI enablement | service config version **4**, tag `TRINO_CONFIG_HAPROXY_1797505126`; `trino-config/content` adds `http-server.process-forwarded=true` |
| Post-proxy restart | stop request **892**; start request **893**, tasks **2100/2101/2102**, all `COMPLETED` |
| Post-proxy Trino SERVICE_CHECK | request **894**, task **2103**, `COMPLETED` / `APPLIED`; query `20261217_105950_00000_5xzyb`, 3 ACTIVE nodes, nation count 25 |
| HAProxy SERVICE_CHECK | request **899**, task **2108**, `COMPLETED` / `APPLIED`; listeners 18080 and 18100–18126, `portal_checked=true`, `proxy_links=27` |

At the end of the HAProxy integration pass the service was `STARTED`, its
current service config version was 4, and its `trino-env` was `production`.
The restart and config-drift operations left the other 34 cluster services
untouched. The later HAProxy discovery and Trino proxy-setting changes touched
only HAProxy routing, the live Trino `trino-config`, and the host nginx
forwarder; HAProxy was not restarted. The lifecycle test in section 10 then
removed and re-added the service; the current service config version is 1 and
still carries the same production settings, including
`http-server.process-forwarded=true`. The earlier version 4 is historical.

## 5. Live multi-node evidence

All three final nodes are `ACTIVE` in the Trino registry:

| Node | Role | HTTP | Node ID |
| --- | --- | --- | --- |
| node4.ambari-cluster.local | coordinator | `http://192.168.48.6:8086` | `c80f75b1-c06b-42b1-aee1-41c7de7051f1` |
| node2.ambari-cluster.local | worker | `http://192.168.48.4:8086` | `e2a3475e-6754-4b3d-aaa0-f8ec5c3a8582` |
| node3.ambari-cluster.local | worker | `http://192.168.48.5:8086` | `1fa16b32-2e25-42bf-922f-2d479b63177a` |

The node IDs survived the stop/start and configuration-drift cycles.

Direct SQL evidence (coordinator `192.168.48.6:8086`):

- `SELECT node_id, http_uri, coordinator, state, node_version FROM system.runtime.nodes ORDER BY coordinator DESC, http_uri`
  returned the three nodes above, with node4 coordinator true and both workers
  coordinator false; query ID `20261217_103409_00001_nkf9n`.
- `SELECT count(*) FROM tpch.sf1.lineitem` returned `6001215`; query ID
  `20261217_103410_00002_nkf9n`.
- `SELECT node_id, count(*) FROM system.runtime.tasks GROUP BY node_id ORDER BY node_id`
  returned task counts on all three node IDs; query ID
  `20261217_103414_00003_nkf9n`. This is evidence that the query work was
  distributed across the coordinator and both workers, not just registered
  idle nodes.
- The final service check executed `SELECT count(*) FROM tpch.tiny.nation`
  through the structured statement API and returned `25` with query ID
  `20261217_103340_00000_nkf9n`.

No Trino archive was pre-staged by this task. The service configuration's
`binary_url` points at the Nexus program artifact, and all install actions
verified the same SHA-512. Each node can reach the Nexus URL anonymously with
HTTP 200 and the expected 851,844,304-byte size.

## 6. Tests, validation and build

| Check | Result |
| --- | --- |
| Static validation | 21 files, `version=1.0.2.0`, `validation=STATIC` |
| Focused tests | 12 tests OK |
| Target full suite | 389 tests OK (1 skipped) |
| Python 3.6.8 syntax compile | all Trino package scripts compiled on node1's Python 3.6.8 |
| Two builds | identical `trino-1.0.2.0.tar.gz` and `trino.bundle.tar.gz` SHA-256 |
| Archive inspection | no AppleDouble, cache or local temporary entries |

Relevant focused tests cover the x86_64/aarch64 launcher selection, temporary
relaxation of the shared ARM64 platform gate, the HTTP mirror with SHA-512
verification and no deletion of existing targets, idempotent account creation,
and a two-worker service-check path in addition to the original version,
readiness, query-lineage, native-configuration and retry tests.

## 7. Nexus publication

The program artifact, checksum and JDK prerequisite were published first; the
plugin and documentation were then published:

| Path | Contents |
| --- | --- |
| `http://192.168.100.103:8081/repository/raw/ambari-env/trino/483/` | `trino-server-483.tar.gz`, `trino-server-483.tar.gz.sha512`, `README.md` |
| `http://192.168.100.103:8081/repository/raw/ambari-env/trino/483/jdk/` | `OpenJDK25U-jdk_x64_linux_hotspot_25.0.5.1_2.tar.gz`, its `.sha256` file |
| `http://192.168.100.103:8081/repository/raw/ambari-env/trino/1.0.2.0/` | final mpack, bundle, README, INSTALL, acceptance record, LICENSE, NOTICE and `SHA256SUMS` |

Verification at publication: all 8 files in the plugin directory were fetched
anonymously and matched the published `SHA256SUMS`; the checksum file itself
matched the staged copy. The Trino program archive was fetched anonymously and
matched the pinned SHA-512; its `.sha512` file matched the same value. The JDK
archive was fetched anonymously and matched the pinned SHA-256; its `.sha256`
file matched the same value. The program README was fetched anonymously. The
pre-existing flat Nexus path `/ambari-env/trino/` for old `trino/1.0.1.0`
artifacts was not overwritten.

## 7.1 HAProxy UI integration (post-publication)

The existing HAProxy 1.0.0.9 service auto-discovered the TRINO Quick Link; no
HAProxy or Trino package code was changed for this integration. The HAProxy
refresh and host nginx update were performed after the plugin publication.

- `REFRESH_PROXY_CONFIG` request **891** / task **2096** (execution
  `bb950829-8b38-492c-8dbc-9719f18d8f4d`) completed with `outcome=APPLIED`,
  `reloaded=true`, `proxy_links=27` (26 before), configuration SHA-256
  `1fd41cb6c423382d27aadf9eb7700af681450308f3aa179f8eb9e0e76efcec24`, and
  proxy manifest SHA-256
  `0ed94e80eab763ae236fe2685f75c1f942d4b74aa341397e149e55106e2082e8`.
  HAProxy was not restarted.
- The portal now has **27 links**. The new link is `Trino UI` (id
  `trino-trino-coordinator`, component `TRINO_COORDINATOR`, path `/ui/`,
  URL `http://192.168.100.103:18122/ui/`). Trino sorts after TIDB/TiKV, so it
  took port 18122; VictoriaMetrics moved 18122→18123, VMAGENT 18123→18124,
  YARN 18124→18125, and ZooKeeper 18125→18126. The existing host nginx
  `18100–18122` file still covers Trino; a new
  `/etc/nginx/conf.d/ambari-haproxy-18126.conf` forwards the shifted ZooKeeper
  port to node1. `nginx -t` and reload passed, and external
  `GET http://192.168.100.103:18126/commands/` returned 200.
- The first proxied `GET /ui/` returned **406**. Direct Trino `/ui/` returned
  200; sending `X-Forwarded-For`, `X-Forwarded-Proto`, or `X-Forwarded-Host`
  directly to Trino also returned 406, while `X-Real-IP` alone did not.
  HAProxy's managed defaults use `option forwardfor`, and the host nginx adds
  `X-Forwarded-For`/`X-Forwarded-Proto`. Trino 483 rejects `X-Forwarded-*`
  unless `http-server.process-forwarded=true`.
- We added `http-server.process-forwarded=true` to `trino-config` (service
  config version **4**, tag `TRINO_CONFIG_HAPROXY_1797505126`) and restarted
  Trino: stop request **892**, start request **893** / tasks **2100/2101/2102**.
  After restart, `GET http://192.168.100.103:18122/ui/` returned 200 through the
  host nginx, and `GET http://192.168.48.3:18122/ui/` returned 200 directly
  against HAProxy. `TRINO_SERVICE_CHECK` request **894** / task **2103** was
  `APPLIED` (query `20261217_105950_00000_5xzyb`, 3 ACTIVE nodes, nation count
  25). `HAPROXY_SERVICE_CHECK` request **899** / task **2108** was `APPLIED`
  with listeners 18080 and 18100–18126, `portal_checked=true`, and
  `proxy_links=27`.
- Scope/security: the property makes Trino trust `X-Forwarded-*` headers from
  the proxy path; it does not add TLS or authentication. Keep the portal on a
  trusted network. The 1.0.2.0 mpack default `trino-config` does **not** include
  this property; it was added to the live service config after package
  acceptance. A fresh install behind HAProxy must configure it (documented in
  `INSTALL.md`) or the proxied UI returns 406. Browser click-through was still
  not executed; the checks above are HTTP and API checks.

After this Trino integration, a separate Presto service was deployed by another
workstream. The current portal has **28 links**; Presto occupies 18114, so
Trino's link shifted to `http://192.168.100.103:18123/ui/`, and host nginx now
forwards through 18127. The Trino UI returned 200 after the lifecycle re-add in
section 10. The 27-link/18122 figures above remain the integration-time record.


## 8. Limitations and not executed

- One coordinator and two workers only; no coordinator HA, multi-coordinator
  deployment, rolling upgrade or definition update acceptance.
- Trino 483's coordinator is configured by the package with
  `node-scheduler.include-coordinator=true`, so node4 can also execute tasks. A
  dedicated coordinator-only scheduling mode was not added in this release.
- HTTP only; no TLS, authentication, authorization, Kerberos, Ranger
  integration, resource groups, backup/restore or production catalogs. Only
  the built-in `tpch` test catalog is installed.
- Java 25 is an external prerequisite; it is not installed or upgraded by the
  management pack. Only node2/node3/node4 have it; node1 is not assigned to
  Trino.
- Browser UI acceptance was not executed. Ambari UI and Trino UI page clicks
  were not exercised; direct `GET /ui/` and the HAProxy URL both returned 200,
  and `/v1/info` showed an active node. The HAProxy portal link uses `iframe`
  with `embed_verified=false`; the portal JSON and HTTP route were checked, but
  not a browser click-through.
- The HAProxy route is HTTP without authentication. For it to work, the live
  Trino config sets `http-server.process-forwarded=true`, which trusts
  `X-Forwarded-*` from the proxy path; keep the portal on a trusted network.
  The 1.0.2.0 package default does not include this property.
- A single worker stop (node3) and its remove/re-add were tested in section
  10: the service check failed while that worker was stopped and passed after
  it was restored. An injected process crash, coordinator failure and
  simultaneous failure of multiple workers were not tested.
- Ambari service deletion is not a full package uninstall: it removes the
  cluster service, host assignments and service config versions but leaves the
  software, native configuration, data and systemd unit files on the hosts.
  Re-adding requires supplying the configuration again; the data directory and
  all three node IDs survived. A new worker host needs Java 25 before install,
  and a worker must not be assigned to the coordinator host.
- `GET /api/v1/mpack_services` hung during the task, so the direct ENABLE plan
  was used and a cluster-specific `mpack_service_plans` deployment record was
  not used or confirmed. The stack binding and running cluster service are
  verified.
- `source.json` intentionally retains the build-time
  `IMPLEMENTED_PENDING_ACCEPTANCE` marker because the imported archive is
  immutable; this document records the subsequent acceptance.
- The Trino working-tree changes on the target repository are uncommitted and
  have not been pushed.

## 9. Post-acceptance re-verification (2026-12-17 19:00 Asia/Shanghai; historical)

This section records the state before the later component and uninstall/re-add
tests in section 10. It is not the current final state.

After the original acceptance, the current service configuration was observed
at version **4** (tag `TRINO_CONFIG_HAPROXY_1797505126`); it adds
`http-server.process-forwarded=true` to `trino-config` version 2. The three
Trino nodes were restarted at 18:59 Asia/Shanghai (10:59 UTC) and all remain
active. The earlier version-3 results in sections 4 and 5 remain the record of
the original acceptance; this section records the current state and a fresh,
read-only verification.

- Service `TRINO` is `STARTED`; all three nodes report `/v1/info` version `483`,
  environment `production`, `state=ACTIVE`, `starting=false`:
  node4 coordinator, node2/node3 workers. The effective definition snapshot
  remains `2bf6724c78bb0b71dbc524a6d440af28100c57813ccafec1089efd6bb1de34a4`.
- Fresh SERVICE_CHECK request **895**, task **2104**: `COMPLETED` / `APPLIED`.
  The structured observation lists all three nodes with their original node
  IDs and `ACTIVE` state, `workers=["node2...","node3..."]`, query ID
  `20261217_105956_00001_5xzyb`, and `nation_count=25`.
- Fresh VERSION_CHECK requests **896/897/898**, tasks **2105/2106/2107**:
  all `COMPLETED` / `APPLIED`, each reporting Trino `483`, the pinned archive
  SHA-512 and four verified distribution files.
- Direct SQL from coordinator `192.168.48.6:8086`:
  - `system.runtime.nodes` query `20261217_110231_00002_5xzyb` returned the
    three original node IDs, node4 coordinator and node2/node3 workers, all
    `active`, version `483`.
  - `SELECT count(*) FROM tpch.sf1.lineitem` query
    `20261217_110231_00003_5xzyb` returned `6001215`.
  - `system.runtime.tasks` grouped by node query
    `20261217_110235_00004_5xzyb` returned task rows on all three nodes
    (`1fa16b32…=7`, `c80f75b1…=10`, `e2a3475e…=8`), confirming distributed
    query work.
- This re-verification did not stop or restart Trino and did not change the
  service configuration; the stop/start, configuration-drift and rollback
  evidence remains the original requests 876/878, 881/882 and 885/886.
- Nexus artifacts were rechecked during this pass: the plugin archive
  `trino-1.0.2.0.tar.gz` matches SHA-256
  `1adb3401f8b6b88cfececd783c22e4454d2f49da930dc0340f1015250883c24d`, the
  program archive is anonymously readable with the pinned size
  (851,844,304 bytes), and the plugin `SHA256SUMS` remains consistent after
  this acceptance document update.

## 10. Component and service lifecycle validation (2026-12-17 20:00 Asia/Shanghai)

This pass exercised component start/stop, component removal and re-addition,
service start/stop, and service uninstall/re-add on the live `TRINO` service.
No mpack code or version changed; the operations used the existing Ambari
commands. The service was restored to one coordinator on node4 and two workers
on node2/node3, all `STARTED`.

### 10.1 Current state after the lifecycle pass

| Item | Value |
| --- | --- |
| Service / components | `TRINO` = `STARTED`; coordinator node4 1/1; workers node2/node3 2/2; `HAPROXY` = `STARTED` |
| Effective definition snapshot | `78da73ba4d9b957bade5b6e8ea492a49995d30ad4fae45116c0f48c7a7c91608` |
| Service configuration | version **1** (re-created after the uninstall/re-add test), `trino-env` production, `http-server.process-forwarded=true` |
| Latest SERVICE_CHECK | request **948**, task **2188**, `COMPLETED` / `APPLIED`; query `20261217_120615_00000_ybabh`, 3 ACTIVE nodes, TPCH nation count 25 |
| Latest VERSION_CHECK | requests **962/963/964**, tasks **2208/2209/2210**, all `APPLIED`; Trino 483 and the pinned archive SHA-512 |
| Node IDs | unchanged: node4 coordinator `c80f75b1-c06b-42b1-aee1-41c7de7051f1`; node2 worker `e2a3475e-6754-4b3d-aaa0-f8ec5c3a8582`; node3 worker `1fa16b32-2e25-42bf-922f-2d479b63177a` |
| HAProxy | refresh request **957** / task **2199** produced 28 links; check request **958** / task **2200** passed with listeners 18080 and 18100–18127; Trino UI `http://192.168.100.103:18123/ui/` = 200 |

The extra HAProxy link is the separate Presto service at 18114, which shifted
Trino from 18122 to 18123 after the earlier Trino-only integration.

### 10.2 Component start/stop

- Stopping only `TRINO_WORKER` on node3: request **929** / task **2160**
  `COMPLETED`. The service stayed `STARTED` with the worker component at 1/2.
  SERVICE_CHECK request **930** / task **2161** then failed with the bounded
  structured observation `error_type=RuntimeError`.
- Starting the same host component: request **931** / task **2162**
  `COMPLETED`; SERVICE_CHECK request **932** / task **2163** was `APPLIED`
  with all three original node IDs active again.
- This verifies single-worker start/stop and failure detection. A coordinator
  component stop, an injected process crash and simultaneous multi-worker
  failures were not tested in this pass.

### 10.3 Component removal and re-add

- After stopping node3 (request **933** / task **2164**), removing the
  `TRINO_WORKER` host component from node3 returned HTTP **200**; the host
  component and component resources then returned 404. SERVICE_CHECK request
  **935** / task **2168** was `APPLIED` with only coordinator node4 and worker
  node2 (`workers=["node2.ambari-cluster.local"]`).
- Re-adding used the Ambari host-component API: `POST
  /api/v1/clusters/ambari-cluster/hosts?Hosts/host_name=node3.ambari-cluster.local`
  returned HTTP **201** and created the component in `INIT`. With this bulk
  form, POST did not create an install request in this environment; a following
  `PUT` of the host component to `INSTALLED` created install request **936** /
  task **2169**, which was `COMPLETED` / `APPLIED` with the same archive
  SHA-512 and four verified files. Starting it (request **937** / task **2170**)
  and SERVICE_CHECK request **939** / task **2172** restored all three nodes;
  the node3 `node-id` remained `1fa16b32-2e25-42bf-922f-2d479b63177a`.
- The removal did not delete `/opt/ambari-mpacks/trino/483`,
  `/etc/trino/ambari` or `/var/lib/trino`; the unit on node3 was inactive and
  `static`. Packages, configuration and data are therefore not removed by a
  component deletion.

### 10.4 Service uninstall/delete and re-add

- After stopping the service with request **941** (tasks **2175/2176/2177**,
  all `COMPLETED`), `DELETE /api/v1/clusters/ambari-cluster/services/TRINO`
  returned HTTP **200**. The service and its component resource returned 404,
  and the cluster service list had no remaining TRINO entry. The cluster
  service, component assignments and service config versions are removed by
  this operation.
- The delete did not uninstall the software or erase host state: all three
  hosts retained `/opt/ambari-mpacks/trino/483`, `/etc/trino/ambari`,
  `/var/lib/trino` and their original `node-id` files; the systemd units were
  `inactive` and `static`. There is no Trino `UNINSTALL` command in the mpack.
- Re-add used the standard top-level AddServiceRequest at `POST
  /api/v1/clusters/ambari-cluster/services` with coordinator node4 and workers
  node2/node3, `INSTALL_ONLY`, and the pre-uninstall `trino-env`/native config
  properties. Request **943** / tasks **2181/2182/2183** installed the service;
  the new service config version was **1** and retained
  `http-server.process-forwarded=true`. Start request **946** / tasks
  **2184/2185/2186** and SERVICE_CHECK request **948** / task **2188** passed.
  All three node IDs survived the delete/re-add. The later VERSION_CHECK
  requests **962/963/964** also passed.
- This makes uninstall a service-definition removal, not a host package
  cleanup. Restoring the service requires re-supplying the configuration and
  host assignment; the saved AddService payload is
  `/home/fireflyer/work/trino-lifecycle-backup-20261217/add-service-request.json`
  on the target host.

### 10.5 Invalid component-add observations and operator constraints

- A failed `TRINO_WORKER` host component on the coordinator host node4 was
  present during the inspection. Requests **915** (node4 worker INSTALL, task
  **2134**), **916** (a stop request with task **2135** for node2 STOP and task
  **2136** for node4 INSTALL), and the following service START **917** (task
  **2137**) failed with bounded `error_type=ValueError`. While the invalid
  worker assignment existed, the coordinator and worker topology validation
  rejected all actions (overlapping coordinator/worker), and Ambari moved the
  service to `INSTALLED` while the systemd units were still active. Deleting
  the node4 worker host component and starting the service (request **926**,
  tasks **2154/2155**) restored the normal three-node state.
- Worker install attempts on node1 (requests **913/914**, tasks
  **2132/2133**) also failed with `ValueError`; node1 has Java 8/17/21 but no
  Java 25. A new worker on node1 requires installing Java 25 first.
- Therefore: do not assign `TRINO_WORKER` to the coordinator host (which also
  makes the two roles overlap), and do not add a worker to a host without
  Java 25. Ambari allowed the invalid assignment; the package rejected it only
  at task execution and the failed component had to be removed manually.
- The coordinator remains cardinality 1. Adding/removing the coordinator on a
  different host was not attempted.

### 10.6 Remaining boundaries

- Browser click-through was still not executed; lifecycle operations were
  performed through Ambari REST and verified by request/task observations,
  service checks and direct HTTP.
- The component add flow above used the bulk `host_components` POST, which
  leaves the new component in `INIT`; the Ambari new-UI add-component widget
  and its known frontend issue (recorded in the K8s acceptance) were not
  re-tested.
- Service deletion does not clean host files, data, users or units. Data and
  node IDs were intentionally retained, as confirmed above; data was not
  deleted during this test.
- This pass modified only Trino and HAProxy routing; the separate Presto
  deployment was left untouched.

## 11. DBX onboarding and live re-test (2026-12-17 20:05-20:25 Asia/Shanghai)

After the lifecycle pass, the restored service was re-tested and added to the
shared DBX **0.6.81** instance (`node1.ambari-cluster.local:4224`,
reported version `0.6.81-beta.20261214.1`).

### 11.1 Trino service re-test

- Ambari reported `TRINO`, `TRINO_COORDINATOR` (node4) and `TRINO_WORKER`
  (node2/node3) as `STARTED`.
- `/v1/info` on node2/node3/node4 returned `state=ACTIVE`,
  `nodeVersion.version=483`, `environment=production`; node4 reported
  `coordinator=true`, node2/node3 `coordinator=false`.
- `SELECT * FROM system.runtime.nodes` returned all three active nodes
  (node4 `c80f75b1-c06b-42b1-aee1-41c7de7051f1`, node2
  `e2a3475e-6754-4b3d-aaa0-f8ec5c3a8582`, node3
  `1fa16b32-2e25-42bf-922f-2d479b63177a`).
- `SELECT count(*) FROM tpch.tiny.nation` returned **25** and
  `SELECT count(*) FROM tpch.tiny.lineitem` returned **60175**.
- `TRINO_SERVICE_CHECK` request **974** / task **2226** was
  `COMPLETED` / `APPLIED`.

### 11.2 DBX connection and agent

- The saved connection **`ambari-dbx-trino`** (name `Ambari - Trino`) uses
  `db_type=trino`, coordinator `node4.ambari-cluster.local:8086`,
  username `dbx_readonly`, no password, `read_only=true` and
  `is_production=true`. Workers do not serve client SQL, so the connection
  targets the coordinator.
- DBX's Trino type is an agent type. The **0.1.99** agent (managed JRE 21) was
  installed manually because the in-app driver-manager installation stalled
  while downloading and the web driver-import route rejected the JAR package as
  "not a linux-x64 native agent". The official
  `dbx-agent-trino-0.1.99.tar.zst` (9,821,827 bytes, SHA-256
  `33bd631c184be665a50613c97eeed08afc647003fa2ab40fb435b9794dad6423`) was
  downloaded separately and verified against the official DBX agent registry;
  its `dbx-agent-trino-0.1.99.jar` (11,111,695 bytes, SHA-256
  `2bfb6322f82b92a6427fc48a86f776767a6e4461abd739463e8a267c0ae08d8b`)
  was installed as
  `/var/lib/ambari-dbx/data/agents/drivers/trino/agent.jar`, recorded in
  `/var/lib/ambari-dbx/data/agents/state.json` as version `0.1.99` with JRE
  `21`, and DBX restarted. `/api/agents/installed/trino` then reported
  `installed=true`, `installed_version=0.1.99`. The previous state file was
  backed up as `state.json.before-trino-0.1.99`.
- `/api/connection/test` returned `Connection successful`; the catalogue sync
  reported `ambari-dbx-trino: tested`, `saved`, `saved=1 failures=0`.
- Through the saved connection, `/api/schema/databases` returned `system` and
  `tpch`; `/api/schema/schemas?database=tpch` included `tiny` and the TPCH
  scale schemas; `/api/query/execute` returned **25** for
  `SELECT count(*) AS nation_count FROM tpch.tiny.nation` and the three active
  nodes for the `system.runtime.nodes` query.
- The declarative entry is in
  [tools/dbx_ambari_connections.json](../tools/dbx_ambari_connections.json);
  the catalogue now has **16** enabled Ambari connections.

### 11.3 Limitations

- Trino 483 in this lab serves HTTP with **no TLS and no authentication**.
  `dbx_readonly` is an arbitrary `X-Trino-User` value, not a Trino account or
  privilege boundary, and anyone who can reach port 8086 can write. The saved
  connection's DBX `read_only` flag is the only write guard. Do not expose the
  port outside a trusted network.
- The online DBX agent registry currently marks 0.1.99 with
  `min_app_version=0.6.82`, while the artifact's embedded registry says
  `0.6.80`; DBX 0.6.81's own agent list offered 0.1.99 and the live
  connection and queries worked. Revalidate this pairing before upgrading DBX.
- The DBX browser UI was not re-checked for this connection; the API, catalog
  and SQL evidence above is authoritative for this acceptance.

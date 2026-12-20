# ClickHouse 26.8.66.20 Multi-Server Ambari Service Extension Acceptance Record

**Current live status: `ACCEPTED_WITH_LIMITATIONS` (2026-12-16, Asia/Shanghai).**
This is a lab acceptance record, not an Apache release certification. The
final management pack is `clickhouse` version **1.1.0.2** with extension
`CLICKHOUSE/1.0`, service `CLICKHOUSE`, component `CLICKHOUSE_SERVER`
(`cardinality=1+`). It is installed, configured and running on
`node2`, `node3` and `node4` of cluster `ambari-cluster` (ID 2). The topology
is a three-shard cluster with one replica per shard and ZooKeeper-backed
distributed DDL; it is **not** a replicated or highly available deployment.

The packaged `source.json` and the package README still say
`IMPLEMENTED_PENDING_ACCEPTANCE` because changing those fields requires another
archive version. The live status is this record. The test count in the packaged
README is 21; the earlier 1.1.0.1 README had a 20-test typo that 1.1.0.2
corrected without changing the service code.

## Environment and final topology

| Item | Value |
| --- | --- |
| Host / Ambari | `fireflyer@192.168.100.103`; Ambari 3.1.0.0-SNAPSHOT at `http://127.0.0.1:28080` |
| Cluster | `ambari-cluster`, ID 2, `BIGTOP-3.3.0`, `security_type=NONE` |
| ClickHouse hosts | `node2.ambari-cluster.local`, `node3.ambari-cluster.local`, `node4.ambari-cluster.local` |
| ZooKeeper hosts | existing `ZOOKEEPER` service, `node1`/`node2`/`node3`, client port 2181 |
| ClickHouse | 26.8.66.20 LTS, official common-static archive |
| Service definition | `CLICKHOUSE/1.0`; service `CLICKHOUSE`; component `CLICKHOUSE_SERVER`; cardinality `1+` |
| Topology | one shard per assigned host; one replica per shard (`internal_replication=false`); cluster name `ck_cluster` |
| Ports | native 9100, HTTP 8123, interserver 9009; ZooKeeper 2181 |
| Users | `admin` (localhost only), `ck` (read-only profile, cluster network), `cluster` (default profile, cluster network); no `default` user in managed users content |
| Final active release | `clickhouse/1.1.0.2` |
| Final effective mpack snapshot | `b345ad5684aec849edab33f23d8fd93efaea07acf9c4f81d4cc04a3cced8ef2d` |
| Final service config version | 2; `clickhouse-env` tag `CLICKHOUSE_ACCEPTANCE_1797363070`; `max_memory_usage_mb=3072` (changed during acceptance from 2048), `max_server_memory_mb=4096` |
| Default source URL | `http://192.168.100.103:8081/repository/raw/ambari-env/clickhouse/1.1.0.0/clickhouse-common-static-26.8.66.20-amd64.tgz` (override in `clickhouse-env` if needed) |
| Program archive SHA-512 / SHA-256 | `28d76fd2ae59ac5f6fa86c6e513c0a32a969342169d7dc82bca1dcc3b5b9fbe42e9b1241af6f112c743111b38ac26180a11d3416876be6f2e8d897fd98f64fb6` / `6da3a7fe3ce9cc023ee0a2566a6194b0e31d67996deaad7e323092ba8093b467` (238,215,630 bytes) |
| Nexus program artifact | `ambari-env/clickhouse/1.1.0.0/clickhouse-common-static-26.8.66.20-amd64.tgz` and `.sha512` (verified anonymous GET 200 and SHA-512) |
| Nexus final plugin path | `ambari-env/clickhouse/1.1.0.2/` (mpack, bundle, checksums, README, install and acceptance records) |

## Static, unit, packaging and publication validation

The target working copies used for validation were
`/tmp/clickhouse-validate-1101` and `/tmp/clickhouse-validate-1102` under
`fireflyer@192.168.100.103`. No validation changed a live cluster service.

- `ambari-mpack --json validate mpacks/clickhouse`:
  `{"files":18,"name":"clickhouse","schema_version":1,"validation":"STATIC","version":"1.1.0.2"}`.
- `python3 -m unittest tests.test_clickhouse`: **21 tests OK**; target full suite
  `python3 -m unittest discover -s tests`: **403 tests OK (skipped=1)**.
- Two independent builds produced the same archives:
  - `clickhouse-1.1.0.2.tar.gz` SHA-256
    `a155e4ce9f93469bd68b16cc79084e320b7b57a7caf31ec2eaa8cb181b3ebb89`
  - `clickhouse.bundle.tar.gz` SHA-256
    `3dd2641fa230bb5ac411feec4db5ceb481d5496ec76dc98c41b7a927b45982f5`
  - The mpack tar has 26 entries; no `._*`, `__pycache__` or `.DS_Store`
    entries were present.
- The 238,215,630-byte official archive was downloaded, its SHA-512 and SHA-256
  matched the values above, and it was uploaded to Nexus
  `ambari-env/clickhouse/1.1.0.0/` with its `.sha512`. An anonymous download
  returned HTTP 200, the full size and the same SHA-512. The same source archive
  is also published under the final plugin directory for convenience; the
  in-package default URL remains the 1.1.0.0 path because that is the import that
  is installed.
- The final plugin artifacts are published under
  `ambari-env/clickhouse/1.1.0.2/` with a `SHA256SUMS` file; each public
  download was checked with anonymous GET and the checksums were verified.

## Live lifecycle evidence

All evidence below is from the shared Ambari instance and the same
`ambari-cluster`. The cluster's mpack catalog is shared with other work; one
import attempt received `OPERATION_CONFLICT` because another lifecycle
operation was unfinished, and the import was retried successfully.

### Import, enable, add and initial start

1. `clickhouse/1.1.0.0` was imported with operation
   `31362470-d78b-4cba-aaef-87ceea3933a2` (plan
   `d0fafcda-af25-4244-adf2-34a83db26880`, archive digest
   `56cacbc87478fba5102a2590bbaec2cc60295a3f466800f6202c5094c289ef81`).
   The catalog view API (`mpack_services` and service-plan preparation) hung in
   `MpackArchiveStore.forceFile`/snapshot materialization while holding the
   service-catalog lock. The Ambari server was restarted once to clear that
   request. The direct equivalent enable plan (operation
   `169170fc-24b0-42f7-9ce7-fe70813f1768`, plan
   `78e66018-3887-487e-b16c-0a121d8765cd`, effective snapshot
   `a7be8470ea9ba610d683d72f2fa057475b5f016e96638deb4915bd2683202bb7`) was then
   used with no deployment handoff; the service was added with the standard
   Ambari ADD_SERVICE API. No other service was stopped for this work.
2. ADD_SERVICE request **526** completed; tasks 1008, 1009 and 1010
   (`node2`, `node3`, `node4`) completed. START request **531** completed;
   tasks 1012, 1013 and 1014 completed. Service `CLICKHOUSE` and all three
   `CLICKHOUSE_SERVER` host components became `STARTED`; native 9100, HTTP
   8123 and interserver 9009 were listening on each node.
3. The initial SERVICE_CHECK request **533** failed: ClickHouse 26.8.66.20
   exposes `system.macros` as `(macro, substitution)`, but 1.1.0.0 queried
   `value`. The error was `Code: 47 ... Unknown expression identifier 'value'`.
   This was fixed in 1.1.0.1 by selecting `substitution` and adding regression
   test coverage for the query.

### 1.1.0.1 update and first full check

1. Import operation `3c886168-06bd-49d1-a5bd-58cb00b4a5aa` (plan
   `ab2aae95-7051-4f22-9227-d79d47a0e0b4`, effective snapshot
   `e2e3ed2ff9ddfe53516d634687d80323f372ac50320170b34be0b2f763debd4d`) installed
   `clickhouse/1.1.0.1`.
2. UPDATE operation `89b7e88e-262d-4f1d-b36a-41572dd743c5` (plan
   `e2525e47-b32a-4634-8bb6-8a4e338c2781`, effective snapshot
   `dc5a53e34870c39f30c00d1c3e7a484010ef64baac53f9082fba438e4ac32a1a`) made
   `clickhouse/1.1.0.1` active.
3. SERVICE_CHECK request **537**, task 1018, outcome `APPLIED`, reported
   `configuration_applied=true`, `local_verification=true`, assigned hosts
   node2/node3/node4, cluster members 3, distributed count 3, server version
   26.8.66.20 and `max_server_memory_usage=4294967296` on every node.
4. VERSION_CHECK requests **538**, **539** and **540** (tasks 1019, 1020 and
   1021) completed with `APPLIED`; each returned the pinned archive SHA-512 and
   ClickHouse 26.8.66.20.

### Saved but not restarted, and stop/start

1. `clickhouse-env` was saved with tag `CLICKHOUSE_ACCEPTANCE_1797363070`
   changing `max_memory_usage_mb` from 2048 to 3072 without restarting.
2. SERVICE_CHECK request **542**, task 1024, correctly failed with:
   `ClickHouse has saved configuration that has not been applied on
   node3.ambari-cluster.local; restart the service`.
3. The service was stopped in two requests because node2 was still finishing a
   transition at the first attempt: request **544** stopped node3 and node4,
   and request **546** stopped node2. After both, all three host components were
   `INSTALLED`, all three ClickHouse ports were closed on every node.
4. START request **547** completed and applied the saved configuration;
   SERVICE_CHECK request **549**, task 1033, outcome `APPLIED`, reported
   `configuration_applied=true`. The applied `max_memory_usage_mb` remains
   3072 in the final service config version 2.

### Final 1.1.0.2 update and final checks

1. Import operation `45e22826-e44b-4959-94d0-50f83723223e` (plan
   `18a8557d-3897-4c71-9cd6-7352d52ba46b`, archive digest
   `a155e4ce9f93469bd68b16cc79084e320b7b57a7caf31ec2eaa8cb181b3ebb89`) installed
   `clickhouse/1.1.0.2`.
2. UPDATE operation `01ff1bb5-33f6-4030-9df1-ad35390ef672` (plan
   `70e18f3b-6a38-4b91-8c66-549c22d40b40`, effective snapshot
   `b345ad5684aec849edab33f23d8fd93efaea07acf9c4f81d4cc04a3cced8ef2d`) made
   `clickhouse/1.1.0.2` active.
3. Final SERVICE_CHECK request **555**, task 1039, outcome `APPLIED`, snapshot
   `b345ad56…`, reported `configuration_applied=true`,
   `local_verification=true`, all three assigned hosts, cluster members 3,
   distributed count 3, server version 26.8.66.20 on every node,
   `max_server_memory_usage=4294967296` and the assigned ZooKeeper hosts.
4. Final VERSION_CHECK requests **556**, **557** and **558** (tasks 1040, 1041
   and 1042) all completed with `APPLIED` for ClickHouse 26.8.66.20.
5. A direct distributed query as the inter-node `cluster` user returned one row
   per host (`node2`, `node3`, `node4`), each reporting version 26.8.66.20.
   `system.clusters` for `ck_cluster` showed shard numbers 1, 2 and 3, replica
   number 1 and native port 9100 on the three hosts.
6. Final service and host state: service `CLICKHOUSE` `STARTED`; all
   `CLICKHOUSE_SERVER` roles `STARTED` with desired state `STARTED`; ports
   9100/8123/9009 listening on every node.

## Scope and intentional limits

- **Sharded, not HA.** One shard per host and one replica per shard. No
  replication, no `ReplicatedMergeTree`, no ClickHouse Keeper, no data
  rebalancing, no node-failure re-replication. A failed node makes its shard
  unavailable.
- **External ZooKeeper required.** The existing `ZOOKEEPER` service is used for
  distributed DDL; this package does not install, restart or modify ZooKeeper.
- **Credential exposure.** `remote_servers` takes plaintext credentials, so the
  rendered `config.xml` (mode 0600) contains the inter-node `cluster` password.
  It is not written to Ambari observations, the runtime document or logs. The
  admin password is localhost-only by default; `ck` is read-only and used by the
  service check; `default` is not defined in the managed users file.
- **No TLS.** HTTP 8123 and native 9100 are plaintext on the configured listen
  address. TLS/9440, certificate management and client authentication are not
  implemented.
- **No upgrades, backups, object storage, multi-disk policies, custom ports per
  host or rolling restarts.** Upgrading means a new mpack version and deliberate
  service update; data directories are persistent and are not deleted by stop.
- **No browser UI or Quick Link acceptance was performed.** The Ambari stack
  service list and the standard REST/CLI lifecycle were exercised.
- The packaged `source.json` and package README retain
  `IMPLEMENTED_PENDING_ACCEPTANCE`; a future documentation-only version can
  change that without changing this live acceptance. The package's
  `validate`/build/test records above are the authoritative implementation
  evidence.

## Artifacts

Local repository: `plugins/ambari-mpacks/mpacks/clickhouse/` and
`plugins/ambari-mpacks/tests/test_clickhouse.py`.

Nexus raw repository `raw` under `ambari-env/clickhouse/`:

- `1.1.0.0/clickhouse-common-static-26.8.66.20-amd64.tgz` and `.sha512`
  (pinned ClickHouse program archive).
- `1.1.0.2/clickhouse-1.1.0.2.tar.gz` (mpack).
- `1.1.0.2/clickhouse.bundle.tar.gz` (bundle).
- `1.1.0.2/SHA256SUMS`.
- `1.1.0.2/README.md`, `INSTALL.md`, `ACCEPTANCE.md` and the program archive
  copy for the final version.

# Apache StreamPark 2.1.7 Multi-Server Ambari Service Acceptance Record

This is a lab acceptance record for `mpacks/streampark` on
`ambari-cluster`, not an Apache release certification. The service manages the
Apache StreamPark 2.1.7 console only. It does not install Flink, register a
Flink cluster, create Flink projects/jobs, configure Hadoop/YARN access, or
deploy MySQL/PostgreSQL. A multi-server deployment shares metadata and a
workspace, but it is not the upstream StreamPark HA control plane.

**Current status: `DEPLOYED / ACCEPTED_WITH_LIMITATIONS`.**

The final deployed management pack is **`streampark` 1.1.0.1**. It adds the
multi-server extension (`STREAMPARK_SERVER` cardinality `1+`), external
MySQL-compatible metadata, a shared workspace, a shared start lock, shared node
markers, automatic empty-database initialization, a race-safe admin-password bootstrap, and a shared UID/GID preflight. The package
was statically validated, unit tested, built, imported into Ambari, enabled,
deployed to two servers, updated in place, and checked live.

## Environment

| Item | Value |
| --- | --- |
| Date | 2026-12-16 (Asia/Shanghai) |
| Host | `fireflyer@192.168.100.103` |
| Ambari | 3.1.0.0-SNAPSHOT, HTTP on `127.0.0.1:28080` |
| Cluster | `ambari-cluster`, ID 2, BIGTOP/3.3.0 |
| Platform | Rocky Linux 8.10 x86_64 containers with systemd |
| Software | Apache StreamPark 2.1.7, Scala 2.12 official binary archive |
| Final topology | `STREAMPARK_SERVER` on `node1` and `node2`; shared TiDB metadata and JuiceFS workspace |
| Port | `10010` on both servers |
| Database | TiDB 8.5.0 in MySQL protocol mode, `node3.ambari-cluster.local:4000`, database `streampark` |
| Workspace | `/mnt/juicefs/streampark/workspace` (JuiceFS mounted on node1 and node2) |
| Service user | `streampark`, aligned to UID/GID `1019:1011` on both servers |
| Cluster security type | `NONE` throughout |
| Code location | `/home/fireflyer/work/ambari-mpacks-worktrees/streampark`, branch `agent/20261216-streampark` |
| Final implementation commit | `f18bf52` (`Implement multi-server StreamPark with shared metadata and workspace`) |
| Source archive | `https://archive.apache.org/dist/streampark/2.1.7/apache-streampark_2.12-2.1.7-bin.tar.gz` |

The pinned source SHA-512 is
`29757587579b40a29b5f96c4f59be39e18075fc096f494071ec4e7a9b61b4864c346bdae4a59951374b0238a1a7c77139cc4e0fc1e3ab709de45c823e03088be`;
its SHA-256 is
`8c59d8b73e72f29b21f500c4ac58862dc7b1e583588641f86f65a0e088b7fe19`.
The source archive is 206,362,551 bytes.

## Implementation

| Item | Value |
| --- | --- |
| Management pack | `streampark` 1.1.0.1, extension `STREAMPARK/1.0` |
| Service / component | `STREAMPARK` / `STREAMPARK_SERVER`, cardinality `1+` |
| Single-server mode | Embedded H2; default workspace under `/var/lib/ambari-streampark` |
| Multi-server mode | External MySQL-compatible metadata plus shared workspace |
| External database name | `streampark` (fixed because the upstream SQL scripts use it) |
| MySQL driver | MySQL Connector/J 8.0.33, downloaded and verified by SHA-256 |
| JDK | JDK 17, `java-17-openjdk-headless` |
| Install prefix | `/opt/ambari-mpacks/streampark/2.1.7` |
| Protected runtime state | `/etc/ambari-streampark/` |
| systemd unit | `ambari-streampark.service` |
| Service user / unit | `streampark` / `ambari-streampark.service` |

The plugin creates the schema and seed SQL only when `t_user` is absent. It
runs that initialization under the shared start lock, so concurrent node starts
serialize database initialization, config generation, JVM start and marker
writing. The service signs in with the upstream `2.1.7` default on first start
and changes `admin` to the Ambari-configured password; subsequent starts and
checks reconcile that credential. The `admin_password` and `db_password` values
are never printed in this record. The native `config.yaml` contains the DB
password because the JVM needs it and is mode `0640`; `admin_password` is not
written to `config.yaml`, `runtime.json`, logs, observations or the bundle.

The final package records the local service UID/GID in each shared node marker.
`start` refuses to continue when an existing marker records a different UID/GID,
because StreamPark creates subdirectories such as `client` and `shims` with
owner-only permissions. The final markers on both nodes contain UID `1019` and
GID `1011`.

## Version History

- `1.0.0.0` was the single-node implementation (H2, port 10000, component
  cardinality 1). It was never deployed.
- `1.1.0.0` introduced the multi-server extension and was imported, enabled and
  initially deployed to node1/node2. The initial start exposed the shared-UID
  prerequisite: node1's `streampark` user was `1019:1011` and node2's was
  `1016:1008`.
- **`1.1.0.1` is the final deployed release.** It adds the shared UID/GID
  preflight, the shared-marker fields, a 30-second sign-in timeout for service
  checks, and the final multi-server documentation. The live service was
  updated in place from `1.1.0.0` to `1.1.0.1`.

## Built Artifacts

The final 1.1.0.1 build used:

```sh
cd /home/fireflyer/work/ambari-mpacks-worktrees/streampark
COPYFILE_DISABLE=1 /home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack \
  --json build --packs streampark --repository . \
  --output dist-streampark-1.1.0.1 --bundle streampark
```

| Artifact | SHA-256 |
| --- | --- |
| `streampark-1.1.0.1.tar.gz` | `28a0f1fca71b69baa3689de0ba13382ee53e154f46f0ea39303ee2b83a93c967` |
| `streampark.bundle.tar.gz` | `f670bd57295064cb0e7d0e0f7d2e8d3acc66030bb2d035d2427c7d02b87ef14a` |

The archive contains the extension and service metadata, configuration,
theme, Quick Link, the service scripts, the shared modules, the MySQL driver
license text, LICENSE, NOTICE, README, `mpack.json` and `source.json`. It contains no `._*` AppleDouble files,
`__pycache__` files or `.pyc` files. The MySQL Connector/J JAR is not embedded;
it is downloaded from the configured HTTPS mirror and verified by SHA-256 at
install/configure time. Its license text is installed alongside it.

## Verification Evidence

### Static validation, tests and build

```sh
cd /home/fireflyer/work/ambari-mpacks-worktrees/streampark
/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack --json validate mpacks/streampark
```

Result: `{"files":17,"name":"streampark","schema_version":1,"validation":"STATIC","version":"1.1.0.1"}`.

```sh
/usr/bin/python3 -m unittest tests.test_streampark -v
```

Result: **20 tests OK**. Coverage includes metadata/source/release/shared
digests; multi-server topology, configuration validation and native YAML
rendering; JDBC URL, DB password fingerprinting and secret exclusion; JDK 17
discovery; runtime command/classpath/environment; MySQL driver install and
license; database initialization-once behavior; shared start lock; shared node
markers and UID/GID mismatch rejection; configuration-marker stale detection;
start idempotence/restart; race-safe admin password bootstrap; UI/version/login
payload validation; multi-host service-check behavior; local saved-but-unapplied
detection; and launcher marker contents.

Full target worktree suite:

```sh
/usr/bin/python3 -m unittest discover -s tests
```

Result: **120 tests OK (skipped=1)**. The worktree is based on main commit
`81bbf24`.

Python 3.6 syntax compilation of the installed package scripts was also run
inside `ambari-cluster-node1` with `/usr/libexec/platform-python -m py_compile`;
all scripts compiled. The deployment also exercised the package through the
Ambari Python runtime (`server.py` and `runtime.py`), and the 2.1.7 console
started successfully.

### Live Ambari operations

1. **Import/enable.** The 1.1.0.0 archive was imported as operation
   `483f2f7a-85c1-477b-9139-147c9360c02f` (SUCCEEDED, snapshot
   `5839f49274c04b9b66ac7dc20655c74ffb992177646f1aca2827d28debd12106`).
   The extension was enabled as operation
   `882ebd2f-a088-481a-bdda-15e642fdb079` (SUCCEEDED, snapshot
   `1c376283a884e860487c08ad80cda18d2fcab511b63e59432e28971d16a16352`).
2. **Add service.** The first ADD_SERVICE request `511` was aborted because the
   node2 archive download was extremely slow. After deleting the partially
   added service, pre-seeding the two node caches with the verified archive, and
   re-adding, request `514` completed with both `STREAMPARK_SERVER` hosts
   INSTALLED.
3. **Initial start and UID finding.** Start request `517` completed node1
   (task `962`) but failed node2 (task `963`) with
   `java.nio.file.AccessDeniedException` deleting
   `/mnt/juicefs/streampark/workspace/client`. Root cause: node1's `streampark`
   user was `1019:1011`, while node2's was `1016:1008`. Node2 was stopped and
   aligned to group `1011`, UID `1019`; node2's local service state was
   chowned to `1019:1011`. Start request `518` then completed.
4. **First check cycle.** SERVICE_CHECK request `519` (task `965`) APPLIED:
   both hosts returned the 2.1.7 UI and configured-admin login succeeded.
   VERSION_CHECK requests `520` (node1) and `522` (node2) APPLIED and verified
   JDK 17 and the MySQL Connector/J SHA-256.
5. **Stop/restart cycle.** Stop request `523` completed; the stopped-state
   SERVICE_CHECK request `524` failed as expected because both endpoints were
   unreachable. Start request `525` completed. SERVICE_CHECK request `532`
   APPLIED after a transient login-timeout retry. This exercised shared node
   startup and marker persistence across a stop/start.
6. **Update to 1.1.0.1.** The 1.1.0.1 archive was uploaded and its release
   updated in place from `streampark/1.1.0.0` through mpack UPDATE operation
   `59021116-31ef-4c5c-8bb5-2af25185e50e` (plan
   `5978ff21-256d-4b3e-b35d-13b5e56dbca3`), SUCCEEDED, effective snapshot
   `89439c57c2182197ae049e0285e607427aadb5bd701651b1cd4659ad3ef605f1`.
   The update required the explicit maintenance policy and waited for a
   concurrent unrelated lifecycle operation to finish; no cluster service was
   stopped by the mpack update.
7. **Final 1.1.0.1 start.** Service start request `543` started node1 (task
   `1025`). node2 remained stopped after the orchestration state was affected by
   the incomplete service-wide stop; the node2 component was then started
   directly with request `548` (task `1032`) and APPLIED. The final service and
   both host components are STARTED.
8. **Final checks.** SERVICE_CHECK request `550` (task `1034`) APPLIED with
   `local_verification=true`, both nodes reachable, UI build
   `2.1.7-1761879061010`, and login true on both. VERSION_CHECK requests `551`
   (task `1035`, node1) and `552` (task `1036`, node2) APPLIED with JDK 17 and
   MySQL Connector/J `8.0.33` SHA-256
   `e2a3b2fc726a1ac64e998585db86b30fa8bf3f706195b78bb77c5f99bf877bd9`.
9. **Shared-state evidence.** Both node markers are present on the same JuiceFS
   workspace and record the same configuration digest
   `17d1ae14b33893a959c72edefab31658845393f97ff061db6e479d351ba913d5`,
   config SHA-256
   `959d1e10745d929fb4585659907f85e5dc9d67aa0c609a2d9f90b3faa047f236`,
   UID/GID `1019:1011`, and the 2.1.7 software version. TiDB's `streampark`
   schema has 24 tables and one `t_user` row after initialization. Both
   StreamPark consoles use the same database and shared workspace.

### Transient observations and limitations

- An Ambari server restart occurred during the exercise; a service-check
  retry later reported no healthy eligible host before recovering. Node1
  reports `HEALTHY`; node2, node3 and node4 report `UNHEALTHY`. The node2 agent
  reports the `chronyd` live service as missing, while no alerts are present.
  This is a lab host-health baseline observation, not a StreamPark application
  failure; the final node2 component start was issued directly and the final
  service check passed.
- Stop request `541` after the 1.1.0.1 update reported ABORTED even though both
  host stop tasks carried `APPLIED` observations. The service-wide stop/start
  then did not automatically re-start node2; node2 was started with the
  component-level request described above. This is an Ambari orchestration
  behavior in this lab, not a claim of HA.
- The first pre-seeded ADD_SERVICE attempt was aborted only for download time;
  the service was deleted and re-added. The final service has no duplicate
  nodes and both host components are STARTED.
- The package is a multi-server shared-state deployment, not upstream StreamPark
  HA. It provides no leader election, automatic failover, stable VIP or
  guarantee that background watchers do not overlap. The upstream project's
  HA design was not part of StreamPark 2.1.7.

## Not Executed

- Browser UI interaction beyond the HTTP UI/version and login checks.
- TLS/HTTPS fronting, LDAP/SSO, Kerberos, Hadoop/YARN connection, Flink cluster
  registration, job submission or Flink HA.
- PostgreSQL metadata support; only H2 (server-mode unit tests) and MySQL/TiDB
  (live) are implemented.
- Single-server live H2 deployment in this acceptance pass.
- Automatic failover, leader election, two-node failure tests, rolling restart
  guarantees, or a production security review of the shared-workspace
  permissions.
- Configuration-save-without-restart live negative testing (the package's
  saved-runtime/config digest checks are unit-tested and the startup marker
  path is live-verified).

## Nexus Publication

The final 1.1.0.1 files were published under the Nexus raw path:

`http://192.168.100.103:8081/repository/raw/ambari-env/streampark/1.1.0.1/`

Anonymous GETs (no credentials) were performed for each implementation and
program asset. All returned HTTP 200 and their downloaded SHA-256 values matched
the local staging copy:

| Asset | Size (bytes) | SHA-256 |
| --- | ---: | --- |
| `README.md` | 12,198 | `4224e590abd9e33087a57eabc9bb4d6e8c9823098a568fb0f481780adea175b8` |
| `INSTALL.md` | 4,711 | `5342cef20d7f7990f33e4f3122c717d088337a4e503011b13918bc14964d4149` |
| `streampark-1.1.0.1.tar.gz` | 64,085 | `28a0f1fca71b69baa3689de0ba13382ee53e154f46f0ea39303ee2b83a93c967` |
| `streampark.bundle.tar.gz` | 64,432 | `f670bd57295064cb0e7d0e0f7d2e8d3acc66030bb2d035d2427c7d02b87ef14a` |
| `mysql-connector-j-8.0.33.jar` | 2,481,560 | `e2a3b2fc726a1ac64e998585db86b30fa8bf3f706195b78bb77c5f99bf877bd9` |
| `mysql-connector-j-LICENSE.txt` | 71,003 | `4a8d6cf7d48e20082b744f6127c1ec5c7248ea58906c197073ea4dc8c4b9f1a5` |
| `apache-streampark_2.12-2.1.7-bin.tar.gz` | 206,362,551 | `8c59d8b73e72f29b21f500c4ac58862dc7b1e583588641f86f65a0e088b7fe19` |

This acceptance record (`streampark-acceptance.md`) and `SHA256SUMS` are also
published in the same directory; `SHA256SUMS` covers this record and the seven
assets above. No existing release path was overwritten. The final plugin archive
digest above is the same archive used for the live mpack UPDATE. The published
`SHA256SUMS` was downloaded anonymously and `sha256sum -c SHA256SUMS` verified
all eight files.

## Reproducibility

The final source artifact for this record is commit `f18bf52` on
`agent/20261216-streampark`. The final built archive/bundle are the 1.1.0.1
digests above. The service configuration uses port 10010, `db_mode=mysql`,
`db_host=node3.ambari-cluster.local`, `db_port=4000`, `db_name=streampark`,
`db_user=streampark`, `db_password` from the protected Ambari configuration,
`workspace_directory=/mnt/juicefs/streampark/workspace`, and
`admin_password` from the protected Ambari configuration. Neither password is
included in this document or in the built artifacts.

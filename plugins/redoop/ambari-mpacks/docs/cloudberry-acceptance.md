# Apache CloudBerry 2.2.0 Management Pack: Implementation, Container Validation And Ambari Cluster Acceptance

Final package: **`cloudberry` 1.0.0.2**. Live acceptance was performed on
`ambari-cluster` (ID 2, `BIGTOP-3.3.0`) on 2026-12-16. The service is
`STARTED` on all assigned components. This is a lab acceptance, not an upstream
Apache release certification or a production-HA certification.

## Final Live State

| Item | Value |
| --- | --- |
| Management-pack version | `1.0.0.2` |
| Service / extension / service definition | `CLOUDBERRY` / `CLOUDBERRY/1.0` / `1.0` |
| Components | `CLOUDBERRY_COORDINATOR` (1), `CLOUDBERRY_STANDBY_COORDINATOR` (0-1), `CLOUDBERRY_SEGMENT` (1+) |
| Active release / effective definition snapshot | `cloudberry/1.0.0.2` / `3afc426a5e9e56e42cd93de382c3384f9c855f5a5f67db69b2b5d42dc4a7c660` |
| Live topology | coordinator `node1`, standby `node2`, segment hosts `node1`–`node4`; 4 primary + 4 mirror segments |
| Service / host-component state | service `STARTED`; coordinator, standby and four segment host components `STARTED` |
| Final service config version | `4` |
| Final GUC content | `work_mem = 64MB` (`gpconfig` verified at runtime; `SHOW work_mem` = `64MB`) |
| Final gpinitsystem content | original saved content restored after the changed-init test |
| Test data | `cloudberry_acceptance_20261216` created, retained across stop/start, then dropped |
| Ambari cluster acceptance | completed through REST/CLI (no browser UI acceptance) |
| Browser UI acceptance | **not executed** |
| Password handling | generated 43-character printable-ASCII password, stored in Ambari PASSWORD config and `~/.config/cloudberry.env` (0600); not written to the repository or logs |
| Nexus publication | `http://192.168.100.103:8081/repository/raw/ambari-env/cloudberry/` |

## Version History And Fixes

| Version | Outcome |
| --- | --- |
| `1.0.0.0` | Imported and enabled. ADD_SERVICE request 577 failed because `sshd -T` ran before OpenSSH host keys existed (`Unable to load host key ... sshd: no hostkeys available`). The service ended `INSTALL_FAILED`. Not published. |
| `1.0.0.1` | Generates missing host keys with `ssh-keygen -A` before validating `sshd`. Host components reinstalled; service started; first service and version checks passed. Its service-level STOP deadlocked because Ambari's `post_stop` waits for each no-op segment/standby component to report stopped, while those STOP tasks were ordered before the coordinator STOP, which is the only task that stops the instances. The stop request was aborted. Not published. |
| `1.0.0.2` | Final. Coordinator STOP runs first and stops all instances; segment/standby no-op STOP tasks then complete. Host-key fix retained. Published and live accepted. |

The 1.0.0.0 and 1.0.0.1 releases remain in the Ambari mpack store as historical
providers; the active provider is `cloudberry/1.0.0.2`.

## Software Provenance

| Item | Value |
| --- | --- |
| Release | Apache CloudBerry (Incubating) `2.2.0`, tag `2.2.0-incubating` |
| Source commit | `13d3c58eaa0c07afab350dcafbbae7ef610aa862` |
| License | Apache-2.0 |
| Official program asset | `apache-cloudberry-db-incubating-2.2.0-1.el8.x86_64.tar.gz` |
| Program archive size | `23207917` bytes |
| Program archive SHA-512 | `6ee0f38519a6eea5b4ff9d9b8f4e208b85f9dbf29d4665ecd6691c05f3c0274bfddd342abc0b885d6bea66ba2266c5bea1b852985e5eaa4a00afb0b4ebf31e3b` |
| Program archive SHA-256 | `c96478fe98ee16fe47741891f7e78ee7d69913a5f4da6e0daf5aeeb005d2c889` |
| Inner RPM | `apache-cloudberry-db-incubating-2` 2.2.0-1.el8 x86_64 |
| Inner RPM SHA-512 | `8b4027ce9e226fecb597d9a88f4aee6d3f9b8236413142fe8d287efc6d8ee7d3ad423ff40a39e7fab66b938ca215a78bed5feb57e6473d66bbbc041ba0a5f765` |

The runtime verifies the archive SHA-512, extracts only the expected RPM and
checks the inner `.sha512` against the pinned digest before installing. A
preloaded cache is accepted only after the same check. The installed version
evidence is `rpm -q apache-cloudberry-db-incubating-2` → 2.2.0-1.el8,
`gpinitsystem -v` → `2.2.0-incubating build 13d3c58eaa0`, and
`SELECT version()` → `PostgreSQL 14.10 (Apache Cloudberry 2.2.0-incubating
build 13d3c58eaa0)`; `gp_version()` does not exist in 2.2.0.

## Implementation

- `cloudberry-env` owns topology, ports, directories, UID/GID, segment count,
  mirror mode, database name, segment prefix, binary mirror URL and the required
  `gpadmin_password`. `cloudberry-gpinitsystem` is the complete native content
  with managed placeholders. `cloudberry-gucs` is an editable `name = value`
  content applied through `gpconfig`.
- The coordinator bootstraps SSH with the coordinator's public key copied using
  `SSH_ASKPASS` (password in a protected environment, not argv), then
  `gpssh-exkeys` for n→n access. 1.0.0.1 ensures OpenSSH host keys exist before
  `sshd -T` and starting `sshd`.
- The coordinator START uses `gpinitsystem -a` for a fresh cluster and
  `gpstart -a` for an existing one. It changes the database superuser password
  through `psql` standard input, applies/verifies GUCs with `gpconfig`, and
  records applied and init markers. Segment/standby START verifies local
  instances.
- The coordinator STOP uses `gpstop -a` and removes no data. In 1.0.0.2 the
  coordinator STOP is ordered before the segment/standby no-op STOP tasks so
  Ambari's `post_stop` wait cannot deadlock.
- The service check resolves the Ambari-assigned hosts, checks
  `gp_segment_configuration`, mirror/standby status, `gpstate -f` sync, runtime
  GUC values, an execution-id-owned SQL write/read/cleanup, and the running
  version. It can run on the coordinator, standby or a segment host.
- REST/CLI acceptance used the standard Ambari 3.1 mpack and service APIs. The
  `mpack_services` catalog request timed out (180 s) while Ambari materialized
  its snapshot; the documented direct ENABLE plan bound `CLOUDBERRY/1.0` to
  `BIGTOP/3.3.0`, and the stack service endpoint returned HTTP 200.

## Validation Summary

### Final static, unit and packaging results

- `ambari-mpack --json validate mpacks/cloudberry` → 20 files, `STATIC`,
  version `1.0.0.2`.
- CloudBerry unit tests: 36 tests OK.
- Full repository test run (temporary verification copy): 613 tests OK
  (skipped=1) with `/usr/bin/python3` Python 3.10.12. The `ambari-mpack-venv`
  interpreter lacks PyYAML, so the full suite was intentionally run with the
  system Python; the package suite passed in both interpreters.
- Final archive/bundle:
  - `cloudberry-1.0.0.2.tar.gz`, SHA-256
    `31dce2395edeee1302469425d4571394aef997018a2e4f7867dd03b2a6bc45ed`,
    47,279 bytes.
  - `cloudberry-bundle.bundle.tar.gz`, SHA-256
    `e322282b4bd42168e4dc99dab2f5f2a8dd1052d9e03a3b3872172142c3b0db08`,
    47,576 bytes.
  - Two independent builds produced the same hashes. The archive contains 27
    members and no `__pycache__`, `.pyc`, `._*` or `.DS_Store` members.
- Historical builds: 1.0.0.0 (archive `30b98df1...`, bundle `ab9b7af5...`) and
  1.0.0.1 (archive `f1ff51fc...`, bundle `3859f65e...`); those versions were
  imported but are not the active provider.

### Temporary-container validation (before the cluster run)

A disposable single-node Rocky 8.10 container passed install, configure,
start, service check, saved-GUC detection, stop/status and data retention. A
separate three-container cluster passed install, coordinator-first start
(before remote configure), standby and spread-mirror initialization, n→n SSH,
service check from a segment, stop/start and data retention. Those tests used
direct runtime requests, not Ambari. The cluster run below then found two
Ambari-first-install issues and fixed them in 1.0.0.1/1.0.0.2.

## Live Ambari Acceptance

### Preflight

- Cluster ID 2, `BIGTOP-3.3.0`, security type `NONE`, four `HEALTHY` hosts:
  `node1`–`node4.ambari-cluster.local`.
- No `CLOUDBERRY` service, no CloudBerry mpack release, and no active mpack
  operations at start.
- All four hosts had no `gpadmin`, no CloudBerry RPM, no CloudBerry directories
  and no target listener on 15432/20000-23003; UID/GID 2000 was free. Memory
  available was about 46 GB per node and free root disk about 98 GB per node.
- The target ports 15432/20000-23003 were unused. Other services, including the
  newly added `ORACLE`, were not modified.

### Import, ENABLE and stack binding

| Step | Operation / result |
| --- | --- |
| Import 1.0.0.0 | Operation `c9b51b01-04cf-4742-9274-ae058af99bba`, generation 185, SUCCEEDED |
| ENABLE/bind 1.0.0.0 | Operation `e7f11880-5a24-420c-acb5-e31714d1293d`, generation 186, snapshot `20bf3715693a09ee372a31bdc41d21e786c27daa0b3eff13f8cd307ba1223c51`; binding `CLOUDBERRY/1.0` to `BIGTOP/3.3.0` |
| Stack service | `GET /api/v1/stacks/BIGTOP/versions/3.3.0/services/CLOUDBERRY` → 200; components and config types visible |
| Catalog | `GET /api/v1/mpack_services` timed out after 180 s; direct ENABLE plan used instead |

### ADD_SERVICE and the 1.0.0.0 host-key failure

ADD_SERVICE request **577** was accepted with coordinator `node1`, standby
`node2` and segments `node1`–`node4`. Its INSTALL tasks **1061–1066** failed or
aborted with `sshd configuration could not be read: Unable to load host key:
/etc/ssh/ssh_host_rsa_key ... sshd: no hostkeys available`. The service was
`INSTALL_FAILED`. The RPM, `gpadmin`, data directories and SSH key had been
created before that step.

1.0.0.1 added `ssh-keygen -A` when any host key was missing. It was imported
(`e7f56b3f-2209-4c4b-853e-122a2d33f304`, generation 187) and applied with an
UPDATE of the active release using the 1.0.0.1 archive
(`f6f10404-bd55-45f6-af69-7f7ad0955f00`, generation 188, snapshot
`ec07b6c415db73855eb5883eeaeaf027f05a809fd559aa2cd01333a9c6629d58`). Failed
host components were reinstalled:

| Request | Component / host | Task | Result |
| --- | --- | --- | --- |
| 580 | coordinator/node1 | 1067 | COMPLETED, APPLIED, `ssh_service=active` |
| 581 | segment/node1 | 1068 | COMPLETED, APPLIED |
| 582 | standby/node2 | 1069 | COMPLETED, APPLIED |
| 583 | segment/node2 | 1070 | COMPLETED, APPLIED |
| 584 | segment/node3 | 1071 | COMPLETED, APPLIED |
| 585 | segment/node4 | 1072 | COMPLETED, APPLIED |

START request **586** completed. Tasks **1073–1078** (coordinator/standby/four
segments) all APPLIED; the coordinator ran `gpinitsystem`, the local segment
tasks reported one primary and one mirror, and the service reached `STARTED`.
SERVICE_CHECK request **587**, task **1079** on `node2`, was APPLIED with
topology `primary=4, mirror=4, standby=1, coordinator=1`, standby synchronized,
SQL cleanup true and version 2.2.0. The first VERSION_CHECK requests **588–590**
(tasks **1080–1085**) were APPLIED on every component.

### Saved GUC and the 1.0.0.1 STOP deadlock

- Service config version 2 added `work_mem = 64MB` to `cloudberry-gucs`.
  SERVICE_CHECK request **591**, task **1086**, failed with
  `CloudBerry runtime configuration was saved but has not been applied; restart
  the service` — the expected saved-but-not-applied result.
- STOP request **592** then deadlocked: coordinator STOP task **1092** stayed
  PENDING behind the no-op segment/standby STOP tasks **1087–1091**, which
  Ambari's `post_stop` kept waiting for. The request was aborted; the cluster
  remained running. This exposed the stop-order defect fixed in 1.0.0.2.

### 1.0.0.2 update and final acceptance

1.0.0.2 was imported
(`af962e1b-95f5-4952-90bb-365ba78c7043`, generation 189) and applied by updating
the current provider release with the 1.0.0.2 archive
(operation `9b199882-b2b2-4f4a-9425-da49dc030aa8`, plan
`fcb476b2-f829-4ea8-8c2f-29657975767c`, generation 190, effective snapshot
`3afc426a5e9e56e42cd93de382c3384f9c855f5a5f67db69b2b5d42dc4a7c660`). An attempted
UPDATE targeting the already-superseded 1.0.0.0 provider returned
`RESOURCE_CONFLICT` naming provider `cloudberry/1.0.0.1`; retargeting the
current provider succeeded.

| Request / version | Operation | Result |
| --- | --- | --- |
| STOP 593 | Service state `INSTALLED` | COMPLETED; tasks 1093–1098 (coordinator 1093 first, then segments/standby), all APPLIED, `data_removed=false` |
| CHECK 594 | `CLOUDBERRY_SERVICE_CHECK` | FAILED (task 1099) as expected while stopped; saved GUC still unapplied at that point |
| START 595 | Service state `STARTED` | COMPLETED; tasks 1100–1105; coordinator `restarted=true`, `started=true`, `guc_count=1`, `gucs_verified=["work_mem"]`; saved GUC applied |
| CHECK 596 | Service check | COMPLETED; task 1106; GUC `work_mem` verified, topology 4/4/1, standby synchronized, SQL cleanup true |
| Init-change config version 3 | `CHECK_POINT_SEGMENTS=8` added to `cloudberry-gpinitsystem` | Saved without restart |
| CHECK 597 | Service check | FAILED; task 1107; `gpinitsystem configuration changed after initialization; reinitialization is required` |
| Init-restore config version 4 | original `cloudberry-gpinitsystem` restored | Saved; service check 598 passed (task 1108) without rebuild |
| STOP 599 | Service state `INSTALLED` | COMPLETED; tasks 1109–1114, all APPLIED, data retained |
| CHECK 600 | Service check | FAILED as expected; task 1115; coordinator socket `/tmp/.s.PGSQL.15432` absent |
| START 601 | Service state `STARTED` | COMPLETED; tasks 1116–1121; cluster reused, `restarted=false` |
| CHECK 602 | Service check | COMPLETED; task 1122; final live check on `node2` |
| VERSION_CHECK 603–605 | Custom command | COMPLETED; tasks 1123–1128 across coordinator, standby and all four segment hosts; definition snapshot `3afc...` |

Final direct verification:

```sql
SELECT role, status, mode, content, hostname, port
FROM gp_segment_configuration ORDER BY content, role;
```

returned coordinator `p/u/n/-1/node1/15432`, standby `m/u/s/-1/node2/15432`,
four primaries (`content` 0–3, hosts `node1`–`node4`, port 20000) and four
mirrors (`content` 0–3, hosts `node2,node3,node4,node1`, port 21000). All rows
were `u`; the coordinator reported `mode=n` and the mirrors/primaries `mode=s`.
`SHOW work_mem` returned `64MB`. The retention table
`cloudberry_acceptance_20261216` contained row `42` before the stop/start
cycles, still returned `1|42|42` after the final restart, and was then dropped.

Final API state: service `STARTED`; all four segment, coordinator and standby
host components `STARTED`; service config version 4 with tags
`ADD_SERVICE_1797366369782` (`cloudberry-env`),
`CLOUDBERRY_ACCEPTANCE_GUC_20261216` (`cloudberry-gucs`) and
`CLOUDBERRY_ACCEPTANCE_INIT_RESTORE_20261216` (`cloudberry-gpinitsystem`).

### Acceptance boundary

The live run covered multi-node topology, standby and mirrors, install,
reinstall after a failed install, start/stop, service check, custom version
check, saved-but-not-applied GUC detection, changed-init detection, stopped
checks and data retention. It did **not** perform browser UI acceptance, live
port-conflict or invalid-config destructive tests, individual segment/standby
STOP (the supported operation is service-level STOP), TLS/Kerberos/FTS/ETCD,
backup/restore, expansion, automatic failover or production certification.
Those negative paths were covered by the unit tests and disposable-container
runs, not by a live destructive test.

## Nexus Publication

All files were uploaded to
`http://192.168.100.103:8081/repository/raw/ambari-env/cloudberry/` and fetched
back anonymously. The plugin and program artifacts were verified by
`sha256sum -c`; the program archive also matched its outer SHA-512.

| Nexus path | Anonymous GET | Verified size / digest |
| --- | --- | --- |
| `1.0.0.2/cloudberry-1.0.0.2.tar.gz` | 200 | 47,279 bytes; SHA-256 `31dce2395edeee1302469425d4571394aef997018a2e4f7867dd03b2a6bc45ed` |
| `1.0.0.2/cloudberry-bundle.bundle.tar.gz` | 200 | 47,576 bytes; SHA-256 `e322282b4bd42168e4dc99dab2f5f2a8dd1052d9e03a3b3872172142c3b0db08` |
| `1.0.0.2/SHA256SUMS` | 200 | plugin checksums pass |
| `2.2.0/apache-cloudberry-db-incubating-2.2.0-1.el8.x86_64.tar.gz` | 200 | 23,207,917 bytes; SHA-256 `c96478fe98ee16fe47741891f7e78ee7d69913a5f4da6e0daf5aeeb005d2c889`; SHA-512 matches the pinned value |
| `2.2.0/apache-cloudberry-db-incubating-2.2.0-1.el8.x86_64.tar.gz.sha512` | 200 | 188 bytes |
| `2.2.0/README.md` | 200 | 1,528 bytes |
| `2.2.0/SHA256SUMS` | 200 | program checksums pass |

The top-level `README.md`, `INSTALL.md`, `acceptance.md`, `prompt.md` and
`SHA256SUMS` are published in the same directory; their hashes are recorded in
that `SHA256SUMS`. The published artifacts are the final 1.0.0.2 package and
the official 2.2.0 program archive. The 1.0.0.0 and 1.0.0.1 packages remain in
the Ambari mpack store but were not published to Nexus.

## S3 External Table Follow-Up (2026-12-18)

A subsequent CloudBerry + RustFS test configured the native `s3` protocol in
a separate `cloudberry_s3_poc` database and verified 10,000-row CSV write and
readback across all four primary segments. The four primary segments read
2,524 / 2,544 / 2,489 / 2,443 rows; DBX's existing read-only CloudBerry
connection queried the test database and returned 10,000. PXF is absent on all
four nodes; Parquet/Iceberg were not tested. No Ambari service configuration,
mpack or Nexus artifact was changed. See
[cloudberry-rustfs-s3-acceptance.md](cloudberry-rustfs-s3-acceptance.md). A
further test verified bidirectional CSV exchange with DuckDB 2.0.1 and
confirmed that CloudBerry's native S3 external table rejects Parquet (PXF
absent); see
[cloudberry-duckdb-rustfs-acceptance.md](cloudberry-duckdb-rustfs-acceptance.md).

## Known Limitations And Risks

- The upstream `gpinitsystem` default superuser password is `gparray`; the pack
  changes it via local `psql` standard input shortly after initialization and
  never passes the managed password on the `gpinitsystem` command line. A short
  trusted-network window for the known default remains.
- Initial SSH bootstrap requires password authentication and the managed
  `gpadmin_password`; after bootstrap the pack verifies password/public-key
  settings and uses keys. A host with password authentication disabled rejects
  the bootstrap with a clear error.
- Short names derived from the Ambari FQDNs must resolve to IPv4 on every
  CloudBerry host. The lab hosts met this.
- FTS/ETCD, TLS, Kerberos/database-auth integration, backup/restore,
  `gpexpand`, automatic standby activation, automatic failover, firewalling,
  SELinux policy and production HA certification are out of scope.
- Only single-value role-independent GUCs are supported. Role-divergent values
  such as `max_connections` are rejected by runtime verification.
- `gpconfig` can return exit status 0 after a validation failure and a cached
  invalid state must not be trusted; the pack inspects output and verifies
  runtime coordinator/segment values.
- Changing `cloudberry-gpinitsystem` after initialization requires a deliberate
  reinitialization; it is never applied silently to a running cluster.
- Stop the service as a whole. Individual segment/standby STOP is a no-op by
  design and is not supported through Ambari.
- The 1.0.0.2 archive's embedded `source.json` and package README retain the
  earlier `CONTAINER_ACCEPTED_PENDING_CLUSTER`/pending wording. The live status
  is recorded here and in the Nexus release README/acceptance documents.
- No browser UI acceptance; all live evidence is from the Ambari REST API and
  native commands.

## Related Files

- Prompt: `plugins/docs/2026-12-16-cloudberry-mpack-prompt.md`
- Package: `plugins/ambari-mpacks/mpacks/cloudberry/`
- Tests: `plugins/ambari-mpacks/tests/test_cloudberry.py`
- Package README: `plugins/ambari-mpacks/mpacks/cloudberry/README.md`
- Install guide: `plugins/ambari-mpacks/docs/cloudberry-install.md`
- Nexus release README: `plugins/ambari-mpacks/docs/cloudberry-nexus-readme.md`
- Final build: `cloudberry-1.0.0.2.tar.gz` / `cloudberry-bundle.bundle.tar.gz`
- CloudBerry + RustFS S3 follow-up: [cloudberry-rustfs-s3-acceptance.md](cloudberry-rustfs-s3-acceptance.md)

## PXF Parquet Follow-Up (2026-12-18)

PXF 2.2.0-incubating (official el8 RPM) was installed on node1–node4 and
`CREATE EXTENSION pxf` was enabled in `cloudberry_s3_poc`. A RustFS Parquet
file written by DuckDB was read through `PROFILE=s3:parquet` as 10,000 rows.
PXF runs as a separate gpadmin-owned JVM on port 5888 and is not managed by
Ambari. The HAProxy S3 endpoint was unavailable during the test, so PXF used a
direct RustFS node endpoint. See
[cloudberry-pxf-rustfs-parquet-acceptance.md](cloudberry-pxf-rustfs-parquet-acceptance.md).

## PXF Component (management pack 1.0.0.3, 2026-12-18)

The optional `CLOUDBERRY_PXF` component was added to the `CLOUDBERRY` service to
manage PXF on segment hosts. It is an `0+` SLAVE component whose Python command
script is `scripts/pxf.py`; it supports `INSTALL`, `CONFIGURE`, `START`, `STOP`,
`STATUS` and `VERSION_CHECK`.

- **Configuration:** `pxf-env` (`pxf_base_dir`, `pxf_port`, `pxf_java_home`,
  `pxf_jvm_opts`, `pxf_rpm_url`, `pxf_s3_server_name`) and `pxf-s3`
  (`s3_endpoint`, `s3_access_key`, `s3_secret_key` as PASSWORD, `s3_region`,
  `s3_use_ssl`, `s3_path_style`, `s3_verify_ssl`).
- **Install:** downloads the pinned PXF 2.2.0 el8 x86_64 RPM, verifies its
  SHA-512 (`d500df69…50503`) and installs it with dnf; prepares
  `$PXF_BASE`; copies the PXF extension SQL/control files into
  `$GPHOME/share/postgresql/extension`.
- **Configure:** writes the managed `pxf-env.sh` block (Java 17, port, JVM
  options) with mode 0640 and `servers/<name>/s3-site.xml` with mode 0600. The
  S3 secret is never returned in the observation.
- **Lifecycle:** start/stop/status use the PXF CLI as `gpadmin`; start waits for
  the listening port and is idempotent. PXF has no service check.
- **Validation:** `tests/test_cloudberry.py` has 45 tests, all passing,
  including PXF role/host validation, PXF settings, RPM pinning and the PXF
  action paths. `ambari-mpack --json validate mpacks/cloudberry` returned
  `STATIC`, `files: 50`, `version: 1.0.0.3`. A local build produced
  `cloudberry-1.0.0.3.tar.gz` (53,097 bytes, SHA-256
  `35c78b3d75947468609d2c1a7cfd032763a2fc527dfd53a6790a47fac29cb22b`). It was
  published to Nexus at
  `ambari-env/cloudberry/1.0.0.3/cloudberry-1.0.0.3.tar.gz` (anonymous GET
  200, size 53,097, SHA-256 matches). The PXF RPM was published at
  `ambari-env/pxf/2.2.0/apache-cloudberry-pxf-incubating-2.2.0-1.el8.x86_64.rpm`
  (anonymous GET 200, size 129,738,288).
- **Not deployed live:** adding a component to the deployed `CLOUDBERRY`
  service changes the component model, which Ambari rejects without an
  explicit migration. No live `CLOUDBERRY_PXF` component was installed, and
  the running service was not changed. The earlier manual PXF installation on
  the four nodes is recorded separately in
  [cloudberry-pxf-rustfs-parquet-acceptance.md](cloudberry-pxf-rustfs-parquet-acceptance.md).

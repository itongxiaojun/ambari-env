# MinIO Multi-Node (MNMD) 1.1.0.0 Acceptance Record

This record covers the live upgrade of the Ambari BIGTOP MinIO management pack
from the single-node `MINIO_BIGTOP/1.0` release 1.0.0.1 to the multi-node
`MINIO/1.0` release 1.1.0.0 on the lab cluster. It is a lab compatibility
record, not an upstream Apache, MinIO or production-support certification.

The earlier single-node acceptance is retained in
[`minio-20210422-acceptance.md`](minio-20210422-acceptance.md); this record does
not rewrite that history.

The final package identity is **`minio/1.1.0.0`**. The 1.1.0.0 implementation
was first published under the temporary name `minio-bigtop/1.1.0.0`; the package
was renamed to `minio` later on 2026-12-15. The earlier 2025 generic `minio`
package is preserved in the repository as `minio-generic`. Operation IDs in
the initial-deployment sections that name `minio-bigtop` describe that temporary
name; the final rename/deployment evidence is in the later section.

## Environment

| Item | Value |
| --- | --- |
| Date | 2026-12-15 (Asia/Shanghai) |
| Host | `fireflyer@192.168.100.103` |
| Ambari | 3.1.0.0-SNAPSHOT, HTTP on `127.0.0.1:28080` |
| Cluster | `ambari-cluster`, ID `2`, `BIGTOP/3.3.0`, `security_type=NONE` |
| Hosts | `node1`–`node4.ambari-cluster.local`, Rocky Linux 8.10 x86_64 containers with systemd |
| Software | MinIO `RELEASE.2021-04-22T15-44-28Z`, Apache-2.0, source commit `a7acfa6158ea53c7a38f2034d85fbb8c8111e08a` |
| Final topology | 4 hosts × 1 directory, one 4-drive XL erasure set, one pool |
| Port | 9000 (S3 API and legacy browser; browser disabled in the new service) |
| Data directories | `/var/lib/minio/mnmd/data` on every node |
| Build toolchain | Go `1.16.15` linux/amd64, verified by the pack |
| Final package | `minio` 1.1.0.0, extension `MINIO/1.0` (the 2025 generic package is archived as `minio-generic`) |
| Root credentials | Rotated for the new deployment; only in Ambari PASSWORD properties and protected mode-0600 files |
| Final service state | `MINIO` STARTED on all four hosts; `JUICEFS` STARTED on node1 after migration |
| UI acceptance | No browser UI acceptance was executed; evidence is REST/CLI and structured task observations |

## Decisions And Upgrade Path

1. The user directed that the extension name `MINIO_BIGTOP` be changed to
   `MINIO`, and later that the management pack name `minio-bigtop` be changed to
   `minio`. The final package is **`minio/1.1.0.0`** with extension
   **`MINIO/1.0`**; the temporary `minio-bigtop/1.1.0.0` release is removed from
   the active Ambari store. The earlier 2025 generic `minio` package is retained
   as `minio-generic`. `MINIO_BIGTOP/1.0` is superseded and was
   unbound/uninstalled.
2. The software version remains the previously pinned `RELEASE.2021-04-22T15-44-28Z`
   (Apache-2.0). No upgrade to the AGPL-3.0 2025 release was performed. The
   GitHub repository is archived and this release has no upstream security
   maintenance.
3. The existing single-node `MINIO` service was **replaced** rather than left
   beside a second service. Ambari's mpack planner refuses to change a deployed
   component model in place (`MINIO_SERVER` cardinality 1 to 1+), so the old
   service was backed up, stopped and deleted, the old extension/releases were
   unbound/uninstalled, and the new definition was added with four hosts.
4. JuiceFS used the old MinIO bucket `juicefs-ambari-vol` through the dedicated
   user `juicefs-ambari`. Because the new cluster uses XL and the old data is
   FS, the bucket and IAM were recreated and the objects were migrated through
   the S3 API. The old `/var/lib/minio/data` and the old configuration were
   preserved as backups. JuiceFS was stopped during the cutover and restarted
   after migration.
5. The new service uses `MINIO_BROWSER='off'`. The legacy browser URL in the
   quick links is therefore not an acceptance endpoint. The S3 API port is 9000.
6. The new deployment is a **4×1 toy topology** on shared container storage.
   It is not a dedicated-disk, production-HA or production-security claim.

## Artifacts

| Artifact | SHA-256 |
| --- | --- |
| `minio-1.1.0.0.tar.gz` | `0bf30841e82afa7475d18b4745f53fade268ebea13a78f370b340b269e88eb9e` |
| `minio.bundle.tar.gz` | `f3a921a0ffd4eba4ab10f5bf5c1116344cae5ba424dba265030cf722732c26d0` |
| Imported release archive digest (`minio/1.1.0.0`) | `0bf30841e82afa7475d18b4745f53fade268ebea13a78f370b340b269e88eb9e` |
| MinIO server binary | `64e5fff2ca4109ae0a8006f79c0d77fcec34cf1c5d8950d2b0ae7b500f126da9` |
| `check-s3` binary (new multi-node admin/S3 check) | `16e4b95299ef34091c606160a39887ccbaea8d80251dccb2e7026d030cd450b2` |
| MinIO source archive SHA-512 | `3aed9c831e22891af85ea1bb4d902a4e2267f95fa2517e386d027a0c5b9bb380aa2aaed468f17d5940229d3e341cac19281de84212c2471ac0ff28cf01df16d3` |
| Go toolchain archive SHA-512 | `4b034e9ded3b2f67e271d07185e697854f4c22018f26312b9118443331b585f0576c2655de899e7c66082218bc00810ba52f7f45832103e7da9320056b4d6e47` |
| Build repeats | Two independent builds produced the same archive and bundle digests |

The initial temporary `minio-bigtop` build had archive digest
`6101bef9139be20befeb8bdd14a7523b0ae89ac755a280ee77cf2b32532951ef` and bundle
digest `9ccc128f1b902788f2301ca51283738a31278dc71fbbb575a93094d6ecebf448`.
Those files remain only in the superseded Nexus path and the protected backup;
they are not the final package.

The MinIO server binary digest is unchanged from the previously verified
single-node build. The `check-s3` binary changed because it now calls the MinIO
admin API `/minio/admin/v3/info`, evaluates all four servers, and reads the
probe from nodes other than the writer. The new digest is pinned in
`source.json` and the runtime.

## Package Validation And Build

- `ambari-mpack --json validate mpacks/minio`: `files: 17`, `name: minio`,
  `validation: STATIC`, `version: 1.1.0.0`.
- `ambari-mpack --json validate mpacks/minio-generic`: `files: 16`,
  `name: minio-generic`, `validation: STATIC`, `version: 1.0.1.0` (the preserved
  2025 generic package).
- Focused tests: 16 MinIO multi-node tests (`tests/test_minio.py`) and 3 legacy
  generic tests (`tests/test_minio_generic.py`) passed.
- Repository full suite on the branch worktree: 104 tests, 1 skipped, OK.
- The archive excludes `__pycache__`, AppleDouble files and temporary artifacts.
- The extension tree is `extensions/MINIO/1.0`; no `MINIO_BIGTOP` contribution
  remains in the new release.
- `mpack.json`, `source.json`, `release.json`, README and tests agree on
  `minio/1.1.0.0`, extension `MINIO/1.0`, topology `SINGLE_OR_MULTI_SERVER`
  and cardinality `1+`.

## Definition Operations

| Operation | Identity | Result |
| --- | --- | --- |
| IMPORT `minio-bigtop/1.1.0.0` | `e0ace414-30e0-49d8-b5d8-e24c449f0fb3` | SUCCEEDED; effective snapshot `5279ba9550eaee6ab614e19ed130c3866a805fbe4466a201c2a4cbd1a091e9c0` |
| UNBIND legacy `MINIO_BIGTOP/1.0` | `4a2f53d2-e2c6-4a03-8b3b-2daad9f352dc` | SUCCEEDED; effective snapshot `b05acfbf6aa08c878838553fea81d9e918c554fae8b8df2a81348d4fb34ee2ad` |
| UNINSTALL `minio-bigtop/1.0.0.1` | `3d8c15de-734c-49bb-8202-ec702b8c4532` | SUCCEEDED |
| UNINSTALL `minio-bigtop/1.0.0.0` | `939b825e-f020-4826-a41e-eb3d06dcd79e` | SUCCEEDED |
| BIND `MINIO/1.0` to `BIGTOP/3.3.0` | `1e5d8613-f753-4b07-ad48-909c62e2f9e8` | SUCCEEDED; effective snapshot `827397e43d7ec21e0cd41fd62b73f3f42540a0ecf927d6939df8ee540fc21222` |
| ADD_SERVICE + INSTALL | request `309`, tasks `516`–`519` | COMPLETED on node1–node4; service `INSTALLED` |
| START | request `313`, tasks `521`–`524` | COMPLETED on node1–node4; service `STARTED` |
| VERSION_CHECK | request `324`, tasks `535`–`538` | COMPLETED on all four hosts |
| SERVICE_CHECK | request `320`, task `531` (node2) | COMPLETED; observation APPLIED |
| SERVICE_CHECK (node4 down) | request `331`, task `545` (node3) | FAILED as expected; node4 health error |
| SERVICE_CHECK (node4 recovered) | request `332`, task `546` (node1) | COMPLETED; observation APPLIED |
| Full STOP / START | requests `339` / `340` | COMPLETED; service back `STARTED`; layout manifest materialized on all hosts |
| SERVICE_CHECK after restart | request `344`, task `566` (node4) | COMPLETED; observation APPLIED |
| VERSION_CHECK after restart | request `348`, tasks `569`–`572` | COMPLETED on all four hosts |
| JUICEFS SERVICE_CHECK after restart | request `347`, task `568` | COMPLETED |

The `mpack_services` catalog listing endpoint did not return during the
upgrade window. A subsequent thread dump showed the catalog build in
`MpackArchiveStore.forceFile` (fsync) holding the `MpackServiceCatalog`
monitor, with other API threads waiting on the same lock; the Ambari server
API became unresponsive. The Ambari server was restarted to clear the stuck
catalog build (MinIO and JuiceFS processes remained active), after which
normal service APIs responded. Activation had already been performed with the
lower-level release bind above. The stack service API returned `MINIO` with
the new multi-node comment, and ADD_SERVICE succeeded. This record does not
claim that the catalog listing/ENABLE plan path was exercised; the catalog
listing endpoint was not called again after the restart.

At initial deployment the tasks used definition snapshot
`e00b04c492f9360334de5903ba2afdfc6eb221c24c38b0ed74305b001b586eb0`; after the
Ambari server restart and subsequent unrelated mpack operations, post-restart
checks observed
`7c653495b69d113544c641101a4f6729c7cf25fe2dc59d64a4295cd001b52956` for the
same 1.1.0.0 definition. The `minio-env` and `minio-environment`
configurations are version 2 and 3 under tag `ADD_SERVICE_1797330773622`.

## Package Rename And Final Redeployment

The user then directed that the management pack name `minio-bigtop` be changed
to `minio`. The repository was changed as follows:

- The 2021 BIGTOP package moved from `mpacks/minio-bigtop` to `mpacks/minio`;
  its `mpack.json` name and artifact are now `minio` / `minio-definitions`. The
  package version remains `1.1.0.0`; the code is the same, with the package
  README and identity updated.
- The earlier 2025-10-15 GENERIC/ARM64 package moved from `mpacks/minio` to
  `mpacks/minio-generic` and was renamed `minio-generic` (version `1.0.1.0`).
  Its source tree was also archived in
  `/home/fireflyer/work/minio-generic-source-backup-20261215.tar.gz` (SHA-256
  `d2a61d005669ee105ad8d794e7b51e44791056af7a7c3763ec75ef10252c09e0`).
- Tests were renamed to `tests/test_minio.py` (multi-node) and
  `tests/test_minio_generic.py` (preserved legacy). `tests/test_new_release.py`,
  `tests/test_expansion.py`, `release.json` and the root READMEs were updated
  for the new identities.
- The final package was built twice with identical results:
  `minio-1.1.0.0.tar.gz` SHA-256
  `0bf30841e82afa7475d18b4745f53fade268ebea13a78f370b340b269e88eb9e` and
  `minio.bundle.tar.gz` SHA-256
  `f3a921a0ffd4eba4ab10f5bf5c1116344cae5ba424dba265030cf722732c26d0`.

Before replacing the running service, the current config, XL layout/format
manifests, package and credentials were backed up under
`/home/fireflyer/work/minio-rename-20261215/` (mode 0700). The rename was then
deployed with this sequence:

| Action | Evidence |
| --- | --- |
| IMPORT new `minio/1.1.0.0` store-only | operation `ff841c33-0064-4e84-8320-088321e4654a`, `SUCCEEDED`, effective snapshot `840419dd48151812a3cb80ebd8795a9b13ac4af8fd118cca5d7f5fdf536f840e`, generation 143 |
| Stop JUICEFS | request `367` ended `FAILED` because the FUSE unmount timed out; service reached `INSTALLED`; the stale mount and lingering unmount process were cleared manually |
| Stop old MINIO and delete the old service | stop request `368` `COMPLETED`; service deleted; data directories left intact |
| UNBIND old `minio-bigtop/1.1.0.0` | operation `4b32f1f1-3391-42b6-8ab7-3fee9b1e310e`, `SUCCEEDED`, effective snapshot `ea2faedd9eaa6402d384e9dc07e23c785ea958b22dfe0952549abc4c339fbd2a`, generation 144 |
| UNINSTALL old `minio-bigtop/1.1.0.0` | operation `ae9c4397-3230-40be-9947-fb1b0e2e7f15`, `SUCCEEDED`, effective snapshot `bbf7dd9f132b04f94d47f28bbc12738e83802badae5b5e7fc17309285a9e8a6e`, generation 145 |
| BIND new `minio/1.1.0.0` extension | operation `13cdccb0-7f4f-4b0c-b9bd-3b187050b973`, `SUCCEEDED`, effective snapshot `58572279da1761ff95096b67977532d60c1d95e3759af093a9e280f4c6f22511`, generation 146 |
| ADD_SERVICE + INSTALL | request `369`, tasks `596`–`599` on node1–node4, `COMPLETED`; service `INSTALLED` |
| START on existing XL data | request `372`, tasks `600`–`603`, `COMPLETED`; service `STARTED` |
| SERVICE_CHECK | request `373`, task `604` (node3), `COMPLETED`; definition snapshot `58572279…`; 4 nodes, 4 online disks, one 4-drive XL set, cleanup true |
| VERSION_CHECK | request `374`, tasks `605`–`608`, `COMPLETED` on all four hosts |
| JUICEFS start/check | request `375`, task `609`, `COMPLETED`; request `376`, task `610`, `COMPLETED`; mount present |

The data remained in place: the same deployment ID
`f2594d43-df4e-4f83-a054-423ddceec752`, the same layout digest
`db9baaa08c6f8b5a0e7d196f3498480d70fbad54969d354fc11fac3cdb1b3c49`, the bucket
`juicefs-ambari-vol`, the `juicefs-ambari-policy`/`juicefs-ambari` IAM
relationship and 28 objects were observed after the rename service check. The
extra objects beyond the initial 23 include JuiceFS metadata backups observed
while the service was running. No data directory or `.minio.sys` content was
removed.
The final service is provided by `minio/1.1.0.0`; the old
`minio-bigtop/1.1.0.0` release is no longer installed.

## Live Multi-Node Evidence

### Layout And Health

All four nodes report active `ambari-minio.service`, listen on port 9000, and
have `.minio.sys/format.json` with:

- format `xl`;
- deployment ID `f2594d43-df4e-4f83-a054-423ddceec752`;
- one erasure set of four drives.

`/etc/minio/ambari/runtime.json` on every node contains schema 2, the same
sorted host list (`node1`–`node4`), the same port and data directory, and one
4-drive set. `/etc/minio/ambari/layout.json` was **not** present immediately
after the first start. A full service stop/start (requests 339 and 340) caused
the runtime to materialize it on all four nodes with schema 1, topology digest
`db9baaa08c6f8b5a0e7d196f3498480d70fbad54969d354fc11fac3cdb1b3c49`, the sorted
host list, data directory and XL layout. The manifest is what makes the
topology-change guard effective; the initial-start race is a known 1.1.0.0
limitation, and the live cluster was restarted to activate the guard. Ensure
the manifest exists after a fresh start.

`mc admin info` reported mode `online`, backend `Erasure`, `onlineDisks: 4`,
`offlineDisks: 0`, `standardSCParity: 2`, `rrSCParity: 2`, and all four
servers online with version `2021-04-22T15:44:28Z` and commit
`a7acfa6158ea53c7a38f2034d85fbb8c8111e08a`.

### Service Check

Request 320, task 531, executed on node2. The structured observation is
`APPLIED` and contains:

- `hosts`: node1–node4; `node_count: 4`;
- `nodes`: all four online, one drive each, one pool;
- `backend`: Erasure, four online disks, parity 2;
- `layout`: XL, set size 4, one set;
- `writer`: `node1...:9000`;
- `readers`: `node2`, `node3` and `node4`;
- a unique `ambari-mpack-...` bucket, `probe` object, SHA-256 match;
- `cleanup: true`, `configuration_applied: true`;
- no root credential in the observation.

The task executed on a different node (node2) than the writer (node1), and the
service check was later executed again on node1, demonstrating that it does
not depend on a fixed "primary" node.

### Version Check

Request 324 produced four `CUSTOM_COMMAND` tasks (535–538) on node1–node4.
Every task observed all four nodes on the pinned version and commit, backend
Erasure with four online disks, and the expected XL layout. The admin API
version `2021-04-22T15:44:28Z` and the local binary string
`RELEASE.2021-04-22T15-44-28Z` are normalized by the check.

### One-Node Failure And Recovery

`node4` was stopped with `systemctl stop ambari-minio.service` while the other
three nodes remained online.

- `mc admin info` reported three online servers, one offline server,
  `onlineDisks: 3`, `offlineDisks: 1`, parity 2.
- Direct S3 verification with `mc` created a unique bucket, wrote and read
  back the test object, and removed the bucket/object successfully. This is the
  expected 4×1 / EC:2 single-node write tolerance from the 2021 SIZING table.
- Ambari service check request 331, task 545 (node3) **FAILED** as expected:
  `MinIO health check failed on node4...:9000/minio/health/live`. The service
  check is intentionally required to cover every assigned host.
- `node4` was restarted with `systemctl start ambari-minio.service`; all four
  nodes returned online. Service check request 332, task 546 (node1) then
  `COMPLETED`/`APPLIED`.

Two-node failure, a rolling one-node-at-a-time restart and production
disk-failure testing were not executed. The failure test used the running
production-like test cluster while JuiceFS had no active workload.

### Full Stop/Start And Manifest Verification

After the failure test, a full service stop and start was executed to confirm
persistence and to materialize the layout manifest: stop request `339` (4
tasks) `COMPLETED`, start request `340` (4 tasks) `COMPLETED`, all four nodes
active and listening, and `/etc/minio/ambari/layout.json` present on all four
nodes with the digest above. Service check request `344`, task `566` (node4)
and VERSION_CHECK request `348`, tasks `569`–`572` passed; JUICEFS service
check request `347`, task `568` also passed and the FUSE mount remained
present. This was a full service stop/start, not a rolling
one-node-at-a-time restart.

## JuiceFS Migration Evidence

The old `MINIO` used the legacy FS format on node1. The new cluster uses XL and
does not convert FS data in place.

1. JuiceFS was stopped (request `300`). The stop request ended `FAILED` because
   the first FUSE unmount attempt timed out; the service reached `INSTALLED`,
   and the stale disconnected mount was cleared manually before restarting.
2. The old `MINIO` was stopped (request `301`, `COMPLETED`) and its Ambari
   service was deleted. A temporary process served the preserved old FS data on
   node1:19100 for the migration only; it was stopped after migration.
3. The new cluster recreated the `juicefs-ambari-vol` bucket, the
   `juicefs-ambari-policy` policy, and the `juicefs-ambari` user with the
   original user credentials. The legacy 2021 admin API was used for
   attaching the policy because the current `mc admin policy attach` call is
   not supported by the 2021 server.
4. `mc mirror --overwrite --preserve` copied 23 objects (20.67 KiB) from the
   old bucket to the new cluster. The new cluster then contained only the
   `juicefs-ambari-vol` bucket. The JuiceFS user could list it.
5. JuiceFS was started (request `329`, task `543`, `COMPLETED`); the mount was
   present and active. JuiceFS service check requests `330` and `333`, tasks
   `544` and `547`, both `COMPLETED`/`APPLIED` (before and after the MinIO
   node-failure test).

The old `/var/lib/minio/data` remains in FS format on node1. The old local
configuration is preserved at `/etc/minio/ambari.single-node-backup-20261215`.
The old root credentials are retained only in the protected backup directory
and are no longer the new cluster's root credentials.

## Backups And Rollback Material

- Host backup directory:
  `/home/fireflyer/work/minio-single-node-backup-20261215/` (mode 0700), with
  old data, `/etc/minio/ambari`, old MinIO binaries/receipt, old root env,
  old admin info, JuiceFS policy/user information, Ambari configuration
  snapshot and SHA256SUMS.
- Old data path: `/var/lib/minio/data` (FS format, preserved).
- Old configuration path: `/etc/minio/ambari.single-node-backup-20261215`.
- New root credentials are in `~/.config/minio-bigtop.env` (0600) on the
  target host and in Ambari PASSWORD properties. JuiceFS credentials remain in
  `~/.config/juicefs-bigtop.env` (0600) and Ambari PASSWORD properties.
- The old 1.0.0.1 package and bundle remain available in the target work
  directories and the old release is no longer installed/bound in Ambari.
  Rollback would require importing the old archive, binding
  `MINIO_BIGTOP/1.0`, restoring the old configuration/data and restarting the
  single-node service; the new XL data would remain separate.
- The package-rename backup is
  `/home/fireflyer/work/minio-rename-20261215/` (mode 0700), with the current
  service/config snapshots, XL layout/format manifests, the temporary
  `minio-bigtop-1.1.0.0` archive/bundle, the protected root env and SHA256SUMS.
  The old 1.1.0.0 archive also remains in the target build directories and at
  the superseded Nexus path; rollback would require reimporting/binding
  `minio-bigtop/1.1.0.0` and re-adding the service against the preserved XL
  data.

## Boundaries And Unexecuted Work

- No MinIO software upgrade was attempted; 2021-04-22 remains the managed
  version and is archived / unsupported upstream.
- No TLS/mTLS, KMS, OIDC/LDAP, site replication, external load balancer/VIP,
  pool expansion, decommission, rebalance, online expansion or rolling
  software-upgrade workflow was implemented or validated.
- No dedicated disks or XFS/JBOD mounts were used. The nodes are containers on
  shared host storage; 4×1 is a toy topology. Do not describe this deployment
  as production HA or disk-failure tolerant.
- No two-node failure, rolling one-node-at-a-time restart, saved-config-not-restarted
  live test, browser UI acceptance, or 2–3 host rejection live test was
  executed; the corresponding validation rules are covered by the focused unit
  tests. The full service stop/start, service check and failure test were
  executed against the running four-node cluster.
- The 1.1.0.0 start path did not materialize `layout.json` on the first start
  when the data format was not yet present; a second start did. The live
  cluster was restarted to activate the guard. This should be corrected in a
  future package version.
- The old `minio-generic` package (formerly the 2025 generic `minio`) also
  declares extension `MINIO/1.0` (with a `GENERIC/1.0` prerequisite). It was
  not imported into this cluster. Do not import both packages on the same
  Ambari server; the final naming follows the user's explicit
  `MINIO_BIGTOP` → `MINIO` and `minio-bigtop` → `minio` directions.
- `source.json` retains `validation_status: IMPLEMENTED_PENDING_ACCEPTANCE` in
  the imported 1.1.0.0 artifact; this document records the lab acceptance
  without changing the already imported version.
- The `mpack_services` catalog listing endpoint hung in
  `MpackArchiveStore.forceFile` (fsync) under the `MpackServiceCatalog`
  monitor; the Ambari server was restarted to clear it. Activation used the
  direct bind operation. This is noted as an Ambari catalog-performance issue,
  not a package acceptance claim.

## Nexus Publication

The final 1.1.0.0 package, bundle, documentation and software were published
under the Nexus raw repository path:

`http://192.168.100.103:8081/repository/raw/ambari-env/minio/1.1.0.0/`

The directory contains `minio-1.1.0.0.tar.gz`, `minio.bundle.tar.gz`,
`README.md`, `INSTALL.md`, `minio-multinode-acceptance.md`, `SHA256SUMS`,
`PINNED-SHA512SUMS` and a `software/` directory with the MinIO source archive,
the Go 1.16.15 archive, the compiled `minio` binary and the compiled
`check-s3` binary. The raw repository is HTTP; the pack downloader requires
HTTPS, so operators must download and pre-seed the source/Go archives as
described in `INSTALL.md`.

The earlier temporary upload at
`/repository/raw/ambari-env/minio-bigtop/1.1.0.0/` remains for history and is
superseded. The old 2025 generic package files under
`/repository/raw/ambari-env/minio/` (flat, version 1.0.1.0) were not overwritten;
the new versioned `/minio/1.1.0.0/` path is separate. The acceptance document
and `SHA256SUMS` reflect the final renamed package and the rename deployment.

## Current State

- `MINIO` 1.1.0.0 (package `minio/1.1.0.0`, extension `MINIO/1.0`) is
  `STARTED` on node1–node4 with four XL drives in one set. The final rename
  SERVICE_CHECK (`373`), VERSION_CHECK (`374`) and JUICEFS SERVICE_CHECK (`376`)
  passed; the layout manifest is present on all four hosts and the deployment
  ID remains `f2594d43-df4e-4f83-a054-423ddceec752`.
- `JUICEFS` is `STARTED` on node1 and its service check passes against the
  persisted MinIO bucket/IAM data.
- The temporary `minio-bigtop/1.1.0.0` release and the legacy `MINIO` service
  are removed from the active cluster; the earlier 2025 generic package is
  archived as `minio-generic`. Old data/configuration and the old package
  remain as backups.
- No root or JuiceFS credential values are reproduced in this record.

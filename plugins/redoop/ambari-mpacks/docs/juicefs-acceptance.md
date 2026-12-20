# JuiceFS 1.4.2 Service Extension: Live Acceptance Record

Date: 2026-12-15 (Asia/Shanghai); the Ambari request timestamps in the server
logs are UTC 2026-12-14. This record covers the live deployment of `mpacks/juicefs`
on the lab cluster. It is laboratory evidence, not a production or HA
certification.

## Environment

| Item | Value |
| --- | --- |
| Host | `fireflyer@192.168.100.103` |
| Ambari | 3.1.0.0-SNAPSHOT, HTTP on `127.0.0.1:28080` |
| Cluster | `ambari-cluster` (ID 2), `BIGTOP/3.3.0`, hosts `node1`-`node3` |
| Service host | `node1.ambari-cluster.local` |
| Platform | Rocky Linux 8.10 x86_64 containers with systemd |
| Software | JuiceFS `1.4.2+2026-10-22.46af7af`, official linux-amd64 release |
| Topology | One `JUICEFS_CLIENT` on `node1`; one shared volume |
| Metadata engine | SQLite at `sqlite3:///var/lib/juicefs/meta/juicefs.db` (single host) |
| Object storage | Existing `MINIO` service, bucket `juicefs-ambari-vol` |
| Volume | `juicefs-ambari`, UUID `6b44fea6-d1f4-463b-a1f3-139a12f4f681` |
| Mount point | `/mnt/juicefs` on `node1` |
| Cluster security type | `NONE` throughout |
| Final package | `juicefs` `1.0.0.3`, built from branch `agent/20261215-juicefsfix` |

Worktree `/home/fireflyer/work/ambari-mpacks-worktrees/juicefsfix`, branch
`agent/20261215-juicefsfix`, based on `a6794e3` (`agent/20261214-juicefs`, on
`81bbf24`). Commits:

| Commit | Change |
| --- | --- |
| `b589bd1` | 1.0.0.1: run metadata status as the `juicefs` service user |
| `ef3a33c` | 1.0.0.2: declare `JUICEFS_CLIENT` as `SLAVE` so Ambari uses the daemon state machine |
| `5c10f91` | 1.0.0.3: refresh package live-acceptance documentation; no service-definition or runtime change |

## Result

Single-client live acceptance is complete:

- `JUICEFS` service `STARTED`; `JUICEFS_CLIENT` component `STARTED` on `node1`
  (category `SLAVE`).
- Real FUSE mount visible from the kernel mount table; the systemd unit
  `ambari-juicefs.service` is `active`.
- Root and non-owner (`hdfs`) read/write/delete probes in `/mnt/juicefs`
  succeeded and only service-created files were removed.
- `JUICEFS_SERVICE_CHECK` outcome `APPLIED`: probe stage `verified`, cleanup
  `true`, active session for the assigned host, `allow_other` effective.
- `VERSION_CHECK` outcome `APPLIED`: JuiceFS reports
  `1.4.2+2026-10-22.46af7af` and the pinned binary digest.

The package was deployed as `1.0.0.0`, then fixed twice during acceptance and
re-deployed as `1.0.0.2`. `1.0.0.3` then refreshed the in-package acceptance
documentation so the archive identity is reproducible; it changed no
service-definition or runtime code. Both defects and the live migration steps
are recorded below. Multi-client and the wider failure-path matrix remain
pending.

## Dependencies

- **Metadata:** local SQLite database on `node1` under
  `/var/lib/juicefs/meta/`. This is the single-host arrangement explicitly
  supported by the package. TiDB was not used; the cluster's TiDB MySQL listener
  is on `node3:4000`, while `node3:9030` belongs to Doris FE. No Redis or new
  database service was deployed.
- **Object storage:** the existing `MINIO` service on `node1:9000`. A dedicated
  bucket `juicefs-ambari-vol` and a dedicated MinIO user restricted to that
  bucket were created; the MinIO root account is not used by JuiceFS. MinIO is
  `RELEASE.2021-04-22T15-44-28Z` (the archived compatibility build). The
  bucket and user were created with the MinIO admin CLI, which is a tool, not a
  deployed service.
- **Credentials:** the JuiceFS object credentials are in the Ambari PASSWORD
  properties and in a protected mode-0600 operator file
  `~/.config/juicefs-bigtop.env` on the target host. No credential value is
  reproduced in this record.
- **FUSE:** `/dev/fuse` is character device `10,229`, mode `0666`;
  `/proc/filesystems` includes `fuse`; the container has `cap_sys_admin`,
  `Seccomp: 0`, `NoNewPrivs: 0`; PID 1 is `systemd`. `fuse3` was absent on
  `node1` and was installed before the Ambari install with
  `yum --disablerepo=BIGTOP-3.3.0-repo-1 install -y fuse3`
  (version `3.3.0-19.el8`). The other declared `osSpecifics` packages were
  already present; the Ambari install logged them as skipped. The manual
  pre-install also checked the declared `util-linux` and `ca-certificates`
  packages, which the node upgraded to the available Rocky 8 versions.

## Package Builds

| Package version | Archive | SHA-256 |
| --- | --- | --- |
| 1.0.0.0 | `juicefs-1.0.0.0.tar.gz` | `9aaf5f36c1cd439c1265b33bd1f9cb9d976f5903a807e228862b221e173e47ce` |
| 1.0.0.1 | `juicefs-1.0.0.1.tar.gz` | `289267443dbffce4879f994b9fdf6a06103309d6b240e92c62530f0a938c26d0` |
| 1.0.0.2 | `juicefs-1.0.0.2.tar.gz` | `b7ca56c6dc7cca406ffb0dc52ac78d79aaf109b0cf978e6a12d00cefec1ac636` |
| 1.0.0.3 | `juicefs-1.0.0.3.tar.gz` | `bf250338f008b85ad8b21de22457914ea57164561994af905b9d6773530a1ec6` |

Final bundle `juicefs.bundle.tar.gz` SHA-256:
`429c2b2a502961639bc3ee78d09baafd48fe5c49199bdc0e898585e57c1fe4db`.
Final `ambari-mpack --json validate mpacks/juicefs`:
`{"files":16,"name":"juicefs","schema_version":1,"validation":"STATIC","version":"1.0.0.3"}`.
Focused tests: 34 tests OK; full repository suite: 134 tests OK, 1 skipped.

## Defects Found And Fixed

### 1. Metadata status ran as root (fixed in 1.0.0.1)

With 1.0.0.0, `_volume_status` ran `juicefs status` as root. On SQLite,
`juicefs status` creates the database, `-shm` and `-wal` files. The first START
attempt (request 237, task 440) failed in `juicefs format` with these files
owned by root:

```text
-rw-r--r-- 1 root root  4096 juicefs.db
-rw-r--r-- 1 root root 32768 juicefs.db-shm
-rw-r--r-- 1 root root     0 juicefs.db-wal
```

A manual check confirmed that root creates root-owned files while the same
status command under `runuser -u juicefs` creates `juicefs:juicefs` files. The
1.0.0.1 fix runs metadata inspection through `_run_as_juicefs`, and the error
detail now prefers the `FATAL`/`ERROR` line rather than an `INFO` line. The
root-owned database was our failed-test artifact and was removed; after the fix,
format created the database as `juicefs:juicefs` and START succeeded.

### 2. Client component model blocked post-start custom commands (fixed in 1.0.0.2)

With 1.0.0.1 the component was declared `CLIENT`. Ambari's client-component
state machine does not allow `VERSION_CHECK` after the component reaches
`STARTED`; request 240, task 443 aborted with:

```text
Invalid transition. Invalid event: HOST_SVCCOMP_OP_IN_PROGRESS at STARTED
```

A STOP request (241/444) failed with the same transition. The component was
changed to `SLAVE` in 1.0.0.2. The component still mounts the shared volume as a
JuiceFS client; the category selects Ambari's lifecycle state machine.

Changing the category of a deployed component is rejected by the Ambari
planner with `Changing a deployed component model requires an explicit
migration`. The live service was therefore removed and re-added after the
1.0.0.2 update. During that removal an intermediate host-component delete left
a stale in-memory reference (the database rows were gone); an Ambari server
restart was used to reconcile the cached state, after which the service delete
returned HTTP 200. This was an Ambari cache/transition issue, not a code change
to Ambari. No other service was modified. The volume, SQLite metadata and MinIO
object data were preserved; the final START reported `formatted: false` and
mounted the existing volume.

### 3. Documentation refresh (1.0.0.3)

After the live acceptance, the package README and `source.json` validation
notes were updated. Because those files are inside the package archive, the
pack was bumped to 1.0.0.3 so the rebuilt archive has a distinct, reproducible
identity. No service-definition or runtime code changed. The live UPDATE to
1.0.0.3 was allowed without a re-add because the component model did not
change; the result was definition snapshot
`ee4a0fb36c1998f9a0c5b8c9f4274f7d96bb3db2461b286798b38cf8b8d809f2`. The
in-package `source.json` note names 1.0.0.2 because that was the first
live-accepted release; 1.0.0.3 only refreshed the package documentation.

## Lifecycle Evidence

| Step | Request / plan / operation | Result |
| --- | --- | --- |
| IMPORT 1.0.0.0 | plan `348e5d17-0561-4d1e-878d-7e970592c01d`; operation `dca049d4-765f-4ae8-bf4c-f8e0fd16a49d` | SUCCEEDED; snapshot `cf045f1580cfdf82bed029a79d2aebde8107b5eaaa660920b8ac449eb82d2631` |
| ENABLE to cluster 2 | service ID `04861864291cbb9964f3ff66138ce423571eabbad2756eb2730878bea66b2b11`; service plan `0d0cb44e-7b2d-4198-8a3e-26b24cf3d700`; operation `f76aed5d-a6f9-4dc5-8427-9e7878affad3` | SUCCEEDED; snapshot `54a51187da3663ddf3d8e0bac7cb1836bc57f41b6843ec1f94cc1c102bef3f7e` |
| ADD_SERVICE (1.0.0.0) | request `232`, task `437` (`INSTALL`) | COMPLETED; service and `JUICEFS_CLIENT` created on `node1` |
| IMPORT 1.0.0.1 | plan `4d13d0f3-6cea-4295-8604-34b86277a3fc`; operation `f0e59a46-0ce0-4d42-afb4-ae28cea7b51e` | SUCCEEDED |
| UPDATE to 1.0.0.1 | plan `28a802c1-d207-46b7-80a4-5a0a3659611a`; operation `652160b1-3367-4482-81ae-8e1f74c3a9ce` | SUCCEEDED; snapshot `af71a920f3a52e5d048b7eeaf8cffdd72495cde6c15532d19dff5fc22dc51ca5` |
| START (1.0.0.1) | request `238`, task `441` | COMPLETED; first successful format and mount |
| SERVICE_CHECK (1.0.0.1) | request `239`, task `442` | COMPLETED; outcome `APPLIED` |
| IMPORT 1.0.0.2 | plan `2bfd97b2-417d-494c-b377-d2f2dc8d5b7c`; operation `03c7c399-2eb3-47e1-83fe-dc6faf22ced9` | SUCCEEDED |
| UPDATE to 1.0.0.2 | plan `ef79c9aa-a07e-4196-be3b-a0c2e045a3cc`; operation `f3e3ac4c-465a-4729-8f0b-11b274d12f17` | SUCCEEDED; snapshot `0fd065945086826a7be4878d9be69707de01aafff91791c354db1011f9b85300` |
| ADD_SERVICE (1.0.0.2 re-add) | request `243`, task `452` (`INSTALL`) | COMPLETED; outcome `APPLIED`; final definition snapshot `0fd065945086826a7be4878d9be69707de01aafff91791c354db1011f9b85300` |
| START (1.0.0.2 final) | request `247`, task `453` | COMPLETED; outcome `APPLIED`; `formatted: false` |
| SERVICE_CHECK (1.0.0.2 final) | request `248`, task `454` | COMPLETED; outcome `APPLIED` |
| VERSION_CHECK (1.0.0.2 final) | request `249`, task `455` | COMPLETED; outcome `APPLIED` |
| IMPORT 1.0.0.3 | plan `bf51ddfe-e37e-4f02-83a5-8ac135a3b000`; operation `ec68e4c6-fa0e-46af-8e8e-2d27cdd65f63` | SUCCEEDED |
| UPDATE to 1.0.0.3 | plan `d4913fe6-4cc1-45a2-989d-d0f7b9ec8e75`; operation `712ef8af-1f81-4760-9fef-e3fd767cd106` | SUCCEEDED; snapshot `ee4a0fb36c1998f9a0c5b8c9f4274f7d96bb3db2461b286798b38cf8b8d809f2` |
| START (final) | request `250`, task `456` | COMPLETED; outcome `APPLIED`; `formatted: false` |
| SERVICE_CHECK (final) | request `251`, task `457` | COMPLETED; outcome `APPLIED` |
| VERSION_CHECK (final) | request `252`, task `458` | COMPLETED; outcome `APPLIED` |

The final service/component state was queried after request `252`: service
`JUICEFS` `STARTED`; component `JUICEFS_CLIENT` `STARTED`, category `SLAVE`.

## Mount, Status And Access Evidence

```text
$ systemctl is-active ambari-juicefs.service
active

$ findmnt -n -o TARGET,SOURCE,FSTYPE,OPTIONS /mnt/juicefs
/mnt/juicefs JuiceFS:juicefs-ambari fuse.juicefs rw,nosuid,nodev,relatime,user_id=1015,group_id=1008,default_permissions,allow_other,max_read=131072

$ mount | grep -i juicefs
JuiceFS:juicefs-ambari on /mnt/juicefs type fuse.juicefs (rw,nosuid,nodev,relatime,user_id=1015,group_id=1008,default_permissions,allow_other,max_read=131072)
```

`runuser -u juicefs -- /opt/ambari-mpacks/juicefs/1.4.2/juicefs status
sqlite3:///var/lib/juicefs/meta/juicefs.db` reported:

- `Setting.Name`: `juicefs-ambari`
- `Setting.UUID`: `6b44fea6-d1f4-463b-a1f3-139a12f4f681`
- `Setting.Storage`: `minio`
- `Setting.Bucket`: `http://node1.ambari-cluster.local:9000/juicefs-ambari-vol`
- `Sessions`: one active session, `HostName: node1`, `MountPoint: /mnt/juicefs`,
  `Version: 1.4.2+2026-10-22.46af7af`.

The SQLite files are owned by `juicefs:juicefs`:

```text
-rw-r--r-- 1 juicefs juicefs  147456 juicefs.db
-rw-r--r-- 1 juicefs juicefs   32768 juicefs.db-shm
-rw-r--r-- 1 juicefs juicefs 1145392 juicefs.db-wal
```

The protected files have mode `600` and are owned by `juicefs`:
`/etc/juicefs/ambari/runtime.json`, `/etc/juicefs/ambari/volume.json` and
`/etc/juicefs/ambari/started.json`.

### Read/write/delete probes

After the 1.0.0.3 deployment, a root-created file and a non-owner `hdfs`-created
file were written, read back and removed:

- root: `/mnt/juicefs/juicefs-ambari-1003.yz5gRD`, content read back, mode
  `600`, size `74`; removed.
- `hdfs` user (validates effective `allow_other`):
  `/mnt/juicefs/juicefs-ambari-hdfs-1003.VUIcKR`, content read back, mode
  `600`, size `19`; removed.

`ls -la /mnt/juicefs` afterward showed only JuiceFS internal entries
(`.accesslog`, `.config`, `.stats`, `.trash`) and no acceptance files. The
final SERVICE_CHECK probe also created, verified and cleaned its own
execution-specific file; its observation reported `probe.stage = verified`,
`probe.cleanup = true` and digest
`1e9ce1a706d4ca3f7131ceeddec232cfe2a64a0bd56d78460a3bfd731b1cd6a1`.

## Final Service Check And Version Check

The final SERVICE_CHECK observation (`request 251`, `task 457`,
`definition_snapshot ee4a0fb3...`) had `outcome: APPLIED` with:

- `allow_other: true`, `configuration_applied: true`
- mount `fstype: fuse.juicefs`, `source: JuiceFS:juicefs-ambari`,
  `ours: true`, `present: true`
- `sessions.assigned_hosts: ["node1.ambari-cluster.local"]`,
  `present_hosts: ["node1"]`
- probe stage `verified`, cleanup `true`
- volume name `juicefs-ambari`, UUID `6b44fea6-d1f4-463b-a1f3-139a12f4f681`

The final VERSION_CHECK observation (`request 252`, `task 458`,
`definition_snapshot ee4a0fb3...`) had `outcome: APPLIED` with JuiceFS version
`1.4.2`, build `1.4.2+2026-10-22.46af7af`, binary SHA-256
`6d450d3c151b6affede364d9a198d2505111b0612a5fb4d31613444c635174cc`, tarball
SHA-256 `79648a0a67145bf42ca4e8336578c13a5bbc9a0bd34df340b3b93dac1e975247`,
and two verified files.

## Still Pending At 1.0.0.3 (Historical)

The multi-client, stop/unmount, restart recovery and browser UI items below were
addressed by 1.0.0.4; see the next section for the new evidence and remaining
limits.

- Multi-client shared-volume acceptance. This deployment intentionally uses
  local SQLite metadata and is single-host; a shared metadata engine such as the
  existing TiDB or MySQL would be required for more than one client.
- Stop/unmount data retention, restart recovery, saved-but-not-applied
  configuration detection, mount-option changes, failure paths (digest mismatch,
  unreachable metadata/object storage, wrong credentials, mount-point conflict)
  and browser UI acceptance.
- HDFS object storage, TLS metadata engines, and other platforms are not
  claimed.

## Boundary And Security

- No credential value is stored in this document, the package or the archive.
  MinIO root credentials were used only for administration; JuiceFS uses a
  dedicated bucket-scoped account in protected Ambari PASSWORD properties and a
  mode-0600 operator file.
- No Ambari core source was modified. The Ambari server was restarted once to
  reconcile a cached host-component reference during the service removal/re-add
  migration described above.
- No other service's process, configuration or data was intentionally changed.
  No Nexus upload and no git push were performed.

## 1.0.0.4 Multi-Client Acceptance (2026-12-16, Asia/Shanghai)

This section supersedes the single-client limits above for two-client shared
metadata, stop/unmount recovery and browser-summary verification. It is still
laboratory evidence, not a production or HA certification.

### Scope And Changes

The package was bumped to `1.0.0.4` on branch
`agent/20261215-juicefsfix`. The archive is
`dist-1004/juicefs-1.0.0.4.tar.gz` with SHA-256
`6279507798fd8a0aa700c6451fe9e63776d15f432832b9d9388219aa5749d0c5`; the
bundle SHA-256 is `296e9008fa0c9408f3a02a3f3d9ba0449bcebba11dac22d0a86373de16c49eb8`.

The 1.0.0.4 runtime changes are:

1. **Shared volume ownership.** A local `/etc/juicefs/ambari/volume.json` is
   per host. The first host now publishes the reserved JuiceFS tier tag
   `ambari-mpacks-juicefs-volume=<volume UUID>` in the shared volume metadata
   with `juicefs config --tag`; other clients accept the volume only when the
   tag matches the metadata UUID. A client that finds a volume without a local
   record or tag waits up to 30 seconds for a concurrently starting owner to
   publish it. The tag is written only when more than one client host is
   assigned.
2. **Stop recovery.** `stop` no longer abandons the operation at the 60-second
   D-Bus observation limit while systemd's `TimeoutStopSec=90` is still running.
   It waits for the unit to settle, then still attempts to unmount the FUSE
   mount after a systemd error. `_unmount_ours` falls back to a lazy kernel
   unmount when the normal unmount helper cannot clear a stale FUSE entry.
3. **UI-visible symptom.** The JUICEFS summary page previously showed
   `Components 0/2 Live` because both assigned clients were stopped after an
   attempt to run two clients on local SQLite metadata, and because the second
   host had no local SQLite database and tried to format the already-populated
   MinIO bucket. After moving the volume to shared etcd metadata and restoring
   both clients, the summary shows `2/2 Live`.

Focused tests on the target host: 41 tests OK (`tests.test_juicefs`). Full
repository discovery on the target: 141 tests OK, 1 skipped.

The existing three-member `ETCD` service (nodes 1-3, port 2379) is the external
shared metadata engine. The volume prefix is `juicefs-ambari`; the object store
is still the existing MinIO bucket `juicefs-ambari-vol`. ETCD has no auth/TLS
in this lab and is not installed or managed by the JuiceFS package.

The SQLite volume `6b44fea6-d1f4-463b-a1f3-139a12f4f681` was backed up on node1
under `/root/juicefs-backup-20261215-164136/`, dumped to
`/var/lib/juicefs/meta/juicefs-1.0.0.3-dump.json`, and loaded into
`etcd://node1.ambari-cluster.local:2379,node2.ambari-cluster.local:2379,node3.ambari-cluster.local:2379/juicefs-ambari`.
The load preserved the UUID, name, storage and bucket; no credentials were
included in the dump. The ownership tag was then set on the etcd volume. The
old SQLite files remain on node1 as a backup but are no longer used by the
service. An intervening manual configuration attempt (service config version 2)
had pointed at bucket `juicefs-ambari-vol-1` with new credentials and failed
with MinIO `AccessDenied`; the accepted configuration (version 3) restored the
known-good bucket and credentials and switched to etcd metadata.

### Live Evidence

| Step | Request / operation | Result |
| --- | --- | --- |
| Import 1.0.0.4 | operation `390332a2-f6da-4576-8851-86f6b441475a`; plan `0ad113bb-0ef8-4a1a-a507-2ea7633fb6a9` | SUCCEEDED; effective snapshot `7656067e44c09964048933f412ef0d266aa47858141b8ea194942fbb900d6738` |
| Update 1.0.0.3 -> 1.0.0.4 | operation `350571d0-c364-424c-8ae5-e233285f6e69`; plan `49ee6c84-5e8c-4213-8214-5d4639a3310e` | SUCCEEDED; effective snapshot `ded7435bec93ce9740ddef5c34bbd9873131f368e106fba9cfde85718ff86051` |
| Service configuration | service config version `3` (current); cluster config `juicefs-env` version `4` | metadata_url `etcd://node1.ambari-cluster.local:2379,node2.ambari-cluster.local:2379,node3.ambari-cluster.local:2379/juicefs-ambari`; bucket `juicefs-ambari-vol` |
| Metadata migration | node1 SQLite dump/load to etcd | UUID preserved; tag `ambari-mpacks-juicefs-volume=6b44fea6-d1f4-463b-a1f3-139a12f4f681`; sessions empty after load |
| Re-add node1 + install | install request `475`, task `894` | COMPLETED |
| START | request `476`, tasks `895` (node1), `896` (node2) | COMPLETED; `JUICEFS_CLIENT` `STARTED` on both, `2/2` |
| SERVICE_CHECK | request `477`, task `897` | COMPLETED; observation `APPLIED`; sessions `node1` and `node2`; probe verified/cleanup; `allow_other=true` |
| STOP | request `478`, tasks `898` (node1), `899` (node2) | COMPLETED after the unit's 90-second systemd timeout; both mounts removed |
| START | request `479`, tasks `900` (node1), `901` (node2) | COMPLETED; both mounts active |
| SERVICE_CHECK | request `480`, task `902` | COMPLETED; observation `APPLIED`; same two sessions |
| VERSION_CHECK | request `482`, tasks `903`/`904` | COMPLETED on both hosts; JuiceFS `1.4.2`; pinned digests verified |
| Cross-host data | write token on node1, read/sha256 on node2, delete on node1 | SHA-256 matched on both; removal visible on both after cache refresh |
| Stop/start retention | file created before request `478`, read after request `479` | same token read from both mounts; removed afterwards |
| Browser summary | `/latest/#/clusters/ambari-cluster/main/services/JUICEFS/summary` | showed `Components 2/2 Live`; screenshot `docs/juicefs-acceptance/summary-2clients.png` |

The service check observation for request `477` saw assigned hosts
`node1.ambari-cluster.local,node2.ambari-cluster.local` and present sessions
`node1,node2`; the mount source was `JuiceFS:juicefs-ambari` with
`fuse.juicefs`, `allow_other` and `configuration_applied=true`. Request `480`
reported the same session set after the stop/start cycle. The final service
state was `JUICEFS`/`JUICEFS_CLIENT` `STARTED`, `started_count=2`,
`total_count=2`.

### Remaining Limits

- The multi-client acceptance covers exactly two client hosts with shared etcd
  metadata and the existing MinIO bucket. HDFS object storage, TLS metadata
  engines, more than two clients and the wider failure-path matrix are not
  claimed.
- The shared ownership tag is stored in JuiceFS's tier tag, so it is also
  applied to uploaded objects. It is an ownership marker, not a security
  control; the package does not expose a separate tag property.
- The React summary page still logs the generic
  `Service model for JUICEFS not found, using static fallback` warnings that also
  appear for other extension services. It shows the aggregate `2/2 Live` count,
  not per-host rows. The service itself and the service check are unaffected.
- A JuiceFS stop can still consume its 90-second systemd stop allowance before
  the unit is killed; 1.0.0.4 makes the stop operation wait and recover instead
  of failing at 60 seconds.

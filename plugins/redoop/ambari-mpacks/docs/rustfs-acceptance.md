# RustFS 1.0.7 Service Store Acceptance Record

This record covers the live runs of `mpacks/rustfs` on the lab cluster. It is
lab evidence, not an upstream Apache release certification. The tested software
is RustFS 1.0.7, Apache-2.0, from the pinned x86_64 musl release archive. The
original `1.0.0.0` run was a single-node/single-disk compatibility deployment on
Rocky Linux 8 x86_64; the later `1.1.0.1` run is a four-node MNMD deployment
described in the final section below. The service and extension are named
`RUSTFS`; `RUSTFS_BIGTOP` was the temporary extension name used only by the
superseded `1.0.0.0` artifact.

Package identity note: the management pack was originally named
`rustfs-bigtop` (versions `1.0.0.0` and `1.1.0.1`) at path
`mpacks/rustfs-bigtop`. On 2026-12-15 it was renamed to `rustfs` at path
`mpacks/rustfs` and released as `rustfs/1.2.0.0`; the extension and service
names did not change. Historical sections below retain the old package names
and release IDs because those artifacts are immutable and the live four-node
service was deployed from `rustfs-bigtop/1.1.0.1`. The `1.2.0.0` artifact is a
packaging rename of the accepted `1.1.0.1` code and is not a new runtime
acceptance.

## Environment

| Item | Value |
| --- | --- |
| Date | 2026-12-14 (Asia/Shanghai) |
| Host | `fireflyer@192.168.100.103` |
| Ambari | 3.1.0.0-SNAPSHOT, HTTP on `127.0.0.1:28080` (host facing `http://192.168.100.103:28080`) |
| Cluster | `ambari-cluster`, ID `2`, stack `BIGTOP/3.3.0`, hosts `node1`-`node3` |
| Service host | `node2.ambari-cluster.local` |
| Platform | Rocky Linux 8.10 x86_64, glibc 2.28, systemd as PID 1 |
| Software | RustFS `1.0.7`, `x86_64-unknown-linux-musl`, static PIE, 302866080-byte binary |
| Topology | One `RUSTFS_SERVER`; single node, single data disk; no erasure-coded or HA mode |
| Ports | 9000 S3 API and 9001 embedded Console; Console enabled during this lab run |
| Cluster security type | `NONE` throughout |
| Final service configuration | Service config version 3, full default environment document plus `RUSTFS_BUFFER_PROFILE='DataAnalytics'` |

The RustFS root credentials are not reproduced here. They are held in the
Ambari PASSWORD property and a mode-0600 operator copy at
`~/.config/rustfs-bigtop.env` on the target host. Existing services were not
changed. The worktree for this task was
`/home/fireflyer/work/ambari-mpacks-worktrees/rustfs` on branch
`agent/20261214-rustfs`.

## Built Artifacts

| Artifact | SHA-256 |
| --- | --- |
| `rustfs-bigtop-1.0.0.0.tar.gz` | `191bca885af47d972013152c502731e401db4c29672e80b9f225c866c11767a3` |
| `rustfs-bigtop.bundle.tar.gz` | `49694d2d692fe8fe03e15d24b3c9ae2d504f7b707dce57862bc172fee219cffc` |

The final artifacts are in `/home/fireflyer/work/rustfs-dist-1/`. A second build
in `/home/fireflyer/work/rustfs-dist-2/` produced identical archive and bundle
digests. Static validation reported
`{"files":16,"name":"rustfs-bigtop","schema_version":1,"validation":"STATIC","version":"1.0.0.0"}`
for `mpacks/rustfs-bigtop`. The focused test file adds 14 tests; the repository
suite ran 114 tests with one skipped at the time of this run. The built package
contains no RustFS binary; the binary is downloaded and verified on the host.

Source provenance is pinned in `mpacks/rustfs-bigtop/source.json`:

| Item | Value |
| --- | --- |
| RustFS tag / commit | `1.0.7` / `03c8a1733d57a6ffc3095f63f765d396f5d04a3a` |
| Release asset | `https://github.com/rustfs/rustfs/releases/download/1.0.7/rustfs-linux-x86_64-musl-v1.0.7.zip` |
| Archive SHA-256 | `c90a40ba8cdc1468c71029a4d65fdd13449720183d3a8e00bc61ab09fcd448a5` |
| Binary SHA-256 / size | `8943cca5bea1735dc924b52b3cdb5f4f62499dba092f0b74f43e80f5c395fba3` / 302866080 |
| Binary version report | `rustfs 1.0.7`, build target `x86_64-unknown-linux-musl` |
| License | Apache-2.0 |

## Catalog, Enable, And Deployment

| Step | Operation / identity | Result |
| --- | --- | --- |
| IMPORT 1.0.0.0 | `fa5b023d-11b3-4e45-8786-1eee92eaa405`; plan `63191f73-f82c-4a1b-bca6-c7d7f141d0fb`; plan digest `a9f18ad1735d44b52a132b8306de41db96a2e760e72f5fe211ca18254f4d1ac6` | SUCCEEDED; effective snapshot `fc27f4f1619be1ca52f61d99390fae689e70e320190e68d6705959e9b304566c` |
| ENABLE with BIGTOP/3.3.0 binding | `c17b1b15-570e-4152-8b2b-b9fba55307d8`; plan `ef031347-a248-417f-8333-9872dd7b15df`; plan digest `803a1d804e29bacd15272293e3945703ae76ce232201a7d38f208544fea6795b` | SUCCEEDED; effective snapshot `ffa33b40c1828eb199a1a4aef8bcfaae523740831e151266e57a2c19421dbfaa` |
| Catalog entry | BIGTOP/3.3.0 service id `db399907870a06603ded7a50690df0b4b049c2dfe8178f3f49a4234c205aae9e` | `service_name=RUSTFS`, `service_version=1.0.7`, `enabled=true`, release `rustfs-bigtop/1.0.0.0` |
| Catalog entry | BIGTOP/3.6.0 service id `75c563678cb76cc0ed2349f8def2f57c59a601362f96d337378bfa13a1eb88a9` | `enabled=false`; not activated |
| ADD_SERVICE | Request 126, task 307, host `node2.ambari-cluster.local` | COMPLETED; service `INSTALLED` |

The ENABLE was submitted as an mpack plan mutation with release
`rustfs-bigtop/1.0.0.0` and the BIGTOP/3.3.0 `RUSTFS_BIGTOP/1.0` binding. The
operation succeeded and the post-enable service catalog reported the 3.3.0
entry as `enabled=true`. The plan's deployment handoff field is null; the
service was then added through the standard Ambari ADD_SERVICE request 126. The
catalog API was exercised separately and returned 30 items, including both
RustFS stack entries. While this task ran, other packages were being imported
and enabled concurrently; a later k8s ENABLE operation moved the effective
snapshot to `62652b04ce681af80b396de4a9da0e0dda7775d89b56815bdf3d999e934cdf54`.
RUSTFS remained active and started; final lifecycle tasks ran under that newer
snapshot. Catalog views were expensive to rebuild while those concurrent
imports were in progress, so the enable was submitted through the plan API
instead of waiting for a service-catalog selection plan.

## Live Lifecycle Evidence

| Step | Ambari request / task | Observed result |
| --- | --- | --- |
| Add and install RUSTFS | Request 126, INSTALL task 307 | COMPLETED; host node2; install observation APPLIED; receipt and binary digests verified; service `INSTALLED` |
| First START | Request 129, task 308 | COMPLETED; `configuration_applied: true`, `health: true`, `version: 1.0.7`; systemd `active`; service `STARTED` |
| First SERVICE_CHECK | Request 130, task 309 | COMPLETED; host `node2.ambari-cluster.local`; operation-owned bucket, object `probe`, `cleanup: true`, `configuration_applied: true`, version 1.0.7 |
| VERSION_CHECK | Request 132, task 310 | COMPLETED; CUSTOM_COMMAND; version 1.0.7, archive SHA-256 and binary SHA-256/size reported |
| Save configuration version 2 | Tag `RUSTFS_ACCEPTANCE_1797262720`; note about saved buffer-profile change | Saved without restart; first content payload changed only the buffer profile |
| SERVICE_CHECK with version 2 unapplied | Request 136, task 314 | FAILED as expected: stage `configuration`, `RustFS has saved configuration that has not been applied`, host node2 |
| Save configuration version 3 | Tag `RUSTFS_ACCEPTANCE_FULL_1797262838`; note about saving the full environment with the changed profile | Saved without restart; complete default environment document plus `RUSTFS_BUFFER_PROFILE='DataAnalytics'` |
| SERVICE_CHECK with version 3 unapplied | Request 137, task 315 | FAILED as expected: stage `configuration`, same saved-not-applied reason, host node2 |
| STOP to apply configuration | Request 139, task 316 | COMPLETED; service `INSTALLED` |
| START to apply configuration | Request 141, task 320 | COMPLETED; `configuration_applied: true`, `health: true`, version 1.0.7 |
| Loaded environment evidence | Direct check of `runtime.json` and the main process environment on node2 | `RUSTFS_BUFFER_PROFILE=DataAnalytics`, `RUSTFS_REGION=us-east-1`, `RUSTFS_CHECK_UPDATE=false`, `RUSTFS_ADDRESS=:9000`, `RUSTFS_CONSOLE_ADDRESS=:9001`, `RUSTFS_HEALTH_ENDPOINT_ENABLE=true` |
| SERVICE_CHECK after configuration applied | Request 142, task 321 | COMPLETED; host node2; `cleanup: true`, `configuration_applied: true` |
| Clean STOP | Request 143, task 322 | COMPLETED; service `INSTALLED` |
| SERVICE_CHECK while stopped | Request 144, task 323 | FAILED as expected: stage `health`, `RustFS health check failed on node2.ambari-cluster.local:9000/health`, `URLError` |
| START after clean STOP | Request 145, task 324 | COMPLETED; `configuration_applied: true`, `health: true`, version 1.0.7 |
| SERVICE_CHECK after restart | Request 146, task 325 | COMPLETED; host node2; `cleanup: true`, `configuration_applied: true` |

### Port Conflict And Retention

- For the port-conflict test, RUSTFS was stopped (request 147, task 326). A
  temporary `python3 -m http.server 9000 --bind 0.0.0.0` process occupied port
  9000 on node2. START (request 148, task 327) FAILED as expected with stage
  `start`, `RustFS unit is not active after start; inspect the service journal`,
  systemd `failed`, and the RustFS startup error `Address in use (os error 98)`.
  The temporary process was removed and the service was restarted (request 149,
  task 328, COMPLETED; `health: true`). The follow-up SERVICE_CHECK (request 150,
  task 329) COMPLETED.
- A real S3 bucket `rustfs-accept-retention-047f9e1e` and object `retained.txt`
  were created directly through the S3 API before a clean stop/start. After
  STOP (request 151, task 330) and START (request 153, task 334), a signed GET
  returned 200 and the object digest matched the pre-stop digest. The test
  object and bucket were then deleted with 204 responses. A final bucket list
  returned zero buckets. The final SERVICE_CHECK (request 154, task 335)
  COMPLETED under effective snapshot
  `62652b04ce681af80b396de4a9da0e0dda7775d89b56815bdf3d999e934cdf54`, with host
  node2, `cleanup: true`, `configuration_applied: true`, and version 1.0.7.
- The install action was executed a second time directly against the installed
  definition snapshot scripts with the same install request. It returned
  `APPLIED` and re-verified the existing archive and binary receipt; it did not
  re-download or replace the installation.

## Additional Validation And Gaps

- Focused unit tests cover configuration rendering and validation, credential
  and default-credential rejection, reserved environment variables, marker and
  digest handling, launcher environment, start readiness, archive extraction
  and digest tampering, owned S3 probe cleanup, shared-file digests,
  metadata/theme/quicklinks, and the platform/x86_64 installation guard.
- Live negative paths covered: saved-but-unapplied configuration (both saved
  versions), service check while stopped, port-conflict start failure, and
  recovery. Live idempotent install and stop/start data retention were also
  exercised.
- Not exercised live: invalid mpack configuration (for example a reserved
  environment key, short password or malformed content) through the Ambari
  save path, missing OS package dependencies, live archive digest tampering
  (covered by unit tests), disk-full/read-only storage, TLS/mTLS, KMS,
  interruption/retry during a host command, uninstall data retention, package
  update, multi-node/erasure-coded operation, and compatibility with
  BIGTOP/3.6.0 or non-x86_64 platforms. An initial VERSION_CHECK request that
  omitted the component host filter returned HTTP 500 with "no healthy eligible
  hosts"; including the `RUSTFS_SERVER` host filter produced request 132.
- Browser UI acceptance was not executed. All cluster evidence was collected
  through REST/CLI requests. The RustFS Console quick link was not opened in a
  browser; the Console health endpoint on port 9001 was probed directly and
  returned 200.
- The immutable `1.0.0.0` package README contains the pre-fix relative link to
  this record; the repository root README carries the correct link. Changing
  the package README requires publishing a new management-pack version (for
  example `1.0.0.1`) because the imported `1.0.0.0` archive must not be rebuilt.
- This section is single-node/single-disk lab evidence only. High availability,
  erasure coding, multi-node RPC secrets, TLS, identity providers, KMS, bucket
  replication, and production hardening were out of scope for that 1.0.0.0 run;
  the follow-up 1.1.0.1 multi-node run is recorded below.

## Boundaries

The tested deployment is RustFS 1.0.7 on Rocky Linux 8 x86_64 under BIGTOP
3.3.0, using the Apache-2.0 musl release, with the embedded Console enabled on
port 9001. RustFS is not MinIO and this package does not migrate MinIO data or
claim MinIO on-disk compatibility (a preview upstream feature). The package
does not bundle RustFS itself; it verifies the pinned release archive and binary
from the upstream HTTPS URL or a digest-identical mirror. STOP and definition
removal do not delete `/var/lib/rustfs/data`; no uninstall of the service or
delete of data was performed during this acceptance.

## 2026-12-15 Multi-Node (MNMD) Acceptance

This section is the live acceptance record for the four-node `1.1.0.1` package.
It supersedes the single-node `1.0.0.0` record above for current naming and
topology. The deployed service is still `RUSTFS`; the extension is now
`RUSTFS/1.0`, not `RUSTFS_BIGTOP/1.0`. The management-pack release identifier
remains `rustfs-bigtop/1.1.0.1` because the package directory and artifact name
were not renamed.

### Environment And Artifact

| Item | Value |
| --- | --- |
| Date | 2026-12-15 (Asia/Shanghai) |
| Ambari | 3.1.0.0-SNAPSHOT; `ambari-cluster`, stack `BIGTOP/3.3.0`, security type `NONE` |
| Hosts | `node1`-`node4.ambari-cluster.local`, one `RUSTFS_SERVER` on each |
| Platform | Rocky Linux 8.10 x86_64 containers, systemd as PID 1 |
| Software | RustFS `1.0.7`, `x86_64-unknown-linux-musl`; archive SHA-256 `c90a40ba8cdc1468c71029a4d65fdd13449720183d3a8e00bc61ab09fcd448a5`; binary SHA-256 `8943cca5bea1735dc924b52b3cdb5f4f62499dba092f0b74f43e80f5c395fba3`, size `302866080` |
| Service / extension | `RUSTFS` / `RUSTFS/1.0` |
| Data layout | One directory per host: `/var/lib/rustfs/mnmd/data`; all four nodes have the same directory list and full-URL volume endpoints |
| Ports | S3/internode API `19000`; Console `19001` disabled (`console_enabled=false`) |
| Credentials | New root access/secret and RPC secret supplied through Ambari PASSWORD properties; operator copy at `~/.config/rustfs-bigtop.env`, mode `0600`; values not recorded here |

The build was reproducible: `rustfs-bigtop-1.1.0.1.tar.gz` SHA-256
`29d167b452604cfc07102835a8a46373eeab51b1bbf91706efed545d089abf52`
and `rustfs-bigtop.bundle.tar.gz` SHA-256
`e5cf4d012f4008bfab084ce0d1f9caa80efb445ca1ed52b46e409bb9141491c6`
from `/home/fireflyer/work/rustfs-multinode-dist-1.1.0.1-1/` and `-2/`.
Static validation reported version `1.1.0.1`; the focused suite ran 27 tests
and the repository suite ran 127 tests with one skip.

The imported `1.1.0.1` artifact is immutable. Its packaged `source.json` still
carries `IMPLEMENTED_PENDING_ACCEPTANCE` and its packaged README refers to
multi-node acceptance as future work because the artifact was built before this
live run was completed. The live evidence below is the current acceptance
record; changing those packaged files would require publishing a later package
version.

### Upgrade And Definition Cleanup

The old single-node service was stopped, its `RUSTFS` service definition was
deleted through Ambari, and its host data/config were retained before removal.
The backup is `/home/fireflyer/work/rustfs-single-node-backup-20261215` (directory
mode `0700`; files mode `0600`), containing `/var/lib/rustfs/data`,
`/etc/rustfs/ambari`, `rustfs-bigtop.env`, a manifest and SHA-256 sums. The old
data path was not reused by the new deployment.

The previous extension name `RUSTFS_BIGTOP` conflicted with the requested
`RUSTFS` plugin name. The extension directory and binding were renamed to
`RUSTFS/1.0`, producing version `1.1.0.1`. The old `rustfs-bigtop/1.0.0.0`
binding was unbound and both `1.0.0.0` and the unused `1.1.0.0` release were
uninstalled. The only installed/active RustFS provider is now
`rustfs-bigtop/1.1.0.1` with `RUSTFS/1.0`.

| Step | Operation / plan | Result |
| --- | --- | --- |
| IMPORT `1.1.0.1` | operation `6bd802fb-6809-4e6e-8a5d-443f32ca9800`; plan `0bbc6f95-3ee7-4e83-af8b-8c4fe1cc4d17`; plan digest `5204d7871d3716e0409a5ad00f87c14d772b104dffe441c5cbdceb54369c4ffa` | SUCCEEDED; release installed inactive |
| UNBIND old extension | operation `10d3f28e-826c-4a33-b592-2db733e33dce`; plan `65ad45d4-878c-4955-a2df-3ec307511c41` | SUCCEEDED; effective snapshot `335ba88339d25c783ffd4adf69871d26431861a8d395e1de11ed89606e67659b` |
| UNINSTALL `1.0.0.0` | operation `b78c9a69-78d2-454f-a739-4bf36143b7c4` | SUCCEEDED; effective snapshot `02549d514ecf61ecb32e9c394c2c6bc2e9d589afc72b2bd809a4bf991c8a7c4d` |
| UNINSTALL `1.1.0.0` | operation `18fd69a3-dbb1-4376-9908-bc6bedfefcdd` | SUCCEEDED; same effective snapshot |
| ENABLE `1.1.0.1` with `RUSTFS/1.0` binding | plan `daed9ef9-d461-4a2c-9a55-1a06b16f619a`; operation `3c29e305-74d6-48ac-ba4d-b22146533bd8`; plan digest `7fdd9e5dceca5c7f40a16471531e2731e981951bfafc60ee2158f8757f6ca117` | SUCCEEDED; effective snapshot `9db8e3f06866ed19905e07d393014c5dbe9bcc66db9e7501f48acc410264b35c` |
| ADD_SERVICE | request `283`, `INSTALL_ONLY` | COMPLETED; service `INSTALLED` |
| START all four components | request `288` | COMPLETED; service `STARTED`; `started_count=4`, `total_count=4` |

### Live Evidence

- All four nodes listen on `19000`; `/health`, `/health/ready`,
  `/minio/health/cluster` and `/minio/health/cluster/read` returned HTTP 200 on
  every node while the cluster was fully healthy. The Console is disabled, so
  `19001` is not an accepted endpoint.
- Runtime on every node reported the same hosts (`node1`-`node4`), the same
  `/var/lib/rustfs/mnmd/data` directory, full-URL volumes for all four nodes,
  `api_port=19000`, `console_enabled=false`, and an RPC secret present.
- The persisted `format.json` on every node is `format: xl`, with one set
  containing the same four drive UUIDs and `distributionAlgo:
  SIPMOD+PARITY`. This is a single four-drive erasure set. The health payload
  does not expose parity explicitly; the upstream automatic table maps a
  four-drive set to EC:2, so EC:2 is expected but was not independently
  asserted as an API field.
- SERVICE_CHECK request `289`, task `495` (node3) COMPLETED with
  `cluster_health=true`, `configuration_applied=true`,
  `local_host_verified=true`, `writer=node1`, readers and version checks for
  all four nodes, object SHA-256 verification, and `cleanup=true`.
- VERSION_CHECK request `290` created tasks `496`-`499` on all four hosts; all
  COMPLETED. The structured observation reported version `1.0.7` for all four
  nodes plus the pinned archive/binary digests and install path.
- An independent S3 SigV4 probe written through `192.168.48.3` and read through
  all four node addresses returned `stage=verified`, matching SHA-256, and
  `cleanup=true`.

### Node Failure And Recovery

Node4's `ambari-rustfs` unit was stopped to exercise a single-node failure.

- The remaining three nodes stayed HTTP-ready and reported `readQuorum=true`,
  `writeQuorum=true` and one `unavailableDrives` entry at disk index 3;
  `/minio/health/cluster` still returned 200.
- A new S3 bucket creation through the three live endpoints returned HTTP 503
  `ServiceUnavailable`. The node1 journal showed `SystemMetadataRepairRequired`
  for `pool.bin`, `Pool metadata writes blocked` with reason
  `transaction_unknown` and phase `native_heal`, and failed heal attempts.
  Therefore this minimal four-drive topology did **not** preserve write
  availability while one node was down, despite the health quorum flags.
- SERVICE_CHECK request `291`, task `500`, was scheduled on the unavailable
  node4 and FAILED; it is recorded as a task-placement failure, not as a valid
  cluster-wide detection result.
- Node4 was restarted. All four nodes returned to HTTP 200 and an empty
  unavailable-drive list. After the heal/repair window, bucket creation returned
  200 and cleanup succeeded. SERVICE_CHECK request `292`, task `501`, COMPLETED
  with all four readers and versions; a final independent all-four-node S3 probe
  also passed.

The honest conclusion is: the four-node MNMD deployment starts, serves
cross-node S3, passes service/version checks, and recovers after a node returns;
this lab run does **not** establish node-failure write tolerance or production
HA. The official 4×4 production topology was not available here, and no
dedicated-disk/disk-failure test was performed.

### Limits

- Data directories are directories on the shared host filesystem, not dedicated
  disks; disk loss, disk replacement and physical disk failure were not tested.
- No TLS/mTLS, load balancer, KMS, identity provider, site replication, online
  expansion/decommission, rolling upgrade, or BIGTOP/3.6.0 compatibility is
  claimed.
- The Console is disabled in this deployment. Only REST/CLI acceptance was
  performed; no browser UI session was used.
- The old `RUSTFS_BIGTOP` releases and service were intentionally removed after
  backup. The old data directory remains untouched on node2 for rollback, and
  the old package artifact can be re-imported from Nexus if needed.

### 1.2.0.0 Packaging Rename And Publication

After the four-node acceptance, the management pack was renamed from
`rustfs-bigtop` to `rustfs` at the user's request. The extension and service
names were not changed. The new release is a packaging rename of the accepted
`1.1.0.1` code; it is not a new runtime acceptance and was not deployed over
the running four-node service.

| Item | Value |
| --- | --- |
| Source path | `mpacks/rustfs` |
| Management pack | `rustfs` version `1.2.0.0` |
| Extension / service | `RUSTFS/1.0` / `RUSTFS` |
| Archive | `rustfs-1.2.0.0.tar.gz`, SHA-256 `ff22d7d0aeb771c4591bd88bfaa17772b511f274ec28306da0a93e2f5a3771d7` |
| Bundle | `rustfs.bundle.tar.gz`, SHA-256 `e4a5e657f5291a9078049eaca5dd875705d89d1a9212a82c5adce9eba85fc252` |
| Ambari import | operation `5c53a23c-f162-4d5f-a9ef-7af49a77caef`; plan `449d3734-2c09-45b4-9747-8f8de8ab7375`; mutation `IMPORT activate=false`; SUCCEEDED |
| Active provider after import | still `rustfs-bigtop/1.1.0.1`; new `rustfs/1.2.0.0` is installed but inactive |
| Running service | `RUSTFS` remains `STARTED`; `started_count=4`, `total_count=4` |
| Nexus | `http://192.168.100.103:8081/repository/raw/ambari-env/rustfs/` |

The Nexus publication contains `rustfs-1.2.0.0.tar.gz`,
`rustfs.bundle.tar.gz`, the pinned software archive, the software SHA-256
manifest, `README.md`, `INSTALL.md`, `rustfs-acceptance.md` and `SHA256SUMS`.
All uploaded assets were anonymously downloaded again and their SHA-256 values
matched the staging files.

The new package was imported with `activate=false` specifically to avoid
changing the running service provider. Both `rustfs-bigtop/1.1.0.1` and
`rustfs/1.2.0.0` are installed in the store; only the former is in
`active_releases` and bound to `BIGTOP/3.3.0`. Switching the service to the
`rustfs` provider would require a separately approved stop/delete/re-add
migration; that switch has not been performed.

### 2026-12-15 Startup Incident And 1.2.0.1 Plugin Fix

Later on 2026-12-15 the RUSTFS service was found `INSTALLED` with all four
components stopped. The startup journals showed `node2` and `node3` failing at
endpoint parsing with `local-host detection failed for host
'node4.ambari-cluster.local': failed to lookup address information: Try again`.
Their `/etc/hosts` files lacked the `node4` entry, while node1 and node4 had it.
Node1's pool-lock timeout and node4's heal/read-quorum errors were cascading
effects of the two nodes failing to start.

The incident was first mitigated by adding the missing entry to node2 and node3
(after backing up their `/etc/hosts`) and starting the existing service. START
request `451` created four COMPLETED START tasks; SERVICE_CHECK request `452`,
task `854`, then COMPLETED with all four hosts, all four readers, versions
`1.0.7`, `configuration_applied=true`, `cluster_health=true` and
`cleanup=true`.

The plugin was then changed to prevent recurrence in the new `rustfs/1.2.0.1`
package:

- every multi-node node gets `RUSTFS_LOCAL_ENDPOINT_HOST=<local FQDN>` so RustFS
  does not depend on resolving every peer during startup;
- the service manager now receives the aligned Ambari `all_hosts` and
  `all_ipv4_ips` lists and, during configure, adds missing assigned-host
  entries to `/etc/hosts`; conflicting existing mappings are rejected rather
  than overwritten.

| Item | Value |
| --- | --- |
| Source path | `mpacks/rustfs` |
| Management pack | `rustfs` version `1.2.0.1` |
| Archive | `rustfs-1.2.0.1.tar.gz`, SHA-256 `d3b1c4b476ddbebdd5d9f7af59d64c9fc7bf4c5a6ab33027d79194297c1669e7` |
| Bundle | `rustfs.bundle.tar.gz`, SHA-256 `c976cabd8ef157cf54efcaaec46e608175317a6b0eae3128a6c8b6fcc83b5035` |
| Tests | focused 30; repository suite 130 (skipped 1); static validation files=17 |
| Ambari import | operation `378d1459-5612-4c9e-a5b0-02b9ba692073`; plan `2d14e487-2640-4fe9-a31d-442efeaef6db`; SUCCEEDED; `activate=false` |
| Store state after import | `rustfs/1.2.0.1` installed inactive; active release remains `rustfs-bigtop/1.1.0.1` |
| Running service | still STARTED from the existing provider; no provider-switch migration performed |
| Nexus | `http://192.168.100.103:8081/repository/raw/ambari-env/rustfs/1.2.0.1/` |

The plugin fix is therefore built, tested, imported as an inactive release and
published, but the running service was not torn down to activate it. A
provider switch to `rustfs/1.2.0.1` still requires the separately approved
stop/delete/re-add operation and a short maintenance window.

### 1.2.0.2 Provider Switch And Validation

The user subsequently approved using the latest code online. The service was
stopped, the `RUSTFS` service definition was deleted, the old
`rustfs-bigtop/1.1.0.1` and `rustfs/1.2.0.0` releases were unbound/uninstalled,
and `rustfs/1.2.0.1` was enabled and re-added to the four hosts.

The first `1.2.0.1` START failed (request `466`, tasks `875`-`878`) with the
RustFS startup error:

`RUSTFS_LOCAL_ENDPOINT_HOST is only supported for distributed URL endpoints in orchestrated mode`

The plugin was therefore corrected to set
`RUSTFS_STARTUP_TOPOLOGY_WAIT_MODE=orchestrated` on every multi-node node in
addition to `RUSTFS_LOCAL_ENDPOINT_HOST`. This was released as `rustfs/1.2.0.2`.
The failed `1.2.0.1` provider was removed, and the service was rebuilt under
`1.2.0.2`.

| Item | Value |
| --- | --- |
| Source path | `mpacks/rustfs` |
| Management pack | `rustfs` version `1.2.0.2` |
| Archive | `rustfs-1.2.0.2.tar.gz`, SHA-256 `3d0eb0d6cef15461d62cc2d44e6bec7507c374f4e076bf74b68ce6dd65d80481` |
| Bundle | `rustfs.bundle.tar.gz`, SHA-256 `ace3293067557fc8c7958c487a1c123b009f38ff0618d0e435a7167883570675` |
| Tests | focused 30; repository suite 130 (skipped 1); static validation files=17 |
| Import | operation `cca87ddf-90bd-4856-a85e-67f9bf2108c7`; SUCCEEDED; inactive until the switch |
| Enable | plan `39de10ca-ceaa-49a8-9e25-a6baba2abaa0`; operation `5300ac55-18a8-411b-bacc-fdb4586fa00b`; SUCCEEDED |
| ADD_SERVICE | request `469`; four INSTALL tasks `881`-`884` COMPLETED |
| START | request `472`; four START tasks `885`-`888` COMPLETED; service `STARTED` |
| SERVICE_CHECK | request `473`, task `889` COMPLETED on node4; all four hosts/readers, versions `1.0.7`, `cluster_health=true`, `configuration_applied=true`, `cleanup=true` |
| VERSION_CHECK | request `474`, tasks `890`-`893` COMPLETED; all four nodes report `1.0.7` |
| Independent S3 probe | writer `192.168.48.3`, readers `.3`-`.6`, `stage=verified`, matching SHA-256, `cleanup=true` |
| Active release | `rustfs/1.2.0.2` (old `rustfs/1.2.0.1` uninstalled) |
| Nexus | `http://192.168.100.103:8081/repository/raw/ambari-env/rustfs/1.2.0.2/` |

Process environments on all four nodes now contain
`RUSTFS_LOCAL_ENDPOINT_HOST=<node FQDN>` and
`RUSTFS_STARTUP_TOPOLOGY_WAIT_MODE=orchestrated`. The node2/node3 `/etc/hosts`
node4 entries were already repaired before the switch and remain present, so
the new auto-sync code succeeded with `added=0`; the fallback code path was
covered by unit tests. The service is running from the latest `rustfs/1.2.0.2`
provider and the old provider is no longer installed.

### 1.2.0.3 Console Quick-Link Path Fix (Local Source Only, 2026-12-17)

RustFS 1.0.7 serves its embedded Console UI under `/rustfs/console/`, not at
the listener root. Requests to the root of the Console listener are handled by
the S3 API and normally return an `AccessDenied` XML error. The `1.2.0.1` and
`1.2.0.2` quick-link templates pointed at `/`, so HAProxy's `RustFS Console`
route returned HTTP 403 after the Console listener was enabled.

`rustfs` 1.2.0.3 is a local source-only update on top of the deployed
`1.2.0.2` commit `421f832`. It changes the Console quick link to
`%@://%@:%@/rustfs/console/` and adds a focused test assertion. It has not been
built, imported or deployed; the live service remains `rustfs/1.2.0.2`.

The live cluster was corrected through runtime configuration instead:

- `rustfs-env/console_enabled=true` (tag
  `RUSTFS_CONSOLE_ENABLED_20261217_061544`), followed by a successful RUSTFS
  STOP/START on all four nodes. Port `19001` now serves
  `GET /rustfs/console/` with HTTP 200 HTML.
- `haproxy-links` overrides `RUSTFS/rustfs_console` path and health-check path
  to `/rustfs/console/` (tag `HAPROXY_RUSTFS_API_20261217_061754`). The
  HAProxy Console URL is
  `http://192.168.100.103:18116/rustfs/console/`.
- Requests carrying a cached non-SigV4 `Authorization` header (for example
  browser Basic credentials) were rejected by RustFS with HTTP 400
  `InvalidRequest: invalid header: authorization`. The host nginx forwarder
  now strips `Authorization` only for the `/rustfs/console` UI prefix on port
  `18116`; `/rustfs/admin/v3` and S3 API paths retain their SigV4 header.
  This was verified with no credentials, Basic, Bearer and SigV4 probe
  requests, plus a headless Chrome load of the Console login page.

# MinIO 2021-04-22 Service Store Acceptance Record

This record covers the live run of `mpacks/minio-bigtop` on the lab cluster. It is
lab evidence, not an upstream Apache release certification. The tested software
is the archived MinIO `RELEASE.2021-04-22T15-44-28Z`; it is a compatibility
package and receives no upstream security updates.

## Environment

| Item | Value |
| --- | --- |
| Date | 2026-12-14 |
| Host | `fireflyer@192.168.100.103` |
| Ambari | 3.1.0.0-SNAPSHOT, HTTP on `127.0.0.1:28080` |
| Cluster | `ambari-cluster`, BIGTOP/3.3.0, hosts `node1`-`node3` |
| Service host | `node1.ambari-cluster.local` |
| Platform | Rocky Linux 8.10 x86_64 containers with systemd |
| Software | MinIO `RELEASE.2021-04-22T15-44-28Z`, built from the pinned tag source |
| Build toolchain | Go `1.16.15` linux/amd64, downloaded and verified by the pack |
| Topology | One `MINIO_SERVER`; no distributed, erasure-coded or HA mode |
| Cluster security type | `NONE` throughout |
| Final service configuration | Service config version 2; `MINIO_API_REQUESTS_DEADLINE='11s'` |

The existing `KERBEROS`, `OPENLDAP` and other cluster services were not changed.
The MinIO root credentials are not reproduced here; the Ambari PASSWORD property
holds them, and a protected mode-0600 copy for the lab operator is in
`~/.config/minio-bigtop.env` on the target host.

## Built Artifacts

| Artifact | SHA-256 |
| --- | --- |
| `minio-bigtop-1.0.0.0.tar.gz` | `dd12e922cc1850b36b4274dc08c46d9f1ac7a5025dcfba9030b11ef362dee1ff` |
| `minio-bigtop.bundle.tar.gz` (1.0.0.0) | `755c3084c79100c18ba76f63a7594b71ac7326665338ee8e3afab67f09f5a0f3` |
| `minio-bigtop-1.0.0.1.tar.gz` | `5bc39421231bff834b84ffe9f9ab139ac7fd98e956cafaa2ab6b5de383de4947` |
| `minio-bigtop.bundle.tar.gz` (1.0.0.1) | `1b4d6b0a57c7eb9518135c56acee1ba27e1f2aa490c644903e17a390792db743` |

The final 1.0.0.1 artifacts are in
`/home/fireflyer/work/minio-bigtop-dist-1.0.0.1/`. Static validation passed for
both versions (`files: 17`, `validation: STATIC`). A second build of each
version produced identical archive and bundle digests. The final pack has 12
focused tests in `tests/test_minio_bigtop.py`; the repository suite ran 111
tests with one skipped.

Software provenance is pinned in `source.json`:

| Item | Value |
| --- | --- |
| MinIO tag / commit | `RELEASE.2021-04-22T15-44-28Z` / `a7acfa6158ea53c7a38f2034d85fbb8c8111e08a` |
| MinIO source archive SHA-512 | `3aed9c831e22891af85ea1bb4d902a4e2267f95fa2517e386d027a0c5b9bb380aa2aaed468f17d5940229d3e341cac19281de84212c2471ac0ff28cf01df16d3` |
| Go archive SHA-512 | `4b034e9ded3b2f67e271d07185e697854f4c22018f26312b9118443331b585f0576c2655de899e7c66082218bc00810ba52f7f45832103e7da9320056b4d6e47` |
| MinIO binary SHA-256 | `64e5fff2ca4109ae0a8006f79c0d77fcec34cf1c5d8950d2b0ae7b500f126da9` |
| `check-s3` binary SHA-256 | `ddc45b07bf77441dd9d3f8aa96c7ce834bba8240375e61db587e9772db2a614f` |
| Go binary SHA-256 | `6b9e41b11bf79b9d8f46df7671dd97e30e87276c48625b09e290b52b80bf02d4` |

## Definition Operations

| Operation | Identity | Result | Effective snapshot |
| --- | --- | --- | --- |
| IMPORT 1.0.0.0 | `ce0650d2-68d9-46b6-b026-d455158cf5a9` | SUCCEEDED | `99e18b4087131da7412a8c6d6db1ce0f966f1c81a8215e7a10b591ea112fd59e` |
| ENABLE for cluster 2 | `53c29da6-3ef0-4dde-8545-223f61602e7f` | SUCCEEDED | `79029bc2eafa011291cf5622dc03ca9287c7e52e292175f22748cef8fc56cbd9` |
| UPDATE to 1.0.0.1 | `3934e217-ffc2-46a6-856e-9193ac922b01` | SUCCEEDED | `84872c0f08c7cafb095f3b8237083693b6706df6fbd78b7d5d79ff509c477a3f` |

The import catalog exposed `MINIO` for BIGTOP/3.3.0 (catalog id
`2f461a679a4410b5b5a2557940eee36059cf1190f59ff44e1c2834043f00fb23`) and
BIGTOP/3.6.0; only the BIGTOP/3.3.0 binding was enabled for this cluster. The
1.0.0.1 release was published with a higher management-pack version and applied
with the explicit maintenance policy because the definition was already in use.
The old 1.0.0.0 release was retained; the running service now resolves through
snapshot `84872c0f08c7cafb095f3b8237083693b6706df6fbd78b7d5d79ff509c477a3f`.

After the update the service catalog showed `minio-bigtop/1.0.0.0` entries
disabled and `minio-bigtop/1.0.0.1` enabled for BIGTOP/3.3.0; the
BIGTOP/3.6.0 entries were not enabled.

## Live Lifecycle Evidence

| Step | Ambari request / task | Observed result |
| --- | --- | --- |
| Add `MINIO` and install | Request 61, INSTALL task 234 | COMPLETED; service/component `INSTALLED`; install observation reports Go 1.16.15, source commit, source SHA-512, server and check binary SHA-256 |
| First START | Request 64, START task 235 | COMPLETED; service/component `STARTED`; `ambari-minio.service` active |
| SERVICE_CHECK | Request 65, task 236 | COMPLETED; observation identifies host `node1.ambari-cluster.local`, S3 bucket, object digest, `cleanup: true`, `configuration_applied: true`, snapshot `79029bc2...` |
| VERSION_CHECK | Request 66, task 237 | CUSTOM_COMMAND COMPLETED; observes `RELEASE.2021-04-22T15-44-28Z`, the pinned source commit and both binary digests |
| Save configuration | Service config version 2, note `MinIO acceptance: save a changed API request deadline without restart` | Saved without restart; `MINIO_API_REQUESTS_DEADLINE` changed from `10s` to `11s` |
| SERVICE_CHECK before restart | Request 67, task 238 | FAILED as expected: `MinIO has saved configuration that has not been applied`, stage `configuration` |
| STOP | Request 68, task 239 | COMPLETED; service `INSTALLED` |
| SERVICE_CHECK while stopped with pending config | Request 69, task 240 | FAILED; the observed reason was still the pending saved configuration |
| START to apply configuration | Request 70, task 241 | COMPLETED; process environment contains `MINIO_API_REQUESTS_DEADLINE=11s` |
| SERVICE_CHECK after restart | Request 71, task 242 | COMPLETED; `configuration_applied: true` |
| Clean STOP | Request 72, task 243 | COMPLETED; service `INSTALLED`, unit inactive |
| SERVICE_CHECK while stopped | Request 73, task 244 | FAILED as expected: health endpoint `node1.ambari-cluster.local:9000/minio/health/live` unreachable |
| START after clean stop | Request 74, task 245 | COMPLETED; service `STARTED` |
| SERVICE_CHECK | Request 75, task 246 | COMPLETED |
| UPDATE to 1.0.0.1 | Operation `3934e217-ffc2-46a6-856e-9193ac922b01` | SUCCEEDED; new snapshot `84872c0f...` |
| SERVICE_CHECK on updated definition | Request 76, task 247 | COMPLETED; observation reports snapshot `84872c0f...` |
| STOP for port-conflict test | Request 77, task 248 | COMPLETED; service `INSTALLED` |
| Start with TCP port 9000 occupied | Request 78, task 249 | FAILED as expected; observation stage `start`, `MinIO unit is not active after start`, systemd state `failed`, health endpoint unreachable |
| Remove the temporary port squatter; START | Request 79, task 250 | COMPLETED; observation reports `health: true`, `configuration_applied: true`, systemd job `done`, service `STARTED` |
| Final SERVICE_CHECK | Request 80, task 251 | COMPLETED; observation reports host `node1.ambari-cluster.local`, `cleanup: true`, `configuration_applied: true`, snapshot `84872c0f...` |

The temporary process used for the port-conflict test was
`python3 -m http.server 9000 --bind 0.0.0.0` on node1. It was removed and the
service was restored to `STARTED` before the final service check.

## Additional Validation

- The start action was hardened in management-pack version 1.0.0.1: it verifies
  the saved configuration marker and the two native health endpoints before
  reporting START success. The live port-conflict test (request 78) confirmed
  that an inactive unit now makes START fail rather than falsely returning
  success. The active-and-healthy case is covered by the focused test suite.
- The focused tests cover configuration and credential validation, reserved
  environment variables, marker/digest handling, launcher output, service-check
  ownership and cleanup, shared-file digests, metadata/theme/quicklinks,
  x86_64 archive-install behavior, Go build environment isolation, start
  readiness and the inactive-unit failure path.
- The service check uses the assigned host from Ambari topology, performs real
  S3 bucket/object operations with the pinned Go SDK client, validates the
  object digest, and only removes its own bucket and object. The final test
  check reported `cleanup: true`.
- The pack installs Go 1.16.15 and the MinIO source archive from pinned HTTPS
  sources; the final installed artifacts matched the digests recorded in
  `source.json`.

## Boundary Of This Acceptance

The run covered Rocky Linux 8 x86_64, one server, source installation, start,
VERSION_CHECK, service checks, a saved configuration awaiting restart, stop and
start, an update from management-pack 1.0.0.0 to 1.0.0.1, and a port conflict.
It did not enable or test distributed MinIO, erasure-coded HA, TLS/mTLS,
backup/restore, data migration, gateway mode, S3 user/policy management, or
integrations with Hive, Spark or Ranger. Browser UI acceptance was not executed. It did not exercise the Ambari browser
Add Service wizard or the legacy MinIO Browser through the Ambari quick link;
all cluster evidence in this record was collected through REST/CLI requests.
BIGTOP/3.6.0, other operating systems and other architectures were not tested.

The 2021-04-22 MinIO project is archived and has no current upstream security
support. This record is lab evidence for compatibility, not a production
support or security certification. The pack's `source.json` keeps
`validation_status` at `IMPLEMENTED_PENDING_ACCEPTANCE`; this file records the
lab run.

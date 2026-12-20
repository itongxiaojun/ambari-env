# MinIO Multi-Node 1.1.0.0 Installation Notes

This is the operator guide for `minio` 1.1.0.0. The management pack
directory/artifact is now `minio` (the earlier `minio-bigtop` name is retired);
the extension is `MINIO/1.0`, the service is `MINIO`, the component is
`MINIO_SERVER`, and the component cardinality is `1+`. The managed software is
MinIO `RELEASE.2021-04-22T15-44-28Z` (Apache-2.0, source commit
`a7acfa6158ea53c7a38f2034d85fbb8c8111e08a`). The earlier 2025-10-15
GENERIC/ARM64 package is preserved as `minio-generic`; it uses the same
`MINIO/1.0` extension and must not be imported alongside this package.

## Artifacts And Digests

Over the Nexus base `http://192.168.100.103:8081/repository/raw/ambari-env/minio/1.1.0.0/`:

| File | SHA-256 |
| --- | --- |
| `minio-1.1.0.0.tar.gz` | `0bf30841e82afa7475d18b4745f53fade268ebea13a78f370b340b269e88eb9e` |
| `minio.bundle.tar.gz` | `f3a921a0ffd4eba4ab10f5bf5c1116344cae5ba424dba265030cf722732c26d0` |
| `software/minio` | `64e5fff2ca4109ae0a8006f79c0d77fcec34cf1c5d8950d2b0ae7b500f126da9` |
| `software/check-s3` | `16e4b95299ef34091c606160a39887ccbaea8d80251dccb2e7026d030cd450b2` |
| `software/minio-RELEASE.2021-04-22T15-44-28Z.tar.gz` | SHA-512 `3aed9c831e22891af85ea1bb4d902a4e2267f95fa2517e386d027a0c5b9bb380aa2aaed468f17d5940229d3e341cac19281de84212c2471ac0ff28cf01df16d3` |
| `software/go1.16.15.linux-amd64.tar.gz` | SHA-512 `4b034e9ded3b2f67e271d07185e697854f4c22018f26312b9118443331b585f0576c2655de899e7c66082218bc00810ba52f7f45832103e7da9320056b4d6e47` |

The Nexus raw repository is HTTP. The pack's downloader currently requires
HTTPS; do not point `source_url` at an HTTP Nexus URL. For an offline rollout,
download the source/Go archives from Nexus manually and place them in the
protected cache before installation:

- `/var/cache/ambari-mpacks/minio-RELEASE.2021-04-22T15-44-28Z.tar.gz`
- `/var/cache/ambari-mpacks/go-1.16.15.tar.gz`

The installer still verifies the pinned SHA-512 values. The compiled binaries
are provided for inspection/seed purposes; the normal installation verifies
the same binaries against `source.json`.

## Requirements

- BIGTOP/3.3.0 on Rocky Linux 8 x86_64 with systemd; `MINIO_SERVER` cardinality
  is `1+`.
- One host is a single-node deployment (one directory uses the legacy FS layout;
  multiple directories use XL). Multi-node requires at least four
  `MINIO_SERVER` hosts, each assigned the same data-directory list and the same
  API port. Two- or three-host multi-node requests are rejected.
- Multi-node/multi-drive deployments require fresh directories. MinIO
  2021-04-22 needs at least four drives and 4–16 drive erasure sets with uniform
  host distribution. A 4×1 deployment is a toy topology; the documented
  production minimum is 4×2. The lab acceptance used 4×1 on shared container
  storage, not dedicated disks.
- All hosts must resolve each other and use the same root credentials, region
  and environment settings. The pack sorts hostnames and generates explicit
  `http://<fqdn>:<port>/<directory>` endpoints; all nodes receive the same
  ordered endpoint list.
- The old FS data directory cannot be reused for XL. Migrate objects through
  the S3 API; do not copy `.minio.sys` from FS to XL.

## Upgrade From 1.0.0.1

Ambari refuses to change a deployed service's component model from cardinality
1 to 1+. The 1.1.0.0 upgrade therefore requires a planned service replacement:

1. Back up the old configuration and data (`/etc/minio/ambari` and
   `/var/lib/minio/data`) and record SHA-256 checksums. Stop any dependent
   service such as JuiceFS.
2. Stop the old `MINIO` service. Delete the old service through Ambari. Unbind
   the old `MINIO_BIGTOP/1.0` extension and uninstall the old
   `minio-bigtop` releases.
3. Import `minio.bundle.tar.gz` (or `minio-1.1.0.0.tar.gz`). Bind the new
   extension `MINIO/1.0` to `BIGTOP/3.3.0`; the next release bind activates the
   service for ADD_SERVICE.
4. Add `MINIO` with `MINIO_SERVER` on all four hosts,
   `provision_action=INSTALL_ONLY`, and a new set of root credentials. Set
   `api_port=9000`, `data_directory=/var/lib/minio/mnmd/data`, and the
   environment content (the lab used `MINIO_BROWSER='off'`). Leave
   `server_host` empty; it is derived from the assigned hosts.
5. Start the service. The first start initializes the XL set. In 1.1.0.0,
   verify `/etc/minio/ambari/layout.json` on every host; the manifest was
   observed to materialize only on a subsequent start. If it is absent, stop
   and start the service once (the lab performed a full stop/start) before
   relying on the topology-change guard. Run the service check and
   VERSION_CHECK.
6. If JuiceFS used the old bucket, recreate the bucket and the bucket-scoped
   IAM user/policy on the new cluster, mirror the objects with an S3 client,
   and restart JuiceFS. The old data and configuration remain as backups.

Do not delete the old data until the new cluster and any dependent service
have passed their checks. The old 1.0.0.1 package is not installed/bound after
this upgrade; keep the archive for rollback.

## Renaming From The Temporary minio-bigtop Package

The final 1.1.0.0 package was first published under the temporary name
`minio-bigtop`. An existing `minio-bigtop/1.1.0.0` deployment can be migrated to
`minio/1.1.0.0` without changing the XL data:

1. Stop JuiceFS and MinIO, then back up the service config, `layout.json` and
   format manifests. Delete the old `MINIO` service through Ambari.
2. Unbind and uninstall `minio-bigtop/1.1.0.0`, import the `minio` package,
   bind `MINIO/1.0` to BIGTOP/3.3.0, and add `MINIO` with the same four hosts,
   port, data directory, environment content and root credentials.
3. Start the service and verify the same deployment ID, XL layout, bucket and
   IAM data; restart JuiceFS and run both service checks. The lab recorded this
   migration in `docs/minio-multinode-acceptance.md`. Do not create a new data
   directory and do not delete `.minio.sys`; the existing directory is reused.

If the Ambari mpack service-catalog listing hangs in
`MpackArchiveStore.forceFile` (fsync), restart the Ambari server to clear it;
running MinIO/JuiceFS processes are independent and stay up. The lab used the
direct release bind path for activation and did not call the catalog endpoint
again after clearing the hang.

## Verification

- `SERVICE_CHECK` must report all assigned hosts, the expected version/commit,
  the erasure backend, one drive per host for 4×1, all nodes online, a
  cross-node write/read SHA-256 match, and cleanup. It must fail if any assigned
  host is unreachable, even if the remaining nodes still satisfy S3 quorum.
- `VERSION_CHECK` must cover every host and report the same pinned version and
  commit.
- With one node down in a 4×1 EC:2 deployment, three drives remain; the 2021
  sizing table documents one-node write tolerance. The lab verified a write
  and read while node4 was stopped, followed by recovery and a passing service
  check.
- The service check uses `/minio/health/live`, `/ready`, `/cluster` and
  `/cluster/read`, plus `/minio/admin/v3/info`. In 2021-04-22 `/ready` alone is
  not a cluster-quorum signal.

## Boundaries

- MinIO 2021-04-22 is archived and has no upstream security maintenance. This
  is a lab compatibility package; it does not upgrade to the AGPL-3.0 2025
  release.
- TLS/mTLS, KMS, OIDC/LDAP, load balancer/VIP, site replication, pool
  expansion, decommission, rebalance and rolling software upgrades are outside
  this release.
- The old `minio` GENERIC package also uses extension `MINIO/1.0` with a
  `GENERIC/1.0` prerequisite. Do not import it on the same Ambari server as
  this BIGTOP package.
- The lab used shared container storage and a 4×1 toy topology. Do not describe
  it as production HA or disk-failure tolerant.
- No browser UI acceptance was executed. `MINIO_BROWSER='off'` in the lab
  deployment means the legacy browser quick link is not an acceptance endpoint.

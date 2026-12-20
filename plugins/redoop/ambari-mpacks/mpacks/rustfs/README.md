<!--
Licensed to the Apache Software Foundation (ASF) under one or more
contributor license agreements. See the NOTICE file distributed with
this work for additional information regarding copyright ownership.
The ASF licenses this file to You under the Apache License, Version 2.0
(the "License"); you may not use this file except in compliance with
the License. You may obtain a copy of the License at
http://www.apache.org/licenses/LICENSE-2.0
Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
-->

# RustFS 1.0.7 Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a `RUSTFS` service to a compatible REDOOP 9.2.0
cluster on Rocky Linux 8 x86_64. It manages RustFS Server and its embedded web
Console in both single-node mode (SNSD, or SNMD with multiple local data
directories) and multi-node mode (MNMD, at least four `RUSTFS_SERVER` hosts,
each with one or more data directories). Multi-node deployments follow the
upstream fixed-topology MNMD model; the pack does not provide a load balancer,
online expansion, a rolling upgrade workflow, TLS, KMS or site replication.
It remains separate from the `minio` and `minio-bigtop` packages and does not
change or remove them.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `rustfs` version `1.2.0.3` |
| Extension / service definition | `RUSTFS/1.0`; service definition version 1.0 |
| Service / component | `RUSTFS` / `RUSTFS_SERVER` |
| Component cardinality | `1+`: one host for single-node, or at least four hosts for multi-node |
| Software | RustFS `1.0.7` |
| Software license | Apache-2.0 |
| Release asset | `rustfs-linux-x86_64-musl-v1.0.7.zip` |
| Source tag / commit | `1.0.7` / `03c8a1733d57a6ffc3095f63f765d396f5d04a3a` |
| Runtime platform | Rocky Linux 8, x86_64, glibc 2.28, systemd |
| Initial target | REDOOP/9.2.0; other stack versions are not validated by this pack |
| Topology | single server, or four-or-more-server MNMD; fixed host/data-directory layout |

The release archive is verified against SHA-256
`c90a40ba8cdc1468c71029a4d65fdd13449720183d3a8e00bc61ab09fcd448a5`.
The extracted static PIE `rustfs` binary is verified against SHA-256
`8943cca5bea1735dc924b52b3cdb5f4f62499dba092f0b74f43e80f5c395fba3`
and size `302866080` bytes. The binary reports `rustfs 1.0.7` and build target
`x86_64-unknown-linux-musl`.

## Why MUSL

RustFS publishes GNU and MUSL Linux builds. Rocky Linux 8 provides glibc 2.28,
while the official installer requires glibc 2.31 or newer for the GNU build and
selects the static MUSL build otherwise. This pack therefore pins and verifies
the MUSL build and never uses the GNU archive, an unpinned `latest` asset, or an
interactive installer. The same digest is enforced when an internal HTTPS mirror
is selected with `source_url` or when the archive is pre-seeded.

## Install

`INSTALL` runs on every `RUSTFS_SERVER` host. It downloads the pinned archive to
`/opt/ambari-mpacks/rustfs/1.0.7`, verifies the archive SHA-256, extracts the
single `rustfs` member, verifies its size and SHA-256, and writes a
`.ambari-receipt.json`. The archive is cached as
`/var/cache/ambari-mpacks/rustfs-1.0.7.zip`; an offline rollout may pre-seed
that file and the installer still verifies the pinned digest. Installation is
idempotent; an existing directory with a different receipt or binary digest is
reported as an error rather than overwritten.

The package does not depend on Go, Rust, a compiler, `unzip`, or the upstream
install script at runtime. It uses the platform Python standard library and the
declared RPM dependencies (`python3-dbus`, `python3-gobject-base`,
`ca-certificates`, `util-linux`).

## Configuration

Service-specific settings live in `rustfs-env`:

| Property | Purpose |
| --- | --- |
| `server_host` | Derived from all assigned `RUSTFS_SERVER` hosts (comma-separated for multi-node); leave empty |
| `api_port` | S3 API port and internode RPC port, default 9000; must differ from `console_port` and be the same on every node |
| `console_port` | Embedded Console port, default 9001, the same on every node |
| `console_enabled` | `true` or `false`; enables the separate Console listener on every node |
| `data_directory` | One or more comma-separated data directories, each below `/var/lib/rustfs/` or `/data/`; default `/var/lib/rustfs/data`. All nodes use the same list and order |
| `access_key` | Explicit root access key: 3-32 uppercase ASCII letters or digits; `rustfsadmin` is rejected |
| `secret_key` | Explicit root secret key, at least twelve characters, Ambari PASSWORD property; `rustfsadmin` is rejected |
| `rpc_secret` | Internode RPC secret, Ambari PASSWORD property, 16-1024 characters. Required for multi-node and must be identical on every node; may be empty for a single-node service |
| `source_url` | Optional HTTPS mirror of the same pinned archive |

`rustfs-environment` is a full content editor for the native `rustfs.env`
environment file. Its default sets `RUSTFS_REGION='us-east-1'`,
`RUSTFS_CHECK_UPDATE='false'` and `RUSTFS_BUFFER_PROFILE='GeneralPurpose'`.
Volume paths, listener addresses, the Console switch, the health endpoint,
root credentials, the internode RPC secret, TLS/mTLS switches and other
software-identity settings are managed by Basic Settings and are rejected in
this file. The saved content is not replaced by package defaults.

The generated `RUSTFS_VOLUMES` value is identical on every host in a cluster:

* A single `RUSTFS_SERVER` uses the local data-directory paths, for example
  `/var/lib/rustfs/data` or `/var/lib/rustfs/data0 /var/lib/rustfs/data1`.
* A multi-node cluster uses every `RUSTFS_SERVER` host and every data directory
  in a deterministic order, for example
  `http://node1.example:9000/data/rustfs0 http://node2.example:9000/data/rustfs0 ...`.
  `server_host` is derived from Ambari topology, never from a user-supplied
  single host. The endpoint count and order are part of the persisted layout.

A multi-node deployment requires at least four `RUSTFS_SERVER` hosts. Two or
three hosts are rejected rather than reported as supported MNMD. A single host
still works with the defaults. The plugin does not create, format or mount
disks; it creates the configured directories with the `rustfs` owner, refuses
unsafe/overlapping paths, and records whether the directories are on distinct
devices. Use dedicated XFS data disks and synchronized clocks for a production
deployment.

## Node Host Resolution

On every multi-node configure/start, the `RUSTFS_SERVER` action receives the
Ambari `clusterHostInfo` host/IP topology. Before writing the protected runtime
and starting RustFS, it checks `/etc/hosts` for all assigned RustFS FQDNs and
adds any missing mappings using the aligned `all_hosts` and `all_ipv4_ips`
lists. Existing mappings are preserved; a conflicting mapping is a hard failure
rather than an overwrite. This prevents a missing peer entry from making
RustFS fail its startup endpoint/locality lookup.

Each multi-node node also receives
`RUSTFS_LOCAL_ENDPOINT_HOST=<its own FQDN>` plus
`RUSTFS_STARTUP_TOPOLOGY_WAIT_MODE=orchestrated` in its systemd environment.
RustFS uses that explicit locality anchor instead of resolving every peer
during startup, and the orchestrated mode is required by RustFS for the
explicit endpoint identity while it converges peer topology. Single-node
deployments leave both variables unset. The host file is
rewritten only when a missing entry must be added; Docker's bind-mounted
`/etc/hosts` is handled without requiring an inode replacement.

## Layout Safety

RustFS persists its pool topology. The pack stores a managed
`/etc/rustfs/ambari/layout.json` containing the host list, generated volumes,
API port, data directories and layout-affecting erasure/storage-class settings.
If any configured local data directory already contains
`.rustfs.sys/format.json` (an initialized RustFS volume), the save operation
refuses to change the host list, port, data-directory list/order or those
erasure settings. Restore the original configuration or perform a separate,
supported migration; changing `RUSTFS_VOLUMES` after initialization can cause
`PoolTopologyMismatch`. An empty cluster may still be reconfigured before its
first initialization.

The layout marker is written by configuration and is checked by the service
check. Do not copy `format.json`, `.rustfs.sys` or old single-node object data
into a new multi-node configuration; use a separate migration through S3.

## Paths And Lifecycle

| Path | Purpose |
| --- | --- |
| `/opt/ambari-mpacks/rustfs/1.0.7/rustfs` | Verified RustFS binary |
| `/opt/ambari-mpacks/rustfs/1.0.7/.ambari-receipt.json` | Archive and binary provenance receipt |
| `/var/cache/ambari-mpacks/rustfs-1.0.7.zip` | Verified archive cache for offline installs |
| `/etc/rustfs/ambari/runtime.json` | Protected runtime configuration and credentials, owned by `rustfs` mode 0600 |
| `/etc/rustfs/ambari/layout.json` | Managed topology/layout marker |
| `/etc/rustfs/ambari/rustfs.env` | Saved native environment document when content is configured |
| `/etc/rustfs/ambari/launcher.py` | Protected systemd launcher |
| `/etc/rustfs/ambari/started.json` | Digest written at process start to detect a saved but unapplied configuration |
| `/etc/systemd/system/ambari-rustfs.service` | systemd service unit |
| `<data_directory>` | Object data; all configured directories are used in order |

The lifecycle implements `install`, `configure`, `start`, `stop`, `status`,
`service_check` and `VERSION_CHECK`. systemd runs the launcher as the `rustfs`
user; the launcher reads the protected runtime document, sets `RUSTFS_VOLUMES`
and, when configured, `RUSTFS_RPC_SECRET`, writes the `started.json` marker and
replaces itself with `rustfs server`.

* **Single-node start** keeps the previous behavior: restart when the saved
  configuration differs, wait for local readiness, and do not restart an
  already active, ready service.
* **Multi-node start** starts the local systemd unit and waits for the local
  process liveness (`/health`) rather than requiring cluster readiness. This
  avoids a first-start deadlock when Ambari starts members sequentially or in
  parallel. It returns `readiness_pending: true`; run the service check after
  all `RUSTFS_SERVER` hosts have started to verify write/read quorum.
* Stopping or removing the definition never deletes object data. A restart
  applies a saved configuration only after changing `runtime.json`, and the
  configuration marker detects a saved-but-unapplied change.

## Service Check And VERSION_CHECK

The service check resolves the complete `RUSTFS_SERVER` host list from Ambari
topology (never assumes a single primary). It verifies the pinned local
installation/configuration when it executes on a `RUSTFS_SERVER` host, then
checks every host:

* `/health/ready` reporting `ready: true` and version `1.0.7`;
* `/minio/health/cluster` and `/minio/health/cluster/read` reporting ready;
* a real S3 SigV4 probe: create an operation-owned bucket, write a
  digest-checked object via the first host, read it back through every host
  (cross-node reads in multi-node mode), verify the digest, and remove only
  that object and bucket. Failed cleanup is reported as an unresolved check.
  Root credentials are used only in-process and never appear in observations
  or output.

`VERSION_CHECK` verifies the local binary and receipt. In multi-node mode it
also checks `/health` on every `RUSTFS_SERVER` host and requires the same pinned
version. It is intentionally not a substitute for the service check's
write/read quorum and data-plane checks.

The service check is cluster-aware even if Ambari schedules it once; local
runtime/config verification is performed only when the executing host is itself
a `RUSTFS_SERVER`. Run it after all nodes have started. If a node is down, the
check reports the specific host/stage as unresolved rather than treating a
single reachable endpoint as cluster health.

## Security And Known Limits

This is a lab implementation. It runs RustFS over HTTP by default, without
TLS/mTLS, KMS, identity providers, replication, site replication, a load
balancer, or online expansion/decommission. TLS and mTLS variables are rejected
in the content editor and are not validated by this pack. The Console is
enabled by default on port 9001 on every Server host with RustFS's default CORS
behavior; the embedded UI is served under `/rustfs/console/`. Expose it only
to trusted networks or set `console_enabled=false`.
The update check (`RUSTFS_CHECK_UPDATE`) is disabled by default for managed and
offline hosts. Do not reuse default credentials or expose root or RPC
credentials on an untrusted network.

Multi-node mode uses the upstream MNMD topology: at least four servers, the
same listening port on all hosts, synchronized clocks, and identical root
credentials, RPC secret, region, storage-class settings and volumes. The pack
does not claim that a particular host count or erasure width tolerates a
particular number of node failures; observe the actual RustFS layout after
startup. Do not use default RustFS credentials. The official upstream minimum
for a production MNMD deployment also requires dedicated data disks per host;
a shared filesystem or directory-only lab deployment is a functional test and
does not validate disk-failure tolerance.

RustFS 1.0.7 is Apache-2.0. The management pack does not change or remove
MinIO, HDFS, Hive, Ranger or any other cluster service and does not claim MinIO
on-disk migration compatibility, which is a preview feature upstream. The
package is source-compatible only with the selected REDOOP/9.2.0 and Rocky
Linux 8 x86_64 platform; no ARM64 or generic-stack support is claimed.

The live acceptance record is in
[docs/rustfs-acceptance.md](../../docs/rustfs-acceptance.md). It covers the
single-node `1.0.0.0` run and the four-node `4×1` MNMD run completed on
2026-12-15. The four-node run established cross-node S3 and recovery after a
node returned, but did not preserve write availability while one node was down;
no production HA or single-node-failure write guarantee is claimed. The
`rustfs` 1.2.0.2 release added multi-node host-resolution hardening; the
`1.2.0.3` package additionally points the Console quick link at RustFS's
embedded `/rustfs/console/` UI path. `1.2.0.3` is a local packaging fix and
has not been built, imported or deployed over the running four-node service.

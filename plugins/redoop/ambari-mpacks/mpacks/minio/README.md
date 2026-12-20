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

# MinIO 2021-04-22 Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a `MINIO` service to a compatible REDOOP 9.2.0
cluster on Rocky Linux 8 x86_64. It manages a source-built MinIO Server and its
legacy browser, either as a single server or as a fixed multi-server erasure
deployment. The management pack directory/artifact is now `minio` (the earlier
`minio-bigtop` name is retired); the extension name is `MINIO/1.0` (the earlier
`MINIO_BIGTOP/1.0` extension is superseded). Do not import the separate
`minio-generic` package, which preserves the 2025-10-15 GENERIC/1.0, ARM64
variant and uses the same `MINIO/1.0` extension name, on the same Ambari
server.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `minio` version `1.1.0.2` |
| Extension / service definition | `MINIO/1.0`; service definition version 1.0 |
| Service / component | `MINIO` / `MINIO_SERVER` |
| Component cardinality | `1+`: one host for single-node, or at least four hosts for multi-node |
| Software | MinIO `RELEASE.2021-04-22T15-44-28Z` |
| Software license | Apache-2.0 at this tag |
| Source | tag archive, commit `a7acfa6158ea53c7a38f2034d85fbb8c8111e08a` |
| Build toolchain | Go `1.16.15` linux/amd64, downloaded and verified by this pack |
| Runtime platform | Rocky Linux 8, x86_64, systemd |
| Initial target | REDOOP/9.2.0; other stack versions are not validated by this pack |
| Topology | one host (FS single-directory or XL multi-directory), or four or more hosts in a fixed single-pool XL deployment |

The source archive is verified against SHA-512
`3aed9c831e22891af85ea1bb4d902a4e2267f95fa2517e386d027a0c5b9bb380aa2aaed468f17d5940229d3e341cac19281de84212c2471ac0ff28cf01df16d3`.
The Go toolchain archive is verified against SHA-512
`4b034e9ded3b2f67e271d07185e697854f4c22018f26312b9118443331b585f0576c2655de899e7c66082218bc00810ba52f7f45832103e7da9320056b4d6e47`.
The compiled Linux/amd64 server and S3-check binaries are verified against
SHA-256 digests recorded in `source.json`. The exact values and build
environment are also held in the service runtime.

## Upgrade And Compatibility Boundary

MinIO's open-source repository is archived and the old community download site
returns HTTP 410 Gone. This package builds the 2021-04-22 source from a pinned
seed. It is a compatibility/laboratory package, not a currently supported MinIO
release; it receives no upstream security fixes. Do not describe it as
production-supported.

The previous `minio-bigtop` 1.0.0.1 release declared the extension
`MINIO_BIGTOP/1.0` and a cardinality-1 `MINIO_SERVER`. Ambari's mpack planner
refuses to change a deployed component model in place. The 1.1.0.2 release
therefore requires a new deployment: back up the old configuration and data,
stop and remove the old service through the approved migration path, unbind the
old extension, import/enable `MINIO/1.0`, and add the multi-node service. Do not
overwrite an imported package version or reuse the old FS data directory for an
XL deployment. Starting the old package's single-drive FS data under a
multi-node topology is rejected by the layout guard; migrate objects through
the S3 API instead.

The 1.1.0.2 package was originally published under the temporary name
`minio-bigtop` and is now the `minio` package; the live lab release was switched
from `minio-bigtop/1.1.0.2` to `minio/1.1.0.2`. The previous 1.0.0.1 release
remains historical.

The existing `minio-generic` package remains the separate GENERIC/1.0,
2025-10-15 package. Importing this package does not change, upgrade or remove
that package, its host installations or its bucket data.

## Install And Build

`INSTALL` runs on every assigned `MINIO_SERVER` host. It creates the service
account, downloads and verifies Go 1.16.15 to
`/opt/ambari-mpacks/go/1.16.15`, downloads and verifies the pinned MinIO source
to `/opt/ambari-mpacks/minio/RELEASE.2021-04-22T15-44-28Z`, and compiles both
the server and its S3 check binary. The build needs outbound HTTPS access to
`dl.google.com`, `codeload.github.com`, `proxy.golang.org` and
`sum.golang.org`. For an offline rollout, pre-seed the verified cache files
`/var/cache/ambari-mpacks/go-1.16.15.tar.gz` and
`/var/cache/ambari-mpacks/minio-RELEASE.2021-04-22T15-44-28Z.tar.gz`; the
installer still verifies their pinned SHA-512 values. The optional
`source_url` setting may point to an HTTPS mirror of the same MinIO archive.
An HTTP Nexus can distribute the files, but the downloader currently requires
HTTPS; download the files from Nexus manually and seed the protected cache,
then let the installer verify the pinned digests.

The build uses a private Go build/module cache under
`/var/cache/ambari-mpacks/minio-go` and fixed `-trimpath`/ldflags settings, so
the server, check and Go toolchain digests can be independently checked. The
pack does not use a login home or an operator-supplied Go installation.

## Configuration

Service-specific settings live in `minio-env`:

| Property | Purpose |
| --- | --- |
| `server_host` | Derived from all assigned `MINIO_SERVER` hosts; leave empty. The runtime sorts the hosts and joins them with commas. |
| `api_port` | Unified S3 API and legacy browser port, default 9000 |
| `data_directory` | One absolute path, or a comma/newline-separated list of absolute paths, default `/var/lib/minio/data`; every node uses the same list |
| `root_user` | Explicit root access key; no default |
| `root_password` | Explicit root secret key, Ambari PASSWORD property; minimum twelve characters; identical on every node |
| `source_url` | Optional HTTPS mirror of the pinned MinIO source archive |

`minio-environment` is a full content editor for the native `minio.env`
environment file. It defaults to the 2021-04-22 variable names
`MINIO_COMPRESS_ENABLE`, `MINIO_COMPRESS_EXTENSIONS` and
`MINIO_COMPRESS_MIME_TYPES` (not the newer `MINIO_COMPRESSION_*` names), with
`MINIO_BROWSER='on'` and `MINIO_UPDATE='off'`. Identity, listeners, data path
and secret-file variables are reserved for Basic Settings and are rejected in
this file. The saved content is not replaced by package defaults.

MinIO 2021-04-22 has no separate 9001 Console. When `MINIO_BROWSER` is on, the
legacy browser is served at `http://<host>:<api_port>/minio/` for browser user
agents. The browser is deprecated upstream and is not part of the service
check. Decide whether to disable it on multi-node deployments; it is not a
cluster health endpoint.

## Multi-Node Topology

- All configured hosts must be assigned `MINIO_SERVER` components in the same
  Ambari service. One host is single-node. Two or three hosts are rejected;
  multi-node requires at least four hosts. Each host may use one or more data
  directories, and the directory list must be identical on every host.
- The single host with one data directory keeps MinIO's legacy FS layout for
  compatibility. Any multi-drive or multi-host topology uses XL. MinIO
  2021-04-22 requires at least four drives and erasure sets of 4-16 drives with
  uniform host distribution. The pack computes the expected set size and set
  count; for example 4×1 uses one 4-drive set, 4×2 one 8-drive set and 4×4 one
  16-drive set. The pack does not perform pool expansion, node addition or
  rebalancing.
- Every node must use the same API port, the same root credentials, the same
  region/environment settings and the same ordered endpoint list. Hosts are
  sorted; directories retain their configured order. Multi-node endpoints are
  explicit `http://<fqdn>:<port>/<path>` arguments passed to `minio server`;
  the pack does not rely on shell brace expansion.
- Multi-node and multi-drive deployments must start with fresh directories.
  The pack rejects a non-empty directory without `format.json`, rejects FS data
  for an XL topology, and validates the persisted XL set layout. After the
  first successful start it records `/etc/minio/ambari/layout.json`; changing
  hosts, directories, port or set layout afterwards fails until the operator
  restores the original assignment or performs an approved migration.
- MinIO 2021-04-22's distributed mode requires all nodes to see the same
  endpoints and listen on the same port. A 4×1 deployment is a toy topology
  (default EC:2): losing one node still meets the documented write tolerance
  on the sizing table, while losing two nodes leaves read quorum only. The
  production minimum documented by the same guide is 4×2. The lab validation
  used shared container storage, not dedicated disks, and does not establish
  disk-failure tolerance or production HA.

## Paths And Lifecycle

| Path | Purpose |
| --- | --- |
| `/opt/ambari-mpacks/go/1.16.15` | Verified Go toolchain used for the source build |
| `/opt/ambari-mpacks/minio/RELEASE.2021-04-22T15-44-28Z` | Pinned source and compiled `bin/minio`, `bin/check-s3` |
| `/etc/minio/ambari/runtime.json` | Protected runtime configuration and credentials, owned by `minio` mode 0600 |
| `/etc/minio/ambari/minio.env` | Saved native environment document when content is configured |
| `/etc/minio/ambari/launcher.py` | Protected systemd launcher |
| `/etc/minio/ambari/started.json` | Digest written at process start to detect a saved but unapplied configuration |
| `/etc/minio/ambari/layout.json` | Protected topology/layout identity written after initialization |
| `/etc/systemd/system/ambari-minio.service` | systemd service unit |
| `/var/lib/minio/data` | Default object data; the multi-node validation uses a fresh `/var/lib/minio/mnmd/data` |

The lifecycle implements `install`, `configure`, `start`, `stop`, `status`,
`service_check` and `VERSION_CHECK`. systemd runs the launcher as the `minio`
user; the launcher reads the protected runtime document and writes the
`started.json` marker before replacing itself with MinIO. `start` avoids a
restart when the service is already active with the applied configuration, and
restarts it when the saved configuration differs. Stopping or removing the
definition never deletes object data. A local start only waits for the local
unit and local health endpoints; cluster readiness and cross-node data paths
are verified by the service check after the nodes have started. The service
does not create a load balancer; clients should connect to any node or to an
externally managed load balancer.

## Service And Version Checks

The service check resolves all assigned `MINIO_SERVER` hosts from Ambari
topology. It verifies the pinned source and binaries, compares the saved
Ambari configuration with `runtime.json`, verifies that `started.json` matches
the on-disk runtime, and checks every node's `/minio/health/live`,
`/minio/health/ready`, `/minio/health/cluster` and
`/minio/health/cluster/read`. It then runs the pinned MinIO Go client and
MinIO admin client: the check reads `/minio/admin/v3/info`, verifies every node
is online with the pinned version/commit and the expected drive count,
verifies the backend type and parity, writes an operation-owned object through
one node, reads it through the other nodes, compares SHA-256, and removes only
its own object and bucket. A failed cleanup is reported as an unresolved check.
Credentials never appear in observations or output.

`VERSION_CHECK` verifies the local source/build receipt and binaries and uses
the admin API to verify the same version and commit on every assigned node.
The 2021 server reports an admin version without the `RELEASE.` prefix; the
check normalizes the two formats. A version check fails if any node is offline
or reports a different version or commit.

## Security And Known Limits

This is a lab compatibility implementation. MinIO 2021-04-22 predates the
current MinIO license and has no upstream support; the source license for this
tag is Apache-2.0. This release can run multi-node erasure storage, but uses
HTTP only and is outside a production TLS/mTLS, KMS, OIDC/LDAP, site
replication or load-balancer design. Do not expose its root credentials on an
untrusted network. The service does not change Hive, Spark, Ranger, JuiceFS or
other cluster services by itself; migration of their bucket data is a separate
approved operation. It does not enable a MinIO gateway or automatic data
migration.

Only Rocky Linux 8 x86_64 with systemd has been selected for validation. No
browser UI acceptance is implied by the presence of the legacy MinIO Browser
link. Multi-node validation in the lab uses container storage on one host, is
a functional/toy topology, and must not be reported as dedicated-disk or
production HA.

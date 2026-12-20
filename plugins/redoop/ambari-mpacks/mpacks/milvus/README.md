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

# Milvus 2.6.3 Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a `MILVUS` service to a compatible REDOOP 9.2.0
cluster on Rocky Linux 8 x86_64. It manages one `MILVUS_STANDALONE` component
from the official Milvus 2.6.3 amd64 RPM and systemd. The package is an
independent extension; it does not replace or upgrade another service pack.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `milvus` version `1.0.0.5` |
| Extension / service definition | `MILVUS/1.0`; service definition version 1.0 |
| Service / component | `MILVUS` / `MILVUS_STANDALONE` |
| Software | Milvus 2.6.3 |
| Software license | Apache-2.0 |
| Source | official release asset `milvus_2.6.3-1_amd64.rpm` |
| Runtime platform | Rocky Linux 8, x86_64, systemd |
| Initial target | REDOOP/9.2.0; other stack versions and ARM64 are not validated |
| Topology | one `MILVUS_STANDALONE`; not Distributed, multi-node or HA |
| SDK used by the service check | pymilvus 2.6.3 in a managed virtual environment |

The official release asset is downloaded from

`https://github.com/milvus-io/milvus/releases/download/v2.6.3/milvus_2.6.3-1_amd64.rpm`

and is verified before installation against SHA-256
`4975dddb7815bbe2b94b7574fffac0e84a49bb8a4af7da947488c3c12ce5bb1a`.
Its size is 232,142,344 bytes. The RPM contains the Milvus server binary
`/usr/bin/milvus` (SHA-256
`f99837706be19782e91fa2f2baac481b1e1bd2b720151d2909186215fca6ac37`), the
native `/etc/milvus/configs/milvus.yaml`, `embedEtcd.yaml`, `glog.conf`, and
the vendor `milvus.service`. The upstream RPM has no detached signature and is
not signed; integrity relies on the pinned SHA-256 and the post-install binary
digest. A cached or mirrored RPM is verified against the same digest.

The pymilvus 2.6.3 SDK is installed by `INSTALL` into
`/opt/ambari-mpacks/milvus/2.6.3/venv` from PyPI. The pinned dependency set is
`grpcio 1.80.1`, `protobuf 5.29.6`, `orjson 3.11.5`, `pandas 2.3.2`,
`numpy 2.0.2`, `python-dotenv 1.2.1`, `python-dateutil 3.0.0`, `pytz 2026.6`,
`tzdata 2026.6`, `setuptools 82.0.1`, `six 1.17.0` and
`typing-extensions 4.16.0`, installed by pip 24.3.1. `INSTALL` requires Python
3.9 or newer for the SDK and outbound HTTPS access to PyPI; it verifies every
installed distribution against the pinned set. The exact values are also held
in `source.json`.

## Dependency Form And Scope

The 2.6.3 RPM was inspected with `rpm -qp` and the extracted default
configuration. Its standalone dependency form is self-contained:

- embedded etcd (`etcd.use.embed: true`), endpoint
  `127.0.0.1:<embedded_etcd_port>` (default `12379`), with
  `/etc/milvus/configs/embedEtcd.yaml`; the systemd drop-in sets
  `ETCD_DATA_DIR=/var/lib/milvus/etcd` so the embedded etcd stores its data
  under the managed data directory;
- local object storage (`common.storageType: local`) under the Milvus data
  directory;
- local RocksMQ (`mq.type: rocksmq`) for the write-ahead log and metadata
  message queue; Woodpecker is not enabled;
- no external etcd, MinIO, Pulsar or Kafka is required.

The package enforces these invariants in `milvus-config` and rejects content
that selects external etcd, remote object storage, Pulsar, Kafka or Woodpecker.
This first version therefore does not manage external dependencies and does not
validate their connectivity. It also does not use any MinIO that may already be
running on the host; the unused upstream `minio.*` section retains its RPM
defaults because `common.storageType` is forced to `local`.

This package implements only the single-host Standalone topology. It does not
implement Milvus Distributed, the proxy/coordinator/node roles, Kubernetes,
multi-node HA, sharding or failover. Do not describe this package as a
Distributed or production-ready cluster. other stack versions, Ubuntu, ARM64 and other
architectures are not selected or validated.

## Install And Dependencies

`INSTALL` checks the platform before changing the host:

- Rocky Linux 8 x86_64 with a running systemd;
- `libstdc++` 8.5.0 or newer (the target node has 8.5.0-22.el8_10);
- `libquadmath` (the target node needed `libquadmath-8.5.0-31.el8_10.x86_64`);
- at least four CPU cores and one of SSE4.2, AVX, AVX2 or AVX-512;
- at least 8 GiB of memory (16 GiB is the upstream recommendation);
- at least 20 GiB of free disk space at the data path (the package floor;
  Milvus capacity depends on the data volume);
- Python 3.9 or newer, PyYAML, the Python DBus/GObject modules and `rpm`;
- the gRPC, metrics and embedded etcd ports (default 12379) must be free of
  another listener; 2379 is not used by default and remains available to a
  separately deployed ETCD service on the same node.

The install downloads the RPM into
`/var/cache/ambari-mpacks/milvus/milvus_2.6.3-1_amd64.rpm`, verifies the
SHA-256, checks the RPM name/version/release/architecture, runs
`rpm -ivh`, verifies `/usr/bin/milvus`, and then installs the pymilvus SDK. A
pre-seeded cache file is accepted only with the same digest. The optional
`source_url` is an HTTPS mirror of the same file. `INSTALL` is idempotent via
`/var/lib/ambari-mpacks/milvus/install.json`; it refuses an unmanaged `milvus`
RPM, unmanaged `/etc/milvus`/binary files, or unmanaged data in
`/var/lib/milvus` (standard service-account home skeleton files are ignored).

## Configuration

`milvus-env` holds the managed Basic Settings:

| Property | Purpose |
| --- | --- |
| `server_host` | Derived from the assigned `MILVUS_STANDALONE` host; leave empty |
| `grpc_port` | Client/proxy gRPC port, default 19530 (`proxy.port`) |
| `metrics_port` | Metrics, management and `/healthz` port, default 9091; set as `METRICS_PORT` in a systemd drop-in |
| `embedded_etcd_port` | Loopback port of the Milvus embedded etcd, default `12379`; between 1024 and 65535 and distinct from `grpc_port` and `metrics_port` |
| `listen_address` | IPv4 bind address for `proxy.ip`; empty by default, which resolves the assigned host's single IPv4 address; an explicit concrete IPv4 is also accepted, but `0.0.0.0` is rejected by Milvus 2.6.3; embedded etcd is always bound to `127.0.0.1` on `embedded_etcd_port` |
| `data_directory` | Persistent data root, default `/var/lib/milvus`; must be `/var/lib/milvus` or a subdirectory |
| `root_password` | Ambari PASSWORD property; explicit 12-72 character root credential, never a default value |
| `source_url` | Optional HTTPS mirror of the pinned RPM |

`milvus-config` is a content editor for the complete native
`/etc/milvus/configs/milvus.yaml`. The saved content is authoritative and is
not regenerated from package defaults. Five managed placeholders are retained
and replaced at configure time:

- `__MILVUS_GRPC_PORT__`;
- `__MILVUS_LISTEN_ADDRESS__`;
- `__MILVUS_ETCD_ENDPOINTS__`;
- `__MILVUS_DATA_DIR__`;
- `__MILVUS_ROOT_PASSWORD__`.

`etcd.endpoints` is rendered as `127.0.0.1:<embedded_etcd_port>`, and the
managed `embedEtcd.yaml` uses the same port for its
`listen-client-urls`/`advertise-client-urls`. A saved 1.0.0.1 content that
still contains the literal `127.0.0.1:2379` is accepted and rewritten to the
configured endpoint at configure time. The embedded etcd port is therefore
safe to change without editing the native content. The default 12379 avoids
the 2379 port that a REDOOP 9.2.0 `ETCD` service commonly occupies on the same
node.

An empty `listen_address` makes the Ambari agent resolve the IPv4 address of the
assigned `MILVUS_STANDALONE` host and write that address to `proxy.ip`; the
Ambari host and Milvus member identity remain the assigned FQDN. Resolution is
deterministic, and configure fails with a readable reason when the host cannot
be resolved or resolves to more than one IPv4 address. An explicit
`listen_address=0.0.0.0` fails with a readable message because Milvus 2.6.3
rejects an unspecified bind address; set a concrete IPv4 value instead. The
resolved address is recorded in `/etc/milvus/ambari/runtime.json`.

Unknown placeholders, missing managed values, empty content, invalid YAML and
attempts to change the enforced embedded-etcd/local-storage/RocksMQ/authorization
invariants fail with a configuration error. The rendered YAML is validated
again before an atomic replacement; a failed validation leaves the previous
file in place. The package also writes the native `glog.conf` with the data
log directory and `embedEtcd.yaml` bound to loopback.

Saving content in Ambari does not restart Milvus. `configure` writes the files
and records their digests in `/etc/milvus/ambari/runtime.json`; the systemd
`ExecStartPre` marker `/etc/milvus/ambari/started.json` records the digests
loaded at the last start. The service check reports three distinct states:
saved but not configured, configured but not loaded, and on-disk content that
differs from the applied configuration. A `START` after a configuration change
stops and restarts the active unit; an already-active, healthy service with the
same applied configuration is not restarted.

Authorization is enabled explicitly with `common.security.authorizationEnabled:
true`. The root password is written only to the mode-0640 root:milvus native
configuration and is not placed in Ambari content, observations, logs or the
SDK check command line. Milvus uses `common.security.defaultRootPassword` when
it first creates the root credential. Changing the Ambari property after that
credential exists does not rotate it automatically; use pymilvus
`update_password` with the old credential (or reset the metadata) and then
update the property. The service check reports an authentication failure until
the credential and property agree. A default `Milvus` password is never
installed by this package.

## Paths And Lifecycle

| Path | Purpose |
| --- | --- |
| `/usr/bin/milvus` | Verified server binary from the RPM |
| `/etc/milvus/configs/milvus.yaml` | Rendered native configuration, root:milvus mode 0640 |
| `/etc/milvus/configs/glog.conf` | Managed glog output path |
| `/etc/milvus/configs/embedEtcd.yaml` | Managed loopback embedded etcd configuration |
| `/etc/milvus/ambari/runtime.json` | Applied configuration digests and managed ports, root mode 0600 |
| `/etc/milvus/ambari/started.json` | Digests written by the systemd start hook |
| `/etc/milvus/ambari/prestart.py` | Root-owned start hook that writes the marker |
| `/etc/milvus/ambari/milvus_check.py` | SDK check script run by the managed virtual environment |
| `/etc/systemd/system/milvus.service.d/ambari.conf` | Drop-in for the vendor unit |
| `/var/lib/milvus` | Persistent data root (etcd, local data, RocksMQ, logs) |
| `/var/lib/ambari-mpacks/milvus/install.json` | Install receipt for RPM/binary/SDK identity |
| `/opt/ambari-mpacks/milvus/2.6.3/venv` | Pinned pymilvus SDK environment |
| `/var/cache/ambari-mpacks/milvus` | Verified RPM cache |

The lifecycle implements `install`, `configure`, `start`, `stop`, `status`,
`service_check` and the `VERSION_CHECK` custom command. The vendor RPM unit is
used with a drop-in that runs Milvus as the dedicated `milvus` account, raises
`LimitNOFILE` to 65536, sets `TimeoutStopSec=300`, sets `METRICS_PORT`, and
runs the start marker hook with root privileges. The package does not add a
systemd enable symlink; Ambari controls start and stop. Stopping never deletes
`/var/lib/milvus`; removing the RPM runs the upstream `%preun`, which stops and
disables the unit and removes `/etc/milvus` (including the managed
configuration), while the persistent data directory remains.

The service check resolves the assigned `MILVUS_STANDALONE` host from Ambari
topology and targets that host, never an assumed localhost. It verifies the RPM
identity, binary digest, applied/loaded configuration digests, active systemd
unit, the embedded etcd listener on `127.0.0.1:<embedded_etcd_port>` and `/healthz` on the
assigned host and metrics port. It then runs pymilvus 2.6.3 against the gRPC
endpoint with the configured root credential:
it creates an execution-owned collection `ambari_mpack_milvus_<execution>`,
inserts two vectors, flushes, searches for the expected nearest id, queries
both ids, and drops only that collection. The collection name is derived from
the Ambari execution id; failures report the stage (client, authentication,
version, create, insert, flush, search, query, cleanup) without the password.
The client uses no HTTP proxy and no command-line credentials.

## Security And Known Limits

This is a laboratory implementation, not a production or HA certification.
Authentication is enabled and the root credential is injected through an
Ambari PASSWORD property, but TLS/mTLS, network firewalling, credential
rotation automation, audit integration, backup/restore and upgrade automation
are out of scope. The metrics/management port (including `/healthz` and the
Milvus WebUI) is unauthenticated; do not expose it to an untrusted network.
The embedded etcd is bound to loopback. The pymilvus SDK and its dependencies
come from PyPI at install time, pinned by version; PyPI TLS is the only
transport protection for that download. The RPM itself is unsigned, so the
pinned SHA-256 is the integrity anchor.

Changing `data_directory` after first use does not migrate existing data.
Changing the root password after the root credential exists does not rotate it.
The package does not manage external etcd, MinIO, Pulsar or Kafka, Woodpecker,
Milvus Distributed, multi-node roles, HA, Kubernetes, GPU indexing, backups or
integrations with Hive, Spark or Ranger. No browser UI acceptance is implied by
the package metadata or quick links.

This package is licensed under Apache-2.0. The upstream Milvus RPM and the
PyPI distributions retain their own licenses and notices; see `NOTICE`.

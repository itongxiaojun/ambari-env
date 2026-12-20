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

# Elasticsearch 8.19.5 Service Extension for REDOOP 9.2.0

This schema-1 management pack adds an `ELASTICSEARCH` service to a compatible
REDOOP 9.2.0 cluster on Rocky Linux 8 x86_64. It manages one single-node
Elasticsearch 8.19.5 deployment or a multi-node cluster of three or more
`ELASTICSEARCH_NODE` hosts. Every node uses authentication and HTTPS.
Importing this pack does not install the service on any host.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `elasticsearch` version `1.1.0.1` |
| Extension / service definition | `ELASTICSEARCH/1.0`; service definition version 1.0 |
| Service / component | `ELASTICSEARCH` / `ELASTICSEARCH_NODE` |
| Software | Elasticsearch `8.19.5` |
| Software license | Elastic License 2.0 for the binary distribution; not Apache-2.0 |
| Source | official Linux/x86_64 tar.gz, SHA-512 pinned |
| Runtime platform | Rocky Linux 8, x86_64, systemd |
| Initial target | REDOOP/9.2.0; other stack versions are not validated by this pack |
| Topology | one `ELASTICSEARCH_NODE` (single-node mode) or three or more `ELASTICSEARCH_NODE` hosts (multi-node mode); two hosts are rejected. Fixed topology, no online expansion |

The download URL is
`https://artifacts.elastic.co/downloads/elasticsearch/elasticsearch-8.19.5-linux-x86_64.tar.gz`
and the pinned SHA-512 is
`221ced5de9c8dc872db088d6dfeed47773e7bd071cbf8ec19a24de85094ac3395379c7285a1eaca6d4ff96e51e88199a34f43836e57c0a81f0b601734b6008c1`.
On 2026-12-14 the official URL returned HTTP 200 with a 665920387-byte archive.
The `8.19.5` tar distribution reports build commit
`d6dd0417f05cd69706f4f103c69bbb8b7688db9c` (2025-10-03) and bundles JDK 25.

## License Boundary

Elasticsearch is not Apache-2.0 software. The `LICENSE.txt` shipped inside the
Elasticsearch 8.19.5 binary distribution is the Elastic License 2.0, and its
`NOTICE.txt` carries the upstream third-party notices (the repository's source
files separately declare a triple license of AGPL-3.0-only, SSPL-1.0 and
Elastic License 2.0, with x-pack files under the Elastic License 2.0 alone).
The pack code in this repository remains Apache-2.0, but the managed software
does not. This pack downloads the distribution from Elastic at install time and
does not bundle or redistribute the Elasticsearch binaries or its source. The
downloaded `LICENSE.txt` and `NOTICE.txt` are retained in the installation
directory and their SHA-256 digests are recorded in the install receipt.
Operators must review the upstream terms before deployment or redistribution;
this document is not legal advice and a legal/compliance review is recommended.

## Upgrade And Compatibility Boundary

Elasticsearch 8.19.5 is the requested version. Do not substitute another
Elasticsearch version or copy its SHA-512. This pack uses
`/etc/elasticsearch/ambari`, `/var/lib/elasticsearch/ambari` and
`/var/log/elasticsearch/ambari` plus the unit
`ambari-elasticsearch.service`. The configured `data_directory` is followed
exactly, so an operator can point a migrating node at its existing data while
new nodes start with empty directories.

Do not overwrite an already imported package version; publish a higher
management-pack version when definitions change. A definition update does not
delete the data directory, the TLS identity, the keystore or the receipt files.
The pack does not migrate data or certificates from any unmanaged
Elasticsearch installation.

## Install

`INSTALL` verifies the host is Linux x86_64, downloads the pinned archive (or
uses an operator-preloaded `/var/cache/ambari-mpacks/elasticsearch-8.19.5.tar.gz`)
and checks the SHA-512 before extracting. The archive is unpacked to
`/opt/ambari-mpacks/elasticsearch/8.19.5`. An install receipt records the
version, archive SHA-512 and SHA-256 digests of required files including
`bin/elasticsearch`, `bin/elasticsearch-keystore`, the bundled JDK, the
versioned jar and the upstream `LICENSE.txt`/`NOTICE.txt`. Re-running install
verifies the existing receipt and does not overwrite an incomplete or foreign
installation. The optional `binary_url` setting may point to an HTTPS mirror of
the same archive, but the SHA-512 must still match.

The archive is large (~635 MB compressed). Allow enough free disk space and
outbound HTTPS access, or pre-seed the verified cache file.

## Prerequisites

- Rocky Linux 8 x86_64 with systemd (the target cluster nodes are containers
  with systemd as PID 1).
- `vm.max_map_count >= 262144` on the host/kernel. Configure checks this and
  fails with a clear error before starting; set it with the host owner's
  approval (for example `sysctl -w vm.max_map_count=262144` plus an
  appropriate `/etc/sysctl.d/` file for persistence). The pack does not change
  host sysctl values itself.
- Free space on the data filesystem (CONFIGURE requires at least 1 GiB free;
  size for the index data separately).
- The systemd unit sets `LimitNOFILE=65535`, `LimitNPROC=4096`,
  `LimitMEMLOCK=infinity` and `LimitFSIZE=infinity` for the service.
- HTTP `9200` and transport `9300` are configurable and must be free on every
  assigned host.
- Multi-node mode requires at least three assigned hosts, working mutual
  resolution (FQDN/DNS or `/etc/hosts`) between all of them, a shared CA and a
  unique CA-signed certificate per host (supplied as the protected
  `tls_bundle`). Two hosts are rejected because the deployment would not be
  resilient.
- The service check is executed on one assigned node and verifies every
  topology-resolved host over HTTPS; it uses the local trust material to
  verify each endpoint.

## Configuration

Basic Settings (`elasticsearch-env`) holds managed identity and listeners:

| Property | Purpose |
| --- | --- |
| `node_host` | Derived from all assigned `ELASTICSEARCH_NODE` hosts as a sorted comma-separated list; leave empty |
| `cluster_name` | Stable cluster name shared by every node, default `ambari_elasticsearch` |
| `http_port` | HTTPS API port, default 9200 |
| `transport_port` | TLS transport port, default 9300 |
| `data_directory` | Persistent data on each host, default `/var/lib/elasticsearch/ambari/data` |
| `heap_size` | JVM heap, default `1G`; passed as both `-Xms` and `-Xmx` |
| `admin_password` | Ambari PASSWORD for the built-in `elastic` user, at least 12 characters |
| `bootstrap_host` | Optional assigned host that bootstraps a brand-new multi-node cluster and owns the one-time administrator initialization; empty selects the first sorted host |
| `tls_bundle` | Ambari PASSWORD containing base64 JSON: shared CA certificate and per-host certificate/private-key pairs, required for multi-node mode; optional per-host `http_certificate`/`http_key` pairs preserve an existing HTTP trust identity |
| `binary_url` | Optional HTTPS mirror of the pinned Linux/x86_64 archive |

Native files are complete content documents:

- `elasticsearch-settings` (`elasticsearch.yml`): YAML. Managed keys
  (`cluster.name`, `node.name`, `network.host`, ports, paths, discovery,
  node roles and `xpack.security.*`) cannot be overridden from the content.
  Single-node mode sets `discovery.type: single-node`; multi-node mode sets
  `discovery.seed_hosts`, `node.roles: [master, data, ingest]`, transport
  `verification_mode: full` and client authentication. `discovery.*`,
  `cluster.initial_master_nodes` and `node.roles` remain reserved. Invalid
  YAML or duplicate keys fail before any file is replaced.
- `elasticsearch-jvm` (`jvm.options.d/99-ambari.options`): one JVM option per
  line; heap options (`-Xms`, `-Xmx`, `-XX:MaxRAM` ...) are reserved for
  `heap_size`. The vendor `jvm.options` is copied unchanged.
- `elasticsearch-log4j2` (`log4j2.properties`): complete vendor file for
  8.19.5. Empty content, unresolved `{{...}}` placeholders or nonexistent
  configuration fail explicitly.

The installer copies the vendor config files into the service config
directory and replaces only managed files. Writes use temporary files with
atomic replacement; a failed validation leaves previously saved files intact.

Saving configuration is not the same as applying it. CONFIGURE writes a
protected receipt containing a digest of the three managed files and the
managed identity (no password, private key or certificate content). START
records the applied digest after the node authenticates. SERVICE_CHECK compares
the Ambari-delivered configuration, the on-host receipt, the on-disk files and
the applied digest, so both "saved but not configured/restarted" and "configured
but not loaded" are detected. The digest excludes credentials and private key
material.

## Paths

| Path | Purpose |
| --- | --- |
| `/opt/ambari-mpacks/elasticsearch/8.19.5` | Verified Elasticsearch distribution and install receipt |
| `/etc/elasticsearch/ambari` | `elasticsearch.yml`, JVM/log4j2 files, TLS identity, keystore, receipts |
| `/etc/elasticsearch/ambari/node.key`, `node.crt` | HTTP TLS identity: the existing hostname-bound self-signed pair in single-node legacy mode, or the bundle-provided HTTP pair in TLS-bundle mode |
| `/etc/elasticsearch/ambari/transport.key`, `transport.crt`, `ca.crt` | Multi-node transport mutual-TLS identity and shared CA (written from `tls_bundle`) |
| `/etc/elasticsearch/ambari/http-trust.crt` | Public trust anchors used by the service check for HTTPS endpoints (CA plus bundle HTTP certificates) |
| `/etc/elasticsearch/ambari/bootstrap.options` | Transient one-time bootstrap option on a fresh bootstrap host; removed automatically after the node has joined/bootstrapped |
| `/etc/elasticsearch/ambari/elasticsearch-launcher.sh` | Systemd launcher that applies `bootstrap.options` only while that transient file exists |
| `/etc/elasticsearch/ambari/elasticsearch.keystore` | Secured settings including the bootstrap password |
| `/etc/elasticsearch/ambari/configuration.json`, `applied.json` | Protected configuration and applied digests |
| `/etc/systemd/system/ambari-elasticsearch.service` | systemd unit |
| `/var/lib/elasticsearch/ambari/data` | Elasticsearch data |
| `/var/lib/elasticsearch/ambari/tmp` | Elasticsearch temporary directory |
| `/var/log/elasticsearch/ambari` | Elasticsearch logs |

## Lifecycle

The scripts implement `install`, `configure`, `start`, `stop`, `status`,
`service_check` and `VERSION_CHECK` using the Ambari mpack definition snapshot
and execution identity. Missing snapshot/execution/task identity fails instead
of using a random identity.

CONFIGURE enables HTTPS and transport TLS and disables security
auto-configuration/enrollment. In single-node mode without `tls_bundle` it
generates a self-signed RSA 3072 certificate bound to the assigned hostname
(DNS SAN, or IP SAN for an IP literal). In TLS-bundle mode it validates the
shared CA and each assigned host's key/certificate pair, writes only the local
identity plus the public trust material, and uses `verification_mode: full`
with required client authentication for transport. Certificate files are
retained across restarts and definition updates; an operator-supplied bundle is
authoritative for multi-node identities. START uses the keystore bootstrap
password, verifies the authenticated superuser and only the specified
`bootstrap_host` may perform the one-time `elastic` password update. Joining
nodes authenticate and record their receipt without resetting the password.
Re-running START on an active node with the applied configuration and a valid
authenticated endpoint does not restart it; a changed configuration or
unready endpoint restarts the unit.

A brand-new multi-node cluster uses a transient local
`-Ecluster.initial_master_nodes=<bootstrap_host>` option on the configured
bootstrap host only, passed through the launcher. The option is removed as soon
as that node has bootstrapped and has data, so normal restarts and full-cluster
restarts never set `cluster.initial_master_nodes` again. Adding a node to an
existing cluster (or reusing an existing node's data directory) never sets that
option; the new node discovers the existing cluster through
`discovery.seed_hosts`. The pack deliberately refuses to guess when discovery
would create a second cluster: service checks reject differing cluster UUIDs
and the operator must stop and repair such a node.

STOP stops the unit and never deletes data. Removing the service definition
does not delete data, configuration, the TLS identity or the keystore.
STATUS requires the unit active and the administrator initialization resolved.
VERSION_CHECK verifies the install receipt and runs the installed binary's
`--version` output, requiring the exact `8.19.5` version.

## Service Check

`SERVICE_CHECK` resolves every assigned `ELASTICSEARCH_NODE` host from Ambari
topology and never assumes it is the local host. It verifies the saved/applied
configuration digests, retrieves `GET /` from every host, and checks the exact
cluster name, node name, cluster UUID and version `8.19.5`. It authenticates as
the `elastic` superuser, checks every node's local node report, requires the
expected roles (`master` and `data`; multi-node also requires `ingest`), checks
that all nodes agree on one cluster UUID and that an elected master is among
them, and verifies the full node set. Single-node health accepts `green` or
`yellow` because replicas cannot be allocated; multi-node requires `green`,
exactly the expected node/data-node counts and no unassigned shards. It then
creates an execution-owned index (with one replica in multi-node mode and waits
for green shard allocation), writes an execution-owned document to the local
node, reads it back from a different node when possible, and deletes only that
index. A failed cleanup is reported as an unresolved check with
`cleanup: false`. Error observations carry the host, port, stage and a safe
error type/message; credentials and private keys are never emitted.

## Security

The deployment is a laboratory design, not a production certification. A
single node uses a self-signed hostname-bound certificate. Multi-node uses a
shared CA and per-host certificates from the protected `tls_bundle`; transport
TLS uses `verification_mode: full` and required client authentication. Clients
such as DBX or API consumers need the appropriate CA or pinned HTTP
certificate. The bundle is an Ambari PASSWORD value, and the runtime writes only
the local private key plus public trust material; CA private keys are not
required by or placed on the nodes. The bundle format currently distributes all
node entries to every Ambari agent because Ambari supplies one configuration
set per cluster; an operator who requires per-host secret separation should
split hosts into configuration groups or deliver certificates out of band in a
future version. The administrator password is supplied through the Ambari
PASSWORD property and is written only into the protected keystore and a hashed
identity marker; it is never logged or returned in observations.

The `elastic` password is initialized on first start. Automatic rotation is not
implemented: changing `admin_password` after initialization is rejected rather
than silently orphaning the old credential. A deliberate rotation is an
operator procedure: back up the configuration/data, stop the node, reset the
password with the official `elasticsearch-reset-password` tool (or the
authenticated password API while stopping/restarting as appropriate), update
the Ambari password, and replace/remove the bootstrap/administrator marker and
keystore files only if no other secure settings are stored there. Do not
delete the keystore blindly. A changed hostname similarly requires an explicit
certificate migration; the pack refuses to silently regenerate an existing
certificate for a different host.

The pack does not integrate Ranger, does not manage additional Elasticsearch
users/roles beyond the `elastic` superuser, and does not enable a fleet of
node roles.

## Backup, Restore And Upgrade

Back up the data directory and the configuration directory together while the
node is stopped (or with an appropriate Elasticsearch snapshot for a running
cluster). The configuration directory contains the TLS key/certificate, the
keystore and the receipts; restoring data without them may require explicit
re-initialization. Restore to the same hostname with the same admin password
or perform a documented migration. The pack does not provide automatic backup
or migration. Upgrading the management pack version changes definitions only;
it does not touch existing data. Upgrading Elasticsearch itself to a newer
software version is out of scope for this pack version.

## Known Limits

- Multi-node uses one `ELASTICSEARCH_NODE` component on every host with the
  `master,data,ingest` role set. No dedicated-role split, cross-cluster
  replication, online node/pool expansion, shard-tier splitting or automatic
  node decommission is implemented. Two hosts are rejected.
- Multi-node requires an operator-provided shared-CA `tls_bundle`. The pack
  validates certificates but does not provide a CA/certificate generator in
  the mpack runtime; generate and rotate bundles out of band.
- Only Rocky Linux 8 x86_64 with systemd is selected for validation.
  other stack versions, other OS versions and ARM64 are not validated by this pack.
- Browser UI acceptance may not have been executed; see
  [docs/elasticsearch-acceptance.md](../../docs/elasticsearch-acceptance.md)
  for the recorded live evidence and remaining steps.
- No Ranger integration, no automated password rotation, no automatic
  backup/restore or data migration.
- The certificate/CA material and a single superuser credential are laboratory
  choices, not a production security design.

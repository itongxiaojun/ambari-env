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

# TiDB/TiKV/PD 8.5.0 Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a `TIDB` service to a compatible REDOOP 9.2.0
cluster on Rocky Linux 8 x86_64. It manages the official TiDB community
binaries for TiDB, TiKV and PD 8.5.0 as direct systemd processes. PD is part of
the required topology; TiDB or TiKV cannot form a usable cluster without it.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `tidb` version `1.0.0.4` |
| Extension / service definition | `TIDB/1.0`; service definition version 1.0 |
| Service / components | `TIDB` / `TIDB_PD`, `TIKV`, `TIDB` |
| Software | TiDB, TiKV, PD `8.5.0` |
| Software license | Apache-2.0 |
| Source mirror | `https://tiup-mirrors.pingcap.com` (fixed URLs in `source.json`) |
| Runtime platform | Rocky Linux 8, x86_64, systemd |
| Initial target | REDOOP/9.2.0; other stack versions are not validated by this pack |
| Live-validated topology | one `TIDB_PD` + one `TIKV` + one `TIDB` on REDOOP/9.2.0; see the acceptance record |
| Implemented topology | any odd PD member count up to five, one or more TiKV/TiDB; only the single-instance topology is live-validated |

Three official component archives are downloaded, verified against their pinned
SHA-256 and SHA-512 values and extracted to
`/opt/ambari-mpacks/tidb/8.5.0`:

| Component | Archive | Server binary |
| --- | --- | --- |
| TiDB | `tidb-v8.5.0-linux-amd64.tar.gz` | `tidb-server` |
| TiKV | `tikv-v8.5.0-linux-amd64.tar.gz` | `tikv-server` |
| PD | `pd-v8.5.0-linux-amd64.tar.gz` | `pd-server` |

The archive digests and expected binary SHA-256 values are recorded in
`source.json` and held in the runtime. The official TiUP mirror is the only
default source; the archives are verified again from the shared
`/var/cache/ambari-mpacks` cache on subsequent installs. A pre-seeded cache is
still verified against the same digests. No 4.0 URLs or checksums from the old
reference implementation are used.

Java is not required by TiDB, TiKV, PD or the lifecycle scripts. The package
uses system Python 3 and the `mariadb` client package (which provides `/usr/bin/mysql`) for SQL checks.

## Topology, Ports, Users And Directories

| Item | Default | Notes |
| --- | --- | --- |
| PD client/API port | `2379` | `pd_client_port` |
| PD peer port | `2380` | `pd_peer_port` |
| TiKV client/Raft port | `20160` | `tikv_client_port`, also the store advertise port |
| TiKV status port | `20180` | `tikv_status_port` |
| TiDB MySQL port | `4000` | `tidb_mysql_port` |
| TiDB status port | `10080` | `tidb_status_port` |
| Service account | `tidb` | non-root; configurable with `service_user` |
| Configuration directory | `/etc/tidb/ambari` | protected `pd.toml`, `tikv.toml`, `tidb.toml` |
| PD data directory | `/var/lib/tidb/pd` | `pd_data_dir` |
| TiKV data directory | `/var/lib/tidb/tikv` | `tikv_data_dir` |
| Log directory | `/var/lib/tidb/log` | `log_dir` |
| Installation directory | `/opt/ambari-mpacks/tidb/8.5.0` | root-owned binaries |
| Download cache | `/var/cache/ambari-mpacks` | verified archives |

All six TCP ports must be distinct. Data and log directories must be below
`/var/lib/` or `/data/`; the PD data, TiKV data and log directories must be
different. Unmanaged `tidb-server`, `pd-server`/`tikv-server` installations,
legacy `tidb/pd/tikv.service` units, occupied ports and non-empty data
directories without this package's ownership marker cause an explicit install or
configure failure instead of being taken over. Stopping or removing the service
does not delete PD or TiKV data.

The PD member name is `pd-<hostname>` and the `initial-cluster` value is built
from the sorted Ambari-assigned `TIDB_PD` hosts, for example
`pd-node1=http://node1:2380,pd-node2=http://node2:2380`. A single host list is
always sorted, so every member computes the same initial cluster. At first
configure the data directory is empty and the native configuration uses
`initial-cluster-state = "new"`. Once PD has written data, configure renders
`"existing"`, so a restart never bootstraps a new cluster over existing data.

TiKV's managed systemd unit sets `LimitNOFILE=131072`, above TiKV's 123880
requirement. PD and TiDB units use 65536.

## Install, Configure, Lifecycle

`INSTALL` creates the service account, installs the declared client packages,
installs the three verified binaries and writes the systemd units. `CONFIGURE`
renders the three native TOML files for the current host, validates them with
the pinned 8.5.0 binaries (`--config-check` / `-config-check`), atomically
replaces the current file and keeps the previous file as
`<name>.ambari-before`. A failed validation leaves the old file in place.
Unknown or residual `{{...}}` placeholders, empty content, duplicate TOML keys,
invalid TOML and managed-value mismatches fail before replacement.

Ambari always configures a component before starting it, and the process
launcher writes an applied-configuration marker using only digests (never
configuration content or credentials). `start` is idempotent: an active,
healthy component whose configuration marker matches the current file is not
restarted. A stale marker or changed configuration stops and restarts the
component. `stop` stops the unit and keeps data. `status` fails when the unit is
not active. `VERSION_CHECK` verifies all three installed binaries and their
pinned digests and reports the 8.5.0 versions.

## Native Configuration And Placeholders

The complete native files live in three content configuration types;
`tidb-env` holds topology, directories, ports and the root password:

* `tidb-pd-conf/content` renders `pd.toml`.
* `tidb-tikv-conf/content` renders `tikv.toml`.
* `tidb-tidb-conf/content` renders `tidb.toml`.

The default documents retain all required placeholders, including
`{{member_name}}`, `{{data_dir}}`, `{{pd_client_urls}}`, `{{pd_peer_urls}}`,
`{{advertise_client_urls}}`, `{{advertise_peer_urls}}`, `{{initial_cluster}}`,
`{{initial_cluster_state}}`, `{{initial_cluster_token}}`, `{{log_file}}`,
`{{tikv_addr}}`, `{{tikv_advertise_addr}}`, `{{tikv_status_addr}}`,
`{{tikv_data_dir}}`, `{{pd_endpoints}}`, `{{listen_host}}`,
`{{tidb_mysql_port}}` and `{{tidb_status_port}}`. `{{pd_endpoints}}` is used by
the TiKV document; TiDB receives the same assigned PD addresses on its launcher
command line. All placeholders are rendered per host.
Managed identity, listener, advertise, data directory, initial-cluster,
bootstrap-state, PD endpoints and log-file values are checked after rendering;
a user cannot silently change the Ambari topology in the file.

The TiDB status port must be written as `status.status-port = <port>` (or the
equivalent `[status]` table). The older `status = <port>` form is rejected
because TiDB would otherwise reinterpret the value. TiDB 8.5.0 rejects a `[pd]`
table at startup (its `-config-check` does not flag it), so the package rejects
`[pd]`, `store` and `path` in `tidb-tidb-conf/content` and the launcher passes
`--store=tikv --path=<comma-separated assigned PD endpoints>` instead. The
TiDB `/config` endpoint is checked for `store`, `path`, `port` and
`status.status-port`. TiKV 8.5.0 uses
`[server] addr`, `advertise-addr` and `status-addr`; PD uses
`client-urls`/`peer-urls` and a `[log.file]` section. These keys were checked
against the 8.5.0 binaries' own configuration checkers.

## Root Credential Handling

`root_password` is an Ambari `PASSWORD` property. It is not written into any
native TOML file, runtime receipt, launcher marker, structured observation,
log, bundle or command argument. On the first TiDB start the runtime connects
to the assigned TiDB host over the MySQL protocol. If root still has no
password it executes `ALTER USER 'root'@'%' IDENTIFIED BY ...` over the local
network using the client environment variable, then verifies the configured
password. If root already has a different password, start and service check
fail with a clear authentication error; rotate or align the TiDB root password
before changing the Ambari property. The SQL client executable does not receive
the password on its command line.

## Service Check

The service-level check resolves the Ambari-assigned hosts for all three
components (never just the local host) and verifies:

* every assigned PD endpoint answers `/pd/api/v1/members`; member names are the
  deterministic `pd-<host>` set, member advertise URLs match the assigned host
  and port, `binary_version` is 8.5.0 and exactly one leader exists;
* PD `/pd/api/v1/config` reports the expected member name and data directory;
* every assigned TiKV status endpoint is reachable and `/config` reports the
  expected data directory and server addresses;
* PD `/pd/api/v1/stores` contains exactly the assigned TiKV store addresses,
  all in the `Up` state, with 8.5.0 store versions when reported;
* every assigned TiDB `/status` endpoint reports TiDB 8.5.0 and `/config`
  reports the expected MySQL and status ports;
* SQL on every assigned TiDB host authenticates with the configured root
  password, checks `SELECT VERSION()` for `8.0.11-TiDB-v8.5.0`, then creates an
  operation-owned database and table, inserts and reads a unique value, drops
  the database and verifies it is gone. Only the database created by this check
  is deleted.

Failures identify the component, host, endpoint/member and stage without
exposing the password. This configuration check is what detects a saved but
not-applied configuration.

## Security Boundary And Known Limitations

* Internal PD, TiKV and TiDB traffic is plaintext HTTP/gRPC. Network isolation
  and firewalling are the operator's responsibility; TLS is not implemented or
  claimed as validated.
* `root_password` is the only TiDB credential managed by this pack. No RBAC,
  application-user or certificate lifecycle management is included.
* PD/TiKV/TiDB data is not backed up or restored by this pack. Plan and test
  backups independently.
* TiFlash, TiMonitor, TiCDC, TiUP orchestration, cross-region DR, other stack versions
  and ARM64 are not included or validated.
* The service check requires a MySQL-compatible client command; this package
  declares the `mariadb` OS package, which provides `/usr/bin/mysql`. This
  avoids a package conflict on hosts that already have MariaDB installed. `python3-dbus` and `python3-gobject-base` are needed for
  systemd observation; `util-linux` and `ca-certificates` are declared for the
  target platform.
* The multi-PD and multi-TiKV/TiDB topologies are implemented (odd PD counts up
  to five, deterministic initial cluster), but are not claimed as live-verified.
  The validated claim remains one PD, one TiKV and one TiDB once acceptance is
  recorded.

## Upgrade, Recovery And Reference Differences

The package version is independent of the software version. Do not overwrite an
imported package version; publish a higher management-pack version for
definition changes. Stop never removes data; uninstall of the Ambari service
also does not remove `/var/lib/tidb/*` or `/opt/ambari-mpacks/tidb/8.5.0`.
Recovery of a failed configure uses the retained `.ambari-before` file. A
reconfigure while data exists renders the PD bootstrap state as `existing`.

Compared with the old 4.0-era XIAOMATECH reference this pack uses fixed 8.5.0
TiUP mirror URLs with SHA-256/SHA-512 verification, official component binary
names, Python 3, native TOML configuration with placeholders, deterministic
PD membership and bootstrap state, systemd management, real PD/TiKV/TiDB
service checks and a non-empty root password initialized from Ambari. It only
defines the components it implements: TIDB, TIKV and TIDB_PD.

## Validation Status

Static validation, unit tests, packaging, the recorded hashes and live
acceptance evidence are in
[`docs/tidb-acceptance.md`](../../../docs/tidb-acceptance.md). Live Ambari
IMPORT/ENABLE/UPDATE, ADD_SERVICE, INSTALL, START, STOP/START, VERSION_CHECK and
SERVICE_CHECK were performed on the single-instance topology on REDOOP/9.2.0.
Browser UI acceptance was not executed. Multi-PD/multi-TiKV HA, TLS, other stack versions, ARM64 and the other component types remain outside this validation.

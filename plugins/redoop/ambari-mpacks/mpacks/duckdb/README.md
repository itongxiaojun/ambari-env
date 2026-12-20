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

# DuckDB 2.0.1 Multi-Node Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a `DUCKDB` service to a compatible REDOOP 9.2.0
cluster on Rocky Linux 8 x86_64. It installs the official DuckDB 2.0.1 Linux
x86_64 CLI, the matching signed `quack` and `httpfs` extensions and a systemd
supervisor on every assigned `DUCKDB_SERVER` host, then serves one persistent
database **per host** over the native Quack HTTP protocol.

This is an Ambari service-store management pack. It is not a DuckDB SQL
extension, a browser extension, or a replacement for the Ambari management UI.
DuckDB is an embedded analytical database. This pack supports multiple Ambari
component hosts so that each host can provide an independent database; it does
**not** turn DuckDB into a distributed database. There is no sharding,
replication, multi-writer sharing, failover or cross-node distributed query.
All instances share the Ambari token but have separate local files.

Deployment status is tracked in the repository acceptance record, not claimed
inside the immutable package artifact.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `duckdb` version `1.0.0.2` (`mpacks/duckdb`) |
| Extension / definition | `DUCKDB/1.0`; service definition version `1.0` |
| Service / component | `DUCKDB`; `DUCKDB_SERVER` cardinality `1+` |
| Software | DuckDB 2.0.1 (MIT), upstream tag `v2.0.1`, commit `8d78114e90a53823803660bf821f6073ac87da8c` |
| Reported version | `v2.0.1 (Cyanoptera) 8d78114e90` |
| Binary source | `duckdb-cli-linux-amd64.tar.gz` from `install.duckdb.org`, SHA-512 `e7ea23dc…49a77` |
| Extensions | `quack.duckdb_extension` SHA-256 `3b6d81cb…91a5d` and `httpfs.duckdb_extension` SHA-256 `b66f800b…8f7b0`, both from `extensions.duckdb.org` |
| Platform | Rocky Linux 8 x86_64, systemd, Python 3.6+ (target nodes use 3.6.8) |
| Initial target | REDOOP/9.2.0; other stack versions are not declared or validated |
| Default protocol/port | Quack over plain HTTP, `9494` |

The archives are downloaded from the official HTTPS endpoints, verified against
pinned SHA-512/SHA-256 digests, and recorded in an install receipt. The
`binary_url`, `quack_extension_url` and `httpfs_extension_url` settings accept
HTTPS mirrors, but the same pinned digests are always enforced. Plain HTTP
mirrors are rejected.

The `source.json` manifest records both the `install.duckdb.org` mirror used by
default and the GitHub release URL. The GitHub asset for `v2.0.1` has the same
SHA-512. Both extensions must match the `v2.0.1` CLI and `linux_amd64`
platform; the pack pins each gzip digest and extracted binary digest. `httpfs`
is required by the Quack client transport and is loaded explicitly so the
client never has to auto-install it into a per-request home directory.

## Topology And Scope

`DUCKDB_SERVER` can be assigned to one or more hosts (`cardinality 1+`). Each
assigned host gets its own installation, service user, database, applied
configuration digest and systemd unit. All hosts use the same `quack_token`
loaded from the service-level Ambari configuration.

The service check reads the complete `DUCKDB_SERVER` host list from the Ambari
topology and verifies **every** assigned node. A missing or failing node fails
the whole check. Adding or removing a component host therefore requires the
Ambari service check to cover the new complete topology; existing nodes do not
need a restart merely because the host list changed.

Included:

- one independent persistent DuckDB database file and WAL per assigned host;
- the signed Quack and httpfs extensions and the native HTTP/Quack protocol;
- token authentication for every Quack client connection;
- query-based readiness and identity checks for every assigned node;
- startup SQL generated from Ambari configuration, with an applied identity
  marker used to detect saved-but-not-restarted configuration;
- install, configure, start, stop, status, service check and `VERSION_CHECK`;
- install receipts and protection against taking over an unknown directory.

Not included:

- distributed query, shared tables across nodes, replication, consensus,
  multi-writer access, automatic failover or backup/restore/PITR;
- per-host tokens, per-user accounts, read-only roles or SQL authorization;
- TLS termination, certificates, Kerberos, LDAP or Ranger policies;
- extension management beyond the pinned Quack and httpfs extensions; other
  DuckDB extensions may be installed explicitly by a token holder and are not
  validated or governed here;
- the DuckDB UI extension or a browser console;
- integration with Hive, Iceberg, PostgreSQL, MySQL, S3, HDFS or other external
  catalogs. Those need their own credentials, network paths and acceptance.

Any client with the Quack token has the full SQL surface of every node it can
reach, including reads, writes and DDL. Do not publish port `9494` beyond a
trusted network. The default `listen_host=0.0.0.0` is for a trusted lab
network; set it to `127.0.0.1` for local-only access.

## Ports, Paths And Process

| Item | Default per assigned host |
| --- | --- |
| Quack HTTP port | `9494` (`duckdb-env/quack_port`) |
| Install prefix | `/opt/ambari-mpacks/duckdb/2.0.1` |
| Installed files | `duckdb`, `quack.duckdb_extension`, `httpfs.duckdb_extension`, `.ambari-receipt.json` |
| Generated configuration | `/etc/ambari-duckdb/startup.sql`, `quack.token`, `launcher.py`, `runtime.json` |
| Persistent data | `/var/lib/ambari-duckdb` (`duckdb.duckdb`, WAL, `tmp/`) |
| systemd unit | `ambari-duckdb.service` with a `KillMode=mixed` drop-in |
| Service user/group | `duckdb` |
| Logs | systemd journal (`journalctl -u ambari-duckdb`) |

The installed CLI has no separate server mode outside the DuckDB process: the
pack runs `/usr/bin/python3 /etc/ambari-duckdb/launcher.py`, which starts
`duckdb ... -init startup.sql -serve` with a held-open stdin and forwards the
child output to the journal. The launcher redacts the Quack token from the
child log stream before writing it. Stop sends a graceful signal to the
supervisor and eventually terminates the DuckDB process; it does not delete
the database, WAL or temporary directory.

`data_directory` must be an empty directory or one previously created by this
service (it carries `.ambari-ownership.json`). The package does not adopt an
arbitrary existing data directory. The database file, when present, must be
owned by the `duckdb` user. Stop and definition removal preserve the data on
each host. Since each node has a local database file, nodes do not see each
other's tables unless an external mechanism explicitly shares data.

## Configuration

All editable settings are in `duckdb-env`:

| Property | Default | Notes |
| --- | --- | --- |
| `server_hosts` | empty | Derived comma-separated list of assigned `DUCKDB_SERVER` hosts; do not set manually |
| `listen_host` | `0.0.0.0` | IPv4 address or hostname; `127.0.0.1` is local-only |
| `quack_port` | `9494` | Must be free on every assigned host |
| `database_file` | `duckdb.duckdb` | Plain `.duckdb` file name inside `data_directory` |
| `data_directory` | `/var/lib/ambari-duckdb` | Under `/var/lib`; editable only at install in the UI |
| `threads` | `4` | Applied with `SET threads`; changing requires restart |
| `memory_limit` | `2GB` | `MB`, `GB` or `TB`; applied with `SET memory_limit` |
| `quack_token` | empty | Required, 24-128 characters from `A-Z a-z 0-9 . _ ~ -`; PASSWORD property shared by all nodes |
| `binary_url` | empty | Optional HTTPS mirror of the pinned CLI archive |
| `quack_extension_url` | empty | Optional HTTPS mirror of the pinned Quack extension gzip |
| `httpfs_extension_url` | empty | Optional HTTPS mirror of the pinned httpfs extension gzip |

Ambari stores these values; it does not apply them until Configure/Start runs
on a node. The pack validates the whole configuration before writing the
generated SQL, writes files through temporary files and atomic replacement, and
keeps the old files if validation fails. A service-wide configuration change
must be restarted on every existing node to be considered applied.

`quack_token` is written to `startup.sql`, `quack.token` and the temporary
client init file used by the service check. All of those are mode `0600` below
a mode `0750` service directory. It is never put in observation output, a
command argument, the runtime JSON document or the systemd unit, and the
launcher redacts it from captured child logs. The generated database marker
stores only its SHA-256, not the token.

### Applied Configuration Digest

The pack computes a per-node SHA-256 over the service version, that node's
assigned hostname, listen address, port, data directory, database filename,
temporary directory, thread count, memory limit and the token fingerprint. The
startup SQL writes that digest, the token fingerprint and the software version
into a marker table `ambari_duckdb_runtime.identity` in that node's database
each time its server starts.

The service check recomputes the digest for every assigned host from the
current Ambari configuration and compares it with that host's marker returned
by a remote Quack query. Saving a new configuration without restarting a node
therefore fails with `has saved configuration that has not been applied` for
that node; restarting runs the new startup SQL and the check passes. This is an
integrity signal for the applied configuration, not a cryptographic signature
or an authorization mechanism.

The generated startup SQL is ordinary DuckDB SQL and performs, in order:

1. `.bail on` and `.output /dev/null` (no row output or token echo);
2. `LOAD` of the pinned `httpfs` and `quack` extensions;
3. `.serve_command` with `quack_serve(... allow_other_hostname=true,
   disable_ssl=true, token=...)`;
4. `SET threads`, `SET memory_limit` and `SET temp_directory`;
5. creation/replacement of the per-node runtime identity table;
6. `-serve` starts the Quack server and the launcher holds stdin open.

There is no editable native properties file in this release. DuckDB's server
settings are applied as SQL statements; exposing arbitrary SQL through an
Ambari content editor would defeat the managed settings and the applied
configuration check.

## Service Check

The service check runs on an assigned `DUCKDB_SERVER` host selected by Ambari.
It:

1. resolves the complete assigned host list from Ambari
   `clusterHostInfo/duckdb_server_hosts` (the `server_hosts` property must
   match that list);
2. rejects a check running on a host that is not in the assigned list;
3. verifies the installed receipt and files on the check host;
4. for **each** assigned host, fetches `http://<host>:<port>/`, requires the
   DuckDB Quack root banner, launches the local DuckDB CLI as a Quack client
   with the protected token in a temporary init file, and executes
   `quack_query(...)`;
5. validates the returned version, thread count, marker row count, applied
   configuration digest, token fingerprint, software version, hostname, port
   and listen address for that host;
6. fails with the offending host and a specific error if any endpoint is
   unreachable, authentication/protocol fails, a marker is missing, or any
   node's saved configuration has not been applied.

All assigned hosts have the component and therefore the local CLI. If Ambari
schedules the service-level check on a cluster host without a
`DUCKDB_SERVER`, the check fails explicitly; do not treat that as a passing
cluster check. The check does not merely inspect a PID, listen port or log
line, and it does not silently verify only the local node.

The check performs read-only queries. A separate data acceptance can create
and drop per-node tables to verify writes, reads and data retention without
altering the package's production service-check semantics.

## Lifecycle And Safety

| Action | Behavior |
| --- | --- |
| `install` | Verifies platform, downloads and SHA-verifies the CLI and both extensions, extracts only the expected members, writes an immutable install receipt, loads both extensions once and reports the binary version |
| `configure` | Validates all basic settings and that the local host belongs to `server_hosts`, requires the install receipt, creates/owns the data and config directories, rejects unknown non-empty directories, checks the database file owner, atomically writes the startup SQL/token/launcher/runtime document, writes the systemd unit and reloads systemd |
| `start` | Checks the port only when the unit is not already active, retrying the bind check for up to 30 seconds across a stop/start transition, starts the unit, then waits up to 90 seconds for the HTTP banner and a matching local identity query; stops the unit again if a newly started service cannot prove readiness |
| `stop` | Stops the unit through systemd and preserves data and configuration |
| `status` | Requires the systemd unit to be active |
| `VERSION_CHECK` | Verifies the install receipt, the reported DuckDB version and a real `LOAD` of both pinned extensions |
| `service_check` | Runs the all-assigned-hosts endpoint/native-query identity check described above |

Common failure paths return structured `ConfigurationError` messages where
possible: missing installation, non-empty foreign directory, database file
owned by another user, invalid token, invalid memory/thread values, port
conflict, unreachable Quack endpoint, failed authentication, missing marker or
unapplied configuration. A failed start does not silently claim success.
Stopping or removing a node's definition does not delete its database files.

## Build And Test

From `plugins/ambari-mpacks`:

```sh
python3 -m unittest tests.test_duckdb -v
ambari-mpack --json validate mpacks/duckdb
ambari-mpack --json build --packs duckdb --repository . \
  --output dist-duckdb --bundle duckdb
```

The test suite covers manifest/source metadata, shared-file digests, platform
gating, install receipt verification, SQL render and validation, token
redaction, HTTP/Quack readiness, multi-host topology parsing, all-host service
check behavior, per-host applied digests, port checks and start semantics.
Live multi-node behavior additionally needs a Rocky Linux 8 x86_64 target and
an authorized Ambari deployment.

## Security And License

The pack is Apache-2.0. DuckDB is MIT-licensed; see `NOTICE`. The install
downloads upstream binaries but does not bundle them in this source tree.

No secret is written into this README, tests, shared code, observation output,
command arguments or systemd unit. The token lives in Ambari's PASSWORD
configuration and protected `0600` files. The database instances use a shared
bearer token; this is not multi-tenant isolation and must not be exposed to
untrusted networks.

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

# Apache StreamPark 2.1.7 Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a `STREAMPARK` service to a compatible
REDOOP 9.2.0 cluster on Rocky Linux 8 x86_64. It installs the official Apache
StreamPark 2.1.7 Scala 2.12 console distribution, renders the native
`config.yaml`, and manages each console with systemd.

The `STREAMPARK_SERVER` component has cardinality `1+`:

- **One server** may use the embedded H2 database and a local workspace.
- **Two or more servers** must share an external MySQL-compatible metadata
  database and a shared workspace visible to every server. The plugin creates
  the schema and seed data for an empty database, but the operator must
  pre-create the database, user and grants. The lab deployment uses TiDB 8.5.0
  in MySQL protocol mode and a JuiceFS workspace.

The first release manages the console and its metadata only. It does not
install Flink, register a Flink cluster, create projects or jobs, configure
Hadoop/YARN access, deploy a MySQL/PostgreSQL server, or provide PostgreSQL
metadata support. Those remain operator steps or later work.

## Important Upstream Limitation

Apache StreamPark 2.1.7 is **not an HA control plane**. The upstream project's
HA design (SPIP-1) was not part of this release. This package can start more
than one console against shared metadata and a shared workspace and can check
every console, but it does not implement leader election, automatic failover,
a stable VIP, or a guarantee that background watchers do not overlap. A
multi-server deployment is therefore a lab multi-node deployment, not an
upstream-supported HA certification. Do not treat it as a replacement for the
upstream HA work.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `streampark` version `1.1.0.1` |
| Extension / service definition | `STREAMPARK/1.0`; service definition version 1.0 |
| Service / component | `STREAMPARK` / `STREAMPARK_SERVER`, cardinality `1+` |
| Software | Apache StreamPark `2.1.7` (Scala 2.12 binary release) |
| Software license | Apache-2.0; the installed `LICENSE` and `NOTICE` are retained |
| Binary source | `apache-streampark_2.12-2.1.7-bin.tar.gz` from the Apache archive |
| Runtime platform | Rocky Linux 8, x86_64, systemd |
| JDK | JDK 17 (`java-17-openjdk-headless`) |
| Single-server database | Embedded H2 under `/var/lib/ambari-streampark/h2-data` |
| Multi-server database | External MySQL-compatible database, database name `streampark` |
| Initial target | REDOOP/9.2.0; other stack versions are not validated by this pack |

The StreamPark archive is verified against SHA-512
`29757587579b40a29b5f96c4f59be39e18075fc096f494071ec4e7a9b61b4864c346bdae4a59951374b0238a1a7c77139cc4e0fc1e3ab709de45c823e03088be`.
The exact value is also in `source.json`.

The official binary archive does not contain a MySQL JDBC driver. When
`db_mode=mysql`, this package downloads **MySQL Connector/J 8.0.33** from
Maven Central, verifies SHA-256
`e2a3b2fc726a1ac64e998585db86b30fa8bf3f706195b78bb77c5f99bf877bd9`,
installs it under the StreamPark `lib` directory, and installs its GPLv2 +
Universal FOSS Exception license text. The driver is a separately licensed
runtime dependency, not Apache-2.0 code. An HTTPS mirror may be configured with
`mysql_driver_url`; the same SHA-256 is always enforced.

## Ports, Paths And Lifecycle

| Item | Default |
| --- | --- |
| Console/API port | `10010` (`streampark-env/server_port`), same on every server |
| Install prefix | `/opt/ambari-mpacks/streampark/2.1.7` |
| Native configuration | `/opt/ambari-mpacks/streampark/2.1.7/conf/config.yaml` |
| Protected runtime state | `/etc/ambari-streampark/` |
| H2 metadata directory | `/var/lib/ambari-streampark/h2-data` (single server only) |
| Default local workspace | `/var/lib/ambari-streampark/workspace` |
| systemd unit | `ambari-streampark.service` |
| Service user | `streampark` |

For multiple servers, configure `workspace_directory` to a shared filesystem
mount, for example `/mnt/juicefs/streampark/workspace`. The directory must
already exist and be writable by the `streampark` user on every server. The
`streampark` service user must also have the **same UID and GID** on every
server: StreamPark creates subdirectories such as `client` and `shims` with
owner-only permissions, and a different UID on another host cannot remove or
update them. Ambari may assign different UIDs on separate hosts, so align the
users and groups before starting a multi-server deployment. The start action
records the local UID/GID in each shared node marker and refuses to continue
when an existing marker has a different UID/GID. The plugin deliberately does
not create or chown a shared directory. The lab mount is world-writable with
the sticky bit for this multi-user container topology; that is a lab permission
choice, not a production security recommendation.

The lifecycle implements `install`, `configure`, `start`, `stop`, `status`,
`service_check` and `VERSION_CHECK`. The install step downloads, verifies and
extracts the pinned archive and installs the MySQL driver when required.
Configuration and start steps write the protected runtime document, install a
root-owned launcher and systemd unit, and run the JVM directly under systemd.

For a multi-server service, start actions are serialized with a lock directory
in the shared workspace. This avoids simultaneous workspace initialization and
admin-password bootstrap by several consoles. The database schema/seed is
created only when `t_user` is absent. The service check requires a node marker
from every assigned server in the shared workspace, so a local-only workspace
cannot pass the multi-server check.

Install, start and configuration changes are idempotent. Stop and definition
removal do not delete the H2/workspace data. An active service with matching
configuration and a healthy API is not restarted by a repeated start.

## Configuration

`streampark-env` is the only configuration type in this release.

| Property | Purpose |
| --- | --- |
| `server_hosts` | Comma-separated assigned `STREAMPARK_SERVER` hosts; leave empty, derived from Ambari topology |
| `server_port` | Console/API port, default 10010, same on every server |
| `data_directory` | Persistent local data root under `/var/lib`, default `/var/lib/ambari-streampark` |
| `workspace_directory` | Local or shared workspace; multi-server requires shared storage, default `/var/lib/ambari-streampark/workspace` |
| `db_mode` | `h2` (single server) or `mysql` (external MySQL-compatible metadata) |
| `db_host` / `db_port` | External metadata database endpoint when `db_mode=mysql` |
| `db_name` | External database name; this release requires `streampark` because the pinned SQL scripts use it |
| `db_user` / `db_password` | External database role credentials; the role and database must be pre-created |
| `jvm_min_mb` / `jvm_max_mb` | Console heap, default 512/1024 MiB |
| `java_home` | Optional JDK 17 home under `/usr/lib/jvm`; empty discovers JDK 17 |
| `source_url` | Optional HTTPS mirror of the pinned StreamPark archive |
| `mysql_driver_url` | Optional HTTPS mirror of MySQL Connector/J 8.0.33; the same SHA-256 is enforced |
| `admin_password` | Required protected password for the `admin` console user, 8–256 characters |

`admin_password` is an Ambari `PASSWORD` property and is never written to
`config.yaml`, `runtime.json`, logs, observations or a bundle. The upstream
2.1.7 distribution creates the `admin` user with the well-known default
`streampark` password. On first start the service signs in with that upstream
default and changes the password to the configured value; later starts
reconcile it, and the service check signs in with the configured value. The
implementation retries the configured credential after a concurrent change so
two servers starting at once do not leave the password mismatched.

`db_password` is an Ambari `PASSWORD` property. It is written only to the
protected native `config.yaml` because the JVM must read it; it is not written
to `runtime.json`, observations, logs or the bundle. The configuration digest
contains a one-way database-password fingerprint so a saved but unapplied
password change is detectable.

The embedded H2 web console is enabled by the upstream 2.1.7 code when H2 is
selected. This package disables `/h2-console` by setting
`spring.h2.console.enabled=false` in `SPRING_APPLICATION_JSON` for the service
process. Do not rely on that console for administration.

Saving configuration does not load it into a running JVM. The launcher writes
a digest marker when the JVM starts. The service check compares the saved
runtime document, the current `config.yaml` digest, the process-start marker,
the Ambari configuration and, for multiple servers, every shared node marker.
"Saved but not restarted" and manual edits are reported as configuration
failures.

## Service Check

The check resolves all assigned `STREAMPARK_SERVER` hosts. For each server it
verifies:

- the console UI is served on that host and its build is 2.1.7;
- the `admin` user can sign in with the configured Ambari password;
- on the local check host, if it is assigned, the archive receipt, saved
  runtime digest, native `config.yaml` digest, process-start marker, MySQL
  driver digest and active systemd unit all agree;
- for a multi-server service, the shared workspace contains a matching marker
  from every assigned server.

The check does not verify Flink clusters, jobs, Hadoop connectivity, user-created
metadata or browser interaction. The lab check is REST/CLI based; browser UI
acceptance is recorded separately in the repository acceptance document.

## Limits And Operational Notes

- The console binds to all interfaces on `server_port`; expose it only on
  trusted networks. This release provides HTTP, not TLS.
- Multiple servers share metadata and a workspace but are not a supported
  upstream HA deployment. No leader election, automatic failover or stable VIP
  is provided, and background watchers may overlap.
- Shared-workspace multi-server deployments require the same `streampark`
  UID/GID on every server. The plugin checks this through shared node markers
  and fails with a diagnostic when it is violated; it does not silently change
  system users.
- The database must be an external MySQL-compatible server with database
  `streampark` and a role that can create/drop tables, insert seed rows and
  run the pinned SQL scripts. The plugin does not create the database or role.
- `db_mode=mysql` requires a downloaded MySQL Connector/J with its own license;
  `db_mode=h2` avoids that dependency but cannot support multiple servers.
- The service is one console per host. Multiple consoles on one host and
  PostgreSQL metadata are out of scope for this release.
- The default `config.yaml` does not configure LDAP/SSO, Kerberos, HDFS, YARN
  or a remote Flink installation. Use StreamPark's UI for optional integrations;
  those changes are stored in metadata but are not represented in Ambari config.
- The `temp` and `logs` directories under the install prefix are owned by the
  service user; the rest of the distribution is read-only to that user.
- A new management-pack version must be published for package changes already
  imported or distributed; do not overwrite an imported release.

See `docs/streampark-acceptance.md` in the repository for the exact validation
and live status of this release.

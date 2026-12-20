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

# Apache Seata 2.5.0 Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a `SEATA` service to a compatible REDOOP 9.2.0
cluster on Rocky Linux 8 x86_64. It installs and manages one Apache Seata
(Incubating) 2.5.0 TC server (`seata-server`), using the file registry, file
config and file store. It is a single-node, laboratory service definition; it
does not manage the separate Seata console/naming server, Raft, or a cluster.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `seata` version `1.0.0.2` |
| Extension / service definition | `SEATA/1.0`; service definition version 1.0 |
| Service / component | `SEATA` / `SEATA_SERVER` |
| Software | Apache Seata (Incubating) `2.5.0` |
| Software license | Apache-2.0; the installed `seata-server/LICENSE` and `seata-server/NOTICE` are retained |
| Binary source | `apache-seata-2.5.0-incubating-bin.tar.gz` from the Apache archive |
| Check client | Official `org.apache.seata:seata-all:2.5.0` from Maven Central |
| Runtime platform | Rocky Linux 8, x86_64, systemd |
| JDK | JDK 17 (`java-17-openjdk-headless`); no JDK 25 requirement is copied from 2.6 |
| Initial target | REDOOP/9.2.0; other stack versions are not validated by this pack |
| Topology | one `SEATA_SERVER`; file store has no HA and no multi-node support |

### Version note

Management pack `1.0.0.2` fixes the protected launcher path validation
for the default `/var/log/seata` directory. `1.0.0.0` was imported during
lab acceptance but could not start with the default log path; do not reuse
or overwrite that imported release.

The server archive is verified against SHA-512
`44052638019e19dc7cf530a83ffdb0284972db5a69d1224c9ba4bc77fde4545f330545f414278977e5d8390b289c106401d29631d43576d1665cf7df94f52ac7`.
The official check client is verified against SHA-512
`336bdada2395ef4267d18b7fcc609862e474178db6f93163851e094a2b054cf486b1bcfd4200fdf4a63452eb53472a1c54e26936abae96ad1c99ba2d93ad68dd`.
The exact values are also held in `source.json` and the service runtime.

### JDK requirement

The 2.5.0 binary archive's `seata-server/Dockerfile` is based on Temurin 8,
and the v2.5.0 Maven build declares `2.5.0.jdk17` and `2.5.0.jdk21` image
tags. This package therefore selects JDK 17 and declares
`java-17-openjdk-headless` in `osSpecifics`. The later 2.6 "JDK 25" statement
for the naming server is not applied to this server-only package. The check
client is run in Java source-file mode, so the selected JDK must include the
`jdk.compiler` module; the Rocky Linux 8 headless package does.

## Ports And Components

| Port | Use |
| --- | --- |
| `8091` | seata-server RPC and Netty HTTP port; 2.5.0 unifies the legacy `8091` and `7091` roles. This is the managed port. |
| `9898` | Prometheus exporter only if `seata.metrics.enabled` is turned on; the default content disables metrics. |
| `8081` | Console and naming server, which are separate from `seata-server` since 2.4 and are not managed by this pack. |

The package does not declare a console or a naming-server component and does
not provide a quicklink. The service check does not depend on a console URL or
on the server's optional HTTP `/health` response. It uses the official Seata
TM client instead.

## Install

`INSTALL` verifies the pinned Apache Seata archive, extracts it to
`/opt/ambari-mpacks/seata/2.5.0`, and downloads and verifies the pinned
`seata-all-2.5.0.jar` check client to
`/opt/ambari-mpacks/seata/2.5.0/check/seata-all-2.5.0.jar`. The archive
contains both `seata-server/` and `seata-namingserver/` directories; only
`seata-server/` is configured, launched, checked or supervised.

The archive cache is `/var/cache/ambari-mpacks/seata-2.5.0.tar.gz` and the
check-client cache is `/var/cache/ambari-mpacks/seata-all-2.5.0.jar`. For an
offline rollout, pre-seed those files with the same bytes; every install and
retry still verifies their SHA-512 values. The optional `source_url` and
`check_source_url` settings must use HTTPS and point at mirrors of the same
artifacts. No ambiguous local Seata installation or data directory is adopted.

`INSTALL` requires a usable JDK 17. The service user `seata` is created by the
mpack service framework with home `/var/lib/seata` and shell `/sbin/nologin`.

## Configuration

Basic settings live in `seata-env`:

| Property | Purpose |
| --- | --- |
| `server_host` | Derived from the assigned `SEATA_SERVER` host; leave empty |
| `server_port` | RPC and HTTP port, default 8091 |
| `data_directory` | Persistent data directory, default `/var/lib/seata/data` |
| `log_directory` | Server log directory, default `/var/log/seata` |
| `server_node` | Numeric node ID passed to seata-server as `-n`, default 1 |
| `heap_size` | JVM `-Xms`/`-Xmx` size, default `2048m` |
| `java_home` | Optional JDK 17 home under `/usr/lib/jvm`; empty discovers JDK 17 |
| `source_url` | Optional HTTPS mirror of the Seata bin archive |
| `check_source_url` | Optional HTTPS mirror of the official check-client jar |

`seata-application` is a full content editor for the native seata-server
`application.yml`. The initial content is based on the 2.5.0
`conf/application.yml` and selected `conf/application.example.yml` settings,
with metrics disabled. The following values are managed from Basic Settings
and are added to or checked against the saved file:

`server.port`, `spring.main.web-application-type=none`, `logging.config`,
`logging.file.path`, `seata.config.type=file`, `seata.registry.type=file`,
`seata.store.mode=file`, `seata.store.session.mode=file`,
`seata.store.lock.mode=file`, `seata.store.file.dir` and
`seata.server.service-port`.

If content sets one of these keys to a different value, configure fails
before replacing the old file. Empty content, invalid YAML, duplicate or
ambiguous keys, unresolved `{{...}}` placeholders and unimplemented
registry/config/store providers (Nacos, Eureka, Redis, ZooKeeper, Consul,
Etcd3, Sofa, DB, Raft, naming-server registry, console/security secrets) are
rejected. Credentials are not part of the first release because only the
unauthenticated file mode is implemented; the server has no console account
or `seata.security.secretKey` in this mode. Do not add registry/database
credentials to this file.

Saving configuration does not load it into a running JVM. The launcher writes
a digest marker at process start. A service check compares both
`runtime.json` and `application.yml` with the saved Ambari configuration and
with the digest marker, so "saved but not restarted" is reported as a
configuration failure.

## Paths And Lifecycle

| Path | Purpose |
| --- | --- |
| `/opt/ambari-mpacks/seata/2.5.0` | Verified archive; `seata-server/` is the managed distribution |
| `/opt/ambari-mpacks/seata/2.5.0/check/seata-all-2.5.0.jar` | Verified official TM check client |
| `/etc/seata/ambari/runtime.json` | Protected runtime paths, JDK, port, node and heap; mode 0600 |
| `/etc/seata/ambari/application.yml` | Native saved application.yml; mode 0600 |
| `/etc/seata/ambari/launcher.py` | Protected systemd launcher |
| `/etc/seata/ambari/started.json` | Digests written at process start |
| `/etc/systemd/system/ambari-seata.service` | systemd service |
| `/var/lib/seata/data/sessionStore` | File transaction store |
| `/var/log/seata` | Server logs |

The lifecycle implements `install`, `configure`, `start`, `stop`, `status`,
`service_check` and `VERSION_CHECK`. systemd runs a Python launcher as the
`seata` user. The launcher validates the protected runtime document and
executes the JDK directly, so systemd supervises the Java process. It writes
the digest marker before replacing itself with Java. `start` avoids a restart
when the service is active, its saved configuration is loaded and port 8091 is
reachable; it stops and restarts when saved configuration is pending. `stop`
and removal never delete the file store or data directory.

## Service Check

The check first resolves the assigned `SEATA_SERVER` host from Ambari
topology and requires the operation to execute on that host. It then verifies:

- the pinned archive, installed version `2.5.0` (server jar manifest) and the
  pinned official check client;
- saved `runtime.json` and `application.yml` match the current Ambari
  configuration, and the start marker matches both files;
- the `ambari-seata.service` unit is active on the assigned host;
- the file-store directory is owned and writable by `seata`;
- port 8091 is reachable on the assigned host; and
- the official `org.apache.seata:seata-all:2.5.0` TM client connects to the
  configured file grouplist, begins a branchless global transaction and rolls
  it back. The check does not open or change a business database.

The file registry is static (`service.default.grouplist`); there is no external
registry to query. Registry resolution is demonstrated by the TM client's
successful connection. A stopped unit, unreachable port, stale configuration,
missing store directory or failed protocol probe produces a structured
failure with the assigned host and failing stage. Credentials are never
printed; none are stored by this file-mode release.

## Security And Known Limits

2.5.0 `seata-server` is single-node in this pack. `store.mode=file` does not
provide HA or shared state, and 8091 has no built-in server-side user
authentication in this mode. Run it only on a trusted laboratory network and
restrict 8091 at the network boundary. The console/naming server, Raft,
database/Redis stores, external registries and multi-node deployment are not
implemented or validated; `configure` rejects those modes instead of creating
placeholder configuration.

The package changes no Ambari core files and no other service. Only Rocky
Linux 8 x86_64 with systemd is selected for validation. Live import, enable,
cluster install and check acceptance have not been executed in this
implementation branch; see [docs/seata-acceptance.md](../../docs/seata-acceptance.md).

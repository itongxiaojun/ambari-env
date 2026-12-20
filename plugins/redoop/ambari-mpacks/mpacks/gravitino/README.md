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

# Apache Gravitino 1.3.0 Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a `GRAVITINO` service to a compatible
REDOOP 9.2.0 cluster on Rocky Linux 8 x86_64. It installs and manages one Apache
Gravitino 1.3.0 metadata lake server (`GRAVITINO_SERVER`), including the
native web UI and REST API.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `gravitino` version `1.0.0.5` |
| Extension / service definition | `GRAVITINO/1.0`; service definition version 1.0 |
| Service / component | `GRAVITINO` / `GRAVITINO_SERVER` |
| Software | Apache Gravitino `1.3.0` |
| Software license | Apache-2.0; the installed distribution LICENSE and NOTICE are retained |
| Binary source | `gravitino-1.3.0-bin.tar.gz` from the official Apache Gravitino GitHub release |
| Archive SHA-512 | `96f53b7dbbc95a80e29d6878be145f8de6d76c84f037f00668d24074a932f1e7bafcf9d147733743de38359b1da2af32e5ed259b1819b5c0f6bde8164cd9fe6e` |
| Runtime platform | Rocky Linux 8, x86_64, systemd |
| JDK | JDK 17 (`java-17-openjdk-headless`) |
| Initial target | REDOOP/9.2.0; other stack versions are not validated by this pack |
| Topology | one `GRAVITINO_SERVER`; no HA and no multi-server support |

The archive digest is also held in `source.json` and in
`package/scripts/runtime.py`. It was read from the official release
`gravitino-1.3.0-bin.tar.gz.sha512` asset, not computed from a local copy.

## Components And Ports

| Port | Use |
| --- | --- |
| `8090` | Gravitino HTTP REST API and web UI. This is the managed port. |
| `9001` | Iceberg REST auxiliary service; disabled by this pack (`gravitino.auxService.names` is empty). |
| `9101` | Lance REST auxiliary service; disabled by this pack. |

The pack exposes one component, `GRAVITINO_SERVER`, with cardinality 1.
There is no separate Iceberg REST or Lance REST component.

## Metadata Store

The default is the embedded H2 entity store under
`/var/lib/gravitino/data/jdbc`. It is persistent across restarts and package
upgrades, and it is not deleted by STOP or by removing the service
definition. H2 is suitable for a laboratory or single-node deployment;
upstream does not guarantee production-grade data consistency and
durability for H2.

An external MySQL-compatible or PostgreSQL store can be selected with
`jdbc_url`, `jdbc_driver`, `jdbc_user`, `jdbc_password`, `jdbc_driver_url`
and `jdbc_driver_sha512`. The database, user and schema must be initialized
outside this package, and the operator must supply the JDBC driver jar at a
pinned HTTPS URL and SHA-512. This package does not run the Gravitino DDL
scripts automatically.

## Install

`INSTALL` verifies the pinned Gravitino archive, extracts it to
`/opt/ambari-mpacks/gravitino/1.3.0`, records a receipt with the verified
file digests, and installs JDK 17 from `osSpecifics`. `CONFIGURE` creates
`/etc/gravitino/ambari`, writes the native `gravitino.conf` and
`gravitino-env.sh`, installs the protected launcher, and creates the
`ambari-gravitino.service` systemd unit.

The service runs as the `gravitino` account. Data is under
`/var/lib/gravitino`; logs are under `/var/log/gravitino`.

## Configuration

- `gravitino-env`: listener host/port, data and log directories, JVM heap and
  metaspace, optional JDK path, optional external JDBC settings, optional
  archive mirror.
- `gravitino-conf`: the complete native Java-properties file. Basic Settings
  owns `gravitino.server.webserver.host`, `gravitino.server.webserver.httpPort`,
  the entity-store and JDBC keys, `storagePath`, `auxService.names` and
  `authorization.enable`.

Authentication and authorization are not implemented in this first release.
The pack starts Gravitino in its default unauthenticated mode; do not expose
the port to an untrusted network. Gravitino's OAuth authenticator and
authorization plugin are a documented follow-up.

## Monitoring Agents

The Gravitino server can attach two independent Java agents. Their settings
are exposed as `gravitino-env` fields in Ambari's Basic Settings, and the
service definition renders them into `/etc/gravitino/ambari/gravitino-env.sh`
at configure time. No systemd drop-in or manual JVM-option edit is required.

| Agent | Validated release | Default agent jar | Default collector |
| --- | --- | --- | --- |
| Pinpoint Java Agent | 4.0.1 | `/opt/pinpoint-agent/4.0.1/pinpoint-bootstrap-4.0.1.jar` | `node1.ambari-cluster.local`: 9991 agent/metadata, 9992 stat, 9993 span |
| SkyWalking Java Agent | 9.8.0 | `/opt/skywalking-agent/9.8.0/skywalking-agent.jar` | `node1.ambari-cluster.local:11800` |

The Pinpoint properties are `pinpoint_enabled`, `pinpoint_agent_jar`,
`pinpoint_service_name`, `pinpoint_application_name`, `pinpoint_agent_id`,
`pinpoint_collector_host`, `pinpoint_agent_port`, `pinpoint_metadata_port`,
`pinpoint_stat_port`, `pinpoint_span_port` and `pinpoint_profile`. The
SkyWalking properties are `skywalking_enabled`, `skywalking_agent_jar`,
`skywalking_service_name`, `skywalking_collector_backend_services`,
`skywalking_instance_name` and `skywalking_namespace`. Both `*_enabled` flags
default to `true`; an empty agent id or instance name derives the node short
hostname plus `-gravitino`, and an empty namespace means no explicit namespace.
The SkyWalking backend value may be a comma-separated list of `host:port`
gRPC endpoints.

The rendered `GRAVITINO_DEBUG_OPTS` contains the enabled Pinpoint options and
the SkyWalking `-javaagent` option. SkyWalking's service, instance, namespace,
backend and logging settings are exported as `SW_AGENT_*` and `SW_LOGGING_DIR`
variables. The SkyWalking agent writes below
`<log_directory>/skywalking-agent`; the directory is created by `CONFIGURE`
when SkyWalking is enabled. The package validates enabled agent jar paths;
`CONFIGURE` (and the other validating actions) fail with a clear message when
a required jar is missing.

The agent distributions and their plugins are host prerequisites and are not
downloaded or upgraded by this pack. Install them under the configured paths
and make them readable by the `gravitino` account. The legacy host-level
Pinpoint drop-in at
`/etc/systemd/system/ambari-gravitino.service.d/pinpoint.conf` is superseded
by these properties and must be removed when adopting 1.0.0.5 so that Ambari
configuration remains the single source of truth.

## Verification

Static validation, unit tests, packaging and a live Ambari acceptance are
required before calling this pack validated. `source.json` currently records
`IMPLEMENTED_PENDING_ACCEPTANCE`. The live monitoring acceptance is
[`docs/gravitino-monitoring-acceptance.md`](../../docs/gravitino-monitoring-acceptance.md)
and the configuration guide is
[`docs/gravitino-monitoring-install.md`](../../docs/gravitino-monitoring-install.md).
The baseline service acceptance remains `docs/gravitino-acceptance.md`.
The 1.0.0.5 live acceptance verified SkyWalking end to end and records that
Pinpoint end-to-end verification remains blocked by a pre-existing HDFS/HBase
outage.

## Limitations

- Single server only; no HA, load balancing or shared external store
  acceptance.
- JDK 17 only.
- No TLS, authentication, authorization or Kerberos.
- No Iceberg REST, Lance REST, lineage store or catalog-specific tuning in
  this release.
- External JDBC schema initialization is the operator's responsibility.
- Browser UI acceptance must be recorded separately from REST/CLI acceptance.
- The Pinpoint and SkyWalking agent distributions are external host
  prerequisites; this pack configures their paths and JVM options but does not
  install or upgrade either agent.

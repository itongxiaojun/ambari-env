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

# Presto 0.300 Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a `PRESTO` service to a compatible REDOOP 9.2.0
cluster on Rocky Linux 8 x86_64. It installs the official Presto 0.300 server
distribution and runs one coordinator plus optional workers under systemd.

The reference `redoop-services` `dataops` branch contains an older legacy
`PRESTO` service definition for Presto 0.303 with `init.d`, placeholder
`assets.example.com` downloads, a required Hadoop Hive environment, and Ranger
plugins. This pack does not copy that definition or its unsafe patterns. It
uses the Ambari 3.1.0 service-store conventions of the current repository and
implements a small, verifiable first release.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `presto` version `1.0.0.3` (`mpacks/presto`) |
| Extension / definition | `PRESTO/1.0`; service definition version `1.0` |
| Service / components | `PRESTO`; `PRESTO_COORDINATOR` cardinality `1`, `PRESTO_WORKER` cardinality `0+` |
| Software | Presto 0.300 (PrestoDB, Apache-2.0), upstream tag `0.300`, commit `01f660ffe6a984fe9e3be5fb75c32ede03e10c8b` |
| Binary source | `presto-server-0.300.tar.gz` from Maven Central, 686,448,511 bytes |
| SHA-512 | `b440ad7e47875402ff8e6e86b9e0943abd0a0a4e1baf3b7c5631fbeb8f57ec2521ee964417c2230325c1c719454ebcf92c84f77b07f12db79766a52c7c692195` |
| Runtime version reported by Presto | `0.300-01f660f` (exact value checked by the service check) |
| Platform | Rocky Linux 8 x86_64, systemd |
| JDK | Java 17; auto-discovered under `/usr/lib/jvm` or set explicitly through `java_home`; other major versions are rejected |
| Initial target | REDOOP/9.2.0; other stack versions are not validated by this pack |

1.0.0.3 is the final accepted release. 1.0.0.0 was imported and started during
development to expose a worker-discovery issue: the applied-configuration digest
was role-specific, so workers did not share the coordinator `node.environment`.
1.0.0.1 made the digest cluster-wide and added a runtime node-registry
membership check, but the coordinator still did not enable the embedded
discovery server, so workers announced against `/v1/announcement` and received
HTTP 404. 1.0.0.2 added `discovery-server.enabled=true` to the coordinator but
also wrote the property to workers, where Presto does not bind it and fails
startup with an unused-property error. 1.0.0.3 sets `discovery-server.enabled`
only on the coordinator and explicitly rejects it in worker configuration,
while keeping the cluster-wide digest and membership check. Earlier releases
are superseded and must not be published as the final artifact.

The archive is verified against the pinned SHA-512 before extraction. The
installer uses the official HTTPS URL by default or an operator-populated
`/var/cache/ambari-mpacks/presto-0.300.tar.gz` cache; `binary_url` may point to
an HTTPS mirror carrying the same archive. The shared downloader rejects
plaintext HTTP URLs.

## Topology

`PRESTO_COORDINATOR` must be assigned to exactly one host. `PRESTO_WORKER` is
optional and may be assigned to zero or more other hosts. A worker cannot be on
the coordinator host. With no workers, the coordinator can execute queries
because `node-scheduler.include-coordinator=true` is the default in
`presto-config`. All nodes must use the same HTTP port, environment and
configuration properties.

The pack declares no required Ambari services. It does not require Hive,
Ranger, ZooKeeper or a shared filesystem. Hive, Iceberg and other connectors
are outside this release; adding a catalog JSON entry alone does not install or
validate a third-party connector or its Kerberos/TLS dependencies.

## Ports, Paths And Process

| Item | Default |
| --- | --- |
| Presto HTTP port | `8089` (`presto-env/http_port`) on every node |
| Install prefix | `/opt/ambari-mpacks/presto/0.300`, verified receipt `.ambari-receipt.json` |
| Native configuration | `/etc/presto/ambari` (`config.properties`, `jvm.config`, `log.properties`, `node.properties`, `catalog/`) |
| Persistent data and node identity | `/var/lib/presto` (`node-id` is preserved across restarts and updates) |
| Temporary/spill storage | `/var/lib/presto/tmp`, passed to the JVM as `-Djava.io.tmpdir` |
| Logs | `/var/log/presto` and `/var/lib/presto/var/log` (launcher/Presto logs) |
| systemd unit | `ambari-presto.service` |
| Service user/group | `presto` |

`java.io.tmpdir` is deliberately moved below the data directory. Presto 0.300
places spill/temp storage under `${java.io.tmpdir}/presto/temp_storage`; the
default `/tmp/presto` can be left owned by another user and make the service
fail to start. The pack creates `/var/lib/presto/tmp` owned by `presto` and
rejects an attempt to override `-Djava.io.tmpdir` in `presto-jvm`.

## Configuration

`presto-env` contains the basic settings:

| Property | Default | Notes |
| --- | --- | --- |
| `coordinator_host` | empty | Derived from the assigned `PRESTO_COORDINATOR`; do not set manually |
| `worker_hosts` | empty | Derived from assigned `PRESTO_WORKER` hosts; empty means coordinator-only |
| `http_port` | `8089` | Must be free on every assigned host; keep on a trusted network |
| `java_home` | empty | Optional Java 17 home under `/usr/lib/jvm`; empty discovers the installed Java 17 runtime |
| `heap_size` | `2G` | JVM `-Xmx`; minimum `2G` |
| `node_environment` | `production` | Stable environment label; the running value also carries an applied-configuration digest suffix |
| `binary_url` | empty | Optional HTTPS mirror of the pinned archive; SHA-512 must match |

Native content editors:

- `presto-catalogs/content`: JSON object mapping catalog names to property
  maps. The `tpch` catalog with `connector.name=tpch` is required by the service
  check. Duplicate keys, invalid catalog names, non-string values, missing
  `connector.name` and unknown managed placeholders fail validation.
- `presto-config/content`: complete `config.properties`. The pack owns
  `coordinator`, `http-server.http.port` and `discovery.uri`; the coordinator
  also receives `discovery-server.enabled=true`, while workers reject that
  property; it rejects
  `http-server.authentication.*`, `http-server.https.*` and
  `internal-communication.*`. Defaults include `query.max-memory`,
  `query.max-memory-per-node`, `query.max-history`, `query.max-length`,
  `query.max-stage-count`, `query.max-run-time`, `task.concurrency` and
  `node-scheduler.include-coordinator=true`.
- `presto-jvm/content`: one JVM option per line. Heap (`-Xmx`) and
  `-Djava.io.tmpdir` are managed. The default includes
  `-Djdk.attach.allowAttachSelf=true`, which Presto 0.300 needs on Java 17.
- `presto-log/content`: `log.properties`; default `com.facebook.presto=INFO`.
- `presto-node/content`: `node.properties`; default
  `node.internal-address-source=IP`. `node.environment`, `node.id` and
  `node.data-dir` are managed by the pack and rejected if written in this
  editor.

Ambari stores saved configuration; it is not active until Configure/Start
runs. The pack renders all native files before writing, writes through
temporary files and atomic replacement, preserves the previous files on
validation failure, and records the managed catalog inventory so removed
catalogs are cleaned up on the next configure. Unmanaged catalog files are
rejected rather than deleted.

### Applied Configuration Digest

`node.environment` is written as
`<node_environment>_<first-16-hex-of-configuration-sha256>`. Presto discovery
requires every coordinator and worker to share the same `node.environment`, so
the digest is cluster-wide and role-independent: it covers the service
version, coordinator and worker assignments, HTTP port, environment,
configured `java_home`, heap size, and the rendered contents of both the
coordinator and worker variants of `config.properties`, `jvm.config`,
`log.properties`, `node.properties` base properties and catalog files. The
node role, hostname and node identity (`node.id`) are excluded; changing the
topology still changes the digest because the coordinator/worker assignments
are part of the material.

The service check computes the same expected digest from the current Ambari
configuration and compares it with each running node's `/v1/status`
`environment`. Saving a configuration without restarting the service therefore
makes the check fail; restarting the service applies the new environment and
the check passes. This is a lightweight integrity signal, not a security
signature.

## Lifecycle And Service Check

The scripts implement `install`, `configure`, `start`, `stop`, `status`,
`service_check` and the `VERSION_CHECK` custom command for both components:

- `install` verifies Rocky Linux 8 x86_64, a Java 17 runtime, verifies the
  SHA-512 of the pinned archive and extracts it into
  `/opt/ambari-mpacks/presto/0.300`. The receipt records the archive digest and
  SHA-256 of nine required files. Reinstall is idempotent when the verified
  receipt matches.
- `configure` validates every native document, topology, port, heap and JDK,
  checks the install receipt, creates owned directories, preserves the node UUID,
  writes all files and reloads `ambari-presto.service`.
- `start`/`stop`/`status` use the pack's systemd unit. Stop does not delete
  data; definition removal does not delete `/var/lib/presto` or
  `/etc/presto/ambari`.
- `VERSION_CHECK` verifies the installed receipt and reports the discovered
  JDK 17 details.
- `service_check` resolves the assigned coordinator and workers from the
  Ambari topology (not from the local host executing the check). For each host
  it reads `/v1/info` and `/v1/status`, requires the exact reported version
  `0.300-01f660f`, the expected role, the expected applied-configuration
  environment and a non-empty unique node identity. It then queries
  `system.runtime.nodes` through the coordinator and requires the registry to
  contain exactly the assigned active node IDs with their expected coordinator
  or worker roles, so a worker that fails to join discovery cannot be reported
  as healthy. It then executes
  `SELECT count(*) AS nation_count FROM tpch.tiny.nation` through the Presto
  `/v1/statement` protocol with `X-Presto-User: ambari_mpack` and
  `X-Presto-Source: ambari-mpack`, follows only same-origin continuation URIs,
  requires `FINISHED`, and requires the single result `25`. The structured
  observation includes node IDs, configuration digests, query ID and result
  count; it never includes credentials or configuration contents.

Errors from configuration validation and service checks are raised as
`ConfigurationError` so Ambari surfaces a readable message containing the
failing host or managed property. The HTTP checks use bounded reads and reject
redirects.

## Security And Scope

- No TLS, HTTP authentication, Kerberos, LDAP, Ranger authorization, resource
  groups, event listeners, query history storage or multi-coordinator HA is
  configured. Do not expose the HTTP port to an untrusted network.
- The pack does not provide secret injection for catalog properties. Do not put
  passwords or tokens in `presto-catalogs`, `presto-config` or other Ambari
  content fields.
- Hive/Ranger integration and third-party connectors are not validated; the
  legacy reference's Hive requirement and Ranger plugin scripts are not part
  of this release.
- No automatic upgrades, rolling restarts, backup/restore or multi-coordinator
  topology are provided. The first release is lab-grade, not production HA.
- No credentials are stored or emitted by the pack. Ambari credentials are
  supplied only through environment or protected config files.

## Validation Status

Package validation covers static validation, the package unit tests, the
repository test suite on the target snapshot, deterministic builds, Python
3.6.8 execution on Rocky Linux 8, and isolated Rocky Linux 8 x86_64 probes of
the real Presto 0.300 distribution (startup, `/v1/info`, `/v1/status`, TPCH
query and applied-configuration drift). The exact static file count, test
counts, archive hashes, Ambari cluster operations and multi-node acceptance
evidence are recorded in
[docs/presto-acceptance.md](../../docs/presto-acceptance.md).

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

# Apache SeaTunnel 3.1.0 Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a `SEATUNNEL` service to a compatible
REDOOP 9.2.0 cluster on Rocky Linux 8 x86_64. It installs the official Apache
SeaTunnel 3.1.0 binary distribution and runs a Zeta engine **hybrid cluster**
(`master_and_worker`) as one `SEATUNNEL_SERVER` component per assigned host.

Every assigned host participates in one Hazelcast cluster. The built-in REST
API v2 and Web UI listen on every node; cluster membership, job submission and
worker metadata are verified by the service check. The release bundles the
`FakeSource`, `Console` and CDC-base connectors; `FakeSource` → `Console` is
used for a real source-to-sink self-test.

The first release intentionally keeps a small supported scope:

- local-file checkpoint storage under `/var/lib/ambari-seatunnel/checkpoint`;
- hybrid mode only (no separate `SEATUNNEL_MASTER` / `SEATUNNEL_WORKER`
  components and no separated-cluster mode);
- no automatic download of additional connectors, no Kafka/JDBC/HDFS
  end-to-end validation, and no SeaTunnel Web product deployment;
- no TLS, Kerberos, LDAP/SSO, Ranger, backups, multi-tenant authorization or
  automatic upgrades.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `seatunnel` version `1.0.0.1` |
| Extension / service definition | `SEATUNNEL/1.0`; service definition version 1.0 |
| Service / component | `SEATUNNEL` / `SEATUNNEL_SERVER`, cardinality `1+` |
| Software | Apache SeaTunnel `3.1.0` (binary distribution) |
| Software license | Apache-2.0; the installed `LICENSE`, `NOTICE` and `licenses/` are retained |
| Binary source | `apache-seatunnel-3.1.0-bin.tar.gz` from the Apache archive |
| Runtime platform | Rocky Linux 8, x86_64, systemd |
| JDK | JDK 17 (`java-17-openjdk-headless`) |
| Cluster mode | Zeta `master_and_worker` hybrid cluster |
| Initial target | REDOOP/9.2.0; other stack versions are not validated by this pack |

The archive is verified against SHA-512
`ca855b7934c375146cdaec9ff0f86e030350210b1391c4fbebea10d472008046b4ca7d05bc4decd5fd2e5f8e57bcde22de79f26ad21bf2d00efbc018c5b613d8`
(size 500,404,776 bytes). The exact values are also in `source.json`.
`seatunnel-env/source_url` may point at an internal HTTP raw mirror, but the
same SHA-512 is always enforced before extraction.

## Ports, Paths And Lifecycle

| Item | Default |
| --- | --- |
| REST API v2 / Web UI | `18081` (`seatunnel-env/http_port`), same on every server |
| Hazelcast member port | `5801` (`seatunnel-env/hazelcast_port`), same on every server |
| Install prefix | `/opt/ambari-mpacks/seatunnel/3.1.0` |
| Native configuration | `/opt/ambari-mpacks/seatunnel/3.1.0/config/` |
| Persistent local state | `/var/lib/ambari-seatunnel` |
| Checkpoint namespace | `/var/lib/ambari-seatunnel/checkpoint/` |
| JVM heap dumps | `/var/lib/ambari-seatunnel/dump` |
| Engine logs | `/opt/ambari-mpacks/seatunnel/3.1.0/logs/` |
| systemd unit | `ambari-seatunnel.service` |
| Service user | `seatunnel` |

The managed configuration files are `config/seatunnel.yaml`,
`config/hazelcast.yaml`, `config/jvm_options` and `config/seatunnel-env.sh`.
They are root-owned, group-readable by `seatunnel`, and regenerated from the
`seatunnel-env` configuration type. Local edits are not durable; change the
Ambari properties and restart. The API password appears only in the protected
`seatunnel.yaml` and is never written to observations, worker tags or logs.

The lifecycle implements `install`, `configure`, `start`, `stop`, `status`,
`service_check`, `VERSION_CHECK` and `SMOKE_TEST`. Install downloads, verifies
and extracts the pinned archive and writes a receipt that includes the archive
digest and key executable/library digests. Start runs
`bin/seatunnel-cluster.sh -r master_and_worker` directly under systemd; it does
not use the upstream process-name based stop script. Stop and definition
removal do not delete checkpoint data.

## Configuration

`seatunnel-env` contains:

| Property | Default | Notes |
| --- | --- | --- |
| `server_hosts` | empty | Filled from Ambari topology; do not set manually |
| `http_port` | `18081` | Must differ from `hazelcast_port` and be free on every server |
| `hazelcast_port` | `5801` | Must be free and reachable between every assigned server |
| `data_directory` | `/var/lib/ambari-seatunnel` | Persistent local state, under `/var/lib/` |
| `checkpoint_directory` | empty | Empty derives `data_directory/checkpoint` |
| `jvm_min_mb` | `1024` | Initial JVM heap |
| `jvm_max_mb` | `2048` | Maximum JVM heap; must be at least `jvm_min_mb` |
| `java_home` | empty | Optional JDK 17 path under `/usr/lib/jvm` |
| `source_url` | Apache archive URL | HTTP(S) mirror of the same pinned archive |
| `api_enable_basic_auth` | `true` | HTTP Basic Auth for REST API v2 and Web UI |
| `api_username` | `admin` | 1–64 letters, digits, dots, underscores or hyphens |
| `api_password` | empty | Ambari `PASSWORD`; required when auth is enabled, 8–256 chars, not `admin` |
| `cluster_name` | `seatunnel` | Hazelcast cluster name shared by all nodes |
| `backup_count` | empty | Empty means 0 for one host and 1 for two or more; max `hosts - 1` |
| `job_history_expire_minutes` | `1440` | Finished-job retention in memory |

All nodes must use the same HTTP/Hazelcast ports, cluster name, JVM settings
and authentication settings. The generated `hazelcast.yaml` writes every
assigned host into `network.join.tcp-ip.member-list`, so changing the component
placement requires a configure/restart cycle.

### Authentication and Security

HTTP Basic Auth is enabled by default because `/submit-job` and the Web UI can
otherwise be used without credentials. Set `api_password` from a protected
Ambari `PASSWORD` property; do not reuse `admin`, and do not store the password
in a repository, command line or log. The smoke test and service check use the
same configured credential. Disabling authentication is supported only for an
isolated lab network and is recorded as a security risk. This release has no
TLS; run it only on a trusted network or behind an authenticating TLS proxy.

## Service Check And Smoke Test

`service_check` verifies every assigned `SEATUNNEL_SERVER`, not only the host
running the command:

1. The local host, when assigned, verifies the install receipt, current config
   files, runtime receipt, started marker and systemd active state.
2. Every assigned host is queried over HTTP (with the configured Basic Auth).
   `/overview` must report `projectVersion` `3.1.0`, and
   `/resource/workers` must contain exactly the assigned workers.
3. Each worker must carry `ambari_host` and `ambari_config_sha256` Hazelcast
   member attributes. The digest comes from the current Ambari configuration,
   so a saved configuration that has not been restarted fails the check.
4. A missing/extra worker, an unassigned host, wrong credentials, an
   unavailable master election snapshot or a stale configuration digest is
   reported with the host, port and failure type.

`SMOKE_TEST` (a component custom command) submits a unique `FakeSource` →
`Console` batch job through `POST /submit-job`, polls until a terminal state,
requires `FINISHED`, and requires the source and sink metrics to both report the
generated row count. It returns the job ID, status and row counts in the
structured observation. The finished-job `/logs` endpoint can be an empty log
index after completion; the row metrics are the authoritative data-path
evidence for this test.

Run it from the Ambari component action or the CLI equivalent, for example
`ambari-mpack ...` or `POST /api/v1/clusters/<cluster>/...` custom-command
request. Do not run the smoke test while the cluster is being stopped.

## Operations, Upgrade And Removal

- Configuration changes require Configure then restart. The check detects a
  saved-but-unrestarted configuration; the payload is not silently accepted.
- `configure` writes all native files atomically, validates the YAML, and keeps
  the previous files if validation fails.
- Start is idempotent. On an already-active node with the current config it
  returns without restarting; an active node with a stale config is stopped,
  its ports are checked and it is started again.
- Stop is idempotent and leaves checkpoints, logs and heap-dump data untouched.
- Deleting the service definition or uninstalling the mpack must not delete
  `/var/lib/ambari-seatunnel` or the install directory; operators decide when
  to remove them explicitly.
- Version updates follow the normal mpack versioning rule: publish a new
  `seatunnel` mpack version and use the Ambari UPDATE flow. Do not overwrite an
  already imported version. This first release has no automatic data migration.

## Verification

The package is validated with `ambari-mpack validate mpacks/seatunnel`, the
repository unit tests (`python3 -m unittest discover -s tests`), Python 3.6
compilation inside a Rocky 8 node, and a built bundle under a new output
directory. Deployment and live acceptance evidence is recorded in
`docs/seatunnel-acceptance.md`. If browser UI acceptance was not executed, that
document says so explicitly.

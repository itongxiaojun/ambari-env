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

# ClickHouse 26.8.66.20 Multi-Server Service Extension for REDOOP 9.2.0

This management pack adds a ClickHouse `CLICKHOUSE` service to a compatible
REDOOP/9.2.0 cluster on Rocky Linux 8 x86_64. It installs the pinned official
ClickHouse 26.8.66.20 LTS common-static archive on every assigned host, renders
native `config.xml`/`users.xml` with a ZooKeeper-backed multi-node topology,
supervises one server per host with its own systemd unit and runs a real
authenticated service check against every assigned node.

**Current package status: `IMPLEMENTED_PENDING_ACCEPTANCE`.** Static validation,
unit tests, the target-worktree test suite and the management-pack build are
recorded in [docs/clickhouse-acceptance.md](../../docs/clickhouse-acceptance.md);
live Ambari deployment results are recorded there separately. This package's
source is version `1.1.0.2`; `1.1.0.2` supersedes `1.1.0.1` with a
documentation-only test-count correction. `1.1.0.1` superseded the imported
`1.1.0.0` service-check build with a `system.macros.substitution` column fix.
The earlier single-server `1.0.0.0` draft was never imported or deployed.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `clickhouse` version `1.1.0.2` |
| Extension / service definition | `CLICKHOUSE/1.0`; service definition version 1.0 |
| Service / component | `CLICKHOUSE` / `CLICKHOUSE_SERVER`; cardinality `1+` |
| Software | ClickHouse `26.8.66.20` LTS |
| Software license | Apache-2.0 |
| Default source | internal Nexus raw mirror `http://192.168.100.103:8081/repository/raw/ambari-env/clickhouse/1.1.0.0/clickhouse-common-static-26.8.66.20-amd64.tgz` |
| Upstream source | official GitHub release `clickhouse-common-static-26.8.66.20-amd64.tgz` (`v26.8.66.20-lts`) |
| Source archive SHA-512 | `28d76fd2ae59ac5f6fa86c6e513c0a32a969342169d7dc82bca1dcc3b5b9fbe42e9b1241af6f112c743111b38ac26180a11d3416876be6f2e8d897fd98f64fb6` |
| Source archive SHA-256 | `6da3a7fe3ce9cc023ee0a2566a6194b0e31d67996deaad7e323092ba8093b467` |
| Source archive size | 238,215,630 bytes |
| Runtime platform | Rocky Linux 8.10, x86_64, systemd |
| Target stack | REDOOP/9.2.0; other stack versions are not declared by this pack |
| Dependency service | required `ZOOKEEPER`; current lab uses `zookeeper_server_hosts` on port 2181 |
| Topology | one shard per assigned ClickHouse host, one replica per shard (`internal_replication=false`), distributed DDL through ZooKeeper. This is a sharded cluster, not a high-availability/replicated cluster. |
| Config types | `clickhouse-env` (ports, paths, limits, credentials, dependency ports), `clickhouse-conf` (complete native `config.xml`), `clickhouse-users` (complete native `users.xml`) |
| Native/default ports | native `9100` (not 9000), HTTP `8123`, interserver `9009`; ZooKeeper client `2181` |
| Data / logs / config | `/var/lib/ambari-clickhouse`, `/var/log/ambari-clickhouse`, `/etc/ambari-clickhouse` |
| Ambari-managed unit | `ambari-clickhouse.service` |
| Ambari OS user | `clickhouse` system account (created by the service definition) |

The source archive is the official GitHub release asset for tag
`v26.8.66.20-lts`: it is downloaded over HTTPS, verified against the pinned
SHA-512, extracted under `/opt/ambari-mpacks/clickhouse/26.8.66.20` and checked
for the required `usr/bin/clickhouse` binary and its recorded digest. For this
lab the package default points at the verified internal Nexus raw mirror under
`ambari-env/clickhouse/1.1.0.0/`; the downloader permits plain HTTP for that
trusted mirror but still checks the same pinned SHA-512 before extraction. The
`source_url` property can be changed back to the official GitHub URL. The
package does not install the system RPM, so it does not create or modify a
distribution `clickhouse-server.service` or the package's default directories.

## Topology, ZooKeeper and users

- `CLICKHOUSE_SERVER` has cardinality `1+`; one server is deployed per host
  carrying the component. Every server has one shard and exactly one replica;
  no replicas exist across nodes. Data is sharded, not replicated.
- The existing `ZOOKEEPER` service is required and is not modified or restarted
  by this package. ClickHouse uses it for the `distributed_ddl` queue. The
  generated ZooKeeper node list and `remote_servers` shard list come from
  Ambari's assigned hosts and must match during validation.
- Three Ambari PASSWORD properties are mandatory:
  - `clickhouse_admin_password` for the `admin` user. The default users content
    restricts this account to localhost. It is a separate credential from the
    inter-node password and must be 12–256 characters and not a default/dictionary
    value.
  - `clickhouse_readonly_password` for the `ck` read-only account used by the
    service check. It is reachable from the cluster network and uses the
    `readonly` profile (`readonly=1`).
  - `clickhouse_cluster_password` for the `cluster` account referenced by the
    generated `remote_servers` block. The `cluster` account uses the default
    profile and is reachable from the cluster network. ClickHouse's
    `remote_servers` syntax accepts plaintext credentials, so the rendered
    `config.xml` contains this password; the file is mode 0600 and the value is
    never written to observations or the runtime document. It must differ from
    the admin and read-only passwords and must not reuse the admin password.
- The default `default` user is not defined in the managed users content. The
  service-check user `ck` must use a read-only profile. Plaintext `<password>`
  and `<no_password>` users are rejected.
- The admin, read-only and cluster password values are never written to the
  service definition, the package archive, the runtime document, logs or
  service-check observations. The rendered users content stores only SHA-256
  hashes; the one exception is the cluster credential required in the
  `remote_servers` XML, which is stored in the mode-0600 generated config file.

## Lifecycle

`INSTALL` on each assigned host:

1. Verifies Rocky Linux 8 x86_64 and systemd.
2. Refuses to take over common system ClickHouse binaries, units or
   `/etc/clickhouse-server` files. The package always uses its own paths.
3. Uses the verified cache or downloads the pinned common-static archive,
   checks SHA-512 and required-file digests, extracts it and verifies the binary
   reports `26.8.66.20`.
4. Creates or validates the ownership-marked data, log and configuration
   directories. A nonempty directory without this service's marker is rejected.
5. Installs the `python3-dbus`/`python3-gobject-base` and archive utilities listed
   in `osSpecifics`; the Ambari runtime uses them for systemd observation.

`configure` renders and validates both content properties before replacing:

- `clickhouse-conf/content` is the complete ClickHouse `config.xml` with
  placeholders for the listen host, local interserver host, HTTP/native/
  interserver ports, data/log roots, users file, server memory limit, generated
  ZooKeeper nodes, generated `remote_servers` shards, distributed DDL path and
  a running-server configuration digest. The root must be `<clickhouse>`. The
  HTTP, native and interserver port values must match `clickhouse-env`; the
  data/log paths must stay below their configured roots; `users_xml.path` must
  be `users.xml`; `max_server_memory_usage` must match `max_server_memory_mb`;
  `interserver_http_host` must be this host; ZooKeeper nodes must match the
  assigned ZooKeeper hosts/port; `remote_servers/ck_cluster` shards must cover
  every assigned ClickHouse host exactly once with the configured native port,
  the `cluster` user, the configured cluster password and
  `internal_replication=false`; `distributed_ddl/path` must be
  `/clickhouse/task_queue/ddl`.
- `clickhouse-users/content` is the complete ClickHouse `users.xml` with
  placeholders for the managed SHA-256 password hashes and per-user memory
  limit. It must define `admin`, `ck` and `cluster`, reject plaintext and
  `no_password` users, require a nonempty networks section for every user and
  require `ck` to use a read-only profile. Its managed hashes must match the
  three Ambari PASSWORD properties.
- Both files are staged as a pair and validated with ClickHouse's
  `extract-from-config` tool after the run directories exist, then committed
  atomically. The previous files are retained as `*.ambari-before`; a validation
  failure leaves the previous files in place. Unknown/missing placeholders,
  malformed XML and the managed mismatches above fail with a readable message.
- A `macros.ambari_config_digest` is rendered into `config.xml`. It is the
  SHA-256 of the rendered config (with the digest placeholder itself) and
  rendered users content. The same digest is stored in the runtime document and
  queried from each running server's `system.macros`.

`start` starts the managed unit after checking all three local ports, waits for a
real HTTP query with the `ck` user, verifies the server reports `26.8.66.20` and
the expected `max_server_memory_usage`, and checks the runtime/configuration
markers. An active healthy service with the current configuration is idempotent;
an active service with a stale runtime is stopped and started again. `stop` uses
systemd and does not delete data. `status` reports the unit state.
`version_check` verifies the installed archive and binary.

`service_check` checks **every assigned `CLICKHOUSE_SERVER` host**, not only the
host that runs the check. For each host it verifies:

- HTTP reachability, authenticated read-only identity and version `26.8.66.20`;
- the running `max_server_memory_usage` equals `clickhouse-env/max_server_memory_mb`;
- the running `system.macros.ambari_config_digest` equals the digest rendered for
  that host from the current Ambari configuration, which detects saved but
  unapplied configuration on every node;
- `system.clusters` contains exactly the assigned ClickHouse hosts, one shard
  per host, one replica, the configured native port and shard numbers 1..N;
- a `cluster('ck_cluster', 'system', 'one')` query reaches all shards (the
  `cluster` user credentials from `remote_servers` are exercised).
- When the check runs on one of the assigned hosts, it also verifies that host's
  runtime document, launcher marker, config/users file hashes and active
  systemd unit. Remote hosts are verified through their live responses above.

## Saved but not restarted

`configure` writes a runtime document containing the SHA-256 hashes of
`config.xml`, `users.xml` and the rendered configuration digest. The launcher
writes a marker containing the runtime document's digest immediately before it
starts the ClickHouse binary. The service check recomputes the expected digest
from the current Ambari configuration for every assigned host and compares it
with that host's running `system.macros.ambari_config_digest`; differences make
the check fail with a clear "has not applied the saved Ambari configuration"
message. After all nodes are restarted the check passes. This works across all
nodes, not just the host running the check.

## Security and scope boundaries

- The service uses HTTP on the configured listen address. TLS/HTTPS, native TLS
  port 9440, certificate management and client authentication are not
  implemented.
- Admin access is local-only by default. The read-only `ck` user and the
  inter-node `cluster` user are reachable from the cluster network where their
  passwords are configured. The cluster user is a full default-profile user
  because ClickHouse's sharded `remote_servers` connections require it; the
  password is strong, separate and present in the mode-0600 `config.xml`.
- Object storage, multi-disk storage policies, external authentication,
  ClickHouse Keeper, replication/HA, backup/restore, rolling restart and upgrades
  are not provided. The topology is sharded with no replicas; it must not be
  described as HA.
- Data, configuration and log directories are persistent. Stopping or removing
  the definition does not delete them. Reinstall with a new version or path must
  be planned separately; no automatic upgrade or migration exists.
- The source archive is Apache-2.0 ClickHouse. The management pack code is
  Apache-2.0; see LICENSE/NOTICE and `source.json` for provenance.

## Validation

```text
ambari-mpack --json validate mpacks/clickhouse
  {"files":18,"name":"clickhouse","schema_version":1,"validation":"STATIC","version":"1.1.0.2"}

python3 -m unittest tests.test_clickhouse -v
  Ran 21 tests ... OK

ambari-mpack --json build --packs clickhouse --repository . \
  --output /tmp/clickhouse-dist --bundle clickhouse
```

The target-host full test suite, build digests, Nexus publication and live
service acceptance results are recorded in
[docs/clickhouse-acceptance.md](../../docs/clickhouse-acceptance.md). No
browser UI, backup, TLS, multi-node failure, or HA test is implied by the
implementation validation above.

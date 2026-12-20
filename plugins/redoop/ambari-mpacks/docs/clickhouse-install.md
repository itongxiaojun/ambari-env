# Install and verify ClickHouse 1.1.0.2 on Ambari 3.1.0

This guide installs the ClickHouse service extension from the published
artifacts on a compatible BIGTOP/3.3.0 cluster. The package installs one
ClickHouse server per assigned host and uses the existing ZooKeeper service
for distributed DDL. It is a sharded cluster (one shard per host, one replica);
it is not replicated or highly available.

## Artifacts

Nexus raw repository `raw`, base
`http://192.168.100.103:8081/repository/raw/ambari-env/clickhouse/`:

| Path | Purpose |
| --- | --- |
| `1.1.0.2/clickhouse-1.1.0.2.tar.gz` | management pack |
| `1.1.0.2/clickhouse.bundle.tar.gz` | bundle |
| `1.1.0.2/clickhouse-common-static-26.8.66.20-amd64.tgz` | program archive (also at `1.1.0.0/`) |
| `1.1.0.2/clickhouse-common-static-26.8.66.20-amd64.tgz.sha512` | program archive SHA-512 |
| `1.1.0.2/SHA256SUMS` | SHA-256 of the published files |
| `1.1.0.0/clickhouse-common-static-26.8.66.20-amd64.tgz` | the source URL used by the package default |

The program archive is pinned as follows:

- SHA-512: `28d76fd2ae59ac5f6fa86c6e513c0a32a969342169d7dc82bca1dcc3b5b9fbe42e9b1241af6f112c743111b38ac26180a11d3416876be6f2e8d897fd98f64fb6`
- SHA-256: `6da3a7fe3ce9cc023ee0a2566a6194b0e31d67996deaad7e323092ba8093b467`
- size: `238215630` bytes

Verify the downloaded mpack against the `SHA256SUMS` in the same directory.
The package and all runtime files must come from the same archive.

## Prerequisites

- Ambari 3.1.0.x with management-pack support,
- an active `BIGTOP/3.3.0` stack,
- an existing `ZOOKEEPER` service that the new ClickHouse nodes can reach on
  port 2181 (the example lab uses `node1`, `node2`, `node3`),
- one or more Rocky Linux 8.x x86_64 hosts with systemd and at least 4 GiB of
  memory free for the ClickHouse server; the lab used three hosts,
- native 9100, HTTP 8123 and interserver 9009 free on every selected host,
- the Nexus host reachable from every ClickHouse node, or a replacement
  `source_url` set in `clickhouse-env`.

The cluster must have the `ZOOKEEPER` service. This package never starts,
stops, restarts or edits ZooKeeper.

## 1. Import the management pack

```bash
export AMBARI_SERVER_URL="http://127.0.0.1:28080"
export AMBARI_PASSWORD='<ambari-admin-password>'

ambari-mpack --server "$AMBARI_SERVER_URL" --json \
  import ./clickhouse-1.1.0.2.tar.gz
```

The operation must reach `phase: SUCCEEDED`. The important release identity is
`clickhouse/1.1.0.2`.

## 2. Enable the service definition

The service ID is derived from the archive digest, stack, service name and
stack version. For the exact 1.1.0.2 archive above and `BIGTOP/3.3.0`, the
catalog service ID is:

```text
ccb3f6ec66457d366b1b06fd05f384ba75e510d122df8b20b8fafe8c0f24e654
```

Enable it with the normal CLI:

```bash
ambari-mpack --server "$AMBARI_SERVER_URL" --json \
  enable ccb3f6ec66457d366b1b06fd05f384ba75e510d122df8b20b8fafe8c0f24e654 \
  --cluster-id 2
```

If the service-catalog listing endpoint is slow or returns a lock timeout on
this Ambari build, do not substitute a stale snapshot. The equivalent direct
enable plan is an `ENABLE` mutation for release `clickhouse/1.1.0.2` with binding
`{"extension_name":"CLICKHOUSE","extension_version":"1.0","stack_name":"BIGTOP","stack_version":"3.3.0"}`
and `activate: true`; submit the returned plan through the normal
`mpack_operations` endpoint. The lab's first enable used this direct route and
then the standard `ADD_SERVICE` API. Avoid repeated `mpack_services` calls
while a catalog request is stuck.

## 3. Add the service and choose hosts

Build an `ADD_SERVICE` request with one `CLICKHOUSE_SERVER` host entry per
selected host. Use strong, unique values for the three passwords; do not reuse
the Ambari administrator password. The minimal `clickhouse-env` properties are:

```json
{
  "clickhouse_admin_password": "<unique-admin-password>",
  "clickhouse_readonly_password": "<unique-readonly-password>",
  "clickhouse_cluster_password": "<unique-cluster-password>",
  "source_url": "http://192.168.100.103:8081/repository/raw/ambari-env/clickhouse/1.1.0.0/clickhouse-common-static-26.8.66.20-amd64.tgz",
  "zookeeper_port": "2181",
  "tcp_port": "9100",
  "http_port": "8123",
  "interserver_http_port": "9009"
}
```

The request shape is:

```json
{
  "operation_type": "ADD_SERVICE",
  "stack_name": "BIGTOP",
  "stack_version": "3.3.0",
  "services": [{"name": "CLICKHOUSE", "provision_action": "INSTALL_ONLY"}],
  "components": [{
    "name": "CLICKHOUSE_SERVER",
    "hosts": [
      {"fqdn": "node2.ambari-cluster.local"},
      {"fqdn": "node3.ambari-cluster.local"},
      {"fqdn": "node4.ambari-cluster.local"}
    ]
  }],
  "provision_action": "INSTALL_ONLY",
  "configurations": [{"clickhouse-env": {"properties": {
    "clickhouse_admin_password": "<unique-admin-password>",
    "clickhouse_readonly_password": "<unique-readonly-password>",
    "clickhouse_cluster_password": "<unique-cluster-password>",
    "source_url": "http://192.168.100.103:8081/repository/raw/ambari-env/clickhouse/1.1.0.0/clickhouse-common-static-26.8.66.20-amd64.tgz",
    "zookeeper_port": "2181",
    "tcp_port": "9100",
    "http_port": "8123",
    "interserver_http_port": "9009"
  }}}]
}
```

POST it to
`/api/v1/clusters/ambari-cluster/services`. Wait for the ADD_SERVICE request to
complete. Then start the service, either through the Ambari UI or with a
`ServiceInfo.state` update, and wait for all `CLICKHOUSE_SERVER` host components
to become `STARTED`. The startup command renders `config.xml` and `users.xml`,
validates them with ClickHouse's own `extract-from-config`, and starts one
managed unit per host.

## 4. Verify

Run **CLICKHOUSE_SERVICE_CHECK** from the Ambari UI, or POST a request such as:

```json
{
  "RequestInfo": {
    "context": "CLICKHOUSE Service Check",
    "command": "CLICKHOUSE_SERVICE_CHECK",
    "operation_level": {"level": "CLUSTER", "cluster_name": "ambari-cluster"}
  },
  "Requests/resource_filters": [{"service_name": "CLICKHOUSE"}]
}
```

A passing result has `software_observation.outcome: APPLIED` and
`configuration_applied: true`. It checks every assigned host for the server
version, the `ck` read-only identity, the memory setting, the rendered
configuration digest in `system.macros`, `system.clusters` membership and a
distributed query through the `cluster` user.

Useful direct checks from any ClickHouse node:

```sql
-- run as ck
SELECT hostName(), version()
FROM cluster('ck_cluster', 'system', 'one')
ORDER BY hostName();

SELECT DISTINCT shard_num, replica_num, host_name, port
FROM system.clusters
WHERE cluster = 'ck_cluster'
ORDER BY shard_num, replica_num;
```

`VERSION_CHECK` on each component is also supported and verifies the pinned
archive digest and binary version `26.8.66.20`.

## 5. Upgrade to 1.1.0.2 from 1.1.0.1

If 1.1.0.1 is already installed, import 1.1.0.2 and use an UPDATE operation with
release `clickhouse/1.1.0.1` and archive digest
`a155e4ce9f93469bd68b16cc79084e320b7b57a7caf31ec2eaa8cb181b3ebb89` in
maintenance mode. 1.1.0.2 is documentation-only relative to 1.1.0.1; no
ClickHouse restart is required for the code change, but the service check must
be rerun after the update. The live lab completed this path (import operation
`45e22826-e44b-4959-94d0-50f83723223e`, update operation
`01ff1bb5-33f6-4030-9df1-ad35390ef672`).

## 6. Security and limits

- `admin` is restricted to localhost by default. `ck` is read-only and is used
  by checks. `cluster` is the full default-profile account used by
  `remote_servers`; its password is necessarily present in the rendered
  `config.xml` (mode 0600). Do not copy that file to shared or world-readable
  locations.
- The service runs HTTP and native protocol without TLS. Put it behind a
  trusted network boundary or add TLS separately.
- One shard per host and one replica: there is no HA, no replica catch-up and
  no automatic rebalancing. Use only when sharded availability is acceptable.
- Backups, ClickHouse Keeper, multi-disk/object storage, rolling restarts and
  automatic upgrades are not implemented.
- The packaged `source.json`/README still carry the implementation-time
  `IMPLEMENTED_PENDING_ACCEPTANCE` marker; the live status for this artifact is
  `ACCEPTED_WITH_LIMITATIONS` in the acceptance record.

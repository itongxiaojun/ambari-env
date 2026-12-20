# Presto 0.300 Ambari management pack install notes

This note records the verified `presto` **1.0.0.3** deployment path on the
`ambari-cluster` lab (`BIGTOP/3.3.0`, `security_type=NONE`, Rocky Linux 8 x86_64
containers with systemd and Java 17). The complete acceptance record is
[presto-acceptance.md](presto-acceptance.md).

## 1. Published artifacts

| Artifact | Location / digest |
| --- | --- |
| Program archive | `http://192.168.100.103:8081/repository/raw/ambari-env/presto/0.300/presto-server-0.300.tar.gz` (686,448,511 bytes; SHA-512 `b440ad7e47875402ff8e6e86b9e0943abd0a0a4e1baf3b7c5631fbeb8f57ec2521ee964417c2230325c1c719454ebcf92c84f77b07f12db79766a52c7c692195`) |
| Program checksum / README | Same directory: `presto-server-0.300.tar.gz.sha512`, `README.md` |
| Final management pack | `http://192.168.100.103:8081/repository/raw/ambari-env/presto/1.0.0.3/presto-1.0.0.3.tar.gz` (SHA-256 `d040aeed19776143ff6017068b4498740baf8abd45a43b5ea1f3dd347695b884`) |
| Final bundle | `.../presto/1.0.0.3/presto-mpackstore.bundle.tar.gz` (SHA-256 `ebe1a11d26a13c2adaf5297b3dd29718557b10f5bc8298e92ff2a51c8b53e4b9`) |
| Docs / checksums | `.../presto/1.0.0.3/`: `README.md`, `INSTALL.md`, `presto-acceptance.md`, `LICENSE`, `NOTICE`, `SHA256SUMS` |

The management pack is `presto` 1.0.0.3, extension `PRESTO/1.0`, service
`PRESTO`, `PRESTO_COORDINATOR` cardinality `1`, `PRESTO_WORKER` cardinality
`0+`. It installs PrestoDB 0.300 to `/opt/ambari-mpacks/presto/0.300`, runtime
configuration to `/etc/presto/ambari`, state/identity to `/var/lib/presto`,
logs to `/var/log/presto` and `/var/lib/presto/var/log`, and manages
`ambari-presto.service` as user `presto`. The default HTTP port is `8089`; Java
17 is required and auto-discovered under `/usr/lib/jvm` unless `java_home` is
set explicitly.

The pack supports one embedded TPCH catalog plus explicitly managed additional
catalog JSON entries. It does not implement Hive/Ranger integration, TLS,
authentication, Kerberos/LDAP, multiple coordinators, HA, backups or automatic
rolling restarts. The accepted cluster uses node4 as the coordinator and
node1/node2/node3 as workers; node1 worker was added after the initial node2/node3
acceptance via Ambari request 979.

## 2. Preconditions and cache

1. Confirm `BIGTOP/3.3.0` is the target stack, `PRESTO` does not already exist,
   nodes are Rocky Linux 8 x86_64 with systemd, Java 17 is installed, and port
   `8089` is free on the assigned hosts.
2. Stage the same verified Presto archive on each assigned host at
   `/var/cache/ambari-mpacks/presto-0.300.tar.gz`, or allow the installer to use
   the official HTTPS Maven Central URL when `binary_url` is empty. The shared
   downloader accepts HTTPS; the Nexus raw copy above is HTTP, so this release
   leaves `binary_url` empty. node2/node3/node4 used the pre-staged cache; the
   later node1 worker install task 2239 downloaded the verified archive from
   the official Maven Central HTTPS source.
   Verify the staged archive SHA-512 before install; the install action also
   verifies it and records `verified_files=9`.
3. Use a protected credential environment such as
   `~/.config/ambari-mpack.env` (`0600`). Do not put credentials in files,
   command arguments or logs.

## 3. Import, enable and start from a fresh cluster

The catalog endpoint `GET /api/v1/mpack_services` hung on this lab during the
previous deployments; the store import and direct ENABLE mutation below were
used instead. Replace archive paths and cluster IDs as appropriate.

```sh
set -a; . ~/.config/ambari-mpack.env; set +a
ambari-mpack --json import /path/presto-1.0.0.3.tar.gz --store-only
```

Submit the returned plan with the normal `POST /api/v1/mpack_plans` and
`POST /api/v1/mpack_operations` endpoints. For the FIRST release imported into
the store, create an ENABLE plan for the new release:

```json
{
  "schema_version": 1,
  "action": "ENABLE",
  "archive_digests": [],
  "release_ids": ["presto/1.0.0.3"],
  "bindings": [{"stack_name": "BIGTOP", "stack_version": "3.3.0",
                "extension_name": "PRESTO", "extension_version": "1.0"}],
  "activate": true,
  "maintenance": false
}
```

When upgrading an already installed release, create an UPDATE plan with
`maintenance: true`, `release_ids` set to the installed release (for example
`presto/1.0.0.2`), `archive_digests` set to the SHA-256 of the new archive, and
the same `PRESTO/1.0` binding. Upload the new archive first with
`ambari-mpack --json import <archive> --store-only`; the UPDATE operation then
publishes the new snapshot. Store-only import does not change the active
snapshot. Wait for the operation phase `SUCCEEDED` and record the effective
snapshot. The verified final snapshot is
`78da73ba4d9b957bade5b6e8ea492a49995d30ad4fae45116c0f48c7a7c91608`.

Add the service with the classic Ambari ADD_SERVICE endpoint. Do not wrap the
body in `RequestInfo`, and do not send `Accept: application/json` to classic
Ambari endpoints (it returns HTTP 406). Use the following body for the accepted
topology:

```json
{
  "operation_type": "ADD_SERVICE",
  "stack_name": "BIGTOP",
  "stack_version": "3.3.0",
  "services": [{"name": "PRESTO", "provision_action": "INSTALL_ONLY"}],
  "components": [
    {"name": "PRESTO_COORDINATOR",
     "hosts": [{"fqdn": "node4.ambari-cluster.local"}]},
    {"name": "PRESTO_WORKER",
     "hosts": [{"fqdn": "node1.ambari-cluster.local"},
               {"fqdn": "node2.ambari-cluster.local"},
               {"fqdn": "node3.ambari-cluster.local"}]}
  ],
  "provision_action": "INSTALL_ONLY",
  "configurations": [{"presto-env": {"properties": {
    "coordinator_host": "", "worker_hosts": "",
    "http_port": "8089", "heap_size": "2G",
    "node_environment": "production", "java_home": "", "binary_url": ""
  }}}]
}
```

Poll the returned request and its task details for all assigned hosts (in the
accepted topology, node4 coordinator plus node1/node2/node3 workers). The
install tasks must complete with `outcome=APPLIED` and the pinned archive
SHA-512.

Start the service with `PUT /api/v1/clusters/ambari-cluster/services/PRESTO`
and body `{"ServiceInfo":{"state":"STARTED"}}`, then poll the request. A start
request can be aborted during an Ambari-agent heartbeat interruption; inspect
tasks, wait for the retried internal request if one appears, or repeat the
state update after all components settle. Do not conclude success from the
service state alone: the final state must have all assigned host components
`STARTED` and live nodes registered.

## 4. Verify

```sh
# Per-component version checks (through Ambari custom command VERSION_CHECK):
# PRESTO_COORDINATOR on node4, PRESTO_WORKER on node2 and node3.

# Service check through Ambari:
# command PRESTO_SERVICE_CHECK, resource filter {"service_name":"PRESTO"}.
```

The service check reads `/v1/info` and `/v1/status` from every assigned node,
verifies `nodeVersion.version=0.300-01f660f`, role, shared
`node.environment=production_<digest>`, unique `nodeId`, then queries
`system.runtime.nodes` through the coordinator and requires exactly the
assigned active node IDs with the right roles; it finally runs
`SELECT count(*) AS nation_count FROM tpch.tiny.nation` and requires `25`.

Useful direct checks from the coordinator:

- `http://node4.ambari-cluster.local:8089/v1/info` and `/v1/status` on each
  node must report coordinator/worker as assigned and the exact version.
- `SELECT node_id, http_uri, node_version, coordinator, state FROM
  system.runtime.nodes` must list all assigned nodes `active`.
- `SELECT count(*) FROM tpch.tiny.nation` returns `25`;
  `SELECT count(*) FROM tpch.sf1.lineitem` returns `6001215`.
- `SELECT node_id, count(*) FROM system.runtime.tasks GROUP BY node_id` should
  show tasks on coordinator and both workers for a distributed query.

The final acceptance expanded the digest over both coordinator and worker
rendered configurations, so all nodes share one `node.environment`. The
coordinator alone gets managed `discovery-server.enabled=true`; workers must
not receive that property (Presto 0.300 rejects it as an unused property and
fails worker startup). The service check defends against this class of bug by
requiring the `system.runtime.nodes` membership match.

## 5. Stop/start and configuration drift checks

Stop with `PUT .../services/PRESTO` and `{"ServiceInfo":{"state":"INSTALLED"}}`.
Verify all assigned host components are `INSTALLED`, all
`ambari-presto.service` units are `inactive`, no
`com.facebook.presto.server.PrestoServer` process remains, and port 8089 is
closed on all assigned nodes. Start again as above and wait for registration and
a passing service check.

For the configuration drift path: save a new `presto-config` version that
changes a non-managed runtime property (the accepted test changed
`query.max-history` from `100` to `101`). A `PRESTO_SERVICE_CHECK` without a
restart must fail with `ConfigurationError` (environment digest mismatch).
Restarting cycles the service, the check passes with the new environment, then
saving the original configuration version and running the check without a
restart must fail again; restarting restores the original environment and the
check passes. On this cluster the current service configuration is version 3
(`PRESTO_ACCEPTANCE_RESTORE_1797509372`, `query.max-history=100`); version 2 is
the historical drift version.

Always verify the final active release snapshot, current service configuration
version, all assigned host component states and the final live query before
handover. The exact request/task IDs and operation generations are in
[presto-acceptance.md](presto-acceptance.md).

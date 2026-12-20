# Trino 483 Ambari mpack installation

This document describes the tested deployment of `trino` **1.0.2.0** on
`ambari-cluster` (`BIGTOP/3.3.0`, Rocky Linux 8.10 x86_64, Ambari 3.1.0.0
snapshot). The acceptance evidence is in `trino-acceptance.md`; the package
README is `README.md` and its source is in the `trino-1.0.2.0.tar.gz` archive.

## Requirements

- Linux with systemd, x86_64 or aarch64. The tested target is Rocky Linux 8.10
  x86_64.
- **Java 25.0.1 or newer** on every host assigned to Trino. Trino 483 does not
  support Java 8, 11, 17, 21 or 24. The tested JDK is Eclipse Temurin
  **25.0.5.1+2** at `/usr/lib/jvm/temurin-25`.
- TCP port `8086` free on every assigned host.
- Ambari service-store support for `BIGTOP/3.3.0` and the `mpack` contract.
- The management pack does **not** install Java. Install and verify Java 25
  before starting Trino, and keep the system default `java` unchanged.

The tested JDK archive is also available on the internal Nexus:

```text
http://192.168.100.103:8081/repository/raw/ambari-env/trino/483/jdk/OpenJDK25U-jdk_x64_linux_hotspot_25.0.5.1_2.tar.gz
```

Its pinned SHA-256 is
`760f91b22c3efc9bd1b64ff950598231be82928cc807e30691a0e7a2995a62c0`.
A typical installation on a Rocky Linux host is:

```sh
mkdir -p /usr/lib/jvm/temurin-25
tar -xzf OpenJDK25U-jdk_x64_linux_hotspot_25.0.5.1_2.tar.gz \
  -C /usr/lib/jvm/temurin-25 --strip-components=1
/usr/lib/jvm/temurin-25/bin/java -version
```

## Program artifact

```text
http://192.168.100.103:8081/repository/raw/ambari-env/trino/483/trino-server-483.tar.gz
```

Expected SHA-512:
`5b6920dcb807608e13bb0f2d6d062233ffafe627d035ac37c37da28dbfd0933f10a37871505247ef65e1f973f503b341f9038d0a52773e0ceb0dcf6d037fb6ee`.
The package's default `trino-env/binary_url` points at this Nexus copy. Clear
that property to use the official HTTPS release URL. Both paths verify the
same digest. A prepopulated
`/var/cache/ambari-mpacks/trino-483.tar.gz` may also be used.

## Import and enable

Use a protected Ambari credential environment; do not put credentials in files
or command arguments:

```sh
set -a; . ~/.config/ambari-mpack.env; set +a
ambari-mpack --json import /path/to/trino-1.0.2.0.tar.gz --stack BIGTOP/3.3.0
```

The computed BIGTOP/3.3.0 catalog service ID for `trino/1.0.2.0` (archive
digest
`1adb3401f8b6b88cfececd783c22e4454d2f49da930dc0340f1015250883c24d`) is:

```text
1d7d11a498b2a7bdc16c82ba953cf6c8cd0230d977f258f97861fd72a4f505d4
```

The normal operation is:

```sh
ambari-mpack --json enable \
  1d7d11a498b2a7bdc16c82ba953cf6c8cd0230d977f258f97861fd72a4f505d4 \
  --cluster-id 2
```

If the service catalog request hangs while rebuilding a large catalog, the
equivalent direct ENABLE mutation is:

```json
{
  "schema_version": 1,
  "action": "ENABLE",
  "archive_digests": [],
  "release_ids": ["trino/1.0.2.0"],
  "bindings": [{
    "stack_name": "BIGTOP",
    "stack_version": "3.3.0",
    "extension_name": "TRINO",
    "extension_version": "1.0"
  }],
  "activate": true,
  "maintenance": false
}
```

Submit the resulting plan to the normal `mpack_operations` endpoint. IMPORT
only registers the archive; it does not install a service.

## Add the service

Use the Ambari Add Service wizard or the equivalent REST API. The tested
topology was one coordinator on node4 and workers on node2 and node3. The
worker component has cardinality `1+`; at least one worker is required.

```json
{
  "operation_type": "ADD_SERVICE",
  "stack_name": "BIGTOP",
  "stack_version": "3.3.0",
  "services": [{"name": "TRINO", "provision_action": "INSTALL_ONLY"}],
  "components": [
    {"name": "TRINO_COORDINATOR", "hosts": [{"fqdn": "node4.ambari-cluster.local"}]},
    {"name": "TRINO_WORKER", "hosts": [
      {"fqdn": "node2.ambari-cluster.local"},
      {"fqdn": "node3.ambari-cluster.local"}
    ]}
  ],
  "provision_action": "INSTALL_ONLY",
  "configurations": [{"trino-env": {"properties": {
    "java_home": "/usr/lib/jvm/temurin-25",
    "http_port": "8086",
    "heap_size": "2G",
    "node_environment": "production"
  }}}]
}
```

`coordinator_host` and `worker_hosts` are derived from the Ambari component
assignment; leave them empty unless intentionally matching the assignment.
After INSTALL completes, set the service state to `STARTED` and poll the
request tasks. Worker start tasks are ordered after the coordinator.

## Service checks and configuration

Run the service check:

```json
{
  "RequestInfo": {
    "context": "TRINO Service Check",
    "command": "TRINO_SERVICE_CHECK",
    "operation_level": {"level": "CLUSTER", "cluster_name": "ambari-cluster"}
  },
  "Requests/resource_filters": [{"service_name": "TRINO"}]
}
```

The check reads the assigned coordinator and all workers, validates version
`483`, role, environment, ACTIVE/non-starting state and unique node IDs, then
runs a real TPCH query through the coordinator's structured statement API.
Run `VERSION_CHECK` on each component to validate the installed archive
receipt. The process is supervised by `ambari-trino.service` and uses the
managed paths:

- install: `/opt/ambari-mpacks/trino/483`
- config: `/etc/trino/ambari`
- data: `/var/lib/trino`
- logs: `/var/log/trino`

The console forms `trino-config`, `trino-node`, `trino-jvm`, `trino-log` and
`trino-catalogs` edit native files; `trino-env` carries management inputs.
Saving a new configuration version does not apply it until the service is
restarted. A stopped service or a saved-but-not-restarted environment change
makes service check fail; this was verified with a full stop/start and a
`node_environment` drift test.

## HAProxy portal integration

The existing HAProxy service (1.0.0.9, port mode) discovers the TRINO Quick
Link from the Ambari service definition. The current accepted portal has **28
links**, with `Trino UI` at `http://192.168.100.103:18123/ui/`. The original
Trino-only integration used 27 links and 18122; the separate Presto service at
18114 later shifted Trino to 18123. No HAProxy package change was needed; run
`REFRESH_PROXY_CONFIG` (or an HAProxy stop/start) after adding or re-adding the
service.

Trino 483 rejects requests carrying `X-Forwarded-*` headers while
`http-server.process-forwarded` is false. HAProxy's managed defaults enable
`option forwardfor`, and the host nginx also sends `X-Forwarded-For` and
`X-Forwarded-Proto`; with those headers the proxied UI returned **406**, while
direct coordinator `/ui/` returned 200. Add this line to the `trino-config`
content and restart Trino:

```properties
http-server.process-forwarded=true
```

The accepted cluster carries this property; after the uninstall/re-add test it
is in service config version **1**. It makes Trino trust forwarded headers from
the proxy path and does not add TLS or authentication; use it only behind a
trusted proxy. The 1.0.2.0 mpack's default `trino-config` does **not** include
this property, so a fresh HAProxy integration must set it or the UI returns
406.

Port-mode groups are ordered by service/component; inserting a service shifts
later ports. In the current portal, Trino is 18123, VictoriaMetrics 18124,
VMAGENT 18125, YARN 18126 and ZooKeeper 18127. Host nginx forwards are outside
the mpack: the current forwarding covers through `18127`; earlier files cover
the lower ports. After `nginx -t` and reload, external
`GET http://192.168.100.103:18127/commands/` returned 200.

Validation: external `GET http://192.168.100.103:18123/ui/` returned 200;
`TRINO_SERVICE_CHECK` request **948** / task **2188** passed; and
`HAPROXY_SERVICE_CHECK` request **958** / task **2200** passed with listeners
18080 and 18100–18127 and `proxy_links=28`. The portal is HTTP and
unauthenticated; browser click-through was not executed. See
`trino-acceptance.md` sections 7.1 and 10 for the full sequence and request/task
IDs.

## Component lifecycle and uninstall behavior

- **Add worker via REST**: `POST
  /api/v1/clusters/ambari-cluster/hosts?Hosts/host_name=<host>` with
  `{"host_components":[{"HostRoles":{"component_name":"TRINO_WORKER"}}]}`
  creates the host component in `INIT`; install it by setting its state to
  `INSTALLED` and wait for the install request, then set it to `STARTED`. In
  this environment the bulk POST did not itself create an install request.
  Verify with `SERVICE_CHECK` and `VERSION_CHECK`. The node ID in
  `/var/lib/trino/node-id` survives remove/re-add.
- **Remove worker**: stop the host component, then `DELETE
  /api/v1/clusters/ambari-cluster/hosts/<host>/host_components/TRINO_WORKER`.
  Ambari removes the assignment but leaves the software, `/etc/trino/ambari`,
  `/var/lib/trino` and the inactive systemd unit. The service check then uses
  only the remaining assigned hosts.
- **Do not add a worker to the coordinator host**, and do not add one to a host
  without Java 25. Ambari accepted those assignments in this cluster, but the
  package's topology/Java validation rejected the task with `ValueError`;
  while the invalid worker assignment remained, all Trino actions failed.
  Remove the bad host component and restart the service.
- **Uninstall/delete**: stop the service and `DELETE
  /api/v1/clusters/ambari-cluster/services/TRINO` (there is no custom UNINSTALL
  script). Ambari removes the service, host assignments and service config
  versions but does not uninstall the software, native config, data, account or
  systemd units. In the test, all three node IDs survived and the unit files
  were inactive/static. Re-adding the service requires re-supplying the
  configuration and host assignment; use the standard top-level
  `AddServiceRequest` at `POST /api/v1/clusters/ambari-cluster/services`.
  The tested restore used the saved request in
  `/home/fireflyer/work/trino-lifecycle-backup-20261217/add-service-request.json`
  on the target host. After re-add and start, `TRINO_SERVICE_CHECK` request
  **948** passed.
- **Scope tested**: worker single-node stop/start, worker remove/re-add, service
  stop/start, and service uninstall/re-add. Coordinator component removal,
  injected process crashes, simultaneous multi-worker failure, browser UI
  operation and a package-level uninstall were not tested. A single-worker
  stop did make SERVICE_CHECK fail as expected.

## Limits

This is a basic trusted-network deployment. It has one coordinator, no
coordinator HA, no TLS or authentication, no Ranger/Kerberos integration, no
production catalogs and no automatic Java installation. The coordinator has
`node-scheduler.include-coordinator=true`, so it may also execute tasks. Do not
expose port 8086 outside a trusted network. The service check failure when the
whole service is stopped reports a generic structured `RuntimeError`; the task
stderr shows the unresolved service action.

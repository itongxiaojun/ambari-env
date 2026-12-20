# StreamPark 1.1.0.1 Installation Notes

This is a quick installation reference for the final `streampark` 1.1.0.1
management pack. The package README and acceptance record are authoritative
for behavior and evidence.

## Prerequisites

- BIGTOP/3.3.0 on Rocky Linux 8 x86_64 with Ambari 3.1.0 services. JDK 17 and
  the `mariadb` client are installed by the service package.
- For multiple servers, an external MySQL-compatible metadata database. The
  operator must pre-create database `streampark`, a role such as
  `streampark` with privileges on `streampark.*`, and the role password. The
  package initializes the schema and seed only when `t_user` is absent.
- A shared workspace directory visible on every server. It must already exist
  and be writable by the service user. The `streampark` UID and GID must be the
  same on every server; the 1.1.0.1 start action rejects a mismatch recorded in
  the shared node markers.
- One free console port on every server. The default is `10010`.
- Network access to the StreamPark archive and MySQL Connector/J Maven URL, or
  configured HTTPS mirrors. The pinned SHA-512/SHA-256 values are always
  enforced.
- For a single server, H2 and the default local workspace work without an
  external database. Multi-server with H2 is rejected.

## Import And Enable

```sh
ambari-mpack --server "$AMBARI_SERVER_URL" import streampark-1.1.0.1.tar.gz
ambari-mpack --server "$AMBARI_SERVER_URL" services
```

The 1.1.0.1 catalog service ID is
`7c3fe87c863fbeffe42c2467be442af0b926a136c334d7a3adb99636a18b2914` (release
`streampark/1.1.0.1`, archive digest
`28a0f1fca71b69baa3689de0ba13382ee53e154f46f0ea39303ee2b83a93c967`,
extension `STREAMPARK/1.0`, BIGTOP/3.3.0). Then enable it on the target cluster:

```sh
ambari-mpack --server "$AMBARI_SERVER_URL" enable \
  7c3fe87c863fbeffe42c2467be442af0b926a136c334d7a3adb99636a18b2914 \
  --cluster-id 2
```

If the catalog or CLI is slow, use the normal mpack lifecycle plan with
`action: ENABLE`, `release_ids: ["streampark/1.1.0.1"]` and the
`BIGTOP/3.3.0`/`STREAMPARK/1.0` binding. Do not modify an existing service or
cluster security mode for this installation.

## Add The Service

Use the Ambari Add Service API or UI. Select service `STREAMPARK`, one
`STREAMPARK_SERVER` component on each intended server, and
`provision_action: INSTALL_ONLY`. Set the following non-secret properties in
`streampark-env` (replace placeholder values with protected secret-store
values):

```json
{
  "streampark-env": {
    "properties": {
      "server_port": "10010",
      "data_directory": "/var/lib/ambari-streampark",
      "workspace_directory": "/mnt/juicefs/streampark/workspace",
      "db_mode": "mysql",
      "db_host": "node3.ambari-cluster.local",
      "db_port": "4000",
      "db_name": "streampark",
      "db_user": "streampark",
      "db_password": "<DB_PASSWORD>",
      "admin_password": "<ADMIN_PASSWORD>"
    }
  }
}
```

Leave `server_hosts` empty; the service observes the assigned hosts. For a
single server with H2, use `db_mode: h2` and a local workspace. Do not set
`admin_password` to the upstream default `streampark`.

## Start And Check

Start service `STREAMPARK`. Install runs as `INSTALL_ONLY`; start transitions
the service to `STARTED`. For multiple servers, start actions acquire the
shared lock under the workspace. On the first mysql start, the plugin creates
the schema/seed and downloads MySQL Connector/J 8.0.33 with SHA-256
verification. The service check requires the configured admin credential and,
for multiple servers, a matching marker from every assigned host. The check
also verifies the local archive receipt, runtime/config digest, MySQL driver
and active systemd unit when the check runs on an assigned host.

Run `STREAMPARK_SERVICE_CHECK` and `VERSION_CHECK` through Ambari after start.
The 2.1.7 UI exposes its build through `/_app.config.js?v=2.1.7-...`. The
service check is REST/CLI based; browser UI interaction is a separate step.

## UID/GID And Shared Workspace

Align the `streampark` UID and GID on all servers before starting. Ambari can
assign different UIDs on separate hosts. The 1.1.0.1 runtime records the local
UID/GID in each node marker and refuses to start if an existing marker records
a different value. The lab deployment aligned both hosts to `1019:1011` and
uses a JuiceFS workspace with sticky, world-writable top-level permissions;
that permission choice is a lab topology, not a production recommendation.

## Verified Artifacts

The final 1.1.0.1 plugin files were published under Nexus raw path
`ambari-env/streampark/1.1.0.1/`. See `streampark-acceptance.md` for live
operation/request IDs, checks, known limitations and the final digests.

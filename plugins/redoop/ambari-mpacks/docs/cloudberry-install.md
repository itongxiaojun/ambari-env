# Install And Upgrade CloudBerry On Ambari

This guide covers the `1.0.0.3` management pack (PXF component added); the database deployment described here was accepted with `1.0.0.2`. The exact lab request
and operation evidence is in [cloudberry-acceptance.md](cloudberry-acceptance.md).

## Requirements

- Ambari 3.1, `BIGTOP/3.3.0`, cluster security type `NONE` or an otherwise
  compatible cluster.
- Rocky Linux 8 x86_64 hosts. The management pack installs
  `openssh-server`, `openssh-clients`, `python3`, `ca-certificates` and `which`
  through Ambari OS specifics.
- One coordinator host, an optional distinct standby host, and at least one
  segment host. The lab used coordinator `node1`, standby `node2`, segments
  `node1`–`node4`.
- Free coordinator/standby port `15432` and segment/mirror port ranges base
  `20000`/`21000` (plus replication bases `22000`/`23000`); free UID/GID
  `2000` (or set `gpadmin_uid`/`gpadmin_gid`).
- The Nexus artifacts are under
  `http://192.168.100.103:8081/repository/raw/ambari-env/cloudberry/`:

  - `1.0.0.2/cloudberry-bundle.bundle.tar.gz`
  - `1.0.0.2/cloudberry-1.0.0.2.tar.gz`
  - `1.0.0.3/cloudberry-1.0.0.3.tar.gz` (PXF component; SHA-256
    `35c78b3d75947468609d2c1a7cfd032763a2fc527dfd53a6790a47fac29cb22b`)
  - `2.2.0/apache-cloudberry-db-incubating-2.2.0-1.el8.x86_64.tar.gz`
  - PXF RPM for the optional component:
    `http://192.168.100.103:8081/repository/raw/ambari-env/pxf/2.2.0/apache-cloudberry-pxf-incubating-2.2.0-1.el8.x86_64.rpm`
    (129,738,288 bytes)

  The archive is 27 members, SHA-256
  `31dce2395edeee1302469425d4571394aef997018a2e4f7867dd03b2a6bc45ed`;
  the bundle SHA-256 is
  `e322282b4bd42168e4dc99dab2f5f2a8dd1052d9e03a3b3872172142c3b0db08`.
  The program archive SHA-512 is
  `6ee0f38519a6eea5b4ff9d9b8f4e208b85f9dbf29d4665ecd6691c05f3c0274bfddd342abc0b885d6bea66ba2266c5bea1b852985e5eaa4a00afb0b4ebf31e3b`.

## Import, Enable And Bind

Use the regular `ambari-mpack` management-pack workflow:

```sh
set -a; . ~/.config/ambari-mpack.env; set +a
ambari-mpack --json import /path/to/cloudberry-bundle.bundle.tar.gz \
  --stack BIGTOP/3.3.0 --no-wait
ambari-mpack --json operations show <import-operation-id>
```

The import operation registers `cloudberry/1.0.0.2`; it does not install a
service. Bind the `CLOUDBERRY/1.0` extension to `BIGTOP/3.3.0` with ENABLE:

```sh
ambari-mpack --json enable <catalog-service-id> --cluster-id 2
```

The lab's `/api/v1/mpack_services` catalog request timed out (180 s) because of
Ambari's snapshot materialization. The equivalent direct ENABLE plan used in
the lab was:

```json
{
  "schema_version": 1,
  "action": "ENABLE",
  "archive_digests": [],
  "release_ids": ["cloudberry/1.0.0.2"],
  "bindings": [{
    "stack_name": "BIGTOP",
    "stack_version": "3.3.0",
    "extension_name": "CLOUDBERRY",
    "extension_version": "1.0"
  }],
  "activate": true,
  "maintenance": false
}
```

Submit it through `POST /api/v1/mpack_plans` and then
`POST /api/v1/mpack_operations` with an `Idempotency-Key`. A successful bind is
visible as `GET /api/v1/stacks/BIGTOP/versions/3.3.0/services/CLOUDBERRY`
returning HTTP 200.

## Add The Service

`POST /api/v1/clusters/ambari-cluster/services` with the top-level
`AddServiceRequest` shape:

```json
{
  "operation_type": "ADD_SERVICE",
  "stack_name": "BIGTOP",
  "stack_version": "3.3.0",
  "services": [{"name": "CLOUDBERRY", "provision_action": "INSTALL_ONLY"}],
  "components": [
    {"name": "CLOUDBERRY_COORDINATOR",
     "hosts": [{"fqdn": "node1.ambari-cluster.local"}]},
    {"name": "CLOUDBERRY_STANDBY_COORDINATOR",
     "hosts": [{"fqdn": "node2.ambari-cluster.local"}]},
    {"name": "CLOUDBERRY_SEGMENT",
     "hosts": [
       {"fqdn": "node1.ambari-cluster.local"},
       {"fqdn": "node2.ambari-cluster.local"},
       {"fqdn": "node3.ambari-cluster.local"},
       {"fqdn": "node4.ambari-cluster.local"}
     ]}
  ],
  "provision_action": "INSTALL_ONLY",
  "configurations": [{"cloudberry-env": {"properties": {
    "gpadmin_password": "<unique-12-to-128-printable-ASCII-password>"
  }}}]
}
```

The service config defaults set `gpadmin_uid`/`gpadmin_gid=2000`,
coordinator/standby port `15432`, primary/mirror bases `20000`/`21000`,
data directories under `/data/cloudberry`, `segments_per_host=1` and
`mirror_mode=spread`. Coordinator, standby and segment hostnames are derived
from the Ambari assignment; do not store them manually. Supply a unique
`gpadmin_password`; it is used for the `gpadmin` OS account and the database
superuser, and is stored in a protected `~/.config/cloudberry.env` copy in the
lab. It is never printed by the management pack.

Wait for the ADD_SERVICE request and all host-component INSTALL tasks to
complete. The 1.0.0.2 RPM install creates missing OpenSSH host keys before
validating `sshd`; older 1.0.0.0 imports can fail at this step.

### Optional PXF Component

`CLOUDBERRY_PXF` is an optional component (cardinality `0+`) that must be assigned only to CloudBerry segment hosts. It installs the pinned PXF 2.2.0 RPM and runs a PXF JVM as `gpadmin`. Add it to the `components` list when PXF external tables are needed:

```json
{"name": "CLOUDBERRY_PXF",
 "hosts": [{"fqdn": "node1.ambari-cluster.local"},
           {"fqdn": "node2.ambari-cluster.local"},
           {"fqdn": "node3.ambari-cluster.local"},
           {"fqdn": "node4.ambari-cluster.local"}]}
```

Configure `pxf-env` and `pxf-s3` in `configurations`: `pxf_rpm_url` (the PXF RPM mirror), `pxf_java_home` (Java 17), `pxf_base_dir`, `pxf_port`, `s3_endpoint`, `s3_access_key`, `s3_secret_key`, `s3_region`, `s3_use_ssl`, `s3_path_style` and `s3_verify_ssl`. The RPM is verified against its pinned SHA-512 before installation, and the S3 secret is written only to a mode-0600 PXF server file. Use a dedicated least-privilege S3 key. PXF has no service check; use the component STATUS and VERSION_CHECK.

Adding this component to an already deployed service changes the component model and requires an explicit Ambari migration (remove/re-add or an approved upgrade path). The `1.0.0.3` release has been statically validated and built; the live PXF component deployment was not performed in this record.

## Start And Check

Set the service desired state to `STARTED`:

```sh
# Request body for PUT /api/v1/clusters/ambari-cluster/services/CLOUDBERRY
{"ServiceInfo": {"state": "STARTED"}}
```

The coordinator START initializes a fresh cluster with `gpinitsystem` (or
starts an existing one with `gpstart -a`), applies any saved `cloudberry-gucs`
with `gpconfig`, and verifies the result. Segment and standby START tasks are
ordered after the coordinator.

Run the service check and, after each component, the custom version check:

```json
{
  "RequestInfo": {
    "context": "CLOUDBERRY Service Check",
    "command": "CLOUDBERRY_SERVICE_CHECK",
    "operation_level": {"level": "CLUSTER", "cluster_name": "ambari-cluster"}
  },
  "Requests/resource_filters": [{"service_name": "CLOUDBERRY"}]
}
```

The service check reads the assigned coordinator, standby and segment hosts,
verifies `gp_segment_configuration`, mirror status and standby
`gpstate -f` synchronization, verifies each saved GUC at runtime, executes an
execution-id-owned SQL write/read/cleanup, and reports the actual running
version. It can be started from any CloudBerry host. A `VERSION_CHECK`
custom command request uses the same request endpoint with
`"command": "VERSION_CHECK"` and a resource filter containing
`service_name`, `component_name` and `hosts` (a comma-separated string).

`CLOUDBERRY_SERVICE_CHECK` passes with the final lab topology of four primary
segments, four mirrors, one standby and one coordinator. The final service
check ran on `node2`.

## STOP And Restart

Set the service desired state to `INSTALLED`. In 1.0.0.2 the coordinator STOP
runs first and stops all instances with `gpstop -a`; the segment and standby
STOP tasks are no-ops and complete after the local instances are stopped. Do
not stop an individual segment or standby component: the supported operation
is a service-level stop. Data is retained, and a subsequent `STARTED` start
reuses the existing cluster.

A saved GUC is reported by the service check until the service is restarted.
A changed `cloudberry-gpinitsystem` content after initialization requires
reinitialization; the runtime refuses to silently rebuild the cluster.

## Upgrade From Older Releases

1. Import the new bundle and record its archive SHA-256.
2. Update the **current provider release** with
   `action="UPDATE"`, `archive_digests=[new archive SHA-256]`,
   `release_ids=[current provider release]`, the same extension binding,
   `activate=true`, `maintenance=true`.
3. For 1.0.0.0 -> 1.0.0.1 -> 1.0.0.2 the lab updated
   `cloudberry/1.0.0.0`, then `cloudberry/1.0.0.1`; the final active provider
   became `cloudberry/1.0.0.2`.
4. Reinstall failed host components if a release failed install. Older
   releases that need no reinstall may be used after the update, but a service
   stop that deadlocked on 1.0.0.0/1.0.0.1 must be aborted before the 1.0.0.2
   update; then stop and start the service again.

The lab's 1.0.0.0 failure was missing OpenSSH host keys. The lab's 1.0.0.1 STOP
deadlock was caused by the coordinator STOP task waiting behind no-op
segment/standby STOP tasks while Ambari's post-stop wait required those
components to report stopped. 1.0.0.2 fixes both.

## Boundaries

No FTS/ETCD, TLS, Kerberos, backup/restore, `gpexpand`, automatic standby
activation, automatic failover, production HA or browser UI acceptance is
included. The embedded `source.json` and package README in the 1.0.0.2 archive
retain the earlier container-acceptance marker; this release's live status is
in `acceptance.md`.

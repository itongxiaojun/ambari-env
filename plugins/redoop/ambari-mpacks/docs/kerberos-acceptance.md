# Kerberos KDC Service Store Acceptance Record

> This record covers the `1.0.0.0` local-KDB run. The optional OpenLDAP
> (`kldap`) backend added in `1.0.1.0` has a separate disposable-container
> record in [kdc-ldap-acceptance.md](kdc-ldap-acceptance.md).

This record covers the live run of `mpacks/kerberos` version `1.0.0.0` on the
lab cluster. It is lab evidence, not an upstream Apache release certification.

## Environment

| Item | Value |
| --- | --- |
| Date | 2026-12-14 |
| Host | `fireflyer@192.168.100.103` |
| Ambari | 3.1.0.0-SNAPSHOT, HTTP on `127.0.0.1:28080` |
| Cluster | `ambari-cluster`, BIGTOP/3.3.0, hosts `node1`-`node3` |
| Service host | `node1.ambari-cluster.local` |
| Platform | Rocky Linux 8.10 x86_64 containers with systemd |
| Software | MIT Kerberos 1.18.2-34.el8_10.1 from Rocky Linux 8 repositories |
| Backend | Service-owned local KDB under `/var/lib/ambari-kdc` |
| Topology | One `KRB5_MASTER`; no KDC replicas |
| Final realm/domain | `EXAMPLE.COM` / `example.net` (the domain was changed during the run) |
| Cluster security type | `NONE` throughout |
| Administrator password | Generated on node1 and kept in a root-only file; not reproduced here |

The `KERBEROS`/`KERBEROS_CLIENT` service remains the built-in BIGTOP definition.
The pack does not redefine it and the Ambari Kerberos workflow was not enabled
on this cluster.

## Built Artifacts

| Artifact | SHA-256 |
| --- | --- |
| `kerberos-1.0.0.0.tar.gz` | `afcdaba2bda92bfb807f94c714bd86dc50e2a95b441cb85e7297dbf5865f22e3` |
| `kerberos.bundle.tar.gz` | `8aa8c521be16089f430edfc315cd69b9678f30b0682da6c319aec580d3c4d3f7` |

`ambari-mpack` 0.1.0 reported `validation: STATIC` with 17 files, and the seven
tests in `tests/test_kerberos.py` passed on the target host. The archive contains
the four shared helper modules but no Python cache files.

## Definition Operations

| Operation | Identity | Result | Effective snapshot |
| --- | --- | --- | --- |
| IMPORT | `38891fb5-681a-49f0-8e91-33d5ae11ba47` | SUCCEEDED | `f62e7ddefc6af3f3f56c8a13c11465acdb370dd70ce351258228f50fa17c7f2d` |
| ENABLE for cluster 2 | `deaf7bb9-ea55-4537-8f60-8151532c4a8f` | SUCCEEDED | `99e18b4087131da7412a8c6d6db1ce0f966f1c81a8215e7a10b591ea112fd59e` |

The import catalog exposed `KRB5` for BIGTOP/3.3.0 and BIGTOP/3.6.0; only the
BIGTOP/3.3.0 catalog service
`61ccf3a066ef865dbd6e955257a3bb5c00833e470384c974c63c9f024bffa9dc` was enabled
for this cluster. The source task observations reference the
`99e18b4087131da7412a8c6d6db1ce0f966f1c81a8215e7a10b591ea112fd59e` snapshot.

## Live Lifecycle Evidence

| Step | Ambari request | Observed result |
| --- | --- | --- |
| ADD_SERVICE and install | Request 48, INSTALL task 224 | COMPLETED; service and `KRB5_MASTER` host state `INSTALLED`; task observation reports krb5 packages 1.18.2-34.el8_10.1 |
| First START | Request 51, START task 225 | COMPLETED; service and component `STARTED`; both service units active |
| Service check | Request 52, SERVICE_CHECK task 226 | COMPLETED; structured output identifies host `node1.ambari-cluster.local`, realm `EXAMPLE.COM`, state `ready`, and applied configuration SHA-256 `9797c497ed91bf463a1bbeb5a900e27853cd5f6b2402b58c1e84307513e67885` |
| VERSION_CHECK | Request 54, CUSTOM_COMMAND task 227 | COMPLETED; reports krb5 package and binary presence observations |
| Save `kdc.domain=example.net` | Service config version 2, tag `e1da193e-597c-49aa-97ea-656b203acf41` | Saved without restarting |
| Service check after save | Request 55, SERVICE_CHECK task 228 | FAILED as expected: the KDC had not applied the saved configuration |
| STOP | Request 56, STOP task 229 | COMPLETED; service state `INSTALLED`; both units inactive |
| Service check while stopped | Request 57, SERVICE_CHECK task 230 | FAILED as expected |
| START after config change | Request 58, START task 231 | COMPLETED; service and component `STARTED`; `example.net` is present in `/etc/ambari-kdc/krb5.conf` |
| Service check after restart | Request 59, SERVICE_CHECK task 232 | COMPLETED; structured output reports applied configuration SHA-256 `777ba5ba0b42710217d654431fadea9952cebe9ffff1b5635972f99f810c7bc6`, realm `EXAMPLE.COM`, host `node1.ambari-cluster.local`, state `ready` |
| Final VERSION_CHECK | Request 60, CUSTOM_COMMAND task 233 | COMPLETED |

The live run left `KRB5`, `OPENLDAP`, and the pre-existing services `HDFS`,
`HIVE`, and `YARN` in state `STARTED`. The KDC units
`ambari-kdc.service` and `ambari-kadmin.service` are active on node1, and
`/etc/ambari-kdc/admin.secret` and the two keytabs are root-only `0600` files.
The generated administrator password is not reproduced here; read it from a root
shell on node1 when configuring the Ambari Kerberos workflow.

## Additional Host-Level Validation

A disposable Rocky Linux 8.10 x86_64 container was used for the following checks
in addition to the cluster run:

- saving a changed domain caused a saved-but-not-applied failure until the
  service was restarted;
- an ACL without administrator privileges was rejected and the previously
  applied configuration remained healthy;
- changing `kdc.adminpassword` was detected before start and applied by the next
  start;
- repeated installs and starts were idempotent;
- occupying TCP port 88 caused START to fail with `Required KDC ports are
  already in use: 88/tcp`; removing the listener allowed a successful start;
- stopping the units made the health check fail, and starting them restored the
  kinit and network kadmin checks.

The lower-level unit tests also cover realm/domain/principal/port validation,
placeholder rendering, ACL requirements, managed-path checks, applied-state
detection, and administrator-secret handling.

## Boundary Of This Acceptance

The run covered Rocky Linux 8 x86_64, one master host, a service-owned local KDB,
standard ports, a generated administrator password, install, start, service
check, VERSION_CHECK, a saved configuration that needed a restart, stop/start,
and a port conflict. It did not enable Kerberos on the cluster, run the browser
UI add-service wizard, install or modify the built-in `KERBEROS` client, exercise
the Ambari Kerberos wizard, test OpenLDAP-backed KDCs, KDC replication or HA,
backup/restore, aarch64, another OS, or an upstream release process. Those remain
outside this release's verified scope.

The pack's `source.json` keeps `validation_status` at
`IMPLEMENTED_PENDING_ACCEPTANCE`; this file records the lab run, not a formal
upstream acceptance.

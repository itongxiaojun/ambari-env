# OpenLDAP Service Store Acceptance Record

This record covers the live run of `mpacks/openldap` on the lab cluster. It is
lab evidence, not an upstream Apache release certification.

## Environment

| Item | Value |
| --- | --- |
| Date | 2026-12-14 |
| Host | `fireflyer@192.168.100.103` |
| Ambari | 3.1.0.0-SNAPSHOT, `ambari-server` container `ambari-cluster-node1` |
| Cluster | `ambari-cluster`, BIGTOP/3.3.0, hosts `node1`-`node3` |
| Service host | `node1.ambari-cluster.local` |
| Platform | Rocky Linux 8 x86_64 containers with systemd |
| Source | OpenLDAP 2.6.16 official release archive |
| Install source | Nexus mirror of the pinned archive; SHA-256 checked before build |
| Rootdn password | Generated on node1 and kept in a root-only file; not reproduced here |

The official `openldap-2.6.16.tgz` SHA3-512 was compared with the published
`.sha3-512` file and matched. SHA-256
`8d8452bc3f56aa7a392c62dd377733f83d1314eed6c52fe44028439a3bb4df18` is the
runtime pin. The lab mirror used for installation was
`http://192.168.100.103:8081/repository/raw/ambari-env/openldap/openldap-2.6.16.tgz`;
its SHA-256 matched the pin.

## Built Artifacts

| Artifact | SHA-256 |
| --- | --- |
| `openldap-1.0.0.0.tar.gz` | `950eacc637e9a83c107107eb1e399ece42d7e5f53262f972084bdc64930c62ed` |
| `openldap.bundle.tar.gz` (1.0.0.0) | `32d918482176769c1212e3ae2b1615109999ebf76fca28f80017bc7bacb18ae8` |
| `openldap-1.0.0.1.tar.gz` | `bfd40af6db46b52d053d85f3e6aa48a5c273662efbc19de7a7ef406360f8d006` |
| `openldap.bundle.tar.gz` (1.0.0.1) | `88791f5592859e537fd4cfd737df19a06b6646bd280c36c24dc7ef2d540875d0` |

Static validation and the four tests in `tests/test_openldap.py` passed for
both versions. The build used the matching `ambari-mpack` 0.1.0 tool.

## Definition Operations

| Operation | Identity | Result | Effective snapshot |
| --- | --- | --- | --- |
| IMPORT 1.0.0.0 | `182374d6-34f4-487f-a137-7945d98da977` | SUCCEEDED | `62c107968e0d4dd7d3ee109566ca473f7fc0433a86d33e6cf345b81da8568a1a` |
| ENABLE for cluster 2 | `1e1a7aed-c511-46bb-af66-02daa3686ad4` | SUCCEEDED | `7aaba68738124f4a6385ab33c3863381d5bdb2da8f0bf214ccad5cccace411f1` |
| UPDATE to 1.0.0.1 | `99e56e93-bd91-4da4-971c-e488b24e982b` | SUCCEEDED | `f62e7ddefc6af3f3f56c8a13c11465acdb370dd70ce351258228f50fa17c7f2d` |

The import catalog exposed the service for BIGTOP/3.3.0 and BIGTOP/3.6.0; only
the BIGTOP/3.3.0 binding was enabled for this cluster. The UPDATE used the
explicit maintenance policy because the definition was already in use.

## Live Lifecycle Evidence

| Step | Ambari request | Observed result |
| --- | --- | --- |
| Add service (`ADD_SERVICE`) and install | 29 (INSTALL task 207) | COMPLETED; service `INSTALLED`; receipt records version 2.6.16, source and binary digests |
| First START on 1.0.0.0 | 32 | FAILED before changing `slapd.conf`: `slaptest` could not open `/run/ambari-openldap/slapd.pid`; fixed in 1.0.0.1 by creating the runtime directory before validation |
| START on 1.0.0.1 | 33 | COMPLETED; `ambari-openldap.service` active |
| SERVICE_CHECK | 34 | COMPLETED |
| Change `base_dn`/`root_dn` to `dc=ambari,dc=local`/`cn=admin,dc=ambari,dc=local`; stop/start | 35, 36 | Stop and start COMPLETED; a query showed the new base and health marker |
| SERVICE_CHECK after restart | 37 | COMPLETED |
| STOP and SERVICE_CHECK while stopped | 38, 39 | Request 39 FAILED as expected with the service inactive |
| Apply invalid `slapd.conf`; START | 40 | FAILED with `slaptest: bad configuration file`; the previous `slapd.conf` SHA-256 `4d81f6b2d1ae63dacf0b249bd8620dd631b43e9c27bc392dcf6682fa32b0b545` was unchanged and the unit stayed inactive |
| Restore valid configuration; START and SERVICE_CHECK | 41, 42 | COMPLETED |
| Occupy TCP port 389 and START | 44 | FAILED; slapd log showed `bind(7) failed errno=98 (Address already in use)` and the unit was not active |
| Remove the squatter; START and SERVICE_CHECK | 45, 46 | COMPLETED |
| VERSION_CHECK custom command | 47 | COMPLETED |

Final observed state: service and `OPENLDAP_SERVER` both `STARTED`;
`ambari-openldap.service` active; anonymous base entry
`dc=ambari,dc=local` and its health marker query succeeded; `slapd -VV` reports
2.6.16; the service check request 46 passed.

## Boundary Of This Acceptance

The run covered Rocky Linux 8 x86_64, one master host, plain LDAP on port 389,
the generated rootdn password, the configured source mirror, configuration
validation, stop/start, a saved configuration that needs a restart, a rejected
invalid configuration, and a port conflict. It did not exercise TLS, LDAPS,
LDAPI, SASL, replication, backup/restore, aarch64, another OS, rolling upgrade
of OpenLDAP itself, or definition uninstall. Those remain outside this
definition's advertised support.

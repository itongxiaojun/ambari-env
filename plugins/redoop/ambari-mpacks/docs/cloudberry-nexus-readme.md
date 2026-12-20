# Apache CloudBerry (Incubating) 2.2.0 Ambari Service Extension

**Status:** live deployed and accepted with limitations on `ambari-cluster`
(BIGTOP/3.3.0), 2026-12-16. Final management-pack version is `1.0.0.2`.

| Item | Value |
| --- | --- |
| Service / extension | `CLOUDBERRY` / `CLOUDBERRY/1.0` |
| Components | `CLOUDBERRY_COORDINATOR` (1), `CLOUDBERRY_STANDBY_COORDINATOR` (0-1), `CLOUDBERRY_SEGMENT` (1+) |
| Live topology | coordinator `node1`, standby `node2`, segments `node1`–`node4`; 4 primary + 4 mirror segments |
| Live service state | `STARTED`; coordinator, standby and all four segment host components `STARTED` |
| Active release / definition | `cloudberry/1.0.0.2`, effective definition snapshot `3afc426a5e9e56e42cd93de382c3384f9c855f5a5f67db69b2b5d42dc4a7c660` |
| Final service config version | `4`; `work_mem=64MB` applied; gpinitsystem content restored to the original |
| Ambari cluster | `ambari-cluster` (ID 2), `BIGTOP-3.3.0`, security type `NONE`, 4 healthy hosts |
| Ambari cluster acceptance | completed via REST/CLI (no browser UI acceptance) |
| Browser UI | not executed |
| Nexus base | `http://192.168.100.103:8081/repository/raw/ambari-env/cloudberry/` |

## Artifacts

- `1.0.0.2/cloudberry-1.0.0.2.tar.gz` — mpack archive, SHA-256
  `31dce2395edeee1302469425d4571394aef997018a2e4f7867dd03b2a6bc45ed`.
- `1.0.0.2/cloudberry-bundle.bundle.tar.gz` — mpack bundle, SHA-256
  `e322282b4bd42168e4dc99dab2f5f2a8dd1052d9e03a3b3872172142c3b0db08`.
- `2.2.0/apache-cloudberry-db-incubating-2.2.0-1.el8.x86_64.tar.gz` — official
  CloudBerry program archive, 23,207,917 bytes, SHA-512
  `6ee0f38519a6eea5b4ff9d9b8f4e208b85f9dbf29d4665ecd6691c05f3c0274bfddd342abc0b885d6bea66ba2266c5bea1b852985e5eaa4a00afb0b4ebf31e3b`,
  SHA-256 `c96478fe98ee16fe47741891f7e78ee7d69913a5f4da6e0daf5aeeb005d2c889`.
- Each directory has a `SHA256SUMS`; the program directory also has the outer
  `.sha512` and a README.

The package installs the official EL8 x86_64 RPM from the program archive after
verifying the outer SHA-512 and the inner RPM SHA-512. Field deployment uses the
official GitHub release URL by default; the Nexus copy is the archival/mirror
copy requested for this publication.

## Version History

- `1.0.0.0` — initial import and ENABLE. ADD_SERVICE failed on all hosts because
  `sshd -T` ran before OpenSSH host keys existed; the service ended in
  `INSTALL_FAILED`. Not published to Nexus.
- `1.0.0.1` — generates missing host keys with `ssh-keygen -A` before validating
  `sshd`; the host components were reinstalled and the service started. Its
  service-level STOP deadlocked because Ambari's post-stop wait blocked the
  no-op segment/standby STOP tasks behind the coordinator STOP task. Not
  published to Nexus.
- `1.0.0.2` — final release; stops the coordinator first and then runs the
  no-op segment/standby stop tasks. Published here and deployed live.

The earlier releases remain in the Ambari mpack store; the active provider is
`cloudberry/1.0.0.2`.

## Validation And Limits

- Static validation: 20 files.
- CloudBerry tests: 36 tests OK; full temporary-copy suite: 613 tests OK
  (skipped=1).
- Packaging: two independent 1.0.0.2 builds produced identical archive and
  bundle SHA-256 values; the archive has 27 members and no `__pycache__`,
  `.pyc`, `._*` or `.DS_Store` entries.
- Live acceptance covers import/update, ADD_SERVICE, install, start,
  stop/restart, service check, `VERSION_CHECK` on every component, standby and
  mirror topology, saved-but-not-applied GUC detection, changed-init-config
  detection, and data retention.
- No browser UI acceptance; no FTS/ETCD, TLS, Kerberos, backup/restore,
  `gpexpand`, automatic failover or production HA certification. Stop the
  service as a whole; individual segment/standby STOP is a no-op by design.
- The embedded package README/source.json in the 1.0.0.2 archive retain their
  container-acceptance markers. The live status is recorded in this release's
  `acceptance.md` and in the repository acceptance record.

See `INSTALL.md` and `acceptance.md` in this directory for the deployment steps
and the full request/operation evidence.

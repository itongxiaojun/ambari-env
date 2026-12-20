# Apache Seata 2.5.0 management pack: implementation, test and live BIGTOP/3.3.0 acceptance record

> Date: 2026-12-14 (Asia/Shanghai)
> Target host: `fireflyer@192.168.100.103`
> Worktree: `/home/fireflyer/work/ambari-mpacks-worktrees/seata`
> Branch: `agent/20261214-seata` (base `81bbf24`)
> Package: `mpacks/seata`, management pack version `1.0.0.1`
> Status: **implementation, static validation, unit tests, packaging and live
> single-node BIGTOP/3.3.0 lab acceptance completed** (not a production or HA
> certification)

## Environment

| Item | Value |
| --- | --- |
| Ambari | 3.1.0.0-SNAPSHOT, HTTP on `127.0.0.1:28080` |
| Cluster | `ambari-cluster`, ID 2, BIGTOP/3.3.0, security type `NONE` |
| Service host | `node1.ambari-cluster.local` |
| Platform | Rocky Linux 8.10 x86_64 container with systemd |
| Software | Apache Seata (Incubating) 2.5.0, single-node `seata-server` |
| Topology | one `SEATA_SERVER`; file registry, file config and file store |
| JDK | OpenJDK 17.0.21.1; `java-17-openjdk-headless` |
| Final service state | `SEATA` and `SEATA_SERVER` `STARTED`; `ambari-seata.service` active |
| Final service config | version 2; `heap_size=1536m` after the acceptance change |
| Final effective snapshot | `b92fa784943d93bbd7e6ceb58a18b8bf5914848d83e64759213383a28d4e6d9b` |
| Browser UI | not executed; all evidence is REST/CLI |

The existing cluster services were not restarted, modified or removed. The
Ambari server itself was observed restarting during the run (not initiated by
this agent); the final start, service check and version check below were
performed after that restart.

## Built artifacts

| Artifact | SHA-256 |
| --- | --- |
| `seata-1.0.0.0.tar.gz` | `eb469cc95a4f670e4fb00a483c23d78e602e7c366e2f204b107e4bb9e2e0cc85` |
| `seata-bigtop.bundle.tar.gz` (1.0.0.0) | `7ae57c6225b352648a8c4b0b08546356151182a115ebe1f21cdebdb6a022d432` |
| `seata-1.0.0.1.tar.gz` | `58df66d8e9c64af407114e6a0aaf844772954a0fbc64fae786ea780bc6b546a7` |
| `seata-bigtop.bundle.tar.gz` (1.0.0.1) | `11f39d98da54d89f4d154b52285605a4aa3e8a8ef21537c761d8415b97ab3ba5` |

The 1.0.0.1 artifacts are in `/tmp/seata-build-1.0.0.1/`; a second build into
`/tmp/seata-build-1.0.0.1-verify` produced identical archive and bundle
digests. The 1.0.0.0 artifacts are in `/tmp/seata-build-1.0.0.0/` and
`/tmp/seata-build-final/`. The build outputs are outside the Git worktree and
are not committed.

Static validation passed for both versions (`files: 16`, `validation: STATIC`).
The focused test suite has 21 tests in `tests/test_seata.py`; the repository
suite runs 121 tests with one skipped. The archive contains no `__pycache__`,
AppleDouble or temporary files.

The install used verified pre-seeded cache files on `node1`:
`/var/cache/ambari-mpacks/seata-2.5.0.tar.gz` and
`/var/cache/ambari-mpacks/seata-all-2.5.0.jar`. Their SHA-512 values were
checked before the install, and the installer again verifies every pinned
digest. The installer's receipt reports `verified_files: 10`.

## 2.5.0 facts and decisions

- Official archive:
  `https://archive.apache.org/dist/incubator/seata/2.5.0/apache-seata-2.5.0-incubating-bin.tar.gz`
  with SHA-512
  `44052638019e19dc7cf530a83ffdb0284972db5a69d1224c9ba4bc77fde4545f330545f414278977e5d8390b289c106401d29631d43576d1665cf7df94f52ac7`.
- Official check client:
  `https://repo1.maven.org/maven2/org/apache/seata/seata-all/2.5.0/seata-all-2.5.0.jar`
  with SHA-512
  `336bdada2395ef4267d18b7fcc609862e474178db6f93163851e094a2b054cf486b1bcfd4200fdf4a63452eb53472a1c54e26936abae96ad1c99ba2d93ad68dd`.
- The 2.5.0 bin archive contains separate `seata-server/` and
  `seata-namingserver/` directories. Only `seata-server/` is managed; the
  naming-server/console directory is not declared as a component.
- The unmanaged `seata-namingserver/` directory ships the upstream example
  configuration, including the upstream default `seata.security.secretKey` for
  the console. This package never loads that file, never starts the naming
  server and never exposes its 8081 console port. The managed
  `seata-server/conf/application.yml` is not used either; the saved
  `/etc/seata/ambari/application.yml` contains no console/security section and
  the content editor rejects `seata.security.*` and `seata.console.*`.
- The 2.5.0 server Dockerfile in the archive uses Temurin 8; the v2.5.0 pom
  declares `.jdk17` and `.jdk21` image tags. JDK 17 is selected for this pack;
  the later 2.6 JDK 25 requirement is not used. `VERSION_CHECK` reports JDK
  `17.0.21.1`.
- Port 8091 is the unified RPC/Netty HTTP port. The extracted 2.5.0 server also
  answered `GET /health` with `"ok"` during preflight, but the service check
  does not depend on that endpoint. It uses the official `seata-all` TM client
  to begin and roll back a branchless global transaction.
- The first 1.0.0.0 start failed because the protected launcher required the
  log directory to be a strict child of `/var/log/seata/`, while the default
  `/var/log/seata` is the root itself. Version 1.0.0.1 allows the root path and
  extends the launcher test. The already imported 1.0.0.0 release was retained;
  the active definition was updated to 1.0.0.1 instead of overwriting 1.0.0.0.
- No server-side authentication secret, database password or registry password
  is stored by this file-mode release. The service is single-node and uses
  `file` registry, config and store; non-file providers and console/security
  sections are rejected by configure. The 8091 listener must be restricted at
  the network boundary.

## Definition operations

The `mpack_services` catalog view did not return within several minutes after
the imports while the environment was under heavy snapshot I/O. The ENABLE and
UPDATE mutations were therefore submitted through the public
`mpack_plans`/`mpack_operations` APIs with explicit release IDs and the
`SEATA/1.0` -> `BIGTOP/3.3.0` binding. The operations themselves succeeded and
the service was installed normally.

| Operation | Identity | Result | Snapshot |
| --- | --- | --- | --- |
| IMPORT 1.0.0.0 | operation `e6bc4dcf-0a5b-4a78-9395-7dde4ca55358`; plan `8488bba8-5323-45c1-b44a-fab286533878` | SUCCEEDED | `a610f43ed25dcdccb1ac7648e34bd53dfd4b72eed9f7fccdf72372e6c5025f57` |
| ENABLE 1.0.0.0 and SEATA/1.0 binding for BIGTOP/3.3.0 | operation `afacbc38-b39b-47ab-bc07-0e503477bf2f`; plan `253f2090-cdc6-4d7e-948d-4ec90117aee1` | SUCCEEDED | `1b05de056e6a6ad09d8413c4a493def28849491b48aebce8d65b76e998ac4dda` |
| UPDATE 1.0.0.0 -> 1.0.0.1 | operation `6da71a71-4117-4093-8b0e-db4472564e92`; plan `4e019174-d5ec-45e4-b037-2cdd2e58d849` | SUCCEEDED | `1d12d2f162e7578211713de2f98a37b0b846baab7da4e88aae6182e36b58cb77` |

The UPDATE plan reported `maintenance_required: true`; it was submitted with
the explicit maintenance policy. The 1.0.0.0 release remains imported but is
not the final active SEATA release. The final effective snapshot used by the
last checks is `b92fa784943d93bbd7e6ceb58a18b8bf5914848d83e64759213383a28d4e6d9b`.

## Live lifecycle evidence

| Step | Ambari identity | Observed result |
| --- | --- | --- |
| Add `SEATA` and install | request 101, INSTALL task 266 | COMPLETED; service and component `INSTALLED`; archive and check client verified |
| First START on 1.0.0.0 | request 104, task 267 | FAILED; `ValueError: Invalid protected Seata runtime path` in the launcher for the default `/var/log/seata` directory |
| START on 1.0.0.1 | request 105, task 268 | COMPLETED; service and component `STARTED`; systemd active |
| SERVICE_CHECK | request 106, task 269 | COMPLETED; official TM probe, host `node1.ambari-cluster.local`, port 8091, version 2.5.0, JDK 17.0.21.1, branchless XID `192.168.48.3:8091:9862548460896257`, begin=Begin, rollback=Finished |
| VERSION_CHECK | request 107, task 270 | COMPLETED; archive SHA-512, check-client SHA-512, server jar SHA-256 `1eee5700a5651ca6bedb4b36a3c10287244488d6cb0dbb00c60c17fd026c945a`, 10 verified files |
| Save configuration without restart | service config version 2, tag `SEATA_LIVE_1797260841361` | `heap_size` changed from `2048m` to `1536m`; note `Seata acceptance: change heap_size without restart` |
| SERVICE_CHECK after save | request 108, task 271 | FAILED as expected; stage `configuration`, "Seata saved runtime configuration has not been applied" |
| STOP | request 109 | COMPLETED; service and host role `INSTALLED`; systemd inactive; 8091 free |
| SERVICE_CHECK while stopped with pending config | request 110, task 273 | FAILED as expected; stage `configuration` (saved runtime configuration not applied) |
| START to apply saved config | request 111, task 274 | COMPLETED; `configuration_applied: true`, port 8091 reachable |
| SERVICE_CHECK after restart | request 112, task 275 | COMPLETED; branchless XID `192.168.48.3:8091:9862549273059329`; runtime and JVM show `-Xms1536m -Xmx1536m` |
| Clean STOP | request 113 | COMPLETED; service and host role `INSTALLED`; systemd inactive; 8091 free; `/var/lib/seata/data/sessionStore/8091/root.data` retained |
| SERVICE_CHECK while stopped | request 114, task 277 | FAILED as expected; stage `systemd`, "Seata unit is not active on node1.ambari-cluster.local" |
| START after clean stop | request 115, task 278 | COMPLETED; service/component `STARTED`; systemd active |
| SERVICE_CHECK | request 116 | COMPLETED |
| Start of port-conflict test | request 117 | STOP accepted; service stopped. The Ambari server was observed restarting during this interval (not initiated by this agent); no port squatter was started and the live port-conflict test was not completed. |
| START after Ambari restart | request 123, task 304 | COMPLETED; service/component `STARTED`; systemd active; snapshot `b92fa784...` |
| Final SERVICE_CHECK | request 124, task 305 | COMPLETED; branchless XID `192.168.48.3:8091:9862553179209729`, host `node1.ambari-cluster.local`, port 8091, version 2.5.0, JDK 17.0.21.1, file store `/var/lib/seata/data/sessionStore` |
| Final VERSION_CHECK | request 125, task 306 | COMPLETED; software 2.5.0, JDK 17.0.21.1, pinned archive and check-client SHA-512 |

Final observed state: service `SEATA` `STARTED`, component `SEATA_SERVER`
`STARTED`, host role `STARTED`; `ambari-seata.service` active; port 8091
listening; service configuration version 2 with `heap_size=1536m`; session
store and its `root.data` retained. The final service check and version check
used effective snapshot
`b92fa784943d93bbd7e6ceb58a18b8bf5914848d83e64759213383a28d4e6d9b`.

## Additional validation

- Focused tests: `python3 -m unittest tests.test_seata -v` ran 21 tests, OK.
- Full suite: `python3 -m unittest discover -s tests` ran 121 tests, OK
  (skipped=1).
- Static validation:
  `ambari-mpack --json validate mpacks/seata` returned STATIC for version
  `1.0.0.1` (16 files).
- Builds: the 1.0.0.1 archive and bundle digests were reproduced by a second
  build. The 1.0.0.0 build was also reproduced before the version update.
- Unit coverage includes managed YAML rendering and rejections, placeholders,
  non-file registry/config/store providers, console/security sections, path/
  port/node/heap validation, digest markers, launcher command construction,
  launcher log-root equality, installed jar version, official client digest,
  platform guard, pinned build inputs, configure transaction, service-check
  success and failure stages, TM probe identity, start idempotency, pending-
  configuration restart, port conflict and data retention.
- The official `seata-all` client was run in Java source mode. The JDK 17
  headless package includes `jdk.compiler`; Java source mode was checked on
  node1. The live service checks used the JDK 17 runtime and produced real
  branchless TC transactions.

## Boundary and remaining work

The live run covered single-node file mode on Rocky Linux 8 x86_64,
BIGTOP/3.3.0, install, start, service check, version check, a configuration
change that required a restart, stop/start recovery, a stopped-unit failure,
and data retention. It did not complete a live port-conflict test after the
Ambari server restart; that path is covered by the unit tests. Browser UI
acceptance, the Ambari Add Service wizard, the console/naming server, Raft,
database/Redis stores, external registries, multi-node HA, BIGTOP 3.6.0 and
ARM64 were not exercised and are not claimed.

The package README embedded in the 1.0.0.1 archive was authored before this
live run and still says live acceptance is pending. This record is the
authoritative live result. `source.json` retains
`validation_status: IMPLEMENTED_PENDING_ACCEPTANCE` following the repository's
lab-record convention; it was not changed because modifying the package after
the 1.0.0.1 import would require another management-pack version. A future
version can update the package README wording.

No Nexus upload and no `git push` were performed. The service was left
`STARTED`; the acceptance changed `heap_size` to `1536m`. If the operator wants
the package default, save `2048m` and restart the service.

# Oracle AI Database 26ai Free 23.26.4 Single-Node Ambari Service Acceptance Record

This is a lab acceptance record for `mpacks/oracle` on `ambari-cluster`, not an
Apache release certification and not a production or HA certification. The
service manages one instance of Oracle AI Database 26ai Free on one host. Oracle
Free does not provide RAC, Data Guard, multiple instances, TLS/TCPS, wallets,
APEX, ORDS, Enterprise Manager Express, patches or Oracle Support.

**Current status: `DEPLOYED / ACCEPTED_WITH_LIMITATIONS`.**

The final deployed management pack is **`oracle` 1.0.0.2** (extension
`ORACLE/1.0`, service `ORACLE`, component `ORACLE_SERVER`, cardinality `1`).
It was statically validated, unit tested, built twice, imported, activated and
checked on `node4` in the existing `ambari-cluster`. The initial `1.0.0.0`
release exposed a missing `import sys` in the Ambari observer entry point;
`1.0.0.1` fixed it and created the database; `1.0.0.2` added verifiable service
check evidence and a stopped-database `VERSION_CHECK` failure. The final package
version is `1.0.0.2`.

Source requirements are in
[2026-12-16-oracle-mpack-prompt.md](../../docs/2026-12-16-oracle-mpack-prompt.md).
The package is in [mpacks/oracle](../mpacks/oracle/README.md). The two Oracle
RPMs are not included in the management pack or bundle.

## Environment

| Item | Value |
| --- | --- |
| Date | 2026-12-16 (Asia/Shanghai) |
| Target host | `fireflyer@192.168.100.103` |
| Ambari | 3.1.0.0-SNAPSHOT, HTTP on `127.0.0.1:28080` |
| Cluster | `ambari-cluster`, ID 2, BIGTOP/3.3.0, `security_type=NONE` |
| Deployment host | `node4.ambari-cluster.local`, Rocky Linux 8.10 x86_64 container, systemd |
| Final component | `ORACLE_SERVER`, cardinality `1`, service `ORACLE` |
| Final states | Service `STARTED`; host component `STARTED`; `oracle-free-26ai.service` active and enabled |
| Database | CDB `FREE`; PDB `FREEPDB1`, `READ WRITE`; instance `FREE`, `OPEN` |
| Listener | `LISTENER`, TCP `1521` inside the container; no host 1521 listener/publish |
| Software | Oracle AI Database 26ai Free `23.26.4`; main RPM release `1`; preinstall `1.0-1.el8` |
| Oracle Home | `/opt/oracle/product/26ai/dbhomeFree` |
| Data | `/opt/oracle/oradata/FREE` (under `/opt/oracle/oradata`) |
| Host resources | 125.65 GiB RAM total, 46.44 GiB available at install; `/dev/shm` 64 MiB; no swap; 92 GiB free on `/` at final checks |
| Source working tree | local `plugins/ambari-mpacks/mpacks/oracle`; target staging `/home/fireflyer/work/oracle-work` |
| Final deployed release | `oracle/1.0.0.2` |
| Final effective definition snapshot | `563eae2eec0f0a4dff1fb218bcdadb3a9fe054ee3de553325ce531aac3ef1134` |
| Password | Generated 18-character vendor-safe SYS password; stored only in Ambari's PASSWORD property and `/home/fireflyer/.config/oracle.env` (mode 0600); not recorded here |

The `1.0.0.0`, `1.0.0.1` and `1.0.0.2` releases all exist in the Ambari
management-pack store. The active release at completion is `oracle/1.0.0.2`.
The extension binding is `ORACLE/1.0` to `BIGTOP/3.3.0`.

## Version History

| Management pack | Change | Live result |
| --- | --- | --- |
| `oracle/1.0.0.0` | Initial implementation | Imported as operation `d1de8b8a-4192-49fd-88f6-ea41a93f2f81` (plan `c07a00fd-2419-44b9-a224-c3807aa54ab1`, generation 174, snapshot `a7be8470ea9ba610d683d72f2fa057475b5f016e96638deb4915bd2683202bb7`). Enabled by direct mutation plan `9e4c9ade-ca3a-4f35-b4a3-3b3b19b37726` / operation `8ff152ef-fe0f-4e4a-8fa7-811f18630925` (generation 175, snapshot `e2e3ed2ff9ddfe53516d634687d80323f372ac50320170b34be0b2f763debd4d`). ADD_SERVICE request 534 / task 1017 could not install because `runtime.py` used `sys.argv` without importing `sys`; the observer produced no result and the task repeatedly failed. The failed request was aborted and no Oracle package was installed by this release. |
| `oracle/1.0.0.1` | Added `import sys` and the observer main test | Imported as operation `c77ce387-437c-4709-9a73-4cbedc3e33ab` (plan `8e46accf-c8ab-46ec-9e5b-0db6e72a315d`, generation 179, snapshot `89439c57c2182197ae049e0285e607427aadb5bd701651b1cd4659ad3ef605f1`). Activated with plan `7549075e-621f-442c-9e3c-e446877afdbc` / operation `72405259-cd3d-433b-9d41-799632b6d10f` (generation 180, snapshot `de2d6888a3236f0cdd22e0264fdb93da9c693f5208c453626ccaa97ac8c9f75a`). Reinstall request 553 / task 1037 failed while fetching the Oracle RPM (`URLError`); request 554 / task 1038 was aborted after the Oracle CDN downloaded only about 8 MiB in about five minutes. The managed cache was then seeded from the project's previously downloaded, SHA-256-verified copies, and reinstall request 559 / task 1043 succeeded. START request 560 / task 1044 created the database. This release remained active for the initial service check 561 / task 1045. |
| `oracle/1.0.0.2` | Final release; adds service-check evidence (`sid`, `pdb`, `listener_port`, `datafile_dest`, config digests, explicit password fingerprint/authentication flags); makes `VERSION_CHECK` fail when a configured database is not running; adds an observer main test and a stopped-version test | Imported as operation `392e60b8-e213-474d-9492-ac3035e23017` (plan `197014f7-7eb0-40d2-bfa3-02f1f0211a08`, generation 183). Activated with plan `38eadd8a-eee7-4442-b015-ce0e3cdcfdd4` / operation `e109b4a8-e7c8-4e70-8f22-cc8e0054b4f2` (generation 184, effective snapshot `563eae2eec0f0a4dff1fb218bcdadb3a9fe054ee3de553325ce531aac3ef1134`). This is the final active release and the one exercised by the final checks. |

The `1.0.0.0` failure was an integration-only defect: the focused unit tests
and disposable-container prototype had invoked `runtime.py` directly, so they
did not execute the Ambari observer's `main()` path. The new
`test_main_writes_identified_result` test would fail with the missing import.

## Build Artifacts

Final build command:

```sh
cd /home/fireflyer/work/oracle-work
/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack \
  --json build --packs oracle --repository . \
  --output dist-oracle --bundle oracle
```

| Artifact | SHA-256 |
| --- | --- |
| `oracle-1.0.0.2.tar.gz` | `4eabc24a287c29142e43ba820c7b29be006f08939d9ec13848867e92ae3f95ee` |
| `oracle.bundle.tar.gz` | `7b44c41ebfba8f41d05380957dea8970449bd96c717bfb42e09c86dcede102cd` |

A second, independent build into `dist-oracle-check` produced the same two
digests. The archive was inspected for the expected Oracle extension/service
files and for the absence of `._*`, `__pycache__` and `.pyc` entries. The
archive contains no Oracle RPMs, RPM cache, credentials or database password.
Historical 1.0.0.1 artifacts were `oracle-1.0.0.1.tar.gz`
(`b90a0b45533cf052df961bba19e268b2cde461352f36737db427bab5bb53c106`) and
`oracle.bundle.tar.gz`
(`11e2c54e90e708199142f5c445aa2beb6d538c933c25e8035aed6792a43bfc23`).

## Implementation Summary

- One `ORACLE_SERVER` per cluster, cardinality `1`. The service creates a
  single-instance Free database; RAC, Data Guard, multiple instances, client
  load balancing and multi-host topology are not implemented.
- Installation verifies the pinned preinstall and main RPM size and SHA-256,
  then runs `dnf -y install --nogpgcheck` on those verified local files.
- First START runs the vendor `/etc/init.d/oracle-free-26ai configure` as root
  with the password on standard input, creates CDB `FREE` and PDB `FREEPDB1`,
  then starts the vendor systemd unit and verifies SQL/listener readiness.
- Lifecycle actions (`install`, `configure`, `start`, `stop`, `status`,
  `service_check`, `version_check`) use the shared Ambari mpack observation
  protocol with the definition snapshot and execution ID. The structured result
  identity is validated before it is accepted.
- The service check uses local Oracle OS authentication as `oracle`; it does not
  transmit the SYS password or verify SYS login over Oracle Net. Its result
  records `password_fingerprint_checked: true` and
  `password_authentication_checked: false`.
- The management pack code is Apache-2.0. Oracle software is under the Oracle
  Free Use Terms and Conditions and is not redistributed in the pack or bundle.

The final package README documents the full configuration contract, initial
versus restart-sensitive settings, refusal of unmanaged installations, safety
checks and known limits. The pack has no Quick Links and no web endpoint;
Health checks use the Oracle listener and SQL.

## Isolated Prototype Evidence

Before the cluster ADD_SERVICE, a disposable Rocky 8.10 x86_64 container
(`oracle-proto`, later removed) on the target host installed the same RPMs,
created the database and exercised start/stop/status and configuration/password
drift rejection. Evidence logs remain under
`/home/fireflyer/work/oracle-proto-evidence/`.

- `oracle-proto-install.log` recorded the verified RPM installation and
  preinstall effects.
- `oracle-proto-configure.log` showed `/dev/shm` 64 MiB, listener configuration,
  DBCA `7%` through `100%`, and completed database creation.
- `FREE.log` showed DBCA running from `2026-12-15 18:48:51 UTC` to
  `2026-12-15 19:06:20 UTC` (about 17.5 minutes) on the disposable container.
- `status.txt` showed both Oracle RPMs installed, `/dev/shm 64M`, `enabled`,
  listener port 1521, `INSTANCE FREE OPEN`, `DATABASE FREE READ WRITE`, and
  `PDB FREEPDB1 READ WRITE`.
- The same final validation sequence showed `V$INSTANCE.VERSION = 23.0.0.0.0`
  while `V$VERSION` carries the 26ai 23.26.4 banner; the pack uses the banner
  and RPM version for version checks.

The prototype also recorded a harmless vendor warning
`/sbin/ss: No such file or directory` from the init script. It ran with
`/dev/shm` at 64 MiB and no swap; no container rebuild was needed.

## Static Validation, Unit Tests And Build

```sh
cd /home/fireflyer/work/oracle-work
/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack --json validate mpacks/oracle
python3 -m unittest tests.test_oracle -q
python3 -m unittest discover -s tests
```

Results:

- `ambari-mpack validate`:
  `{"files":15,"name":"oracle","schema_version":1,"validation":"STATIC","version":"1.0.0.2"}`.
- Oracle-focused tests: **21 tests OK**. The suite covers package metadata,
  source URLs/sizes/hashes, password policy and fingerprinting, sysconfig
  rendering and validation, initial/permanent settings, unmanaged-install
  protection, RPM cache and download failure, install/configure/start/stop/
  status/version state transitions, host assignment, listener and SQL facts,
  service-check output and secret exclusion, configuration/password drift,
  stopped-database version check, and the observer request/result identity.
- Full repository suite: **403 tests OK (skipped 1)**.
- All package `.py` files compiled with the target's
  `/usr/libexec/platform-python` (Python 3.6.8).
- Two independent 1.0.0.2 builds produced identical hashes. The archive
  contains no `._*`, `__pycache__` or `.pyc` entries.

## Live Ambari Operations

### Catalog, import, enable and update

The `GET /api/v1/mpack_services` catalog and `ambari-mpack services` did not
return during this work (multiple 60–300 second requests). The operation was
therefore performed with the equivalent management-pack APIs, without
restarting Ambari Server or Agent:

- `oracle/1.0.0.0` import/enable is recorded in the Version History section.
- `oracle/1.0.0.1` was imported, then activated with an `UPDATE` that replaced
  the old `oracle/1.0.0.0` active release (operation
  `72405259-cd3d-433b-9d41-799632b6d10f`).
- `oracle/1.0.0.2` was imported as operation
  `392e60b8-e213-474d-9492-ac3035e23017`, then activated with plan
  `38eadd8a-eee7-4442-b015-ce0e3cdcfdd4` / operation
  `e109b4a8-e7c8-4e70-8f22-cc8e0054b4f2`. The final effective snapshot is
  `563eae2eec0f0a4dff1fb218bcdadb3a9fe054ee3de553325ce531aac3ef1134`.
- Because the catalog view was unavailable, no `mpack_service_plans` deployment
  record was created. The extension was activated and bound, then the service
  was added with the standard ADD_SERVICE API. The service-catalog identifier
  computed from the release/archive/service/stack inputs for the final release
  is `f5b9b7a84ef848b33c8e49db142192eba4ee656b038671f79f4e4c6b56a4d6f7`
  (derived, not read from the unavailable endpoint). The confirmed provider
  release ID is `oracle/1.0.0.2`.

### ADD_SERVICE, package installation and first start

- Standard ADD_SERVICE request 534 created the `ORACLE` service and
  `ORACLE_SERVER` component on `node4.ambari-cluster.local` with
  `provision_action=INSTALL_ONLY`. Request 534 / task 1017 failed on the
  1.0.0.0 missing `sys` import. The request was aborted; the service object was
  retained for reinstall.
- `1.0.0.1` reinstall request 553 / task 1037 failed during the Oracle CDN
  download (`<urlopen error [Errno 0] Error>`). A second attempt, request 554 /
  task 1038, was aborted because the CDN delivered only about 8 MiB in about
  five minutes. The managed cache was seeded from
  `/home/fireflyer/work/oracle-rpm-cache` after verifying the two SHA-256
  values (main
  `2d8e6e9e1a8b65b1f7f77295db4856a81262f9e77efe235ee3edd3f714e1bae1`, size
  1,528,894,184; preinstall
  `050f1c3f3214f5979519147d08661d5670317288bd9a09d0863f3419206158e4`, size
  30,036). The package still performed its own size and digest verification of
  the cached files before installing them. This was a deployment cache
  pre-seed, not an artifact integrity bypass.
- Reinstall request 559 / task 1043 succeeded with the `1.0.0.1` observation:
  RPMs `oracle-ai-database-free-26ai-23.26.4-1.x86_64` and
  `oracle-ai-database-preinstall-26ai-1.0-1.el8.x86_64`, Oracle Home, init
  script and receipt were present. The task ran with definition snapshot
  `b345ad5684aec849edab33f23d8fd93efaea07acf9c4f81d4cc04a3cced8ef2d`.
- START request 560 / task 1044 completed. There was no separate CONFIGURE
  Ambari task; START invoked the vendor configure script and DBCA, creating
  `FREE` and `FREEPDB1`. The task's observation recorded `database_created:
  true`, listener port 1521, `FREEPDB1 READ WRITE`, the expected banner and
  `config_sha256` `97597a84d246fef320c4eb38e4fd2fda971c97a862a29cb2be47a3befbcd02b5`.
  The final `1.0.0.2` service-check/version path was then activated.
- The database creation was awaited with the Ambari command/timeout policy
  (install/start observer timeout 7200 seconds). The service was installed on
  node4 only.

### Installation receipt and host effects

The root-owned receipt is `/var/lib/ambari-mpacks/oracle/install.json` (mode
0600). It records the installed RPMs, pinned source URLs/hashes, host,
installation time, resources and the sysctl values before and after the vendor
preinstall script. It contains no password.

| sysctl | Before install | After install |
| --- | --- | --- |
| `fs.aio-max-nr` | `65536` | `1048576` |
| `fs.file-max` | `6553600` | `6815744` |
| `kernel.sem` | `32000 1024000000 500 32000` | `250 32000 100 128` |
| `kernel.shmall` | `18446744073692774399` | `1073741824` |
| `kernel.shmmax` | `18446744073692774399` | `4398046511104` |
| `net.ipv4.ip_local_port_range` | `32768 60999` | `9000 65535` |
| `kernel.panic_on_oops` | `1` | `1` |
| `kernel.shmmni` | `4096` | `4096` |

The preinstall RPM changed shared host-kernel settings, PAM/limits and the
Oracle user/group as expected; this was authorized and is recorded in the
receipt. `/dev/shm` remained 64 MiB and no swap was present. The Oracle data
files were under `/opt/oracle/oradata`; after successful DBCA the datafile count
reported by SQL was 11.

## Final Service Checks

Final `SERVICE_CHECK` request **576 / task 1060** returned `COMPLETED` with
`outcome=APPLIED` on node4. The structured observation reported:

- `software_version: 23.26.4`, `sid: FREE`, `pdb: FREEPDB1`,
  `listener_port: 1521`, `datafile_dest: /opt/oracle/oradata`;
- instance `FREE` `OPEN`; database `FREE` `READ WRITE`; PDB `FREEPDB1`
  `READ WRITE`;
- banner `Oracle AI Database 26ai Free Release 23.26.4.0.0 - Develop, Learn,
  and Run for Free`;
- listener port 1521, instance `FREE READY`, and services including lowercase
  `freepdb1`;
- `configuration_applied: true`;
- `password_fingerprint_checked: true` and
  `password_authentication_checked: false`;
- `sysconfig_sha256: b6fcb0de8081ae7e948859a97b7d5ce2913a04ed1ba6a8b45d5ec2b35b941aae`
  and applied configuration digest
  `97597a84d246fef320c4eb38e4fd2fda971c97a862a29cb2be47a3befbcd02b5`;
- installed RPMs matching the pinned 26ai 23.26.4 main and preinstall packages.

`VERSION_CHECK` request **575 / task 1059** returned `COMPLETED` and verified the
installed RPM/Home and the running banner. The database compatibility view
`V$INSTANCE.VERSION` is `23.0.0.0.0`; the 26ai release is correctly reported by
`V$VERSION.BANNER` and the RPM.

The final service state was `STARTED`. The host component was `STARTED` with
desired state `STARTED`. The vendor unit `oracle-free-26ai.service` was active
and enabled. The host has no listener on 1521; only the container's node4
listener is bound to `*:1521`.

### Lifecycle and data retention

- Stop request **564 / task 1048** completed (`stopped: true`,
  `database_remains: true`) and moved the service to `INSTALLED`.
- SERVICE_CHECK **565 / task 1049** failed while stopped as expected; the
  observation reported an unavailable database/listener and stage
  `service_check`.
- Start request **566 / task 1050** completed with `database_created: false`;
  the instance and PDB returned to `OPEN`/`READ WRITE`, and the listener
  returned to port 1521.
- A marker table `SYSTEM.ORACLE_ACCEPTANCE_PROBE` was created in `FREEPDB1`
  before the stop. After the restart, the row `PROBE|1|retained-after-stop-start`
  was still returned. The probe table was then dropped.
- SERVICE_CHECK **567 / task 1051** completed after the restart. The final
  checks above were executed after the probe cleanup.

### Configuration and credential drift

The tests changed only the `ORACLE` service configuration and restored the
original configuration afterwards. No database file was deleted and no data
was recreated.

| Test | Config request | SERVICE_CHECK result | Restoration |
| --- | --- | --- | --- |
| `DB_DOMAIN` changed to `acceptance.example` without restart | `ORACLE_ACCEPTANCE_DRIFT_1797365532`, version 2 | Request **568 / task 1052** failed with `The Oracle creation settings differ from the applied settings; a database recreate is required` (`stage: configuration`, `requires_database_recreate: true`) | `ORACLE_ACCEPTANCE_RESTORE_1797365555`, version 3; check **569 / task 1053** passed |
| A different valid SYS password saved without recreating the database | `ORACLE_ACCEPTANCE_PASSWORD_1797365587`, version 2 | Request **570 / task 1054** failed with `oracle_sys_password differs from the password recorded at database creation; manual Oracle password rotation is required` (`requires_password_rotation: true`) | `ORACLE_ACCEPTANCE_PASSWORD_RESTORE_1797365614`; check **571 / task 1055** passed |
| Weak password | `ORACLE_ACCEPTANCE_WEAK_PASSWORD_1797365672` | Request **572 / task 1056** failed with the 12–30 character/complexity policy error | Original value restored; subsequent tests continued from the restored credential |
| Missing password | `ORACLE_ACCEPTANCE_MISSING_PASSWORD_1797365692`, version 6 | Request **573 / task 1057** failed with the same password-policy validation (empty/missing value rejected) | `ORACLE_ACCEPTANCE_PASSWORD_RESTORE_1797365713`, version 7; check **574 / task 1058** passed |

Final desired configuration tags are `oracle-conf`
`ORACLE_ACCEPTANCE_RESTORE_1797365555` (version 3) and `oracle-env`
`ORACLE_ACCEPTANCE_PASSWORD_RESTORE_1797365713` (version 7). The subsequent
final SERVICE_CHECK 576 and VERSION_CHECK 575 passed. The password is not included in process arguments, task observations, logs,
README, bundle or this record; Ambari stores it as a PASSWORD property and
delivers it as configuration to the agent.
The SYS password was not verified with a network SYS login; the product
password fingerprint and OS-auth checks were used instead.

### Not executed live

- Browser/UI acceptance was not performed; the service has no web UI or Quick
  Links.
- Oracle Net TLS/TCPS, wallet, APEX, ORDS, EM Express, RAC, Data Guard,
  multi-instance/load-balanced topology and backup/RMAN are not implemented.
- Port-conflict, unmanaged-install, disk-space and `/dev/shm` shortage negative
  paths are covered by unit tests and code review, not by destructive live
  changes on this shared cluster. The live negative tests were stopped-service
  check, immutable configuration drift, changed password and weak/missing
  password.
- SYS password rotation is not automated. Changing the Ambari password without
  an actual Oracle rotation is rejected and requires manual recovery, as tested.

## Known Limitations And Risks

- The deployment is one Free-edition instance, not the requested "multi-node"
  topology if that is read as Oracle RAC or multiple database instances. Oracle
  Free 23.26.4 does not provide RAC, and the service declares cardinality 1.
- Free edition limits: 2 CPUs, 2 GB RAM (SGA+PGA) and 12 GB user data; no
  patches or Oracle Support.
- The preinstall RPM modified shared host-kernel sysctl, PAM and limits. The
  values before and after are recorded in the receipt. No rollback was executed.
  The container did not require `/dev/shm` enlargement or a rebuild.
- No TLS on listener 1521; the database is intended for the cluster-internal
  network only. The host does not publish 1521. This is a lab boundary, not a
  production security claim.
- Service checks authenticate by Oracle OS authentication and compare a stored
  password fingerprint. They do not prove that the SYS password works over
  Oracle Net; a separate least-privilege monitoring account and wallet are not
  included.
- The `mpack_services` catalog API remained unavailable; the active release was
  established by direct lifecycle operations. No `mpack_service_plans`
  deployment record exists for this service. The derived service ID above was
  not read from the endpoint.
- The Oracle CDN delivered the 1.5 GB main RPM too slowly for a bounded install
  on node4. Deployment succeeded after pre-seeding the verified managed cache
  and still performed the package's own size/digest verification. A clean host
  without a cache will download from Oracle and may again be slow.
- The root filesystem was about 90% used (92 GiB free) at the final check;
  Oracle data growth is bounded by the Free-edition limit and should be
  monitored.
- `source.json` remains `IMPLEMENTED_PENDING_ACCEPTANCE`, following the
  repository's immutable-package convention; this acceptance record and the
  package README provide the actual status. The final package version is
  1.0.0.2.

## Nexus Publication

Publication target: `raw` repository,
`ambari-env/oracle/1.0.0.2/` (Nexus at `http://192.168.100.103:8081`).

On 2026-12-16 the initial deliverables were uploaded through the Nexus raw
component API. Authentication was confirmed (HTTP 200); preflight found no
existing destination assets. All seven initial assets were uploaded (HTTP 204)
and then fetched **anonymously** with HTTP 200; the downloaded SHA-256 matched
the local file for each. The seven initial assets were:

| Asset | Anonymous GET | SHA-256 |
| --- | --- | --- |
| `oracle-1.0.0.2.tar.gz` | 200 | `4eabc24a287c29142e43ba820c7b29be006f08939d9ec13848867e92ae3f95ee` |
| `oracle.bundle.tar.gz` | 200 | `7b44c41ebfba8f41d05380957dea8970449bd96c717bfb42e09c86dcede102cd` |
| `oracle-ai-database-free-26ai-23.26.4-1.el8.x86_64.rpm` | 200 | `2d8e6e9e1a8b65b1f7f77295db4856a81262f9e77efe235ee3edd3f714e1bae1` |
| `oracle-ai-database-preinstall-26ai-1.0-1.el8.x86_64.rpm` | 200 | `050f1c3f3214f5979519147d08661d5670317288bd9a09d0863f3419206158e4` |
| `README.md` | 200 | `d10db9f6fa1eeb52bd2cfeb1ed8b867fb96bacc423912079e8042bd35a35896c` |
| `LICENSE` | 200 | `6fcb884c684c264416e1b6557af31c9d4c9ec9ce52f4d5339b88bb2f3055fbbd` |
| `NOTICE` | 200 | `efc4d5fd85148eded4cf506dd476b8d522a269805bb3575b78938a93c93056ba` |

This acceptance record and the generated `SHA256SUMS` are published as the final
two assets in the same directory. No Oracle RPM, password, RPM cache or
credential was placed in the management-pack archive or bundle. The Nexus
upload helper read the lab credential from the existing protected publish helper
and did not write it to the staging tree or to this record.

## References

- Requirement document:
  [2026-12-16-oracle-mpack-prompt.md](../../docs/2026-12-16-oracle-mpack-prompt.md)
- Package README and configuration/lifecycle contract:
  [mpacks/oracle/README.md](../mpacks/oracle/README.md)
- Oracle Free terms and download information:
  <https://www.oracle.com/database/free/get-started/>
- Oracle AI Database 26ai Free documentation:
  <https://docs.oracle.com/en/database/oracle/oracle-database/26/xeinl/>

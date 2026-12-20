# Apache Doris 4.1.5 Service Store Acceptance Record

This record covers the implementation, static validation, unit tests and packaging
of `mpacks/doris` version `1.0.2.0`, plus the live x86_64 deployment acceptance
performed on 2026-12-15. It is lab evidence, not an upstream Apache release
certification. The implementation sections below were written on 2026-12-14; the
live deployment section was added after the deployment run. Browser UI acceptance,
Nexus upload and git push were not performed.

## Scope

| Item | Value |
| --- | --- |
| Date | 2026-12-14 |
| Repository worktree | `/home/fireflyer/work/ambari-mpacks-worktrees/doris` |
| Branch / base | `agent/20261214-doris` / `81bbf24` |
| Target stack | `BIGTOP/3.3.0` |
| Service / extension | `DORIS` / `DORIS/1.0` |
| Components | `DORIS_FE` (1), `DORIS_BE` (1), may share a host |
| Managed software | Apache Doris `4.1.5`, Apache-2.0 |
| Primary target | Rocky Linux 8.10 x86_64 with systemd |
| Secondary architecture | aarch64 official distribution selected per host; not live-tested |
| Management-pack version | `1.0.2.0` (incremented from `1.0.1.0`) |
| Live deployment date | 2026-12-15 |
| Live deployment worktree / branch | `/home/fireflyer/work/ambari-mpacks-worktrees/dorisfix` / `agent/20261215-dorisfix` (based on `agent/20261214-doris`) |
| Live deployment target | `ambari-cluster` (ID 2), `BIGTOP/3.3.0`, Rocky Linux 8.10 x86_64 |

The single-FE/single-BE topology is preserved. No multi-node, HA, replication,
Broker, cloud, TLS-authentication, automatic-scale or schema-upgrade feature is
claimed. The previous `1.0.1.0` package source (Doris 4.1.4, ARM64) remains in
Git history; at the time `1.0.2.0` was produced the store had no imported Doris
definition, so incrementing the version did not overwrite a published bundle.

## Software Provenance

| Item | Value |
| --- | --- |
| Tag / commit | `4.1.5-release` / `d1cbb760d2680b17f8971c3bf396e94f1adbf32b` |
| Official download page | `https://doris.apache.org/download/` (4.1.5 presented as Stable) |
| x86_64 URL | `https://apache-doris-downloads.oss-accelerate.aliyuncs.com/apache-doris-4.1.5-bin-x64.tar.gz` |
| x86_64 SHA-512 | `ec7660a4cef05ec9134914941bb6c2f3df0d5c19319b31469fdc1b0edb7da697f225669a3f31f749178b15df5ef2bfca0cd985726c1c029bbab133eb5cb371b6` |
| x86_64 compressed bytes | `4323043285` |
| aarch64 URL | `https://apache-doris-downloads.oss-accelerate.aliyuncs.com/apache-doris-4.1.5-bin-arm64.tar.gz` |
| aarch64 SHA-512 | `00ac18195fe23268276757cfd16e3a490e6dc7470348c553a5baf8f933aa0e7cd84c7a01fbe8fb3d5821686cff07242aef40436c553ebd3b4599ca3b49b35d3f` |
| aarch64 compressed bytes | `4414472687` |

Provenance checks performed on the target host:

- A HEAD on the x86_64 URL returned HTTP 200, `Content-Length: 4323043285` and
  `Last-Modified: Mon, 12 Oct 2026 03:10:05 GMT`; the adjacent `.sha512` object
  returned the hash above.
- The x86_64 archive was downloaded to a temporary path, its size was
  `4323043285` bytes and `sha512sum` returned the pinned value above. The
  archive top-level member is `apache-doris-4.1.5-bin-x64`; it contains 1759
  members with 7,187,881,023 file bytes. The required members
  `fe/bin/start_fe.sh` (15,671 bytes), `fe/lib/doris-fe.jar` (33,747,273),
  `fe/conf/fe.conf` (3,641), `be/bin/start_be.sh` (20,937),
  `be/lib/doris_be` (2,793,593,800) and `be/conf/be.conf` (4,813) are present.
- The aarch64 URL returned HTTP 200 with `Content-Length: 4414472687`; its
  `.sha512` object returned the pinned aarch64 hash. The aarch64 archive itself
  was not downloaded and its SHA-512 was not recomputed in this run.
- `git ls-remote https://github.com/apache/doris.git refs/tags/4.1.5-release`
  returned the commit above. The historical 4.1.4 ARM64 object under the old
  `apache-doris-releases` bucket returned HTTP 403 during this run; 1.0.2.0 uses
  the current `apache-doris-downloads` objects instead of reusing that URL.

The 4.1.5 x86_64 archive was inspected for layout only. A temporary copy was
removed after recording these observations; it is not part of the repository.

## Changes From 1.0.1.0

- Bumped the management-pack version to `1.0.2.0`, incremented `release.json`,
  and moved the managed software to Doris 4.1.5 with its source tag/commit.
- Added per-architecture URL, SHA-512, archive prefix and size selection. A host
  selects exactly one official archive from `platform.machine()`; the runtime and
  `source.json` keep the x86_64 and aarch64 metadata separate. A `binary_url`
  mirror still has to match the selected architecture's pinned digest.
- Added the local `doris_archive.py` wrapper for the repository-wide
  `verified_archive` helper, which still carries its historical ARM64 platform
  guard. The wrapper checks for Linux x86_64/aarch64, lifts the shared guard for
  the shared installer call and restores it in `finally`; the shared helper is
  unchanged.
- Added software-filesystem and data-filesystem space preflights, a readable
  BE `vm.max_map_count`/swap prerequisite check, `priority_networks` host
  binding from the assigned name's unique IPv4 `/32`, and systemd
  `LimitNOFILE=655350` / `LimitNPROC=65536`.
- Changed the `java_home` default to the Rocky Linux alternatives path
  `/usr/lib/jvm/jre-17-openjdk`, which resolves to the installed JDK 17.
- Made the FE `fe_heap_size` basic setting effective for Java 17 by rewriting the
  `-Xmx`/`-Xms` tokens of `JAVA_OPTS_FOR_JDK_17` instead of using the ignored
  `JAVA_OPTS` environment value.
- Added configuration content validation for empty content and unresolved
  `{{...}}` placeholders, and added a per-role applied-configuration marker with
  STATUS reporting, START restart detection and SERVICE_CHECK enforcement.
- SERVICE_CHECK now verifies FE/BE native version strings contain 4.1.5, all
  managed FE/BE listener ports, and the native `SHOW FRONTEND CONFIG` /
  `SHOW BACKEND CONFIG` values for the managed ports, metadata and storage paths.
- Root bootstrap uses `SET PASSWORD = PASSWORD(...)` for the built-in
  `'root'@'%'` identity documented for 4.1.5; the password is still supplied only
  through the Ambari PASSWORD property and is not written to files or output.

The service and component names, extension version, configuration type names,
port defaults, data paths (`/var/lib/doris`) and single-FE/BE topology remain
compatible with the earlier package.

## Static, Unit and Package Verification

All commands below ran on `fireflyer@192.168.100.103` in the assigned worktree.

| Step | Command | Result |
| --- | --- | --- |
| Static validation | `ambari-mpack --json validate mpacks/doris` | `files: 18`, `validation: STATIC`, `version: 1.0.2.0` |
| Focused tests | `python3 -m unittest tests.test_doris -v` | 22 tests, `OK` |
| Repository tests | `python3 -m unittest discover -s tests` | 115 tests, `OK (skipped=1)` |

The focused tests cover architecture/version/source metadata, per-architecture
archive selection, the shared platform-guard wrapper, full native content and
FE heap rendering, empty/placeholder rejection, Java 17 and credential
validation, FE identity/bootstrap, BE host prerequisites, port placement and
occupancy, systemd file limits, applied-configuration markers and stale-unit
restart, service-check inventory/version/configuration/owned SQL, cleanup
failure, authentication failure, disk preflight and data preservation through
configure. Some failure paths still require live acceptance because they depend
on an installed Doris runtime.

Final build commands (run twice, including a second output directory, to confirm
deterministic results):

```text
ambari-mpack --json build --packs doris --repository . \
  --output /tmp/doris-dist-1.0.2.0 --bundle doris
ambari-mpack --json build --packs doris --repository . \
  --output /tmp/doris-dist-1.0.2.0-b --bundle doris
```

| Artifact | SHA-256 |
| --- | --- |
| `/tmp/doris-dist-1.0.2.0/doris-1.0.2.0.tar.gz` | `dc3d3afde185ea267748f37fd1c67fc4930aa7652d9e3a777c3b14621948d39e` |
| `/tmp/doris-dist-1.0.2.0/doris.bundle.tar.gz` | `bd3fb3b67fde9fdad342cead905a814a9908128570ffc5d265d61c0110d0d426` |
| bundle member `bundle.json` | `24320d909f542da9c100dfb14f4602891cda1ceb16d1c48066b801abc090c26d` |
| bundle member `mpacks/doris-1.0.2.0.tar.gz` | `dc3d3afde185ea267748f37fd1c67fc4930aa7652d9e3a777c3b14621948d39e` |

Both builds reported identical archive and bundle digests. The mpack archive has
26 members and contains no `__pycache__`, AppleDouble `._*` or `.DS_Store`
entries. The bundle has the expected two members. The build output directories
are temporary build evidence, not committed repository content.

## Live Deployment Acceptance (2026-12-15)

The `1.0.2.0` package was deployed from the build below into cluster
`ambari-cluster` (ID `2`, `BIGTOP/3.3.0`) on Rocky Linux 8.10 x86_64. No package
code was changed and no new management-pack version was issued. The live worktree
was `/home/fireflyer/work/ambari-mpacks-worktrees/dorisfix` on branch
`agent/20261215-dorisfix` (created from `agent/20261214-doris`).

### Build Artifacts

| Artifact | SHA-256 |
| --- | --- |
| `doris-1.0.2.0.tar.gz` | `dc3d3afde185ea267748f37fd1c67fc4930aa7652d9e3a777c3b14621948d39e` |
| `doris.bundle.tar.gz` | `bd3fb3b67fde9fdad342cead905a814a9908128570ffc5d265d61c0110d0d426` |

Built with
`ambari-mpack --json build --packs doris --repository /home/fireflyer/work/ambari-mpacks --output /home/fireflyer/work/doris-deploy-dist --bundle doris`.
`ambari-mpack --json validate mpacks/doris` returned `files: 18`,
`validation: STATIC`, `version: 1.0.2.0`.

### Topology And Node Placement

The single-FE / single-BE topology was deployed on separate worker containers,
not on the busy master node1:

| Component | Host | Ports |
| --- | --- | --- |
| `DORIS_FE` | `node3.ambari-cluster.local` (192.168.48.5) | HTTP `8030`, RPC `9020`, MySQL `9030`, edit-log `9010` |
| `DORIS_BE` | `node2.ambari-cluster.local` (192.168.48.4) | service `9060`, HTTP `8041`, heartbeat `9050`, BRPC `8060` |

`node2` already had YARN ResourceManager on `8030` and YARN NodeManager on
`8040`; `node3` already had YARN NodeManager on `8040`. To avoid touching those
services, FE was placed on `node3` with its default FE ports, and BE was placed on
`node2` with `be_http_port=8041` (`doris-env`) while the required MySQL port
`9030`, heartbeat port `9050` and other BE ports remained at their defaults.
`node1` was not used for Doris. Java 17 and `python3-PyMySQL` were installed from
AppStream on both nodes with `--disablerepo=BIGTOP-3.3.0-repo-1`; the Ambari
install task then skipped the already-present packages. No other service was
stopped, restarted or state-changed. The standard Ambari component INSTALL action
did run its normal platform hooks on the target nodes; the agent logs show
`/etc/hadoop/conf/core-site.xml` was regenerated from the cluster's HDFS
configuration. The Doris package itself only wrote Doris paths.

### Deployment Operations And Results

| Operation | ID / request | Result |
| --- | --- | --- |
| IMPORT | operation `7c0557a5-6750-467d-b1da-680bb4ce4e76`, plan `ab03ffe8-3071-4eb4-a84a-03d2cd560e38`, generation `87` | `SUCCEEDED`; effective snapshot `b6d4cb6992da0b2fae1349e8efbea408b64371d0b6fa7af384dbb39b823593d0` |
| Service catalog | `GET /api/v1/mpack_services` | `DORIS` service id `c371201c8e4245c8a983dc2fd2be40768f544b8031d06e22123a71e96d56ca0b`, `release_id=doris/1.0.2.0`, `service_version=4.1.5`, `stack_name=BIGTOP`, `stack_version=3.3.0`, `enabled=true`, binding `DORIS/1.0` |
| ENABLE | operation `9bf727de-a4e7-4e0e-a137-b546e91c1795`, plan `c4fcbb6e-8dc6-449c-aba1-aafbb3340c66`, generation `88` | `SUCCEEDED`; effective snapshot `cf045f1580cfdf82bed029a79d2aebde8107b5eaaa660920b8ac449eb82d2631`; release `doris/1.0.2.0` |
| ADD_SERVICE | request `225` | `COMPLETED`; service state `INSTALLED` before start |
| INSTALL | tasks `430` (`DORIS_BE`, node2, execution `f15ceae9-8271-4e08-8118-335e161e197a`) and `431` (`DORIS_FE`, node3, execution `e47b1d98-2df3-48db-a5fc-6948671811e6`) | both `COMPLETED`, outcome `APPLIED`; software `4.1.5`, archive SHA-512 `ec7660a4cef05ec9134914941bb6c2f3df0d5c19319b31469fdc1b0edb7da697f225669a3f31f749178b15df5ef2bfca0cd985726c1c029bbab133eb5cb371b6`, `verified_files=6` |
| START | request `228` | `COMPLETED`; final service state `STARTED` |
| START tasks | task `432` (`DORIS_FE`, node3, execution `a046ad0b-5b82-42bf-87f9-c965398b6330`) and task `433` (`DORIS_BE`, node2, execution `96911664-a35c-4d1b-ae30-95e0030d2287`) | both `COMPLETED`, outcome `APPLIED`; FE bootstrap `administrator=root, phase=COMPLETE`; BE registration `host=node2.ambari-cluster.local, heartbeat_port=9050, alive=true`; both `configuration_applied=true` |
| SERVICE_CHECK | request `229`, task `434` (`DORIS_SERVICE_CHECK`, node2), execution `d302498c-2f5e-4282-ad50-c8adfe8bc98a` | `COMPLETED`, outcome `APPLIED`; operation-owned DB `ambari_mpack_d302498c2f5e4282ad50c8adfe8bc98a`, `row_count=1`, `value_sum=42`, `cleanup=true` |
| VERSION_CHECK | request `230`, task `435` (`DORIS_FE`, node3), execution `8b984fac-a2e4-4376-8266-67a5f35b9580`; request `231`, task `436` (`DORIS_BE`, node2), execution `0682d185-630f-4e0e-b802-d8a24dfef214` | both `COMPLETED`, outcome `APPLIED`; software `4.1.5`, `verified_files=6` |

All Doris commands above used definition snapshot
`cf045f1580cfdf82bed029a79d2aebde8107b5eaaa660920b8ac449eb82d2631`. The service
id was read from `GET /api/v1/mpack_services` after the catalog was populated.
The ENABLE operation was submitted through the equivalent `mpack_plans` ENABLE
mutation (`release_ids=["doris/1.0.2.0"]`, binding `DORIS/1.0` on
`BIGTOP/3.3.0`, `activate=true`) after repeated `mpack_services` /
`mpack_service_plans` calls timed out while Ambari was resolving the catalog;
the catalog request subsequently returned the `enabled=true` entry and service id
above. IMPORT and ENABLE succeeded without maintenance mode and no UPDATE was
needed.

### Live FE, BE And SQL Evidence

After START, direct evidence from the FE through the native MySQL-compatible
protocol on port `9030` was:

* `SELECT version()` returned `5.7.99` (the MySQL-compatibility version).
* `SHOW FRONTENDS` returned one FE: host `192.168.48.5`, role `FOLLOWER`,
  `IsMaster=true`, `Alive=true`, ports `8030`/`9020`/`9030`/`9010`, version
  `doris-4.1.5-release-917b20be838`.
* `SHOW BACKENDS` returned one BE: host `node2.ambari-cluster.local`,
  `Alive=true`, heartbeat `9050`, BE `9060`, HTTP `8041`, BRPC `8060`, version
  `doris-4.1.5-release-917b20be838`.
* The SERVICE_CHECK observation reported the same FE/BE versions, heartbeat
  port `9050`, `row_count=1`, `value_sum=42` and `cleanup=true`.
* After SERVICE_CHECK, `SHOW DATABASES` listed only `__internal_schema`,
  `information_schema` and `mysql`; no `ambari_mpack_*` database was left
  behind.

Ambari's final state was `DORIS=STARTED`, `DORIS_FE=STARTED` (1/1 started),
`DORIS_BE=STARTED` (1/1 started); the host components on node3/node2 reported
`STARTED` with desired state `STARTED`.

### Remaining Not Executed

* STOP/START data-retention, saved-configuration-without-restart detection and
  restart recovery.
* Live negative paths: port conflict, malformed configuration, wrong root
  password, foreign FE metadata, failed BE registration and retry/idempotency
  cases.
* aarch64 4.1.5 runtime verification. Only URL, checksum and size metadata were
  checked for aarch64.
* Browser UI acceptance, Nexus upload and git push.
* Migration or upgrade from the historical 4.1.4/ARM64 1.0.1.0 installation.
  The package rejects a retained FE identity with a different software version;
  that path is intentionally not an upgrade or adoption mechanism.

The x86_64 4.1.5 build is now live-accepted for the single-FE/single-BE
topology on the target stack. The aarch64 and negative-path evidence above
remains required before those claims can be made.

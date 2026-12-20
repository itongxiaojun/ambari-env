# TiDB/TiKV/PD 8.5.0 BIGTOP Extension Acceptance Record

Date: 2026-12-15 (Asia/Shanghai)

Status: **implemented; static validation, unit tests and packaging passed; live
single-instance Ambari acceptance completed**. Live acceptance covered mpack
IMPORT/ENABLE/UPDATE, ADD_SERVICE, component INSTALL, service START, VERSION_CHECK,
SERVICE_CHECK, STOP/restart with data retention, and a saved-not-applied
configuration check. Browser UI acceptance, multi-PD/multi-TiKV HA, TLS,
BIGTOP 3.6.0 and ARM64 were not executed.

## Environment

| Item | Value |
| --- | --- |
| Target host | `fireflyer@192.168.100.103` |
| Worktree | `/home/fireflyer/work/ambari-mpacks-worktrees/tidb2` |
| Branch | `agent/20261214-tidb2` |
| Ambari | `http://127.0.0.1:28080`, cluster `ambari-cluster`, ID `2` |
| Stack / security | `BIGTOP/3.3.0`, `NONE` |
| Target nodes | `node1/node2/node3.ambari-cluster.local`, Rocky Linux 8.10 x86_64, systemd, containers `ambari-cluster-node1/2/3` |
| Live topology | `TIDB_PD` on node1, `TIKV` on node2, `TIDB` on node3 |
| Live TCP ports | PD 12379/12380 (chosen because existing ETCD uses 2379/2380), TiKV 20160/20180, TiDB 4000/10080 |
| Tool | `/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack` |
| Source software | TiDB, TiKV, PD `8.5.0`, Apache-2.0 |
| Source mirror | `https://tiup-mirrors.pingcap.com` (official TiUP mirror) |

The TiDB root password was generated as a random secret and stored only in the
Ambari `tidb-env/root_password` PASSWORD property and a mode-0600 operator copy
at `~/.config/tidb-bigtop.env` on the target host. It is not reproduced in this
record, command arguments, observations or logs. Only the `TIDB` service,
components, configurations and management-pack operations were changed; no
existing service state, security mode, Ambari core file or other worktree was
modified.

## Software And Source Pins

Official TiUP mirror artifacts, verified with `sha256sum`, `sha512sum` and size
checks before installation and again from the binary digests:

| Component archive | SHA-256 | Size (bytes) |
| --- | --- | --- |
| `tidb-v8.5.0-linux-amd64.tar.gz` | `79d11eafc1ca2934aef199070b9d4517a0bf26c1270207f475c56e1290bb0b9b` | 96903035 |
| `pd-v8.5.0-linux-amd64.tar.gz` | `40069970172f0aa14e655a2d5af09aae79c0688fedc47abdae84d7fd9ec34903` | 57788164 |
| `tikv-v8.5.0-linux-amd64.tar.gz` | `bc1266b5a5a82dea39c75f93f84b2d5118b73ad5a82a3f43a370e9f4264257eb` | 407738942 |

Extracted server binary SHA-256 values (recomputed from the extracted binaries
and rechecked on all three installed nodes):

| Binary | SHA-256 |
| --- | --- |
| `tidb-server` | `8d5d676ffce0a003673184f23d55bcd7115cfe0ddd6fb2b8e22464a531363812` |
| `pd-server` | `6cfbad02195273ff9953c170c2a476e49cde958f37712a6c38b012d9749a9aac` |
| `tikv-server` | `8db87da89a54baf8034e7dbbaca6dc0fca9ed1f2a3041e03eaabff402bebd38b` |

SHA-512 values are pinned in `source.json` and `tidb_config.PACKAGES`; they
were computed from the same downloaded TiUP archives with `sha512sum`. All
three official TiUP URLs returned HTTP 200 during the work. No digest was
fabricated.

The management pack was published through four internal versions while removing
live blockers; old releases were retained and not overwritten:

| Mpack version | Change | Archive SHA-256 |
| --- | --- | --- |
| `1.0.0.0` | Initial implementation | `ce0367868923dac12ceef30708a86022d6443b6933d826f5c885688c7f36028e` |
| `1.0.0.1` | OS package changed from `mysql` to `mariadb`; node1 already had MariaDB 10.3 and `mysql` 8.0 conflicted with it | `f92c596cf9696ac622a32c6f6eab7c8604bef1fb42e8dba98b6ce99d4d5fd879` |
| `1.0.0.2` | Runtime entrypoint now imports `sys`; the 1.0.0.1 install failed because `runtime.main()` raised `NameError` before writing a structured result | `3e75aec80ad3d7749c52527564243f371dd4c13b40497c36f94e0da09d4c0ef7` |
| `1.0.0.3` | Documentation/status-only update after live acceptance; runtime code identical to `1.0.0.2` | `43f08aeddd90b4ffe072ec5adeb1914dd3a6a5a0b0c1229a4bb5aaf2d4985053` |

The final bundle `tidb-1.0.0.3.bundle.tar.gz` has SHA-256
`bbf789609e790de673d4ce620da61c6919a1629a5d5c8f9e1c35235130f7c709`. The
`1.0.0.2` bundle was `81d19893921c6b45a11a9fef6f054dd5d193dd7d69e32a7ba63c3e29e18d09ee`.
The live runtime behavior was verified on `1.0.0.2`; `1.0.0.3` was then
activated and passed a final service check under its own snapshot.

## Static Validation, Unit Tests And Packaging

Final `1.0.0.3` validation:

```sh
/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack --json validate mpacks/tidb
```

Observed result:

```json
{"files":22,"name":"tidb","schema_version":1,"validation":"STATIC","version":"1.0.0.3"}
```

Focused tests:

```sh
python3 -m unittest tests.test_tidb
```

Observed result: `Ran 30 tests ... OK`.

Full repository suite:

```sh
python3 -m unittest discover -s tests
```

Observed result: `Ran 130 tests in 2.494s ... OK (skipped=1)`.

The focused suite covers source/spec pin consistency and shared-file digests;
metadata, components, configuration dependencies, theme and quicklinks;
PD/TiKV/TiDB native TOML rendering, per-host placeholders and deterministic
PD member names/initial clusters; managed-key enforcement and rejection of
unknown/legacy placeholders, duplicate keys, invalid TOML, hardened
`status = port` and invalid managed values; first-bootstrap versus existing-data
PD state; TiKV `LimitNOFILE=131072`; configuration digests and stale-marker
detection; runtime documents without passwords; root-password initialization
from an empty root and failure without secret leakage; MySQL client password
delivery through the environment rather than command arguments; idempotent
start, restart on a stale marker, stop preserving data and status failure when
inactive; archive single-member extraction and cache digest/size checks; the
launcher `--store=tikv --path=<PD endpoints>` arguments; the runtime entrypoint
structured failure result; and service-check success/failure paths for PD
membership/leader/version, TiKV assigned store state, TiDB version/config/SQL
probe, cleanup of the operation-owned database and aggregation across all
assigned components.

The final `1.0.0.3` build:

```sh
/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack --json build \
  --packs tidb --repository . --output /home/fireflyer/work/tidb-dist-1.0.0.3 \
  --bundle tidb
```

Observed build digest and independent `sha256sum` matched:

```text
43f08aeddd90b4ffe072ec5adeb1914dd3a6a5a0b0c1229a4bb5aaf2d4985053  tidb-1.0.0.3.tar.gz
bbf789609e790de673d4ce620da61c6919a1629a5d5c8f9e1c35235130f7c709  tidb.bundle.tar.gz
```

The `1.0.0.2` build used for live runtime validation was:

```text
3e75aec80ad3d7749c52527564243f371dd4c13b40497c36f94e0da09d4c0ef7  tidb-1.0.0.2.tar.gz
81d19893921c6b45a11a9fef6f054dd5d193dd7d69e32a7ba63c3e29e18d09ee  tidb.bundle.tar.gz
```

Both archives were inspected: extension definitions, configuration files, all
shared scripts injected at their target paths, and no `__pycache__`, `.pyc` or
`._*` entries.

The pinned 8.5.0 binaries independently checked the rendered default documents
with their own configuration checkers (`pd-server --config-check`,
`tikv-server --config-check -C`, `tidb-server -config-check -config`): all
returned `config check successful` (exit 0). The same probe confirmed:

* PD `[log.file].filename`; TiKV `[server].addr`/`advertise-addr`/`status-addr`;
  TiDB `status.status-port` are the 8.5.0 keys.
* TiDB 8.5.0 `-config-check` accepts a `[pd]` table but a real `tidb-server`
  start logs `contained invalid configuration options: pd, pd.endpoints`.
  TiDB also defaults to `unistore` unless given `--store=tikv` and
  `--path=<PD endpoints>`. The package therefore has no `[pd]` table, rejects
  `pd`/`store`/`path` in `tidb-tidb-conf/content`, and the launcher supplies
  `--store=tikv --path=<comma-separated assigned PD endpoints>`.
* PD `/pd/api/v1/members` exposes member names, a top-level `leader` object and
  `binary_version`; `/pd/api/v1/stores` exposes `store.address`, `store.version`
  and `store.state_name`; TiDB `/status` is JSON containing
  `8.0.11-TiDB-v8.5.0`; TiDB `/config` exposes `port`, `status.status-port`,
  `store` and `path`; TiKV `/config` exposes nested storage/server/log/PD
  fields. These shapes are what the service check validates.

## Live Management-Pack Operations

The final active release is `tidb/1.0.0.3`; all older releases remain installed
in the Ambari mpack store. Snapshot values below are the operation effective
snapshots at the time; other agents' concurrent mpack operations changed the
cluster-wide snapshot between some steps, so task observations may show a later
snapshot that still contains the active TIDB release.

| Action | Operation ID | Plan ID | Generation | Effective snapshot |
| --- | --- | --- | --- | --- |
| IMPORT `1.0.0.0` | `5e78cdab-d7c9-4851-b712-e6864ece111b` | `6bc10756-9786-4e45-b0bd-c92d814f1870` | 34 | `4b1f4c262f07ba996ff862dad891575d5aa2397401f03719e1348d11638bc92b` |
| ENABLE `1.0.0.0` with BIGTOP/3.3.0 binding | `c5d46414-d3c4-4823-b4b8-4efd01707790` | `6a71961e-f6bf-4d1e-9528-abe17fb9bcc0` | 35 | `bf4934596ec75994997f2487518cbbc97ab1289af8c0c561cc295d733d9c234a` |
| IMPORT `1.0.0.1` | `51e474b6-b985-499c-b30c-39b0a3af0a7f` | `bda66e73-ee5c-41e9-b94b-38513988a76c` | 36 | `bf4934596ec75994997f2487518cbbc97ab1289af8c0c561cc295d733d9c234a` |
| UPDATE `1.0.0.0`→`1.0.0.1` | `d551d123-b78c-476e-9d1a-1adf6b6acfe0` | `d6c43733-8c83-4d81-9298-880d54523066` | 37 | `f18865bc76502429ad56cd888325d5e895c1062bafc18d81f8875e1b51aaf498` |
| IMPORT `1.0.0.2` | `49f4a4dd-a2a6-4312-bfb4-6f291e2b27fe` | `c23ad874-a597-4074-9618-2126dca37cfd` | 41 | `00694b735ae53b23e3e3935657c5bbc85038b530eb57f9125c5a8dcc9abd10dc` |
| UPDATE `1.0.0.1`→`1.0.0.2` | `ae42c668-f1d6-47ce-bab5-4bcc01b4b1e8` | `fdbb61a5-1e7e-4d68-af33-cbdb74d0379e` | 42 | `c7edf36a0a68edc1066ae9f0b78f039ddd8efaf91bc42880a3ab9b1d4f881dc8` |
| IMPORT `1.0.0.3` | `f0262aa0-0b71-48f3-8e88-ac10da8e24c8` | `2f4a2276-2861-4b9a-a071-bc7910193729` | 54 | `92f125d02f77403348a864a43d71763bfe7035301ced4a38c8d81fb634a6301f` |
| UPDATE `1.0.0.2`→`1.0.0.3` | `6995e09e-3680-4de5-ad69-41b132dedcef` | `e8613d8e-9d8e-4a65-86a8-f858afbf770f` | 57 | `4d62debd9cebd3b0b298407de3e56043d3ea89e4c74b5e1245848cb0b246812d` |

ENABLE was submitted as a direct mpack plan mutation against release
`tidb/1.0.0.0` with the BIGTOP/3.3.0 `TIDB/1.0` binding because the
`/api/v1/mpack_services` catalog endpoint timed out in this environment (the
same known catalog timeout recorded for other packages). After IMPORT 1.0.0.3
and during two UPDATE attempts, `OPERATION_CONFLICT` reported another lifecycle
operation unfinished from concurrent cluster work; the update was retried and
succeeded with the final effective snapshot above. The final `1.0.0.3`
service check used that snapshot.

## Live ADD_SERVICE, Install And Configuration

ADD_SERVICE was submitted through the standard Ambari Add Service request:

```text
POST /api/v1/clusters/ambari-cluster/services
operation_type=ADD_SERVICE, stack BIGTOP/3.3.0, services=[TIDB],
components: TIDB_PD->node1, TIKV->node2, TIDB->node3,
provision_action=INSTALL_ONLY
```

The request supplied `tidb-env` with service user `tidb`, data/log directories,
PD ports 12379/12380, TiKV 20160/20180, TiDB 4000/10080 and the PASSWORD root
credential; the three native content types retained their default TOML with
`{{...}}` placeholders. Request `167` created the service and the four
configurations (`ADD_SERVICE_1797266383868`, version 1), and created INSTALL
tasks 352-354. Those tasks were aborted after the `1.0.0.1` runtime entrypoint
defect (`NameError: sys`) prevented structured results. The service and configs
were retained; the defect was fixed in `1.0.0.2` and installed by retrying the
component INSTALL through:

```text
PUT /api/v1/clusters/ambari-cluster/services/TIDB
{"ServiceInfo":{"state":"INSTALLED"}}
```

Request `171` completed all three INSTALL tasks under snapshot
`c7edf36a...`:

| Host | Task | Execution ID | Outcome |
| --- | --- | --- | --- |
| node1 | 358 INSTALL TIDB_PD | `9c447e7f-24f5-4d7c-bcb5-5e3ee7375171` | APPLIED |
| node2 | 359 INSTALL TIKV | `31f0d44e-1554-431c-bf12-428de8b3cea6` | APPLIED |
| node3 | 360 INSTALL TIDB | `f53195db-b00d-49fe-8bc3-7fccb5ba394c` | APPLIED |

Each host now has `/opt/ambari-mpacks/tidb/8.5.0/{pd-server,tikv-server,tidb-server}`,
the verified install receipt, the protected launcher and its
`ambari-tidb-*.service` unit. `mariadb` is installed on node2/node3; node1
already had MariaDB 10.3. `mariadb` supplies `/usr/bin/mysql`, used only by the
SQL service check and root initialization.

## Live START, VERSION_CHECK And SERVICE_CHECK

Service START (`PUT .../services/TIDB` state `STARTED`) request `173` completed
tasks 364-366 under snapshot `594ce31b...`:

| Host | Task | Execution ID | Outcome |
| --- | --- | --- | --- |
| node1 | 364 START TIDB_PD | `ac76a86e-fd91-4483-a7cc-bb2ee9ee89b7` | APPLIED |
| node2 | 365 START TIKV | `f71fd94a-515a-4f61-bb25-9a746ad0316a` | APPLIED |
| node3 | 366 START TIDB | `35fe1522-8b33-4afb-9d0c-544cb83b3f25` | APPLIED |

Every observation reported `configuration_applied=true`, `local_ready=true`,
`restarted=true`, systemd `active_state=active`, and cluster health deferred to
the service check. The service reached `STARTED` and all three host components
`STARTED`.

VERSION_CHECK request `175` ran custom command tasks 368-370 on all three
components under snapshot `594ce31b...`:

| Host | Task | Execution ID | Reported versions |
| --- | --- | --- | --- |
| node1 | 368 TIDB_PD | `7619d3e3-516e-4b95-aed7-0e25aaf70000` | pd `v8.5.0`, tidb `v8.5.0`, tikv `8.5.0` |
| node2 | 369 TIKV | `96d4328e-9434-4f3e-8cf4-872f231666db` | pd `v8.5.0`, tidb `v8.5.0`, tikv `8.5.0` |
| node3 | 370 TIDB | `7794aa89-ca72-4fa8-9656-9c1e9f7dd1fe` | pd `v8.5.0`, tidb `v8.5.0`, tikv `8.5.0` |

All three tasks completed `APPLIED`. Each invocation verified the pinned
binary SHA-256 values and all three software versions.

SERVICE_CHECK request `174` (task 367 on node1, execution
`a710e659-fca9-4ed4-b091-62a8e597d54c`, snapshot `594ce31b...`) completed
`APPLIED`. Its structured observation verified the assigned topology, not just
the local host:

* PD: one member `pd-node1.ambari-cluster.local`, leader same, member ID
  `16917333030137276902`, `binary_version=v8.5.0`, client URL
  `http://node1.ambari-cluster.local:12379`, peer URL
  `http://node1.ambari-cluster.local:12380`, quorum 1/1 available.
* TiKV: store `node2.ambari-cluster.local:20160` in `Up`, version `8.5.0`.
* TiDB: `/status` and SQL reported `8.0.11-TiDB-v8.5.0`; SQL on node3 created,
  wrote, read and dropped operation-owned database
  `ambari_mpack_tidb_a710e659fca94ed4_0` with `cleanup=true`; the running
  config reported the expected `store=tikv`, PD path, port and status port.
* The same check reports `configuration.verified=true` and never includes the
  root password.

The service check also ran after restart and after final release updates; each
pass created a new operation-owned database and reported cleanup true (for
example final task 395, database `ambari_mpack_tidb_bbf4b1991ebf4958_0`).

## Stop, Restart And Data Retention

For the retention test the service was stopped with `PUT .../services/TIDB`
state `INSTALLED`; request `177` completed STOP tasks 374-376 under snapshot
`126d02c9...`:

| Host | Task | Execution ID | Outcome |
| --- | --- | --- | --- |
| node1 | 374 STOP TIDB_PD | `016db558-a511-447a-afa0-6cad6c954a80` | APPLIED |
| node2 | 375 STOP TIKV | `6752ceab-d448-4a81-8679-6a3a32e5c6be` | APPLIED |
| node3 | 376 STOP TIDB | `3a26d50d-4353-4c1e-b349-59bee0d07543` | APPLIED |

The service became `INSTALLED`, all units were inactive, and data remained:
node1 PD data 62 MiB, node2 TiKV data 9.6 GiB plus logs, node3 TiDB logs.
SERVICE_CHECK while stopped (request `178`, task 377, execution
`5e4cbddc-607f-4fad-8c90-28f1bb936956`) failed as designed with outcome
`UNRESOLVED`, stage `http` and
`TIDB native HTTP endpoint is unreachable: http://node1...:12379/pd/api/v1/members`.

Start request `179` completed tasks 378-380 under snapshot `bac4ce9b...`; the
service returned to `STARTED`. The PD member ID `16917333030137276902` matched
the pre-stop service-check observation; after restart the TiKV store was still
ID `1` (`Up`, version `8.5.0`) and the surviving PD cluster ID was
`7719204929704560442`.
SERVICE_CHECK request `183` (task 382, execution
`5561f134-2ee9-4902-a255-2faae5df1f7a`) completed `APPLIED` with the same
topology and a fresh operation-owned SQL probe/database/cleanup.

## Saved But Not Applied Configuration Detection

The standard Ambari desired-config API was used to save a changed `pd_data_dir`
(`/var/lib/tidb/pd-save-check`) without restarting:

```text
PUT /api/v1/clusters/ambari-cluster
tidb-env tag TIDB_ACCEPTANCE_SAVENOTAPPLIED_1797268366
```

The service stayed `STARTED`; the saved service config version became 2.
SERVICE_CHECK request `188` (task 391, execution
`004ddc20-77cf-4665-a979-ad443483d263`, snapshot `92f125d0...`) failed with
outcome `UNRESOLVED`, stage `configuration`, component `PD`, host node1, error
`PD running configuration differs from the saved TIDB configuration: data-dir`.
The original value was saved back with tag
`TIDB_ACCEPTANCE_RESTORE_1797268418` (service config version 3), without a
restart. SERVICE_CHECK request `189` (task 392, execution
`fffe12b2-2aaa-4bf2-8045-2b8725d984b6`) completed `APPLIED`, including a fresh
SQL probe. The final current service config version is 3 with the restore tag;
the three native content types remain at `ADD_SERVICE_1797266383868` version 1.

After `1.0.0.3` was imported and activated, final SERVICE_CHECK request `192`
(task 395, execution `bbf4b199-1ebf-4958-90b6-e73c9872bb88`, snapshot
`4d62debd...`) completed `APPLIED` with PD member/leader
`pd-node1.ambari-cluster.local`, TiKV store `node2.ambari-cluster.local:20160`
up, TiDB SQL `8.0.11-TiDB-v8.5.0`, database
`ambari_mpack_tidb_bbf4b1991ebf4958_0`, and `cleanup=true`.

## Host-Level Evidence

Observed in the three Rocky 8.10 containers after acceptance:

* Node1: `ambari-tidb-pd.service` active, `pd-server` listening on 12379 and
  12380, working directory `/var/lib/tidb/pd`, PD data and logs owned by the
  non-root `tidb` user.
* Node2: `ambari-tidb-tikv.service` active, `tikv-server` listening on 20160
  and 20180, working directory/data under `/var/lib/tidb/tikv`, TiKV data
  retained.
* Node3: `ambari-tidb-server.service` active, `tidb-server` listening on 4000
  and 10080, working directory `/var/lib/tidb`, logs under `/var/lib/tidb/log`.
* All three hosts have the pinned binary SHA-256 values above; PD and TiDB
  units report `LimitNOFILE=65536`, the TiKV unit reports `LimitNOFILE=131072`.
* `/etc/tidb/ambari/{pd,tikv,tidb}-runtime.json` and `*-started.json` exist with
  mode 0600, are owned by `tidb`, and contain no `root_password` key. The
  launcher and the root-owned install receipt are protected; the native TOML
  files are mode 0600 under `/etc/tidb/ambari`.
* The TiDB start action initializes root only when it is empty and verifies the
  configured password; the service check authenticates with the configured
  password. The root credential is not in any structured observation, native
  TOML, runtime receipt or runtime marker; it exists only in the Ambari
  PASSWORD property and the mode-0600 operator copy named in Environment.

## Not Executed / Remaining Limits

* **Not executed:** browser UI acceptance; multi-PD (3 PD) and multi-TiKV HA
  topologies, quorum loss/recovery, member replacement and rolling restart;
  TLS/mTLS, RBAC beyond the root password, backup/restore and cross-region DR.
* Not executed: live invalid TOML, bad download digest, archive extraction
  attack, port conflict, foreign data-directory takeover, wrong root password,
  failed package repository or other negative-path injections; those paths are
  covered by unit tests and static behavior rather than live failure tests.
* BIGTOP 3.6.0, ARM64, TiFlash, TiMonitor, TiCDC and TiUP orchestration remain
  outside this package version and are not claimed.
* Root password rotation is not automated: if an existing TiDB root password
  differs from the Ambari PASSWORD property, start/check fail clearly until the
  operator aligns the TiDB user password. No Nexus upload or `git push` was
  performed.

## Final State

Ambari service `TIDB` is `STARTED`; host components `TIDB_PD`, `TIKV` and `TIDB`
are `STARTED` on node1, node2 and node3 respectively. The final active mpack
release is `tidb/1.0.0.3` (archive SHA-256
`43f08aeddd90b4ffe072ec5adeb1914dd3a6a5a0b0c1229a4bb5aaf2d4985053`), with
effective snapshot `4d62debd...` at the final service check. The repository
branch `agent/20261214-tidb2` contains the package, tests, bilingual README
row, this record and the exact release entry; the final commit SHA is reported
in the delivery message.

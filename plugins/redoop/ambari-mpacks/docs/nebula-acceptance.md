# NebulaGraph 3.8.0 Service Store Acceptance Record

This record covers the implementation, static validation, unit tests, packaging,
local runtime probe and live Apache Ambari acceptance of `mpacks/nebula`.
Live IMPORT, ENABLE, ADD_SERVICE, INSTALL, START, SERVICE_CHECK and
VERSION_CHECK were executed on 2026-12-15 against `ambari-cluster` (ID 2).
The live run found a platform-python glibc detection defect; the corrected
package is mpack `1.0.0.1` (fix commit `a04b998`). This is lab acceptance
evidence, not an upstream Apache release certification.

## Environment

| Item | Value |
| --- | --- |
| Acceptance date | 2026-12-15 (UTC; 2026-12-15 +08:00) |
| Control host | `fireflyer@192.168.100.103` (Ubuntu 22.04.5 x86_64) |
| Cluster hosts | `node1/node2/node3.ambari-cluster.local`, Rocky Linux 8.10 x86_64 containers with systemd |
| Ambari | `3.1.0.0-SNAPSHOT`, `http://127.0.0.1:28080` |
| Cluster | `ambari-cluster`, ID `2`, `BIGTOP/3.3.0`, security type `NONE` |
| Worktree | `/home/fireflyer/work/ambari-mpacks-worktrees/nebula` |
| Branch | `agent/20261214-nebula` |
| Base commit | `f7b9473`; glibc fix commit `a04b998` |
| Mpack tool | `/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack` |

Baseline checks found no `/usr/local/nebula`, no existing Nebula systemd unit
and no listener on the standard Nebula ports on the three target nodes. Only the
`NEBULA` service was imported, enabled, added, installed, started and checked.
No other cluster service, no security mode and no data directory was changed.
The host Ubuntu installation is not the supported runtime platform; the local
disposable probe below is not a substitute for the Rocky Linux 8.10 acceptance.

## Package And Sources

| Item | Value |
| --- | --- |
| Package | `mpacks/nebula`, mpack `1.0.0.1`, schema 1 |
| Extension / service definition | `NEBULA/1.0` / service `NEBULA` version `1.0` |
| Components | `NEBULA_METAD` (1+), `NEBULA_STORAGED` (1+), `NEBULA_GRAPHD` (1+) |
| Software | NebulaGraph `3.8.0`, Apache-2.0 |
| Server archive | `nebula-graph-3.8.0.el8.x86_64.tar.gz`, SHA-256 `f994f7e4cddf03cc3c3f40d34a9c43644705fd60337015d12144a0f11f442957` |
| Server SHA-512 | `ebf70eb396156c974238fcb55abf51205ba27ae9c8bcaf5883ae2a995c19ddfe1e5c1e299a7dd314bcf7b1346b5c15741eca64e3489bbff68810b71af3263645` |
| Service-check client | `nebula-console-linux-amd64-v3.8.0`, SHA-256 `8beb952e0b9a0e6bd47479d57680550dc36a4046c58fc5e28f74da3df4c4dfd1` |
| Reference RPM (recorded, not installed) | `nebula-graph-3.8.0.el8.x86_64.rpm`, SHA-256 `2a3db5b777d792b9f6d54e8e2a4d11a31a16e9fbf8ea2e4d7dd631c9ae699ef4` |
| Target stack | `BIGTOP/3.3.0` only; `BIGTOP/3.6.0` and ARM64 are not claimed |
| Deployed build | `nebula-deploy-dist-1.0.0.1-final/nebula-1.0.0.1.tar.gz`, 49,229 bytes, SHA-256 `a1f8e4259338a218ada4d2b4204d5018afe81243712ed22e331fe179c10c1465` |
| Deployed bundle | `nebula.bundle.tar.gz`, 49,525 bytes, SHA-256 `55926417cdedd67c7b296e4327c13e911b390c8f31a19cd8818ebf4a50e35e69` |

The initial `1.0.0.0` build (`4e886510e4cefb2acd00c2d427a89f3a783e0a1265d7a9980c598b662b7caf82`)
was imported and enabled, but its INSTALL failed on the glibc preflight described
below. The `1.0.0.1` build was used for the successful live deployment.

The official tar archive is installed by SHA-512 verification with a per-file
receipt; the console binary is verified by SHA-256 and SHA-512. Optional
`source_url`/`console_url` mirrors must be HTTPS and carry the same digests. The
Reference RPM has the same `/usr/local/nebula` layout and shell wrappers but no
systemd units; the pack uses the tar so it can manage its own units.

## Implementation Summary

- The pack installs the pinned tar under `/opt/ambari-mpacks/nebula/3.8.0` and
  installs the pinned console under its `bin/`. It uses
  `/etc/nebula/ambari/nebula-{metad,storaged,graphd}.conf`,
  `/var/lib/nebula/{meta,storage}`, `/var/log/nebula`, and
  `ambari-nebula-{metad,storaged,graphd}.service`.
- The systemd working directory is the install root because the 3.8.0 binaries
  resolve `share/resources/date_time_zonespec.csv` relative to the working
  directory. Data, log, PID and configuration paths are absolute.
- The three native content files retain placeholders and are rendered per host.
  Unknown/malformed placeholders, empty content, non-flag lines, duplicate flags
  and conflicting managed flags are rejected. Writes are atomic and retain
  `<file>.ambari-before`.
- `meta_server_addrs` is generated from the assigned Meta hosts in sorted order
  and is identical on all hosts. Each host uses its Ambari-assigned hostname for
  `local_ip` and `ws_ip`.
- Storage startup is ordered after Graph. `ADD HOSTS` registers only assigned,
  missing Storage hosts and is idempotent; the pack never runs `DROP HOSTS`. The
  Storage `cluster_id_path` is pinned to `/var/lib/nebula/storage/cluster.id`.
- Authorization is always enabled (`enable_authorize=true`,
  `auth_type=password`). `root_password` is mandatory, 12-24 allowed ASCII
  characters, and weak/upstream-default values are rejected. The first Graph
  start changes the upstream initial root password with `ALTER USER`, verifies
  the new login and stores the password in a root-only `0600` file.
- **Live fix (1.0.0.1):** the platform preflight no longer depends on
  `platform.libc_ver()`. Ambari executes the runtime helper with
  `platform-python` 3.6, where `platform.libc_ver()` can report glibc 2.28 as
  `2.3.4` (or return no usable version), so the original 1.0.0.0 package failed
  every INSTALL with `NebulaGraph 3.8.0 requires glibc 2.28 or newer`. The fixed
  code asks the C library for `CS_GNU_LIBC_VERSION` (`glibc 2.28`), falls back to
  parsing `ldd --version`, and only then uses `platform.libc_ver()`. Unit tests
  cover the glibc 2.28 pass, the 2.27 rejection, the Python 3.6 misparse
  fallback and the final fallback.
- `configure` does not update the applied marker. A saved configuration that has
  not been applied is detected by the marker digest and the managed `/flags`
  comparison.
- The service check verifies the local applied marker and files, every assigned
  host's `/flags` view, Meta/Storage/Graph `SHOW HOSTS`, the Meta leader, and a
  unique-space nGQL insert/fetch/drop. It checks all assigned hosts, not only
  the local host.

## Static, Unit, And Build Evidence

Commands were run from the worktree on `fireflyer@192.168.100.103`:

```sh
/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack --json validate mpacks/nebula
python3 -m unittest tests.test_nebula
python3 -m unittest discover -s tests
/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack --json build \
  --packs nebula --repository . --output /home/fireflyer/work/nebula-deploy-dist-1.0.0.1-final \
  --bundle nebula
```

Observed results:

- Static validation: `{"files":22,"name":"nebula","schema_version":1,"validation":"STATIC","version":"1.0.0.1"}`.
- Focused Nebula tests: 29 tests, OK.
- Full repository suite: 129 tests, OK (1 pre-existing skip).
- Build result:

| Artifact | SHA-256 |
| --- | --- |
| `nebula-1.0.0.1.tar.gz` (deployed) | `a1f8e4259338a218ada4d2b4204d5018afe81243712ed22e331fe179c10c1465` |
| `nebula.bundle.tar.gz` (deployed) | `55926417cdedd67c7b296e4327c13e911b390c8f31a19cd8818ebf4a50e35e69` |
| `nebula-1.0.0.0.tar.gz` (initial, failed live) | `4e886510e4cefb2acd00c2d427a89f3a783e0a1265d7a9980c598b662b7caf82` |

The deployed archive has 30 members, including the eight shared runtime files
injected by the build. It contains no `__pycache__`, `._*` or `.DS_Store`
entries. Build artifacts are under `/home/fireflyer/work/` and are not committed.

## Local Disposable Runtime Probe

A disposable probe was run on the control host (Ubuntu 22.04) using temporary
data/log/configuration directories, high ports, the official 3.8.0 binaries and
the pinned console. It did not touch Ambari, the cluster hosts or the standard
Nebula ports. A random ephemeral root password was generated inside the probe
and is not reproduced here. The probe exercised rendering the native configs,
starting all three 3.8.0 processes, changing and verifying the root password,
`SHOW HOSTS META`/`SHOW META LEADER`, `ADD HOSTS`, Storage/Graph online state,
`/flags` comparison, and a unique-space insert/fetch/drop. Result:
`PROBE_RC=0`. This was not a Rocky Linux 8.10 or Ambari acceptance.

## Live Cluster Acceptance (2026-12-15)

### Topology

| Host | Component | Default ports | Final state |
| --- | --- | --- | --- |
| `node1.ambari-cluster.local` | `NEBULA_METAD` | 9559 RPC, 9560 Raft, 19559 HTTP | STARTED |
| `node2.ambari-cluster.local` | `NEBULA_STORAGED` | 9779 RPC, 9778 admin, 9780 Raft, 19779 HTTP | STARTED |
| `node3.ambari-cluster.local` | `NEBULA_GRAPHD` | 9669 RPC, 19669 HTTP | STARTED |

One Meta, one Storage and one Graph host were used. Three-Meta HA and
multi-Storage/multi-Graph live failure testing were not executed in this pass.

### Store And Service Operations

| Step | Identity | Result |
| --- | --- | --- |
| IMPORT 1.0.0.0 | operation `0edfa874-c2b9-4ddf-89a1-906f075dd1b9`, plan `c94ec2b9-4b19-43b1-a147-813290d96f5a` | SUCCEEDED; generation 72; snapshot `f6dcc1b4ab8745a814707604f88edad5662a4de68f30a5dd9f1a52bdfe82eff3` |
| ENABLE 1.0.0.0 fallback | operation `19401136-1149-4aa0-914f-09f6c7717695`, plan `5ba79567-b83c-4480-9747-c9d69ec0254a` | SUCCEEDED; generation 74; snapshot `6f1a583030d6298a09159d8a4fc92a374bd9b3b506cfd393e141a33004be6e00`; binding `NEBULA/1.0` on `BIGTOP/3.3.0` |
| First ADD_SERVICE + INSTALL | request `204`; tasks `407` (`node1`), `408` (`node2`), `409` (`node3`) | INSTALL failed at platform preflight; aborted after root cause was confirmed; all three tasks `ABORTED` |
| IMPORT 1.0.0.1 | operation `97e08ab9-5a0d-4093-8809-b37306b0f09c`, plan `afa60377-6b8f-4596-8ff1-9de81bbd3e56` | SUCCEEDED; generation 77; snapshot `4b02ed788325b2ba67a611481c7bc781a629d251c5c24b8678546b34ebdfae12` |
| UPDATE 1.0.0.0 -> 1.0.0.1 | operation `655a445e-e065-48db-a8ba-1ce016d65855`, plan `029418f8-f61a-4594-993e-9c67e364a867` | SUCCEEDED; generation 78; maintenance; snapshot `ba33c1e125da11e396c20624d4b61903aa943abd149ee25973febbfebf1b6612` |
| Attempted direct component INSTALL | requests `209`, `210`, `211`; tasks `412`, `413`, `414` | Accepted, then immediately `ABORTED` before agent dispatch; no cluster change |
| Remove failed NEBULA service | `DELETE /api/v1/clusters/ambari-cluster/services/NEBULA` | HTTP 200; only `NEBULA` was removed; other services untouched |
| Re-ADD_SERVICE 1.0.0.1 + INSTALL | request `213`; tasks `416` (`node1`), `417` (`node2`), `418` (`node3`) | **COMPLETED**; task definition snapshot `ba33c1e1...`; config version 2, tag `ADD_SERVICE_1797272284782` |
| START | request `218`; tasks `421` (`node1`), `422` (`node3`), `423` (`node2`) | **COMPLETED**; start order Meta -> Graph -> Storage; outcome `APPLIED` |
| SERVICE_CHECK | request `220`; task `425` on `node2` | **COMPLETED**; outcome `APPLIED` |
| VERSION_CHECK | requests `221`/`222`/`223`; tasks `426`/`428`/`427` | **COMPLETED**; outcome `APPLIED` for Storage/Graph/Meta |

`mpack_services` repeatedly timed out (including a 300 s direct request), so the
service-id lookup was unavailable and the documented direct ENABLE fallback was
used with explicit release IDs and the `NEBULA/1.0` binding. The binding was
present after ENABLE and remained unchanged through deployment.

### Root Cause And Fix

The first INSTALL tasks (`407`, `408`, `409`) returned:

```json
{"software_observation": {"action": "install", "definition_snapshot": "6f1a583030d6298a09159d8a4fc92a374bd9b3b506cfd393e141a33004be6e00", "outcome": "UNRESOLVED", "observations": {"configuration_error": "NebulaGraph 3.8.0 requires glibc 2.28 or newer", "stage": "platform"}}}
```

The nodes have `glibc-2.28-251.el8_10.2.x86_64` (`ldd --version` 2.28), so this
was a false negative. Ambari runs the mpack runtime helper through
`platform-python` 3.6; `platform.libc_ver()` there did not return a usable 2.28
value and the 1.0.0.0 preflight rejected the host. The `1.0.0.1` fix queries
`CS_GNU_LIBC_VERSION`, then parses `ldd --version`, then falls back to
`platform.libc_ver()`. The fix is covered by the 29 focused tests and the fixed
package installed on all three nodes without further changes.

After the fix, every install task reported the pinned archive and 3.8.0
binaries, for example task `417`:

```json
{"environment": {"platform": {"architecture": "x86_64", "glibc": "2.28", "os": "rocky", "version": "8.10"}},
 "software": {"archive_sha512": "ebf70eb396156c974238fcb55abf51205ba27ae9c8bcaf5883ae2a995c19ddfe1e5c1e299a7dd314bcf7b1346b5c15741eca64e3489bbff68810b71af3263645", "name": "nebula", "verified_files": 9, "version": "3.8.0"},
 "versions": {"graphd": {"git": "7458486", "role": "graphd", "version": "3.8.0"}, "metad": {"git": "7458486", "role": "metad", "version": "3.8.0"}, "storaged": {"git": "7458486", "role": "storaged", "version": "3.8.0"}},
 "console": {"sha256": "8beb952e0b9a0e6bd47479d57680550dc36a4046c58fc5e28f74da3df4c4dfd1"}}
```

### Start Evidence

| Host | Task | Role | systemd | Outcome |
| --- | --- | --- | --- | --- |
| `node1` | `421` | `NEBULA_METAD` | `ambari-nebula-metad.service` active | `APPLIED` |
| `node3` | `422` | `NEBULA_GRAPHD` | `ambari-nebula-graphd.service` active | `APPLIED` |
| `node2` | `423` | `NEBULA_STORAGED` | `ambari-nebula-storaged.service` active | `APPLIED` |

Each start observation reported `configuration_applied: true` and `idempotent:
false`. The graphd start changed the root password, verified the Meta leader and
registered the Storage host with idempotent `ADD HOSTS`; the Storage start then
verified its own `ONLINE` state. The password was supplied as an Ambari
PASSWORD property from the operator file `~/.config/nebula-bigtop.env` (mode
0600) and is not recorded here, in task output or in the bundle.

### SHOW HOSTS And Meta Leader

Live `nebula-console` output on `node3`:

```text
(root@nebula) [(none)]> SHOW HOSTS META;
+------------------------------+------+----------+--------+--------------+---------+
| Host                         | Port | Status   | Role   | Git Info Sha | Version |
+------------------------------+------+----------+--------+--------------+---------+
| "node1.ambari-cluster.local" | 9559 | "ONLINE" | "META" | "7458486"    | "3.8.0" |
+------------------------------+------+----------+--------+--------------+---------+

(root@nebula) [(none)]> SHOW HOSTS STORAGE;
+------------------------------+------+----------+-----------+--------------+---------+
| Host                         | Port | Status   | Role      | Git Info Sha | Version |
+------------------------------+------+----------+-----------+--------------+---------+
| "node2.ambari-cluster.local" | 9779 | "ONLINE" | "STORAGE" | "7458486"    | "3.8.0" |
+------------------------------+------+----------+-----------+--------------+---------+

(root@nebula) [(none)]> SHOW HOSTS GRAPH;
+------------------------------+------+----------+---------+--------------+---------+
| Host                         | Port | Status   | Role    | Git Info Sha | Version |
+------------------------------+------+----------+---------+--------------+---------+
| "node3.ambari-cluster.local" | 9669 | "ONLINE" | "GRAPH" | "7458486"    | "3.8.0" |
+------------------------------+------+----------+---------+--------------+---------+

(root@nebula) [(none)]> SHOW META LEADER;
+-----------------------------------+---------------------------+
| Meta Leader                       | secs from last heart beat |
+-----------------------------------+---------------------------+
| "node1.ambari-cluster.local:9559" | 3                         |
+-----------------------------------+---------------------------+
```

All three roles report `ONLINE` and version `3.8.0`; the Meta leader is
`node1.ambari-cluster.local:9559`.

### SERVICE_CHECK Observation

Request `220`, task `425` on `node2.ambari-cluster.local`; outcome `APPLIED`:

```json
{
  "action": "check",
  "definition_snapshot": "a1cf16bf7e75122fba0be21619ffef8a7c60e6b17a3138221d4e577a48f18a31",
  "execution_id": "d1780a94-506c-42aa-b947-9a07acc83683",
  "outcome": "APPLIED",
  "observations": {
    "cleanup": true,
    "configuration_sha256": "5cdf34e428521b92c0960a2bb676531b6e6271041ca93cc979347a7dee1800d8",
    "flags_verified": 31,
    "graphd": ["node3.ambari-cluster.local"],
    "hostname": "node2.ambari-cluster.local",
    "local_roles": ["storaged"],
    "meta_leader": "node1.ambari-cluster.local:9559",
    "metad": ["node1.ambari-cluster.local"],
    "space": "ambari_mpack_d1780a94506c42aa",
    "storaged": ["node2.ambari-cluster.local"],
    "versions": {"graphd": "3.8.0", "metad": "3.8.0", "storaged": "3.8.0"}
  }
}
```

The check created the unique space `ambari_mpack_d1780a94506c42aa`, created a
tag, inserted and fetched one vertex, and dropped the space (`cleanup: true`).
`flags_verified: 31` confirms the managed native runtime flags on all assigned
hosts. The check ran on `node2` and queried all three assigned hosts, not only
the local host.

### VERSION_CHECK Evidence

| Request | Task | Host | Component | Reported version | Outcome |
| --- | --- | --- | --- | --- | --- |
| `221` | `426` | `node2` | `NEBULA_STORAGED` | storaged `3.8.0` (git `7458486`) | `APPLIED` |
| `222` | `428` | `node3` | `NEBULA_GRAPHD` | graphd `3.8.0` (git `7458486`) | `APPLIED` |
| `223` | `427` | `node1` | `NEBULA_METAD` | metad `3.8.0` (git `7458486`) | `APPLIED` |

Each VERSION_CHECK also reported `nebula-console version Git: , Build Time:
2024-05-23T03:40:54+0000`.

### Definition Snapshot Note

The successful INSTALL tasks (`416`-`418`) used the NEBULA 1.0.0.1 definition
snapshot `ba33c1e125da11e396c20624d4b61903aa943abd149ee25973febbfebf1b6612`
from UPDATE `655a445e...`. START, SERVICE_CHECK and VERSION_CHECK report
`a1cf16bf7e75122fba0be21619ffef8a7c60e6b17a3138221d4e577a48f18a31` because a
concurrent, unrelated K8S mpack UPDATE (generation 84, operation
`301ba897-7430-4af1-823c-6212289775b3`) changed the cluster-wide effective
snapshot after the NEBULA update. The `NEBULA/1.0` / `BIGTOP/3.3.0` binding was
unchanged and no NEBULA mpack operation ran after UPDATE `655a445e...`; the
start/check/version results therefore use the same installed 1.0.0.1 NEBULA
definitions plus the concurrent snapshot content.

### Final State

| Item | Value |
| --- | --- |
| Ambari service `NEBULA` | `STARTED` |
| `NEBULA_METAD` on `node1` | `STARTED` / desired `STARTED` |
| `NEBULA_STORAGED` on `node2` | `STARTED` / desired `STARTED` |
| `NEBULA_GRAPHD` on `node3` | `STARTED` / desired `STARTED` |
| Service config | `nebula-env` version 2, tag `ADD_SERVICE_1797272284782` |
| Systemd (capture time) | node1 `ambari-nebula-metad` PID `843403`; node2 `ambari-nebula-storaged` PID `555548`; node3 `ambari-nebula-graphd` PID `453180`; all `active` |
| Listeners | node1 `9559`, `9560`, `19559`; node2 `9779`, `9778`, `9780`, `19779`; node3 `9669`, `19669` |
| Other services | untouched |

The HTTP listeners are bound to the assigned host addresses
(`192.168.48.3:19559`, `192.168.48.4:19779`, `192.168.48.5:19669`); RPC/Raft
listeners use the package's managed listeners. The protected TiDB PD
(`12379`/`12380`), ETCD (`2379`/`2380`/`2383`) and Milvus embedded etcd
(`12479`) ports and processes were not touched.

## Not Executed / Remaining

The following were not performed in this acceptance pass:

- explicit STOP/START data-retention and saved-but-not-restarted negative tests;
- failure injection for download/digest errors, port conflicts, invalid
  configuration, Meta unavailability, Storage registration failure, Graph
  authentication failure and repeated-start interruption;
- 3-Meta HA quorum/failure testing and multi-Storage/multi-Graph scaling;
- browser UI acceptance (all verification above is REST/CLI based);
- `BIGTOP/3.6.0`, ARM64, TLS/LDAP/Cloud authentication, Studio, Analytics,
  Operator/Kubernetes and backup platforms;
- Nexus upload and `git push`.

The live environment did execute the glibc failure path and verified the
`1.0.0.1` correction through all three component installs, component starts,
service check and version checks.

## Release And Documentation Changes

- `mpacks/nebula/` is version `1.0.0.1`; `runtime.py` contains the glibc
  preflight fix; `tests/test_nebula.py` adds 29 focused tests.
- `mpacks/nebula/README.md` records the `1.0.0.1` management pack version.
- `release.json` records `nebula` at `1.0.0.1`.
- `docs/nebula-acceptance.md` is this record.
- No other package, worktree, cluster service or security setting was changed.
- No `git push` and no Nexus upload were performed.

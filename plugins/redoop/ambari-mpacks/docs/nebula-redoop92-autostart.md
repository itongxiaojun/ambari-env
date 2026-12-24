# NEBULA 1.0.0.3: Ambari Auto Start recovery after stale PID files

Date: 2026-12-24 (Asia/Shanghai). Cluster: `redoop92` (`REDOOP/9.2.0`), Ambari
`http://192.168.100.103:28200`. Service `NEBULA` was deployed with
`NEBULA_METAD` on `node1.redoop92.local`, `NEBULA_STORAGED` on
`node2.redoop92.local` and `NEBULA_GRAPHD` on `node3.redoop92.local`.

## Symptom and root cause

All three component containers were restarted at 2026-12-24 12:54:47 CST
(`04:54:47Z`). The NEBULA systemd units stayed `failed`/`inactive` and Ambari
reported service `INSTALLED` with each component `installed_count=1`,
`started_count=0`, host component `desired_state=STARTED`, `state=INSTALLED`.

The start attempts failed because each node kept a PID file from the previous
run (`/var/lib/nebula/run/nebula-<role>.pid`) and the kernel reused those PIDs
for other services:

| Node | Stale PID file | Reused by |
| --- | --- | --- |
| node1 | `4511` | HDFS JournalNode JVM thread, user `hdfs` |
| node2 | `10425` | `doris_be`, user `doris` |
| node3 | `5631` | process no longer present |

node1 journal contained:

```text
E20261224 09:27:10.088234 435169 MetaDaemon.cpp:74] Process `4511' already existed but denied to access
```

NebulaGraph 3.8.0 `ProcessUtils::isPidAvailable(pidFile)` reads the PID from the
PID file and calls `kill(pid, 0)`. `EPERM` (the PID exists but belongs to another
user) is reported as `already existed but denied to access` and the daemon exits
before starting. It does not verify that the PID belongs to a Nebula process.

Ambari Service Auto Start was already enabled on `redoop92`
(`cluster-env` `recovery_enabled=true`, `recovery_type=AUTO_START`,
`recovery_max_count=6`, `recovery_window_in_minutes=60`,
`recovery_retry_interval=5`) and all NEBULA components had
`recovery_enabled=true`. The agent retried the `START` transition but every
attempt hit the stale PID file. `NEBULA_GRAPHD-START` depends on
`NEBULA_METAD-START` and `NEBULA_STORAGED-START` depends on
`NEBULA_GRAPHD-START`, so the METAD failure also prevented GRAPHD and STORAGED
recovery.

## Fix in mpack 1.0.0.3

`mpacks/nebula/.../package/scripts/runtime.py` adds `process_comm()` and
`clear_stale_pidfile(role)`. The START path calls `clear_stale_pidfile(role)`
immediately before starting the systemd unit:

- read the role PID file and parse its PID;
- keep the file when `/proc/<pid>/comm` equals the role binary
  (`nebula-metad`, `nebula-storaged`, `nebula-graphd`);
- remove the file when the PID is gone, or belongs to another process/command;
- keep conservative behavior when the PID file is malformed, a symlink, or
  `/proc` cannot be inspected.

This keeps Ambari's desired-state contract (`AUTO_START` only starts components
whose desired state is `STARTED`) and does not enable systemd units
independently of Ambari. No data or configuration files are removed.

Focused tests: `python3 -m unittest tests.test_nebula` — 31 tests OK (Linux).

## Build

```sh
~/work/ambari-mpack-venv/bin/ambari-mpack --json validate ~/work/redoop-mpack-src/mpacks/nebula
# {"files":22,"name":"nebula","schema_version":1,"validation":"STATIC","version":"1.0.0.3"}

~/work/ambari-mpack-venv/bin/ambari-mpack --json build --packs nebula \
  --repository ~/work/redoop-mpack-src --output ~/work/nebula-dist-1.0.0.3 --bundle nebula
```

| Artifact | SHA-256 |
| --- | --- |
| `nebula-1.0.0.3.tar.gz` | `32bf1f1746e4486ee3d48c8209039111db23e053a9e8c4090106c3740e57fead` |
| `nebula.bundle.tar.gz` | `c0b68ce55b4b2bc50d4b81fb31614b87b7dc3ec63359ab773563ff4bf6ad8a24` |

## Ambari mpack UPDATE

Dry-run plan (reviewed before submission):

| Item | Value |
| --- | --- |
| Plan | `b9ad3f8f-9fe7-4a73-b44b-7fe3fa49783e` |
| Plan digest | `6fc13e807cae2709b218c4bf2066b6c9e77906623a9369fe3ebdd4f8341076ff` |
| Action / target | `UPDATE` `nebula/1.0.0.2` |
| New archive digest | `32bf1f1746e4486ee3d48c8209039111db23e053a9e8c4090106c3740e57fead` |
| Binding | `NEBULA/1.0` on `REDOOP/9.2.0` |
| Affected cluster | `redoop92` |
| Maintenance / restart required | `true` / `false` |
| Previous / candidate snapshot | `2b45f2c6…` / `bd8da4f3…` |

Submission result:

| Item | Value |
| --- | --- |
| Operation | `4e4d13f1-ffa4-4033-8dae-7d640c83b8ef` |
| Phase | `SUCCEEDED` |
| Generation | `57` |
| Effective snapshot | `bd8da4f3c5975b6ef0bbf85d6e9bbcd9f4e576c7e826fa545ba7090071736614` |

The agent next downloaded the new definitions into
`/var/lib/ambari-agent/cache/mpacks/bd8da4f3c5975b6ef0bbf85d6e9bbcd9f4e576c7e826fa545ba7090071736614/`.

## AUTO_START verification

To emulate a node coming back after boot, only `ambari-agent` on node1 was
restarted at `2026-12-24 09:43:36 UTC` (`17:43:36 CST`). No manual Ambari
`START` request was submitted for any NEBULA component. The stale PID files
were still present before this run (node1 `4511`, node2 `10425`, node3 `5631`).

The agent recovered the topology and executed the dependency chain:

| Component | Host | Recovery START created (UTC) | State set to STARTED (UTC) | Recovery task id |
| --- | --- | --- | --- | --- |
| `NEBULA_METAD` | node1 | `09:44:49.332` | `09:44:54.561` | `1798105447` |
| `NEBULA_GRAPHD` | node3 | `09:44:57.031` | `09:45:02.673` | `1798097426` |
| `NEBULA_STORAGED` | node2 | `09:45:04.024` | `09:45:08.393` | `1798097583` |

After recovery:

- Ambari `NEBULA` service state `STARTED`; all three components
  `started_count=1/1`, `state=STARTED`.
- NEBULA units `active` on all three nodes; with the stale PIDs replaced:
  node1 metad PID `462459`, node2 storaged PID `333978`, node3 graphd PID
  `261803`, all owned by `nebula`.
- The old PID files pointing at HDFS/Doris were removed by the new START action.

## Service check

`NEBULA_SERVICE_CHECK` was submitted as Ambari request `453`, task `955`:

- status `COMPLETED`, observation `outcome=APPLIED`,
  `definition_snapshot=bd8da4f3…`, `flags_verified=31`;
- all three roles reported version `3.8.0`; meta leader
  `node1.redoop92.local:9559`;
- unique space check created and cleaned up (`cleanup=true`).

## Result

Ambari Service Auto Start can now start all three NEBULA components after a
host/container/agent restart even when an unrelated service has reused an old
PID from the previous boot. The change is limited to the NEBULA mpack START
path and the 1.0.0.3 definition; no other mpack or business data was modified.

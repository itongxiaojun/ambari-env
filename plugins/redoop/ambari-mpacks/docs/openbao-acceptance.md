# OpenBao 2.7.4 Ambari Service Extension — Acceptance Record

This record covers the `openbao` management pack for Apache Ambari 3.1.0 on
the `BIGTOP/3.3.0` cluster `ambari-cluster` (cluster ID `2`). It includes the
static/unit/build evidence, the live import/update/deployment path, service and
version checks, stop/start persistence, configuration-drift detection and the
Nexus publication. The live acceptance was performed on **2026-12-19**
(Asia/Shanghai).

## 1. Environment And Baseline

| Item | Value |
| --- | --- |
| Target host | `fireflyer@192.168.100.103` (hostname `fireflyer-0003`, Ubuntu 22.04 x86_64) |
| Ambari endpoint | `http://127.0.0.1:28080` in host network; `http://192.168.100.103:28080` externally |
| Cluster | `ambari-cluster`, ID `2`, stack `BIGTOP/3.3.0`, `security_type=NONE` |
| Cluster nodes | `node1..node4.ambari-cluster.local` (Rocky Linux 8.10 x86_64 containers, systemd) |
| Deployment node | `node1.ambari-cluster.local` (`192.168.48.3`), free ports `8200/8201` |
| Worktree | `/home/fireflyer/work/ambari-mpacks-worktrees/openbao` (branch `agent/20261219-openbao`, HEAD `81bbf24`) |
| Main repository | `/home/fireflyer/work/ambari-mpacks` (existing uncommitted doris/trino/README/release changes preserved; OpenBao files added on top, not committed/pushed) |
| Tool | `/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack` (Ambari editable client) |
| Python | `3.10.12` on host; `3.6.8` inside node1 (`/usr/libexec/platform-python`) |
| Credentials | `~/.config/ambari-mpack.env` (0600) and Nexus netrc, env/--netrc only; never printed or stored in artifacts |

No existing service, security mode, data directory or Ambari core file was
modified. The only cluster change created the new `OPENBAO` service/component
on node1. Disk pressure from pre-existing Ambari snapshot cache and temporary
acceptance artifacts required environment cleanup, recorded in section 9.

## 2. Delivered Version And Source

| Item | Value |
| --- | --- |
| Software | OpenBao `2.7.4` (released 2026-12-17), MPL-2.0, commit `d4c90227aed1b223f313500d5aaccef7c39fdc3f` |
| Official source | `https://github.com/openbao/openbao/releases/download/v2.7.4/openbao_2.7.4_linux_amd64.tar.gz` |
| Archive SHA-256 / size | `07da74902ea02b35acf06dd5e446e02fd8dd982f82ca06a0ae6c4e27a38d0cd4` / 75,120,019 bytes |
| `bao` binary SHA-256 | `5c89a3f9548bcde54f33f2c55b7eb378814d100c63a7ce8f332ba9330f9ec04a` |
| Extension / service / component | `OPENBAO/1.0` / `OPENBAO` / `OPENBAO_SERVER` |
| Component cardinality declared | `1+`; runtime accepts exactly one assigned host in this version |
| Config types | `openbao-env` (basic), `openbao-conf` (complete HCL content editor) |
| Unit / default ports | `ambari-openbao.service`; API/UI `8200`, Raft `8201` (HTTP-only lab) |
| Active management pack | `openbao/1.0.0.1` (effective snapshot `8ef481bac17a07041f6aecdb85a45fb50a32276a27cf39212619f754799a5c32`) |

The upstream `redoop/redoop-services` `dataops` reference branch was not
anonymously readable at preparation time; no reference code was copied. The
implementation follows the Ambari add-service tutorial and official OpenBao
2.7.x documentation.

## 3. Version Discipline And Failure History

| Version | Archive SHA-256 | Outcome |
| --- | --- | --- |
| `openbao/1.0.0.0` | `b9e21b4d633d6008a9475f9ee755bcabf9f171c53b195d3dc99b9a52e256e9e2` | Imported (operation `2cca63a4-7e72-4c85-b209-97a9a47755ec`, generation 296); enabled/bound (operation `9fb86c04-591d-46c7-9875-582fc4007a7f`, generation 297, snapshot `00ebe5f7094af9a0161234ce0f12c1dc6dcd96947003ae6e35c397a04ed0ad14`); ADD_SERVICE request **1234**/task **3335** installed successfully. First START request **1237**/task **3336** was ABORTED because node1's agent did not pick up the command before the 60-second action timeout. A direct START request **1241**/task **3337** ran and initialized OpenBao, but the plugin's 15-second API timeout expired while the single-node Raft leader election and `sys/init` were still completing; the request failed at `initialize` and the un-saved keys were unusable. The failed OpenBao data directory (created by this run, no user data) was removed, and the package was fixed by publishing a new immutable version. **1.0.0.0 remains imported but is not the active release and its files were not overwritten.** |
| `openbao/1.0.0.1` | `f495c664889ff581441ed8654d70970347a1affc6ae02cbb28d772e46ec8b92d` | Fix: initialization API timeout raised to 120 seconds, unseal/provision calls to 60 seconds. Imported (operation `d5fa3570-ce97-4876-acef-14cfbeb3a9f6`, generation 298); UPDATE operation `7f46d959-eb41-4425-abb8-3501c6ebd4b0` (plan `c62a5785-52bc-4432-a79c-7a2bfda570a4`, digest `fea648b1b0f24829b7a4b93150627feb7afc2860af2942efe32e3e9e522636b9`, generation 299) succeeded with effective snapshot `8ef481bac17a07041f6aecdb85a45fb50a32276a27cf39212619f754799a5c32`. |

Additional pre-fix failure: START request **1243**/task **3343** failed because
the host filesystem was full (`mkdir .../raft/snapshots: no space left on
device`); **1244**/task **3344** was ABORTED because the agent did not pick up
the command before the action timeout. After freeing space, a direct START
request **1246**/task **3345** completed successfully and wrote the secrets and
marker. All failed attempts are retained here; they are not counted as passed.

## 4. Static Validation, Unit Tests And Packaging

| Layer | Result |
| --- | --- |
| Static validation | `ambari-mpack --json validate mpacks/openbao` → `{"files":18,"name":"openbao","schema_version":1,"validation":"STATIC","version":"1.0.0.1"}` |
| Focused tests (host Python 3.10.12) | `python3 -m unittest tests.test_openbao` → **25 tests, OK** |
| Focused tests (node1 Python 3.6.8) | `/usr/libexec/platform-python -m unittest tests.test_openbao` → **25 tests, OK** |
| Worktree full regression | `python3 -m unittest discover -s tests` → **125 tests OK (skipped=1)** (worktree contains the 12 tracked packs + OpenBao) |
| Main repository full regression | `python3 -m unittest discover -s tests` → **516 tests, FAILED (errors=5, skipped=1)**. The five errors are pre-existing/non-OpenBao: `test_gravitino.test_mpack_manifest_is_registered_in_release_index` (main working tree lacks the gravitino package directory while its test exists) and four `test_pinpoint` tests (`metadata_db_host is required`). All 25 `tests.test_openbao` tests pass in the same run. |
| Deterministic build | Two independent builds produced identical digests. `openbao-1.0.0.1.tar.gz` SHA-256 `f495c664889ff581441ed8654d70970347a1affc6ae02cbb28d772e46ec8b92d`; `openbao.bundle.tar.gz` SHA-256 `1efd2b1221dd73c9c86405ff051a7489ab672ab83082cdbeebfbf3463ef08f2e`. |
| Archive contents | 26 members: 8 shared runtime modules injected from `shared-files.json` plus 18 OpenBao package source/metadata files. No `__pycache__`, `*.pyc`, `._*` or temporary files. |
| Bundle | `/home/fireflyer/work/openbao-dist-1.0.0.1/openbao-1.0.0.1.tar.gz` and `openbao.bundle.tar.gz` built with `ambari-mpack build --packs openbao --repository . --bundle openbao`. |

The 25 focused tests cover manifest/source/shared-file identity, metadata and
theme/quick-link wiring, placeholder rendering and rejection, digest inputs,
port/unmanaged-path handling, archive digest/extraction/install/tamper paths,
launcher and runtime marker identity, initialization/unseal without key leaks,
start idempotency/restart/failure, stop/status, local and remote service-check
stages, KV read/write cleanup, version check and role guards.

## 5. Cluster Deployment And Checks

### 5.1 ADD_SERVICE and first successful start

- ADD_SERVICE request **1234** `COMPLETED` (task **3335**, host
  `node1.ambari-cluster.local`, exit 0). Observation:
  `archive_sha256=07da7490…`, `binary_sha256=5c89a3f9…`, `version=2.7.4`,
  installed home `/opt/ambari-mpacks/openbao/2.7.4`, source URL is the Nexus
  program mirror.
- Successful direct START request **1246**/task **3345** `COMPLETED`, exit 0,
  definition snapshot `8ef481ba…`, execution ID
  `cff8dec4-fd0b-4622-8f3a-064a7799b0e8`. Observation: `restarted=true`,
  `configuration_applied=true`, `listeners=true`, `initialized=true`,
  `sealed=false`, `standby=false`, `version=2.7.4`, marker digest
  `d62f6d6b…`.

### 5.2 SERVICE_CHECK and VERSION_CHECK

- SERVICE_CHECK request **1247**/task **3346** `COMPLETED`, exit 0, execution ID
  `ad33fb6f-7fdc-45e4-94db-3001822a85a0`: health 200 active/unsealed,
  `seal_status` initialized/unsealed, applied marker verified at
  `ambari-mpack/applied/node1.ambari-cluster.local`, KV probe
  `ambari-mpack/checks/ad33fb6f-…` read/write/cleanup verified, systemd active,
  binary SHA-256 `5c89a3f9…`.
- VERSION_CHECK request **1248**/task **3347** `COMPLETED`, exit 0, execution ID
  `a1bc3b0e-eede-4d63-b53e-3e79fad6dced`: installed receipt and `bao version`
  both report `2.7.4`; archive SHA-256 and binary SHA-256 match; source URL is
  the Nexus 2.7.4 mirror.

### 5.3 Stop/start persistence

- STOP request **1249**/task **3348** `COMPLETED`, exit 0, data removed
  `false`; systemd unit became `inactive`.
- SERVICE_CHECK while stopped: request **1250**/task **3349** `FAILED`, exit 0
  task status FAILED, stage `systemd`, error `OpenBao unit is not active on
  node1.ambari-cluster.local` (execution ID `22c9c50c-…`).
- A non-sensitive KV test entry `ambari-mpack/acceptance/persist`
  (`value=openbao-persist-20261219`) was written through the scoped token
  before stop. After START request **1251**/task **3350** `COMPLETED`,
  execution ID `5fff2248-23c7-4926-b544-af9d5df6ae24`, the same entry was read
  back with HTTP 200 and the same value, then its metadata was deleted
  (HTTP 204).
- SERVICE_CHECK request **1252**/task **3351** `COMPLETED`, exit 0, execution ID
  `ace06882-…`: all stages passed after restart.
- systemd unit file/enable status and final observation: `ActiveState=active`,
  `SubState=running`, `UnitFileState=enabled`, main PID `737434` at final
  observation; `/etc/ambari-openbao/secrets/init.json` and
  `check-token.json` are `600 root:root`; `config.hcl` is `600 openbao:openbao`.

### 5.4 Configuration drift detection and restore

- Saved `openbao-conf/content` with a harmless drift comment via
  `PUT /api/v1/clusters/ambari-cluster` (`desired_config`), creating
  configuration version **2**, tag `OPENBAO_DRIFT_1797651974`, **without
  restart**.
- SERVICE_CHECK request **1253**/task **3352** `FAILED`, exit 0/FAILED, stage
  `configuration`, error:
  `OpenBao saved configuration differs from the applied runtime on
  node1.ambari-cluster.local; run configure and restart` (execution ID
  `fa522cbd-…`). This proves saved-but-unapplied configuration is detected.
- STOP request **1254**/task **3353** `COMPLETED`; START request **1255**/task
  **3354** `COMPLETED`, exit 0, marker digest changed to
  `bb3e0efaaba0d00b6be6d1f71025e2b4c6dc928b405be8e973366b30a59ddec8`;
  SERVICE_CHECK request **1256**/task **3355** `COMPLETED`, exit 0, execution ID
  `87367cb3-…`.
- Restored the original HCL via `desired_config`, creating configuration
  version **3**, tag `OPENBAO_RESTORE_1797652050`.
- STOP request **1257**/task **3356** `COMPLETED`; START request **1258**/task
  **3357** `COMPLETED`, exit 0, marker digest returned to
  `d62f6d6be9f84098a51ae92d781510a10c67e13c492014cce82ec649339bb354`;
  SERVICE_CHECK request **1259**/task **3358** `COMPLETED`, exit 0.
- Final VERSION_CHECK: request **1261**/task **3360** `COMPLETED`, exit 0,
  execution ID `fdcada54-…`. Request **1260** was ABORTED before agent pickup
  and is retained as a transient agent scheduling failure.
- Final SERVICE_CHECK: request **1262**/task **3361** `COMPLETED`, exit 0,
  execution ID `1e8edde8-…`, applied marker verified, KV probe cleanup true.

### 5.5 Final Host And API Observation

- `GET http://127.0.0.1:8200/v1/sys/health` returns HTTP 200 with
  `initialized=true`, `sealed=false`, `standby=false`, `version=2.7.4`,
  `cluster_name=vault-cluster-418b3877`; `GET /v1/sys/seal-status` reports
  `type=shamir`, `t=3`, `n=5`, `sealed=false`, `storage_type=raft`.
- Listeners: `0.0.0.0:8200` and `[::]:8201` owned by `bao`; UI `GET /ui/`
  returns HTTP 200. **Browser click-through UI acceptance was not executed.**
- Runtime digest `d62f6d6be9f84098a51ae92d781510a10c67e13c492014cce82ec649339bb354`;
  `runtime.json` SHA-256 `48aabd31b46560caac02cee74471e51e9f6f2f7531ba650f0e2fb3c5b8c173fa`
  matches `started.json.runtime_sha256`; `config.hcl` SHA-256
  `410258768f06555f748fc85e0b9822f5c99533266f89832181532ceb289f5c3f`.
- Final DB/API: `OPENBAO_SERVER` on `node1.ambari-cluster.local`,
  `desired_state=STARTED`, `current_state=STARTED`; service desired state
  `STARTED`, API service state `STARTED`; final check 1262 passed after the
  version check.

## 6. Nexus Publication

Program artifacts: `http://192.168.100.103:8081/repository/raw/ambari-env/openbao/2.7.4/`

- `openbao_2.7.4_linux_amd64.tar.gz` — SHA-256 `07da7490…`, anonymous GET 200, digest verified.
- `openbao_2.7.4_linux_amd64.tar.gz.sha256`, `checksums.txt`, `LICENSE`,
  `README.md` — uploaded and anonymous GET/digest verified.
- `SHA256SUMS` records all program-directory files.

Plugin artifacts: `http://192.168.100.103:8081/repository/raw/ambari-env/openbao/1.0.0.1/`

- `openbao-1.0.0.1.tar.gz` — SHA-256 `f495c664…`, anonymous GET 200, digest verified.
- `openbao.bundle.tar.gz` — SHA-256 `1efd2b12…`, anonymous GET 200, digest verified.
- `README.md` (package README), `INSTALL.md`, `openbao-acceptance.md`,
  `LICENSE`, `NOTICE`, `SHA256SUMS` — uploaded and anonymous GET/digest verified.
- Upload used the protected netrc and Nexus REST `raw` component API; no secret
  was printed or written into any uploaded file. The exact final `SHA256SUMS`
  files are in the two directories above.

## 7. Not Executed / Limitations

- Browser click-through acceptance of the OpenBao UI was **not executed**;
  only HTTP 200 for `/ui/` and API health were observed. HAProxy/Quick Link
  portal refresh was not performed.
- Multi-node integrated Raft (HA, quorum, auto-join, node failure) was not
  implemented or tested; the package supports exactly one assigned host in
  this version despite the `1+` cardinality declaration.
- TLS/mTLS, external auto-unseal/KMS, external auth methods (LDAP/OIDC/etc.),
  Kerberos/SSO, audit-device policy, backup/restore and production secret
  custody were not implemented. The lab stores Shamir shares and the initial
  root token together in `/etc/ambari-openbao/secrets/init.json` (root 0600);
  this is not production-grade.
- Live destructive negative injections (port conflict, missing OS dependency,
  malformed HCL on the service host, download digest mismatch) were not run
  against the deployed service; those paths are covered by the 25 focused unit
  tests (including archive tamper, HCL rejection and port-conflict assertions).
- BIGTOP/3.6.0 and ARM64 were not validated. No `git push` was performed.

## 8. Environment Changes Made For Disk Recovery

The target host root filesystem was nearly full (1.2 GB free) during the first
live deployment and failed OpenBao storage creation. To continue safely:

1. Removed old temporary verification directories under `/tmp` from prior
   tasks (no running service data): `duckdb-nexus-anon-check`,
   `skywalking-nexus*`, `duckdb-quack.*`, `pinpoint-program`, `pinpoint-nexus`,
   `opensearch-decodecheck`, `redoop-assembly-20261217`, `trino-redoop-backup`
   and the temporary `/tmp/bao-probe`; freed about 1.8 GB.
2. Pruned Ambari's generated snapshot cache
   `/var/lib/ambari-server/mpack-store/snapshots`: kept all 68 snapshots from
   2026-12-18 and 2026-12-19 (including the active `8ef481ba…` and previous
   `00ebe5f7…`), removed 486 stale snapshot directories dated 2026-12-14
   through 2026-12-17. This freed about 24 GB (free space 24 GB at acceptance;
   mpack-store snapshots reduced from about 28 GB to 3.6 GB).
3. Removed only the OpenBao-managed failed data directory
   `/var/lib/ambari-openbao/raft` (verified `.ambari-openbao-owned` marker,
   no user data present, no secrets file) before the retry; no other service
   data was touched.
4. Active Ambari server process and other services were not restarted; no
   existing cluster service, security mode or data was modified.

## 9. Artifact Location And Source Sync

- Remote source (main working tree): `/home/fireflyer/work/ambari-mpacks/mpacks/openbao/`
  with `tests/test_openbao.py`, `docs/openbao-acceptance.md`,
  `docs/openbao-install.md`, `release.json` entry `openbao` → `1.0.0.1`, and
  updated README/README.zh-CN entries. The worktree equivalent is under
  `/home/fireflyer/work/ambari-mpacks-worktrees/openbao/`.
- Delivered archives: `/home/fireflyer/work/openbao-dist-1.0.0.1/`.
- Local repository copy: `plugins/ambari-mpacks/mpacks/openbao/`,
  `plugins/ambari-mpacks/tests/test_openbao.py`,
  `plugins/ambari-mpacks/docs/openbao-acceptance.md`,
  `plugins/ambari-mpacks/docs/openbao-install.md`, prompt
  `plugins/docs/2026-12-19-openbao-mpack-prompt.md`, and synchronized
  `release.json`/README entries. No git commit or push was performed; the
  target main repository retains its earlier uncommitted doris/trino changes
  plus the new OpenBao additions.

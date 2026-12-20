# Apache SeaTunnel 3.1.0 extension acceptance

Date: 2026-12-16 (Asia/Shanghai). Target host: `fireflyer@192.168.100.103`.
Cluster: `ambari-cluster` (ID 2, `BIGTOP/3.3.0`, `security_type=NONE`), hosts
`node1.ambari-cluster.local` and `node2.ambari-cluster.local`, Rocky Linux 8.10
x86_64 containers with systemd. The final active management pack is
**`seatunnel` 1.0.0.1** (`SEATUNNEL/1.0`, service `SEATUNNEL`, component
`SEATUNNEL_SERVER`, cardinality `1+`). The task prompt is
[`../../docs/2026-12-16-seatunnel-mpack-prompt.md`](../../docs/2026-12-16-seatunnel-mpack-prompt.md).

## 1. Final result

| Item | Value |
| --- | --- |
| Active release / definition | `seatunnel/1.0.0.1`; extension binding `SEATUNNEL/1.0` → `BIGTOP/3.3.0` |
| Effective definition snapshot | `2fa161ad089b5d18a789a942da772f8ff67cc0f91b665758c4f8362967b82a34` |
| Service / component state | `SEATUNNEL` = `STARTED`; `SEATUNNEL_SERVER` on node1/node2 = `STARTED` (maintenance `OFF`) |
| Service configuration | service config version 9; `job_history_expire_minutes=1440`; `source_url` = verified Nexus mirror |
| Runtime ports | REST/UI `18081`; Hazelcast `5801` |
| JDK | JDK 17.0.21.1, pinned to `/usr/lib/jvm/java-17-openjdk-17.0.21.1.2-2.1.el8_10.x86_64` |
| Runtime configuration digest | `b497daf367216f902cc1d0e2fa6c5899da12a6671019185a476d3482b33783dc` |
| Final service check | request 674, task 1220, `COMPLETED` / `APPLIED` |
| HAProxy route | `SEATUNNEL` group `seatunnel-seatunnel-server` at `http://192.168.100.103:18116/`; portal 25 links; `REFRESH_PROXY_CONFIG` 675/task 1221 and `HAPROXY_SERVICE_CHECK` 676/task 1222 `APPLIED` |
| Final version check | pre-cleanup requests 644/645, tasks 1186/1187, `COMPLETED` / `APPLIED` |
| Final smoke job | job `1185501443013017602`, status `FINISHED`, source/sink rows `4/4`; request 646, task 1188 |
| Browser UI | **not executed**; authenticated HTTP `/` returned 200 `text/html` and unauthenticated `/overview` returned 401 |

The extension installs the official Apache SeaTunnel 3.1.0 distribution and
runs Zeta in hybrid cluster mode (`master_and_worker`) on each assigned host.
It does not implement separated master/worker components, external checkpoint
storage, TLS, Kerberos, additional connectors, backups or automatic upgrades.
The release uses local-file checkpoints and the bundled `FakeSource`, `Console`
and CDC-base connectors.

## 2. Artifacts and versions

| Item | Value |
| --- | --- |
| Management pack | `seatunnel` 1.0.0.1, package `mpacks/seatunnel` |
| Software | Apache SeaTunnel 3.1.0, Apache-2.0 |
| Official archive | `apache-seatunnel-3.1.0-bin.tar.gz`, 500,404,776 bytes, SHA-512 `ca855b7934c375146cdaec9ff0f86e030350210b1391c4fbebea10d472008046b4ca7d05bc4decd5fd2e5f8e57bcde22de79f26ad21bf2d00efbc018c5b613d8` |
| Verified mirror | `http://192.168.100.103:8081/repository/raw/ambari-env/seatunnel/3.1.0/apache-seatunnel-3.1.0-bin.tar.gz` (anonymous GET 200, SHA-512 rechecked) |
| 1.0.0.1 mpack archive | `/home/fireflyer/work/seatunnel-dist-3/seatunnel-1.0.0.1.tar.gz`, SHA-256 `9eddd19916f74fa9a80513880482b78919d71b41c3a5b53b666a30ca62772ab4` |
| 1.0.0.1 bundle | `/home/fireflyer/work/seatunnel-dist-3/seatunnel.bundle.tar.gz`, SHA-256 `af2f221d368d4315fe085d9b42d4025f7667a97d1ed01050b1eec742c083bcb2` |
| Reproducible build | a second build (`seatunnel-dist-4`) produced the same archive and bundle SHA-256 |
| Archive hygiene | no `__pycache__`, `.pyc` or `._*` entries in the built archive |

The official archive, not the mpack archive, was uploaded to Nexus so the
cluster could install quickly after the Apache download proved too slow. The
uploaded archive was re-downloaded and its SHA-512 matched the pinned value.
The 1.0.0.1 mpack archive/bundle remain in the target host work directories and
in the local `plugins/ambari-mpacks` snapshot; they were not published to
Nexus.

## 3. Version history

| Version | Result |
| --- | --- |
| `seatunnel/1.0.0.0` | Initial implementation. Imported, enabled and installed on node1/node2; started and passed SERVICE_CHECK and VERSION_CHECK. The first `SMOKE_TEST` failed because it required a finished-job `/logs` body to contain a row marker; `/logs/<jobId>` was an empty log index after completion, while `/job-info` already reported `FINISHED` with source/sink row counts 4/4. The JDK auto-discovery also picked different symlink names on the two hosts when `java_home` was empty, producing different configuration digests. Both defects were corrected in 1.0.0.1. |
| `seatunnel/1.0.0.1` | Final release. JDK discovery canonicalizes the JDK path so equivalent symlink layouts produce the same digest; the smoke test requires `FINISHED` plus source/sink row metrics (4/4) and no longer depends on the finished-job log body. Imported, activated with the UPDATE path, and accepted on both hosts. |

The 1.0.0.0 archive remains in the Ambari store; the active definition after
UPDATE is `seatunnel/1.0.0.1`. Do not overwrite either archive.

## 4. Control-plane operations

| Operation | Result |
| --- | --- |
| `IMPORT seatunnel/1.0.0.0` | operation `eb686067-2a06-42e3-b74d-947b9f3548ff`, plan `7ba0ba9a-1898-4507-81e1-77b549347b02`, `SUCCEEDED` |
| ENABLE 1.0.0.0 | direct ENABLE plan `0e33d47f-cbac-499e-98a0-6d624917a083`, operation `d54da0c2-ed15-4318-b13b-4eb24caea533`, `SUCCEEDED`; effective snapshot `884690ec80ed125b1b31c74d90a9d88f0bf949cec268c24022198f594b1f8dd5` |
| `IMPORT seatunnel/1.0.0.1` | operation `740e58a9-ca4a-493b-b881-1494084a2c68`, plan `3bf77c62-8fd8-46bf-b48a-9f542c8a060c`, `SUCCEEDED` |
| UPDATE 1.0.0.0 → 1.0.0.1 | operation `1ddbd2fd-75ad-4011-98fd-a0920c8536ec`, plan `d5fd5c74-346a-42c8-9d0a-0307cd37a10e`, `SUCCEEDED`; effective snapshot `2fa161ad089b5d18a789a942da772f8ff67cc0f91b665758c4f8362967b82a34` |

The computed catalog service ID for the BIGTOP/3.3.0 entry is
`ee1918373bef8f4a29107869192f36357a5e69d20cf4a4d7368a5f86468e6b19`
(release `seatunnel/1.0.0.0`, archive digest
`d120059987e8859d6ae726ff9820f972b165cc07ea3014e98c26d066cfb4e620`,
service `SEATUNNEL`, stack `BIGTOP`, version `3.3.0`). `GET
/api/v1/mpack_services` was not usable during this task: it hung without a
response while rebuilding the large catalog. The direct ENABLE plan API was
used instead. Visibility was also verified with
`GET /api/v1/stacks/BIGTOP/versions/3.3.0/services/SEATUNNEL` (HTTP 200).

## 5. Deployment and start

- Standard ADD_SERVICE request **634** created `SEATUNNEL` and
  `SEATUNNEL_SERVER` on node1/node2 with `provision_action=INSTALL_ONLY` and a
  generated API password (stored only in Ambari's PASSWORD property). It was
  sent without an `Accept: application/json` header because the classic Ambari
  add-service/stack endpoints return HTTP 406 for that Accept value.
- Request 634's install tasks were **1176 (node1)** and **1177 (node2)**. Node1
  completed. Node2 downloaded only about 5.1 MiB from
  `downloads.apache.org` in about nine minutes; the request was aborted, the
  failed component was reinstalled as request **637 / task 1178** after the
  source was pointed at the verified Nexus mirror and the archive was placed in
  the managed `/var/cache/ambari-mpacks/seatunnel-3.1.0.tar.gz` cache. The
  package still verified the SHA-512 itself. Request 637 completed with
  `APPLIED` and seven required files verified.
- Start request **638** (tasks **1179 node1**, **1180 node2**) completed with
  `configuration_sha256=b497daf367216f902cc1d0e2fa6c5899da12a6671019185a476d3482b33783dc`.
- The initially auto-discovered JDK paths differed between the nodes
  (`/usr/lib/jvm/java-17` on node2 vs the versioned `java-17-openjdk-...`
  directory on node1). Service config version 2 switched the archive source to
  the verified Nexus mirror; version 3 pinned the canonical JDK path
  `/usr/lib/jvm/java-17-openjdk-17.0.21.1.2-2.1.el8_10.x86_64`.
- Service check **639** (task **1181**) and version checks **640/641** (tasks
  **1182/1183**) passed. The first smoke request **642** (task **1184**) failed
  on the log-body assertion; its job `1185501443012952066` was
  `FINISHED` with source/sink metrics 4/4, confirming the engine data path
  itself. This is fixed in 1.0.0.1.
- After the UPDATE, service check **643** (task **1185**), version checks
  **644/645** (tasks **1186/1187**) and smoke request **646** (task **1188**,
  job `1185501443013017602`) all succeeded with definition snapshot
  `2fa161ad...`.

## 6. Live acceptance: configuration, stop/start and data retention

The final acceptance run used the 1.0.0.1 definition and the current component
configuration. The configuration drift marker was `job_history_expire_minutes`
1440 → 1441, then restored to 1440.

| Step | Request / task | Result |
| --- | --- | --- |
| Baseline check | 661 / 1201 | `APPLIED`, digest `b497daf...` |
| Save changed config without restart | config v8, tag `SEATUNNEL_ACCEPTANCE_1797410735` | Saved |
| Check with saved-but-unrestarted config | 662 / 1202 | Failed: `SeaTunnel has saved configuration that has not been applied; restart the service on node1...` |
| Stop service | 663 / 1203,1204 | `APPLIED`; both `SEATUNNEL_SERVER` nodes stopped |
| Check while stopped | 664 / 1205 | Failed; the first reported condition was the still-pending configuration drift because the local check runs before the unit-state assertion |
| Start with the changed config | 665 / 1206,1207 | `APPLIED`; new digest `c85061df850739b244caa126cf5d5504bd5e254bbe4a6c8536a559cc54fcf86a` |
| Check after restart with changed config | 666 / 1208 | `APPLIED`, new digest confirmed |
| Restore config without restart | config v9, tag `SEATUNNEL_ACCEPTANCE_1797410771` | Saved |
| Check after restoration, before restart | 667 / 1209 | Failed with the stale-configuration message |
| Stop to apply restoration | 668 / 1210,1211 | `APPLIED` |
| Start with restored config | 669 / 1212,1213 | `APPLIED`; digest returned to `b497daf...` |
| Final check | 670 / 1214 | `APPLIED` |

A retention marker file was created in `/var/lib/ambari-seatunnel` before the
first stop. It was present after the stop, after the restart, and before
cleanup; it was then removed. The install directory, config, runtime state and
checkpoint directory remained in place throughout. This is a controlled
marker test; the service itself does not delete data on stop or definition
removal.

A separate clean stop/start with no configuration drift produced the clearest
stopped-state evidence:

| Step | Request / observation |
| --- | --- |
| Clean stop | request 671, tasks 1215/1216 `COMPLETED`/`APPLIED`; `systemctl is-active` = `inactive`; HTTP to `127.0.0.1:18081/overview` returned connection failure (`http=000`) |
| Service check while stopped | request 672, task 1217 failed with `SeaTunnel systemd unit is not active on node2.ambari-cluster.local` |
| Clean start | request 673, tasks 1218/1219 `COMPLETED`/`APPLIED` |
| Service check after restart | request 674, task 1220 `APPLIED` |

An earlier automation attempt (requests 647–660) used the wrong service-state
endpoint or the unsupported `STOPPED` enum and returned HTTP 400; it did not
stop the service. Those requests are not counted as stop/start acceptance
evidence. The corrected requests 663–674 are the evidence above.

## 7. Service check and smoke behavior

`SEATUNNEL_SERVICE_CHECK` runs on an assigned host and verifies all assigned
`SEATUNNEL_SERVER` nodes. For each node it requires HTTP API access with the
configured Basic Auth credential, `/overview` version 3.1.0, and
`/resource/workers` containing exactly the assigned workers. Each worker's
Hazelcast tags must contain `ambari_host` and the current
`ambari_config_sha256`. The local assigned host additionally verifies the
install receipt, generated config files, runtime receipt, started marker and
systemd state. Authentication failure, a missing/extra worker, an unassigned
worker, a stale digest or a stopped unit is reported with the affected host and
port.

`SMOKE_TEST` is a component custom command. It submits a unique
`FakeSource`→`Console` batch job through `POST /submit-job`, polls
`/job-info/<jobId>` and the finished-job endpoint, requires `FINISHED`, and
requires `SourceReceivedCount` and `SinkWriteCount` both to equal 4. The
finished-job `/logs/<jobId>` endpoint returned an empty log index for the
observed finished batch job; it is therefore not used as the authoritative
success signal. The successful job's `/job-info` metrics are the output
evidence. The job body uses the bundled `connector-fake-3.1.0.jar` and
`connector-console-3.1.0.jar`.

## 8. Security boundary and limitations

- API Basic Auth is enabled by default. The password is stored as an Ambari
  PASSWORD property and is written only to the root/group-protected
  `seatunnel.yaml`; it is not present in observations, worker tags, logs,
  source files or this document. Unauthenticated `/overview` and `/` return
  401.
- The service is HTTP only. There is no TLS, Kerberos, LDAP/SSO or fine-grained
  authorization in this release. It should run only on a trusted network or
  behind an authenticating TLS proxy.
- Hybrid cluster mode only. There are no separate `SEATUNNEL_MASTER` or
  `SEATUNNEL_WORKER` components, no separated-cluster mode and no cross-zone
  placement controls.
- Checkpoint storage is local file (`/var/lib/ambari-seatunnel/checkpoint/`);
  checkpoint data is not shared or replicated across hosts. HDFS/S3/OSS/COS/GCS
  checkpoint storage is not managed.
- Only the bundled connectors are part of this release. No connector download,
  JDBC/Kafka/HDFS end-to-end validation, or connector version matrix was
  exercised. The `Console` connector is used for the smoke test.
- No automatic backup/restore, monitoring rules, upgrades beyond Ambari's
  definition UPDATE flow, or multiple SEATUNNEL service instances in one Ambari cluster.
- Browser UI acceptance was not performed. The authenticated static UI asset
  was fetched over HTTP (200 `text/html`), and the API/REST paths were
  exercised. Do not read this as a browser click-through.

## 9. Verification summary

| Layer | Result |
| --- | --- |
| Static validation | `ambari-mpack --json validate mpacks/seatunnel` → 15 files, version 1.0.0.1, validation `STATIC` |
| Focused unit tests | `python3 -m unittest tests.test_seatunnel` → 23 tests OK (1 skipped locally because PyYAML was unavailable on the Mac; PyYAML was present on the target) |
| Full worktree tests | `python3 -m unittest discover -s tests` → 123 tests OK, skipped=1 |
| Python 3.6 compile | scripts, shared modules and test compiled with `/usr/libexec/platform-python` in node1 → `PY36_OK` |
| Build | two 1.0.0.1 builds had identical archive/bundle SHA-256 |
| Directory/stack visibility | `GET /api/v1/stacks/BIGTOP/versions/3.3.0/services/SEATUNNEL` → 200 |
| Cluster deployment | request 634 (node1 install), request 637 (node2 reinstall), request 638 start; service/component states `STARTED` |
| Final checks | service check 674; version checks 644/645; smoke 646/job `1185501443013017602` |
| Drift/stop/retention | requests 661–674; retention marker present through stop/start and removed at cleanup |

## 10. HAProxy integration

The SeaTunnel extension Quick Link was automatically discovered by the existing
HAProxy route generator after the 1.0.0.1 UPDATE. No HAProxy package version,
service configuration version or `haproxy-links` override was changed; the
service configuration stayed at version 19 and the package at `haproxy/1.0.0.9`
(HAProxy 3.4.9). The effective snapshot used by the refresh was
`2fa161ad089b5d18a789a942da772f8ff67cc0f91b665758c4f8362967b82a34`.

- Generated group: `seatunnel-seatunnel-server`, service `SEATUNNEL`, component
  `SEATUNNEL_SERVER`, backend `node1.ambari-cluster.local:18081` and
  `node2.ambari-cluster.local:18081`, frontend `18116`, public URL
  `http://192.168.100.103:18116/`, link `seatunnel_webui`, embed `iframe`.
- `REFRESH_PROXY_CONFIG` request **675** / task **1221** completed with
  `APPLIED`, `reloaded=true`, `proxy_links=25`. Proxy manifest SHA-256
  `a1e0d3c66f3894f61044fda6be24d18b2859a4766b63a67e367f8dce23603d13`;
  generated configuration SHA-256
  `1fd41cb6c423382d27aadf9eb7700af681450308f3aa179f8eb9e0e76efcec24`.
- `HAPROXY_SERVICE_CHECK` request **676** / task **1222** completed with
  `APPLIED`; it verified listeners `[18080, 18100, …, 18124]`,
  `proxy_links=25`, `portal_checked=true` and HAProxy version `3.4.9`.
- The portal now has **25 links from 21 services**. SeaTunnel sorts before
  StreamPark; the groups after it shifted by one: StreamPark `18117`, TiDB
  `18118`, PD `18119`, TiKV `18120`, VictoriaMetrics single-node `18121`,
  VMAGENT `18122`, YARN `18123`, ZooKeeper `18124`. Groups before SeaTunnel are
  unchanged (`18100–18115`).
- Host nginx already forwarded 18116 through the existing `18100–18122` range
  file and 18123 through its single-port file. A new
  `/etc/nginx/conf.d/ambari-haproxy-18124.conf` forwards the shifted ZooKeeper
  port 18124; `nginx -t` and reload succeeded. External checks:
  `http://192.168.100.103:18116/` → 401 (Basic Auth required),
  `http://192.168.100.103:18124/commands/` → 200, and
  `http://192.168.100.103:18080/__ambari/portal.json` → 25 links including the
  SeaTunnel URL. From node1, authenticated `18116/` returned 200 `text/html`
  and `18116/overview` returned 200 JSON.
- SeaTunnel's generated health check is `GET /` with accepted statuses
  `^(2\d\d|3\d\d|401|403)$`, so Basic Auth does not mark the backend
  unhealthy. The portal itself is unauthenticated, while SeaTunnel UI/API keep
  Basic Auth; a user may need to authenticate when opening the iframe or a new
  tab. Browser click-through for SeaTunnel was not executed.

## 11. Remaining work / unexecuted items

- Browser UI click-through, HTTPS, Kerberos/LDAP/SSO, Ranger, HA/failover and
  separated master/worker topology were not implemented or tested.
- Additional connectors and non-local checkpoint storage were not tested.
- The mpack catalog API `GET /api/v1/mpack_services` was not made to complete;
  direct plan operations and the stack service endpoint were used instead.
- The deployed config pins `java_home` explicitly. The 1.0.0.1 canonicalization
  code was unit-tested, but the live service was not switched back to empty
  `java_home` auto-discovery, so that default path remains a unit-tested rather
  than live-tested behavior on this heterogeneous-symlink cluster.
- No package artifacts were uploaded to Nexus; only the verified SeaTunnel
  distribution mirror was uploaded.
- The final local deliverable is the `plugins/ambari-mpacks` snapshot; the
target worktree carries the same package, tests, README entries and this
acceptance record.

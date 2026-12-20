> **Rename note:** this record was produced for the `elasticsearch-bigtop`
> package (`ELASTICSEARCH_BIGTOP/1.0`) version 1.0.0.0. In the consolidated
> snapshot the package and extension were renamed to `elasticsearch`
> (`ELASTICSEARCH/1.0`) and the host directories/unit no longer carry the
> `-bigtop` suffix. Operation IDs and artifact names below are preserved as
> historical evidence.

# Elasticsearch 8.19.5 BIGTOP Service Store Implementation Record

> **Multi-node update (2026-12-16):** package version **`1.1.0.0`** adds
> single-node/multi-node support with a shared-CA TLS bundle. It was imported,
> bound and deployed to four nodes on `ambari-cluster`; the live multi-node
> acceptance is recorded in the final section of this file. The single-node
> 1.0.0.0 record above remains as historical evidence.

This record covers the implementation, static validation, unit tests, packaging,
an offline security smoke test and the single-node live Ambari acceptance of
`mpacks/elasticsearch-bigtop`. **Single-node live acceptance was completed on
2026-12-14**: IMPORT, ENABLE, ADD_SERVICE, INSTALL, START and SERVICE_CHECK all
completed on `node3.ambari-cluster.local`. Further negative/configuration,
stop/recovery, upgrade/backup and browser UI checks remain pending. The record
is laboratory evidence, not an upstream Apache or Elastic certification.

## Environment

| Item | Value |
| --- | --- |
| Date | 2026-12-14 |
| Host | `fireflyer@192.168.100.103` |
| Worktree | `/home/fireflyer/work/ambari-mpacks-worktrees/elasticsearch` |
| Branch / base | `agent/20261214-elasticsearch` based on `81bbf24` |
| Target stack | BIGTOP/3.3.0 |
| Target platform | Rocky Linux 8.10 x86_64 with systemd (target cluster nodes) |
| Software | Elasticsearch `8.19.5`, official Linux x86_64 tar.gz |
| Topology | one `ELASTICSEARCH_NODE`; no multi-node or HA mode |
| Cluster security | unchanged; not touched |

The existing `mpacks/elasticsearch` package (GENERIC/1.0, ARM64, 9.5.4) and the
existing host state were not modified. The new package uses its own host paths
and unit name. `release.json`, the root README files and the new package are the
only repository changes made by this task.

## Software Source And License

| Item | Value |
| --- | --- |
| URL | `https://artifacts.elastic.co/downloads/elasticsearch/elasticsearch-8.19.5-linux-x86_64.tar.gz` |
| SHA-512 | `221ced5de9c8dc872db088d6dfeed47773e7bd071cbf8ec19a24de85094ac3395379c7285a1eaca6d4ff96e51e88199a34f43836e57c0a81f0b601734b6008c1` |
| Observed HTTP result | HTTP 200 on 2026-12-14, `content-length: 665920387` |
| SHA source | official `elasticsearch-8.19.5-linux-x86_64.tar.gz.sha512` |
| Reported build | `tar/d6dd0417f05cd69706f4f103c69bbb8b7688db9c`, 2025-10-03, bundled JVM 25 |

The SHA-512 is not copied from the 9.5.4 package. The pack downloads the
distribution at install time (or validates an operator-preloaded
`/var/cache/ambari-mpacks/elasticsearch-8.19.5.tar.gz`) and does not bundle the
Elasticsearch binary in the Apache-licensed package. `LICENSE.txt` and
`NOTICE.txt` are part of the required-file receipt and are retained in the
installation directory.

License findings: the `LICENSE.txt` in the 8.19.5 binary distribution is the
Elastic License 2.0; its `NOTICE.txt` carries third-party notices. The source
repository at tag `v8.19.5` separately declares a triple license of
AGPL-3.0-only, SSPL-1.0 and Elastic License 2.0, with x-pack files under the
Elastic License 2.0 alone. Elasticsearch is **not Apache-2.0**; legal/compliance
review is recommended before production use or redistribution. The pack's own
code is Apache-2.0 and its NOTICE states the boundary.

## Changes

Added:

- `mpacks/elasticsearch-bigtop/` (extension `ELASTICSEARCH_BIGTOP/1.0`, service
  `ELASTICSEARCH`, component `ELASTICSEARCH_NODE`, mpack version `1.0.0.0`)
- `tests/test_elasticsearch_bigtop.py`
- `docs/elasticsearch-bigtop-acceptance.md` (this file)

Modified:

- `release.json`: added only the `elasticsearch-bigtop` entry
  (`mpacks/elasticsearch-bigtop`, `1.0.0.0`).
- `README.md` / `README.zh-CN.md`: package list, package count and the
  unsupported-versus-pending validation wording. No other package entries were
  changed.

The package contains `mpack.json`, `LICENSE`, `NOTICE`, `source.json`,
`shared-files.json`, an extension `metainfo.xml`, a service `metainfo.xml`, four
configuration type XML files, a theme, quicklinks and scripts. The shared
runtime modules are listed in `shared-files.json` and injected at build time;
the build archive also contains the package-local
`elasticsearch_archive.py` x86_64 platform wrapper.

## Static Validation And Unit Tests

```sh
/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack --json validate mpacks/elasticsearch-bigtop
# {"files":17,"name":"elasticsearch-bigtop","schema_version":1,"validation":"STATIC","version":"1.0.0.0"}

python3 -m unittest tests.test_elasticsearch_bigtop -v
# Ran 16 tests in 1.299s - OK

python3 -m unittest discover -s tests
# Ran 116 tests in 3.822s - OK (skipped=1)
```

The focused tests cover the pinned version/URL/SHA-512, settings and placement
rejection, managed TLS/security YAML rendering, reserved-key rejection, invalid
YAML/JVM/empty log4j2/placeholder rejection, configuration digests and the
saved-but-unapplied and configured-but-not-loaded paths, hostname-bound
certificate retention, service-check ownership and cleanup, start
idempotence/restart/inactive-unit failure, administrator bootstrap status,
`vm.max_map_count` and disk preflight, `VERSION_CHECK` binary output, x86_64
archive platform guard, shared-file digests, and metadata/theme/quicklinks
consistency. The full repository suite passed with one existing skip.

## Packaging

```sh
/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack --json build \
  --packs elasticsearch-bigtop --repository . \
  --output /tmp/elasticsearch-bigtop-dist-1.0.0.0 \
  --bundle elasticsearch-bigtop
```

| Artifact | SHA-256 |
| --- | --- |
| `/tmp/elasticsearch-bigtop-dist-1.0.0.0/elasticsearch-bigtop-1.0.0.0.tar.gz` | `ccffec3e01a9e7e0d480931b8834f38e6d08d85e5713653b0642296a3f49069b` |
| `/tmp/elasticsearch-bigtop-dist-1.0.0.0/elasticsearch-bigtop.bundle.tar.gz` | `90835e83bf863bda7f12f91a063eb69e5a0d47f5e39a15c579483f1d6adb701f` |

A second independent build to `/tmp/elasticsearch-bigtop-dist-second` produced
the same archive and bundle SHA-256. The build archive was inspected: it contains
the shared runtime files injected by `shared-files.json`, no `__pycache__`,
AppleDouble `._*` or other host junk, and its mpack version is `1.0.0.0`.
`source.json` keeps the package's own `validation_status` at
`IMPLEMENTED_PENDING_ACCEPTANCE`.

## Offline Security Smoke Test

A disposable container smoke test was run on the host to validate the rendered
`elasticsearch.yml`/JVM/log4j2 files and the 8.19.5 security behaviour outside
Ambari. It used the operator's existing image
`192.168.100.103:8083/cloudeon/elasticsearch:8.19.5-b1` (the image reports
Elasticsearch 8.19.5, build `tar/...`, JVM 25) with a self-signed hostname-bound
certificate and `bootstrap.password` in a keystore. The rendered managed files
were produced by this package's `configuration_files()` function with the
single-node managed security settings. The temporary container and directories
were removed after the test.

Observed:

- `GET /` reported version `8.19.5`, node name `127.0.0.1`, cluster `es_smoke`;
- `GET /_security/_authenticate` reported `elastic` with `superuser`;
- `GET /_cluster/health` reported `green`, 1 node and 1 data node;
- `GET /_nodes/_local` reported the node version `8.19.5` with the expected
  roles including `master` and `data`;
- index creation, document write (`created`), document read (owned
  `_source`) and index deletion all succeeded.

The smoke test used the host's Docker image, not the official tar.gz install
path, and it was not an Ambari ADD_SERVICE/service-check run. It validates the
selected 8.19.5 configuration and security mechanism; it does not replace live
acceptance. No credentials were printed.

## Live Cluster Acceptance (2026-12-14)

Environment: Ambari `3.1.0.0-SNAPSHOT`, cluster `ambari-cluster` (ID 2),
`BIGTOP/3.3.0`, Rocky Linux 8.10 x86_64 containers with systemd. The service
host is `node3.ambari-cluster.local`. The existing cluster services were not
modified.

| Step | Identity | Result |
| --- | --- | --- |
| IMPORT `elasticsearch-bigtop/1.0.0.0` | operation `23ee7f83-ef6f-4af1-95a3-0ddea1448e63` | SUCCEEDED; effective snapshot recorded as `9428fd6f...` |
| ENABLE for cluster 2 | operation `ab1b7e4c-888e-4aa0-8ada-3cb57594c7b7` | SUCCEEDED; effective snapshot `a610f43ed25dcdccb1ac7648e34bd53dfd4b72eed9f7fccdf72372e6c5025f57` |
| ADD_SERVICE + INSTALL | request `96`, task `263` | COMPLETED; `ELASTICSEARCH` installed on node3 |
| START | request `99`, task `264` | COMPLETED; service/component state `STARTED` |
| SERVICE_CHECK | request `100`, task `265` | COMPLETED; structured observation outcome `APPLIED` |

The SERVICE_CHECK observation used the immutable definition snapshot
`a610f43ed25dcdccb1ac7648e34bd53dfd4b72eed9f7fccdf72372e6c5025f57` and
reported:

- host `node3.ambari-cluster.local` and node name `node3.ambari-cluster.local`;
- Elasticsearch version `8.19.5`, cluster `ambari_elasticsearch`, port `9200`;
- single node, cluster health `green`;
- authenticated API and an execution-owned index/document write, read and
  cleanup, with `cleanup: true`;
- configuration digest
  `14fda4fe40b956cb2f397989b0b38dfa20013a15015c4408dcb2acf422d54b85`.

The administrator password was supplied through the Ambari PASSWORD property.
The generated lab credential was retained on the target host in a mode-0600
operator file and is not reproduced here. The credentials were not printed in
Ambari task output, this record or the review transcript. Browser UI acceptance
was not executed; verification was through the Ambari REST API and the
structured service-check result.

## Not Executed (Remaining Live Acceptance)

The following steps remain to be run in the live environment:

- explicit CONFIGURE, STOP, STATUS and VERSION_CHECK requests;
- saved-but-not-restarted configuration detection and configuration-change
  restart evidence;
- failure paths on the cluster (download/digest failure, bad YAML/JVM, password
  or certificate mismatch, port conflict, insufficient `vm.max_map_count`,
  data-directory conflict, node not ready, retry/recovery);
- data retention after stop/uninstall, upgrade/UPDATE path, backup/restore;
- browser UI acceptance. The live evidence in this record is REST/CLI based.

## Boundary And Known Limits

- Single node only; no multi-node discovery, quorum, shard allocation, role
  splitting, cross-cluster replication or HA.
- Only Rocky Linux 8 x86_64 with systemd is targeted. BIGTOP/3.6.0, other OS
  versions and ARM64 are not validated by this package.
- Automatic `elastic` password rotation, managed TLS trust distribution, Ranger
  integration, backup/restore automation and data migration are not implemented.
- The package expects `vm.max_map_count >= 262144` on the host/kernel; it checks
  the value and fails clearly but does not change host sysctl settings.
- The self-signed certificate and single superuser are laboratory choices, not
  a production security design.


# Multi-node Elasticsearch 1.1.0.0 Acceptance (2026-12-16)

This section records the implementation and live acceptance of the
single-node/multi-node unified package **`elasticsearch/1.1.0.0`** (extension
`ELASTICSEARCH/1.0`). It supersedes the single-node-only boundary of the
1.0.0.0 record above. The package was developed in the repository snapshot
`plugins/ambari-mpacks` and synced to the target staging directory
`/home/fireflyer/work/ambari-mpacks-worktrees/elasticsearch-multinode`; the
artifact was built with the target host's `ambari-mpack` toolchain.

## Result

| Item | Value |
| --- | --- |
| Date | 2026-12-16 (Asia/Shanghai) |
| Target | `ambari-cluster` (ID 2), `BIGTOP/3.3.0`, Rocky Linux 8.10 x86_64, 4 containers `node1`–`node4` |
| Package / extension / service | `elasticsearch/1.1.0.0` / `ELASTICSEARCH/1.0` / `ELASTICSEARCH` |
| Component | `ELASTICSEARCH_NODE`, cardinality `1+`, four hosts (`master,data,ingest` each) |
| Data path | `/var/lib/elasticsearch/ambari-bigtop/data` (existing node3 data retained) |
| TLS | Shared CA bundle; node3 existing HTTP identity preserved, transport mutual TLS with `verification_mode: full`; `tls_bundle` stored as an Ambari PASSWORD/`SECRET` |
| Cluster UUID | `hGkzMdZsSlKWLY6q8PxsjQ` — unchanged from the pre-migration single-node cluster |
| Final state | Service and all four `ELASTICSEARCH_NODE` host components `STARTED`; cluster health `green`; 4 nodes, 6 active shards, 0 unassigned |
| Bootstrap options | `bootstrap.options` absent on all four nodes after start/restart |
| DBX | Service `STARTED`; unchanged HTTP trust file; `dbx_readonly` + `dbx_read` authenticated and read a probe document |
| HAProxy | ES frontend `18103` remained routed to node3:9200 over HTTPS; unauthenticated 401, DBX-authenticated 200 |

## Source, Build And Validation

- Software: Elasticsearch `8.19.5`; official archive
  `elasticsearch-8.19.5-linux-x86_64.tar.gz`, size `665920387` bytes,
  SHA-512 `221ced5de9c8dc872db088d6dfeed47773e7bd071cbf8ec19a24de85094ac3395379c7285a1eaca6d4ff96e51e88199a34f43836e57c0a81f0b601734b6008c1`
  (SHA-256 `61a9ecb659f924ab2de3d40c96517e75fe6718454a1026877d1cc1ef291af0a0`).
- Static validation: `ambari-mpack --json validate mpacks/elasticsearch` —
  17 files, schema 1, version `1.1.0.0`.
- Focused tests: `python3 -m unittest tests.test_elasticsearch` — **23 tests
  OK**; full repository suite on the target host — **531 tests OK (1 skipped)**.
- Two independent builds produced identical artifacts:
  - `elasticsearch-1.1.0.0.tar.gz` SHA-256
    `e470e16daea0b534c2c4e3edb1abb715b244cea0c54e125f8bb90a702c423169`
  - `elasticsearch.bundle.tar.gz` SHA-256
    `3148bf09fa14d4128025e46054a6e000ff3322e7cb4ae6856d2c41bd1222ffd7`
- The generated protected TLS bundle contains the shared CA plus four node
  identities; node3's `http_certificate`/`http_key` preserve its existing HTTP
  identity. The bundle SHA-256 is
  `b6ee8d8a7fcd12cc62314515420286e0d7a9e71bbaccae13051f5d2c4a9b372e`.
  The CA private key was retained only in an operator-only 0700 directory on
  the target host and was not included in the package or Nexus upload.

## Migration Sequence And Evidence

The live `ELASTICSEARCH` service was stopped and deleted, its legacy extension
was unbound/uninstalled, and the new release was imported and bound. Old
`/etc/elasticsearch/ambari-bigtop`, `/var/lib/elasticsearch/ambari-bigtop`,
the old unit and the old DBX certificate were backed up under
`/home/fireflyer/es-migration-backup-20261216` (0700) with `SHA256SUMS`; a
full Ambari database dump is part of that backup.

| Step | Identity / result |
| --- | --- |
| Back up old node3 data/config/unit/DBX certificate and Ambari DB | `node3-elasticsearch.tar.gz`, `dbx-elasticsearch-node.crt`, `es-service.json`, `cluster-configurations.json`, `ambari-db.dump`; all checksums verified |
| Stop old single-node service | request `487`; service `INSTALLED`; old unit `ambari-elasticsearch-bigtop.service` stopped |
| Delete old service | `DELETE .../services/ELASTICSEARCH` HTTP 200; subsequent GET 404 |
| Disable legacy unit | moved to `/etc/systemd/system/ambari-elasticsearch-bigtop.service.disabled` and `systemctl daemon-reload` |
| Import new release | operation `a864fc30-4324-4206-ad92-250ed67940ed`; snapshot `ded7435bec93ce9740ddef5c34bbd9873131f368e106fba9cfde85718ff86051`; generation 166 |
| Unbind legacy extension | operation `95103ba6-bb3a-4a15-a1ca-c4fd9a331369`; generation 167; snapshot `f61755ff9e1f75580cff27277fd224f634fbd31e07489eae36b9c271d3af8dec` |
| Uninstall legacy release | operation `4386a52c-b927-459b-bc19-a93b18bdea6b`; generation 168; snapshot `2a032be2cd5f8e8392cfe92fcafa163c9b0b5b44b1d80f26ee5b361a73499646` |
| Bind new extension | operation `42f0b360-de24-44d6-8ea5-c73e47b9832d`; generation 169; snapshot `5839f49274c04b9b66ac7dc20655c74ffb992177646f1aca2827d28debd12106`; extension id 201, link 203 |
| First ADD_SERVICE | request `488`; Ambari aborted four `INSTALL` tasks with "agent is not heartbeating or agent was restarted" during a transient agent heartbeat response-id reset; all four agent structured results were nevertheless `APPLIED` |
| Retry INSTALL | request `491`, tasks `920`–`923` (`node1`–`node4`) `COMPLETED`; service `INSTALLED` |
| Admin marker migration | copied old node3 `administrator.json` into `/var/lib/elasticsearch/ambari/administrator.json` (0600) so the existing `elastic` credential receipt and cluster identity were retained |
| START | request `492`, tasks `924`–`927` `COMPLETED`; all four nodes joined |
| First SERVICE_CHECK | request `493`/task `928` on node4, `APPLIED`; 4 nodes, `green`, cluster UUID preserved, roles `master/data/ingest`, **read on node1 after write on node4**, cleanup true |
| VERSION_CHECK | requests `494`–`497`, tasks `929`–`932` on node1–node4 `COMPLETED` |
| DBX read-only probe | `dbx_readonly` authenticated with the unchanged node3 HTTP trust certificate and read a probe document; index cleaned up |
| HAProxy probe | ES frontend `18103` returned 401 without auth and 200 with `dbx_readonly` |

The first ADD_SERVICE request did not fail inside the package runtime: every
agent wrote an `APPLIED` install observation. The retry used the standard
Ambari recovery path `PUT .../services/ELASTICSEARCH {"ServiceInfo":{"state":"INSTALLED"}}`.
This Ambari heartbeat/abort behavior is an environment observation, not a
package defect.

## Configuration Saved-But-Not-Restarted Test

Starting from the deployed Ambari desired configuration tag
`ADD_SERVICE_1797358343219`, a new `elasticsearch-settings` version was saved
without restart via `PUT .../clusters/ambari-cluster` with
`action.destructive_requires_name` changed from `true` to `false`
(tag `ES_ACCEPTANCE_1797359582`).

- SERVICE_CHECK request `498`, task `933` on node4 **FAILED** with
  `stage=configuration`, `error_type=UNRESOLVED`, message
  `Elasticsearch has saved configuration that has not been applied; restart the service`.
- STOP request `499`/tasks `934`–`937` and START request `500`/tasks `938`–`941`
  completed; the new setting was applied and the cluster returned `green` with
  the same UUID.
- SERVICE_CHECK request `501`/task `942` on node3 `COMPLETED`/`APPLIED`.
- The original setting was restored by saving tag `ES_RESTORE_1797359779`,
  then STOP request `502`/tasks `943`–`946` and START request `503`/tasks
  `947`–`950`; SERVICE_CHECK request `504`/task `951` on node1
  `COMPLETED`/`APPLIED`.

The full-service stop/start cycles exercised four-node shutdown and recovery
without re-bootstrapping: the cluster UUID remained
`hGkzMdZsSlKWLY6q8PxsjQ`, the administrator and `dbx_readonly` identities
remained, and no `bootstrap.options` file was left behind.

## One-Node Failure And Recovery

`node2` was stopped with `systemctl stop ambari-elasticsearch.service` while
the other three nodes remained online.

- After the cluster's `NODE_LEFT` allocation delay, cluster health was
  `green`, 3 nodes, 6 active shards, 0 unassigned; the elected master moved to
  node1 as needed.
- An execution-owned index with one replica was created, written and read
  while node2 was down, then deleted; the probe succeeded with 3 nodes.
- Ambari SERVICE_CHECK request `505`, task `952` on node4 **FAILED** as
  expected with `stage=identity`, `host=node2.ambari-cluster.local`,
  `Elasticsearch HTTPS endpoint node2...:9200 failed at stage identity`.
- `node2` was restarted with `systemctl start ambari-elasticsearch.service`;
  all four nodes returned, health became `green` with 4 nodes and 6 active
  shards. SERVICE_CHECK request `506`/task `953` on node3 then
  `COMPLETED`/`APPLIED`.
- Final VERSION_CHECK requests `507`–`510`, tasks `954`–`957` on
  node1–node4 all `COMPLETED`.

## Disk Watermark Adjustment (Laboratory Environment)

The shared container filesystem was about 89% full when replicas were
created. Elasticsearch's default low disk watermark (85%) prevented replica
allocation, leaving the four-node cluster `yellow` with unassigned replicas.
For this laboratory acceptance only, the ES cluster persistent settings were
raised to:

```json
{"cluster.routing.allocation.disk.watermark.low":"92%",
 "cluster.routing.allocation.disk.watermark.high":"95%",
 "cluster.routing.allocation.disk.watermark.flood_stage":"97%"}
```

Replicas then allocated and the cluster reached `green` (3 primaries + 3
replicas). This is an environment-specific operational decision, not a package
default; the package still relies on Elasticsearch's native allocation and
reports non-green or unassigned-shard health as a service-check failure. The
settings must be reconsidered or reverted when enough disk is freed. The
original 85% default was not changed in the package configuration.

## Remaining / Not Executed

- Browser UI acceptance was not executed; all live evidence is REST/CLI based.
- Two-node simultaneous failure (master quorum loss) was not executed; one-node
  failure and recovery were. Rolling one-at-a-time restart was not separately
  scripted beyond the full-service stop/start cycles.
- TLS CA/key rotation, certificate expiry handling and adding a fifth node
  after deployment were not executed. The operator TLS helper and bundle
  format support regenerating a bundle; the CA private key is needed to issue
  certificates for a new host.
- Dedicated master/data/ingest role splitting, online topology changes,
  cross-cluster replication, snapshot/restore automation, Ranger integration
  and upgrade of the Elasticsearch software version are out of scope.
- The disk-watermark adjustment is lab-specific as described above.

## Disposable Fresh-Bootstrap Verification (2026-12-16)

Because the live `ambari-cluster` migration reused node3's existing data, the
brand-new-cluster bootstrap path was additionally exercised with a disposable
3-node cluster that was not managed by Ambari. The test used the exact package
runtime code from the Ambari agent cache
(`.../extensions/ELASTICSEARCH/1.0/services/ELASTICSEARCH/package/scripts/runtime.py`)
on `node1`, `node2` and `node4`, with alternate ports and directories:

- cluster name `ambari_es_fresh_test`, HTTP `19200`, transport `19300`,
  data `/var/lib/elasticsearch/ambari-fresh-test/data`, unit
  `ambari-elasticsearch-fresh-test.service`, `bootstrap_host=node1`;
- a fresh shared-CA TLS bundle for those three hosts and a random test
  administrator password (removed after the test).

Results:

- CONFIGURE on all three hosts wrote the shared-CA material and multi-node
  configuration. `bootstrap.options` existed **only on node1** and contained
  `-Ecluster.initial_master_nodes=node1.ambari-cluster.local`; it was absent on
  node2 and node4. `discovery.seed_hosts` used
  `node1/node2/node4:19300` and `node.roles` was `[master, data, ingest]`.
- The first node1 START reached a running, authenticating ES process but its
  cluster was `red` with 0 active primary shards because the shared root
  filesystem was above the default 85% low disk watermark, so the security
  index could not allocate. This is the same laboratory capacity condition as
  the live cluster. After setting the test cluster's persistent watermarks to
  low 92%/high 95%/flood 97%, the security index allocated and the cluster
  became `green`.
- START then succeeded on node1, node2 and node4. The cluster reached
  `green`, 3 nodes, 6 active shards, 0 unassigned, cluster UUID
  `i8mySrxJRmiXKJN32uvfSQ`, elected master node1, and every node reported roles
  `master,data,ingest`.
- `bootstrap.options` was automatically removed on all three nodes after
  bootstrap. The cluster's administrator marker was written only on the
  configured bootstrap host.
- A full stop of all three test units and a fresh start from all-stopped
  preserved the same cluster UUID (`i8mySrxJRmiXKJN32uvfSQ`), returned to
  `green` with 3 nodes and 6 active shards, and left `bootstrap.options` absent
  everywhere. No second cluster was bootstrapped.
- Cleanup stopped and removed the test unit, configuration, data, logs and
  temporary runner on all three hosts; ports 19200/19300 were no longer
  listening. The live four-node `ambari_elasticsearch` cluster remained
  `green` with 4 nodes and 6 active shards.

This validates the fresh bootstrap and full-restart path through the package
runtime. It was not an Ambari ADD_SERVICE acceptance; the Ambari-managed
acceptance above is the four-node production/lab service.

## Nexus Publication (2026-12-16)

The final artifacts were uploaded to the internal Nexus raw repository and
verified with anonymous GETs:

- `raw/ambari-env/elasticsearch/1.1.0.0/`: `elasticsearch-1.1.0.0.tar.gz`,
  `elasticsearch.bundle.tar.gz`, `README.md`, `INSTALL.md`,
  `elasticsearch-acceptance.md`, `elasticsearch_tls_bundle.py`,
  `SHA256SUMS` (7 files).
  - `elasticsearch-1.1.0.0.tar.gz` SHA-256
    `e470e16daea0b534c2c4e3edb1abb715b244cea0c54e125f8bb90a702c423169`
  - `elasticsearch.bundle.tar.gz` SHA-256
    `3148bf09fa14d4128025e46054a6e000ff3322e7cb4ae6856d2c41bd1222ffd7`
  - `elasticsearch_tls_bundle.py` SHA-256
    `820395350b7da6b8476f2c0bcc394b52652b5fe9648412b098b48a334fb6b438`
- `raw/ambari-env/elasticsearch/8.19.5/`:
  `elasticsearch-8.19.5-linux-x86_64.tar.gz`,
  `elasticsearch-8.19.5-linux-x86_64.tar.gz.sha512`, `README.md`,
  `SHA256SUMS` (4 files).
  - Program archive SHA-256
    `61a9ecb659f924ab2de3d40c96517e75fe6718454a1026877d1cc1ef291af0a0`
    and SHA-512
    `221ced5de9c8dc872db088d6dfeed47773e7bd071cbf8ec19a24de85094ac3395379c7285a1eaca6d4ff96e51e88199a34f43836e57c0a81f0b601734b6008c1`.
- All 11 files returned HTTP 200 anonymously, and each directory's
  `SHA256SUMS` verified. The program archive was downloaded anonymously and
  its SHA-512 recomputed to the pinned value.
- The TLS bundle, CA private key, node private keys and the administrator
  password were not uploaded.

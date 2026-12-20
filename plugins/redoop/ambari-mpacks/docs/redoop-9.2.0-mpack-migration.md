# REDOOP/9.2.0 mpack migration and Ambari validation

Date: 2026-12-20

## Source and branch

- Source snapshot: `plugins/ambari-mpacks` in `ambari-env`.
- REDOOP copy: `plugins/redoop/ambari-mpacks`.
- Branch: `redoop/9.2.0-mpacks`.
- The copy keeps the shared runtime, tools, tests, and all packs. Thirty-six
  service packs that previously declared `BIGTOP/3.3.0` now declare
  `REDOOP/9.2.0`; the first ten migrated were `doris`, `elasticsearch`,
  `etcd`, `juicefs`, `minio`, `nebula`, `onlyoffice`, `seata`, `tidb`, and
  `trino`.

Each target pack's extension `metainfo.xml` now declares:

```xml
<min-stack-versions>
  <stack><name>REDOOP</name><version>9.2.0</version></stack>
</min-stack-versions>
```

The corresponding `mpack.json` descriptions, component READMEs, service
comments, Nebula `source.json` `target_stack`, and target tests were updated.
The first ten versions were incremented because Ambari retains old release
identities and rejects reusing an identity with different archive bytes; the
new versions also avoid overwriting the inherited `BIGTOP/3.3.0` mpack paths
in Nexus.

| Pack | REDOOP version | Archive SHA-256 |
| --- | --- | --- |
| doris | 1.0.2.1 | `4abe9071fa470bb6e7db139d7f3c6493f545dae0b6d0836043bee1af1537cc77` |
| elasticsearch | 1.1.0.1 | `00395acffeebc79c95aad6519b1f09a88458d6e57cb448a89233d99447ee0d0c` |
| etcd | 1.0.0.2 | `5f17debbbd2fc2933d5d40d621fbbd682c62ba1b82930e5b4f5ea401c670fbea` |
| juicefs | 1.0.0.5 | `0e9b82deb466d96a77386c3008fffffe30991d61fea209bb0ceb35770247e80d` |
| minio | 1.1.0.2 | `c5a1bcf14f3e3756679c9a9e613d8fb8f533344fb8d814ce0f9ef1b9a3ee8a55` |
| nebula | 1.0.0.2 | `344511df2c1359c2a17297ac515b44050a0c3c33c173864d8b7d825b2ab54c65` |
| onlyoffice | 1.0.0.4 | `32e82165787c2578628b941900a3e78b1ca57334732788ae5820337fc2e31afa` |
| seata | 1.0.0.2 | `8551d95e892237282c960b65c46663c7dffc6961d06f756ee17074c0df87ad2f` |
| tidb | 1.0.0.4 | `f6a68d6c4eeff5bd722f6a7c2df049f7c1bec2c61f9ab8ee505418f4be057878` |
| trino | 1.0.2.3 | `962edc5a87d7294455af1b81098564e0549f158e283a55b2a0b897247a4ac031` |

## Follow-up: remaining 26 packs

The remaining 26 packs that previously declared `BIGTOP/3.3.0` were rebound to
`REDOOP/9.2.0` without changing their versions:

`celeborn`, `clickhouse`, `cloudberry`, `cloudeon`, `dbxio`,
`dolphinscheduler`, `duckdb`, `gravitino`, `haiplatform`, `haproxy`,
`jumpserver`, `k8s`, `kerberos`, `kyuubi`, `maxkey`, `milvus`, `oceanbase`,
`openbao`, `openldap`, `oracle`, `presto`, `rancher`, `rustfs`, `seatunnel`,
`skywalking`, and `streampark`.

All 26 passed `ambari-mpack --json validate` and built successfully. The
affected stack-declaration test modules passed: 369 tests OK. HAProxy's stack
cache fallback now prefers `REDOOP`/`9.2.0`. Kyuubi's RPM name and default
`/usr/bigtop/3.3.0/...` paths are runtime inputs and were left unchanged by
this declaration-only migration.

## Static validation and tests

- `ambari-mpack --json validate mpacks/<pack>` passed for all ten packs.
- Per-pack builds and a combined ten-pack build completed with `ambari-mpack`.
- On Rocky Linux 8 (host `192.168.100.103`, Python 3.10.12), the target test
  suites passed:

```text
python3 -m unittest tests.test_doris tests.test_elasticsearch tests.test_etcd \
  tests.test_juicefs tests.test_minio tests.test_nebula tests.test_onlyoffice \
  tests.test_seata tests.test_tidb tests.test_trino tests.test_trino_config
Ran 247 tests in 7.120s
OK
```

## Ambari validation

Ambari: `http://192.168.100.103:28200/`, cluster `redoop92` (id 2),
stack `REDOOP/9.2.0`, Ambari `3.1.0.0-5`.

All ten new mpack releases were imported. `GET /api/v1/mpack_services` lists
all ten with stack `REDOOP` / version `9.2.0` and no unavailable entries.
MinIO and Trino were enabled, installed, started, and service-checked:

| Item | MinIO | Trino |
| --- | --- | --- |
| mpack | `minio/1.1.0.2` | `trino/1.0.2.3` |
| Host | node1.redoop92.local | node4.redoop92.local |
| Add Service request / task | 57 / 184 COMPLETED | 65 / 189 COMPLETED |
| Start request / task | 60 COMPLETED | 66 / 190 COMPLETED |
| Service check request / task | 61 / 186 COMPLETED | 67 / 191 COMPLETED |
| Service state | STARTED | STARTED |

MinIO is served by `ambari-minio.service` and its health endpoint returned HTTP
200. Trino is served by `ambari-trino.service`; `/v1/info` returned version
`483`, state `ACTIVE`, coordinator `true`, and environment `production`.
Trino is coordinator-only (no worker hosts).

The first Trino Add Service request (62) automatically placed a `TRINO_WORKER`
host component on the same node as `TRINO_COORDINATOR`, and the mpack correctly
rejected the overlapping topology. Request 62 was aborted; the node4
`TRINO_WORKER` host component was removed; reinstall and service check then
completed as shown above.

Cluster state after validation: 72 HostComponents, 40 `STARTED` and 32
`INSTALLED`; no unrelated service was removed. `TEZ` remains `INSTALLED`.
The standalone MinIO and Trino systemd units used earlier in this environment
were disabled for the Ambari-managed test. Their data/config were preserved as
`/var/lib/minio/data-standalone-20261220` on node1 and
`/var/lib/trino-standalone-20261220` plus `/etc/trino-standalone-20261220` on
node4.

## Nexus backup

Base: `http://192.168.100.103:8081/repository/raw/redoop/9.2.0/mpacks/`

Each pack was published under
`<pack>/<version>/` with its archive, `<pack>.bundle.tar.gz`, `README.md`, and
`SHA256SUMS`; Trino also includes `INSTALL.md`, `LICENSE`, `NOTICE`, and
`trino-acceptance.md`. The combined bundle is at
`mpacks/redoop-mpacks.bundle.tar.gz` with its `.sha256` file.

Upload count: 46 objects. Every object was fetched anonymously after upload and
its SHA-256 matched the local staged file. Existing inherited `BIGTOP/3.3.0`
mpack paths were not overwritten.

## Follow-up: Trino worker requirement (1.0.2.3)

`TRINO_WORKER` cardinality was changed from `0+` to `1+`; the mpack version was
bumped to `1.0.2.3` and the live `redoop92` service was migrated to coordinator
node4 plus workers node2/node3. Details and evidence are in
`docs/trino-worker-1.0.2.3-validation.md`.

## Component test pass (2026-12-20)

JuiceFS, Doris, Elasticsearch, etcd, NebulaGraph and Seata were installed,
started, and service-checked on `redoop92`; TiDB failed during TiDB bootstrap
with TiKV request timeouts; OnlyOffice was blocked by missing external
prerequisites. See `docs/redoop-9.2.0-mpack-component-testing.md`.

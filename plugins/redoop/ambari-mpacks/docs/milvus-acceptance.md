# Milvus 2.6.3 Service Store Acceptance Record

This record covers the implementation, static validation, packaging and live
cluster deployment of `mpacks/milvus`. **Live acceptance completed on
2026-12-15 for management packs 1.0.0.4 and 1.0.0.5.** The requested 1.0.0.2
release made the embedded etcd port configurable; the embedded etcd data
directory environment and a concrete `proxy.ip` required 1.0.0.3 and 1.0.0.4.
1.0.0.5 closes the two follow-ups from that acceptance: the listen-address
default and the `libquadmath` dependency. This is lab evidence, not an upstream
Apache or Milvus release certification.

## Environment

| Item | Value |
| --- | --- |
| Date | 2026-12-15 |
| Host | `fireflyer@192.168.100.103` |
| Ambari | 3.1.0.0-SNAPSHOT, HTTP on `127.0.0.1:28080` |
| Cluster | `ambari-cluster`, BIGTOP/3.3.0, hosts `node1`-`node3` |
| Live service host | `node1.ambari-cluster.local` |
| Platform | Rocky Linux 8.10 x86_64 containers with systemd |
| Software | Milvus 2.6.3, official amd64 RPM |
| Topology | one `MILVUS_STANDALONE`; no Distributed, multi-node or HA mode |
| Cluster security type | `NONE`; not changed by this work |
| Worktree | `/home/fireflyer/work/ambari-mpacks-worktrees/milvus` |
| Branch | `agent/20261214-milvus`, based on `81bbf24` |
| Final code commit | `8371a66` (1.0.0.5); earlier fixes `395b4c7` (1.0.0.4), `0e16659` (1.0.0.3) and `b3d1d5e` (1.0.0.2) |

An unrelated MinIO process on port 9000 and the TiDB `pd-server` on port 12379
were already running on `node1`; neither was modified. The BIGTOP ETCD service
was running with `127.0.0.1:2379` and `192.168.48.3:2379` bound by its `etcd`
process throughout the live work.

## Implementation Evidence

The package provides `mpacks/milvus` with:

- `mpack.json` (version `1.0.0.5`), `source.json`, `shared-files.json`,
  `LICENSE`, `NOTICE` and the package README;
- `extensions/MILVUS/1.0/metainfo.xml` requiring at least BIGTOP/3.3.0;
- service `MILVUS`, component `MILVUS_STANDALONE`, `milvus-env` and
  `milvus-config` configuration types, a full native `milvus.yaml` content
  editor, theme and quick links;
- lifecycle scripts `server.py`, `service_check.py`, `runtime.py`,
  `prestart.py` and `milvus_check.py`;
- repository tests `tests/test_milvus.py`.

### 1.0.0.2 Embedded etcd port fix

The original failure was `Required Milvus port is already in use: 2379`: the
embedded etcd listened on loopback 2379, exactly where the BIGTOP ETCD service
listens on the same host. 1.0.0.2 adds `milvus-env/embedded_etcd_port`:

- property type/value: integer, default **12379**, populated in `milvus-env`
  and the default theme;
- runtime validation: 1024-65535 and distinct from `grpc_port` and
  `metrics_port`;
- the value drives `embedEtcd.yaml` `listen-client-urls` and
  `advertise-client-urls`, `milvus.yaml` `etcd.endpoints`
  (`127.0.0.1:<port>`), install/start port-conflict checks,
  `check_embedded_etcd()`, the runtime state and the service-check
  observations;
- the existing constraints are unchanged: `etcd.use.embed: true`, local
  object storage, RocksMQ, authorization enabled and no default password;
- the managed `milvus-config` content now uses a managed
  `__MILVUS_ETCD_ENDPOINTS__` placeholder. Saved 1.0.0.1 content that still
  contains the literal `127.0.0.1:2379` is accepted and rewritten to the
  configured endpoint during configure.

Focused tests cover the default 12379, explicit ports, invalid/duplicate
ports, a 2379-only listener not being treated as a Milvus conflict, and the
rendered `milvus.yaml` / `embedEtcd.yaml` values.

### 1.0.0.3 / 1.0.0.4 Embedded etcd data-directory fixes

The live START exposed the upstream RPM's embedded etcd default:
`embedEtcd.yaml` without an explicit data directory makes the in-process etcd
use relative `default.etcd`. The unit has no writable working directory, so
Milvus failed with `mkdir default.etcd: permission denied`. 1.0.0.3 adds
`data-dir: /var/lib/milvus/etcd` to the managed `embedEtcd.yaml`, but live
testing showed Milvus overrides the file's `cfg.Dir` with the
`ETCD_DATA_DIR` parameter. 1.0.0.4 therefore sets
`Environment="ETCD_DATA_DIR=/var/lib/milvus/etcd"` in the systemd drop-in,
which is the same mechanism used by upstream standalone containers. The
embedded etcd then stores its member data under the managed data root.

### 1.0.0.5 Listen-address default and libquadmath dependency

The 1.0.0.4 live run required an explicit `listen_address=192.168.48.3` because
Milvus 2.6.3 rejects `proxy.ip=0.0.0.0`, and the host needed
`libquadmath-8.5.0-31.el8_10.x86_64` installed manually. 1.0.0.5 closes both
default/dependency gaps:

- `milvus-env/listen_address` now defaults to empty; when empty, `runtime.py`
  resolves the assigned `MILVUS_STANDALONE` host (the FQDN) to one IPv4 address
  and renders it as `proxy.ip`. The host/member identity remains the FQDN.
- resolution is deterministic and takes an injectable lookup; configure fails
  when resolution returns no IPv4 or more than one distinct IPv4 address;
- an explicit `listen_address=0.0.0.0` fails with a readable message that
  Milvus 2.6.3 does not accept it;
- `libquadmath` is declared in `metainfo.xml` `osSpecifics` alongside the
  existing `python39`, `python39-pip`, `python3-pyyaml`, Python DBus/GObject
  and base packages;
- tests mock host resolution and do not depend on DNS for these cases.

The live deployment keeps its explicit `listen_address=192.168.48.3` and
`embedded_etcd_port=12479`; neither value is changed by the update.

### 1.0.0.2 / 1.0.0.3 / 1.0.0.4 / 1.0.0.5 build artifacts

Static validation of the final package:

```sh
$ /home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack --json validate mpacks/milvus
{"files":16,"name":"milvus","schema_version":1,"validation":"STATIC","version":"1.0.0.5"}
```

Final tests on the target host (Python 3.10.12):

```sh
$ python3 -m unittest tests.test_milvus -v
Ran 61 tests in ...

OK

$ python3 -m unittest discover -s tests
Ran 161 tests in ...

OK (skipped=1)
```

Builds were made twice into separate output directories and produced identical
digests:

| Version | Archive | Archive SHA-256 | Bundle SHA-256 |
| --- | --- | --- | --- |
| 1.0.0.2 | `milvus-1.0.0.2.tar.gz` | `74072c1666f0695d2179c02588943d54c36107bbb3514ee00fae26a2aa81bfbf` | `7d86f135402e68b0743ce7f5b3a81c3a8d67983bfaf3d7c2c4b0e2c9958065f1` |
| 1.0.0.3 | `milvus-1.0.0.3.tar.gz` | `a5141ce1e7c1713e62bf319c8fa69768752316f79662c1a493d0cb56ab886268` | `dfb055d4428498161ebcf8e79d3f291dd838bd4a8d71229337ac421d5bb84de1` |
| 1.0.0.4 | `milvus-1.0.0.4.tar.gz` | `02e08b9b96bd667c6afdae9a6e749ece625c1c9a36b0793b8b92b0019d00b428` | `7290744c8ac7e166162df6f3fb2865fda4164cc6e4a38cd003f36100cc1f9ec9` |
| 1.0.0.5 | `milvus-1.0.0.5.tar.gz` | `37dfde6fdfd33e5c86e37091ec0f0de0022abaac121043a2a25a93eb1476791b` | `6423f8b371ac87414f6dc70aac49e2a31de31106df6b949f57c137840d2af050` |

Artifacts are in `/home/fireflyer/work/milvus-dist-1.0.0.2/`,
`.../milvus-dist-1.0.0.3/`, `.../milvus-dist-1.0.0.4/` and
`.../milvus-dist-1.0.0.5/`; the second 1.0.0.5 build in
`.../milvus-dist-1.0.0.5-rebuild/` produced the same digests.

## Live Acceptance Trace

### Store and service-selection operations

`GET mpack_services` repeatedly timed out (ambari-mpack's 180 s/300 s client
limits), so service selection used the documented fallback: direct
`mpack_plans` / `mpack_operations` mutations with explicit release IDs and the
MILVUS/BIGTOP binding. A stale failed `MILVUS` service (state
`INSTALL_FAILED`) was present even though the task started from a claimed
clean state; it was deleted through the Ambari API (HTTP 200; the DELETE
returned no request ID).

| Action | Object ID | Effective snapshot | Generation |
| --- | --- | --- | --- |
| IMPORT 1.0.0.2 | operation `f9280ade-d77d-43d1-92c5-0eb319ffab41` (plan `e87adbbc-03b3-4e91-91ff-707962812d06`) | `f18865bc76502429ad56cd888325d5e895c1062bafc18d81f8875e1b51aaf498` | 39 |
| UPDATE 1.0.0.1 -> 1.0.0.2 | operation `e2af273d-dff2-42b6-9c5b-ad14e1138a86` | `bac4ce9b17b31bf8eb7c6ec8c7661a4f2054b252ac9a7c6f07f19547df2b9ee7` | 47 |
| IMPORT 1.0.0.3 | operation `adef1fdf-ce51-405e-a750-dc1aecdb7d3b` | `7498715de00ed8fa16430c2ec5f536e5840251afd3806a64a3fe213f89cb635c` | 60 |
| UPDATE 1.0.0.2 -> 1.0.0.3 | operation `90a0db6c-3c0a-4eba-b9a8-4c932cf6652a` | `80e9b847cb82635c786b60fe77a5a3d335629b96f9fdc477712935bccf1ad98e` | 61 |
| IMPORT 1.0.0.4 | operation `eac7d175-fa1d-427f-b997-dbc322e42611` | `c4277665c6e157ba0b65b3ad37a77e7e49205c8ff237706782e15d4722fd9ff0` | 64 |
| UPDATE 1.0.0.3 -> 1.0.0.4 | operation `e3ad4894-ec33-4aa7-898a-1995bed02609` | `2382452995d0f63d76270d8180d89bb670db7c563a955a47c36baebd5be9a620` | 67 |
| ENABLE 1.0.0.4 fallback | operation `56dbba4d-5192-4ca8-99ff-06c06c37a824` (plan `4c98d3d4-67ce-456e-b79d-6c379899c7c8`) | `2382452995d0f63d76270d8180d89bb670db7c563a955a47c36baebd5be9a620` | 68 |
| IMPORT 1.0.0.5 | operation `ac172efd-5cb3-4b4a-97a0-da62abb4833e` (plan `d91d631a-6575-4b4e-bce7-4866fc2876f5`) | `f6dcc1b4ab8745a814707604f88edad5662a4de68f30a5dd9f1a52bdfe82eff3` | 71 |
| UPDATE 1.0.0.4 -> 1.0.0.5 | operation `a12621be-9413-4b6b-9cfb-0448f18d8888` (plan `7c454b33-9b8d-4cdf-b18e-09f0744aa2e8`) | `62b15785d8c4a591d0ca6b3492e4b48d5d63e6abe11aed3df350c9cef2c1cce1` | 73 |

`UPDATE` was required instead of `ENABLE` for the version switches because a
previously installed release (initially 1.0.0.1) still owned the
`extensions/MILVUS/1.0` definitions; a plain ENABLE returned
`RESOURCE_CONFLICT`. The ENABLE entry above is the direct fallback. It does
not carry cluster deployment metadata because `mpack_services` could not be
read; the cluster service itself was added against the active snapshot.

The first 1.0.0.5 UPDATE invocation (without `--stack`) was rejected locally
with `BINDING_SELECTION_REQUIRED` because the extension advertises both
BIGTOP 3.3.0 and 3.6.0; no operation was created. Re-running with
`--stack BIGTOP/3.3.0 --maintenance` succeeded as operation
`a12621be-9413-4b6b-9cfb-0448f18d8888` and produced effective snapshot
`62b15785d8c4a591d0ca6b3492e4b48d5d63e6abe11aed3df350c9cef2c1cce1`
(generation 73). The update needed no maintenance window or restart.

### ADD_SERVICE, INSTALL and START

`ADD_SERVICE` was submitted to `POST
/api/v1/clusters/ambari-cluster/services` with one `MILVUS_STANDALONE` on
`node1.ambari-cluster.local`, `INSTALL_ONLY`, and the protected root password
read from the target host's `~/.config/milvus-bigtop.env`. The request also
carried `milvus-env/embedded_etcd_port=12479` because the requested default
12379 was occupied by the TiDB `pd-server` on node1. The value was used as a
property override; the package default remains 12379. The password was not
written to this record, logs or command output.

| Request / task | Operation | Result |
| --- | --- | --- |
| Request 180 / Task 381 | `ADD_SERVICE` + `INSTALL` on `MILVUS_STANDALONE` | **COMPLETED** |
| Request 190 / Task 393 | first `START` | **FAILED** — Milvus rejected `proxy.ip=0.0.0.0` as an unspecified address |
| Request 194 / Task 397 | `START` after setting `listen_address=192.168.48.3` | **FAILED** — embedded etcd attempted `default.etcd` and hit permission denied |
| Request 196 / Task 399 | `START` with 1.0.0.3 `embedEtcd.yaml` data-dir | **FAILED** — Milvus still used `ETCD_DATA_DIR` (default `default.etcd`) |
| Request 199 / Task 402 | `START` with 1.0.0.4 `ETCD_DATA_DIR` drop-in | **COMPLETED** |

The first install attempt failed because the host lacked `libquadmath.so.0`.
`libquadmath-8.5.0-31.el8_10.x86_64` was installed with yum (with
`--disablerepo=BIGTOP-3.3.0-repo-1`); Ambari's agent retry then completed task
381. The service configuration is version 2, with tags
`ADD_SERVICE_1797267802095` for `milvus-config` and
`MILVUS_ACCEPTANCE_LISTEN_1797268961` for `milvus-env`;
`listen_address=192.168.48.3`, `embedded_etcd_port=12479`, `grpc_port=19530`
and `metrics_port=9091`. The explicit `listen_address` was required because
Milvus 2.6.3 rejects `0.0.0.0`; the 1.0.0.4 package default still said
`0.0.0.0`, and 1.0.0.5 replaces it with an empty value that resolves the
assigned host's IPv4 address. The 1.0.0.4 package also did not declare
`libquadmath`; 1.0.0.5 adds it to `osSpecifics`.

### SERVICE_CHECK and VERSION_CHECK

| Action | Request / task | Result |
| --- | --- | --- |
| `MILVUS_SERVICE_CHECK` | Request 200 / Task 403 | **COMPLETED**, outcome `APPLIED` |
| `VERSION_CHECK` | Request 201 / Task 404 | **COMPLETED**, outcome `APPLIED` |
| `MILVUS_SERVICE_CHECK` after 1.0.0.5 UPDATE | Request 203 / Task 406 | **COMPLETED**, outcome `APPLIED` |

SERVICE_CHECK observation: execution
`18728d93-b461-4a69-817a-d37a691bdbde`; collection
`ambari_mpack_milvus_18728d93b4614a69817ad37a691bdbde`; server version
`2.6.3`; SDK version `2.6.3`; inserted 2, search_id 1, query_count 2,
cleanup true; `embedded_etcd_port=12479`; `host=node1.ambari-cluster.local`;
`configuration_applied=true`; `/healthz` returned `OK`.

VERSION_CHECK observation: RPM `milvus` 2.6.3-1 x86_64 with pinned SHA-256
`4975dddb7815bbe2b94b7574fffac0e84a49bb8a4af7da947488c3c12ce5bb1a`;
`/usr/bin/milvus` SHA-256
`f99837706be19782e91fa2f2baac481b1e1bd2b720151d2909186215fca6ac37`; pymilvus
`2.6.3`; `configuration.configured=true` and `configuration.applied=true`.

The post-update SERVICE_CHECK (Request 203 / Task 406) ran against effective
snapshot `62b15785d8c4a591d0ca6b3492e4b48d5d63e6abe11aed3df350c9cef2c1cce1`
with execution `b940d224-86f4-4376-94b8-868d7cac1891`; server and SDK versions
were `2.6.3`, `inserted=2`, `search_id=1`, `query_count=2`, `cleanup=true`,
`configuration_applied=true`, `host=node1.ambari-cluster.local`,
`grpc_port=19530`, `metrics_port=9091` and `embedded_etcd_port=12479`. The
`/healthz` endpoint returned HTTP 200 with body `OK`.

### Final state and coexistence evidence

- Ambari service `MILVUS`: **STARTED** (maintenance `OFF`); component
  `MILVUS_STANDALONE`: **STARTED** (`started_count=1`, `total_count=1`);
  `milvus.service` stayed active/running after the 1.0.0.5 UPDATE, and no
  MILVUS restart was performed.
- Service configuration version 2, unchanged by 1.0.0.5:
  `listen_address=192.168.48.3`, `embedded_etcd_port=12479`,
  `grpc_port=19530`, `metrics_port=9091`. Final effective mpack snapshot
  `62b15785d8c4a591d0ca6b3492e4b48d5d63e6abe11aed3df350c9cef2c1cce1`.
- Port ownership on node1:
  - `127.0.0.1:2379` and `192.168.48.3:2379` — BIGTOP `etcd` (PID 596633), unchanged;
  - `127.0.0.1:12479` — Milvus embedded etcd (PID 767255);
  - `127.0.0.1:2380` — Milvus embedded etcd peer (PID 767255);
  - `192.168.48.3:2380` — BIGTOP `etcd` peer;
  - `*:19530` gRPC and `*:9091` metrics/health — Milvus (PID 767255).
  - `*:12379` was already held by the TiDB `pd-server`; Milvus was configured
    to use 12479 instead.
- Embedded etcd data now exists under `/var/lib/milvus/etcd/member`.

## Known Limits And Follow-ups

- `mpack_services` never returned during this work; the direct ENABLE fallback
  succeeded but no service-catalog ID or cluster deployment record was
  obtained. A later read of the catalog should reconcile that metadata.
- Resolved in 1.0.0.5: the package default `listen_address` is now empty and
  resolves the assigned host's single IPv4 address; explicit `0.0.0.0` fails
  with a readable Milvus 2.6.3 reason. The live deployment still explicitly
  sets `192.168.48.3`, which remains valid.
- Resolved in 1.0.0.5: `libquadmath` is declared in the service metainfo
  `osSpecifics`; the 1.0.0.4 live host had it installed manually as
  `libquadmath-8.5.0-31.el8_10.x86_64`.
- The 1.0.0.3 `data-dir` line in `embedEtcd.yaml` is harmless but Milvus
  overrides it with `ETCD_DATA_DIR`; 1.0.0.4 sets the environment in the
  systemd drop-in.
- The broader failure-injection matrix from the original plan (stop/start
  retention, saved-but-unapplied/not-loaded configuration, forced conflicts,
  authentication/RPM-digest failures, browser UI) was not re-executed in this
  acceptance pass. The requested live criteria (running service, port
  coexistence, SERVICE_CHECK and VERSION_CHECK) were verified.
- BIGTOP/3.6.0, ARM64, Ubuntu, Distributed mode, Kubernetes, multi-node HA,
  TLS and backups remain unvalidated.

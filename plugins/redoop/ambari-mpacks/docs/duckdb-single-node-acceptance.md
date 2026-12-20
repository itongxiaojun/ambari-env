<!--
Licensed to the Apache Software Foundation (ASF) under one or more
contributor license agreements. See the NOTICE file distributed with
this work for additional information regarding copyright ownership.
The ASF licenses this file to You under the Apache License, Version 2.0
(the "License"); you may not use this file except in compliance with
the License. You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
-->

# DuckDB 2.0.1 single-server (1.0.0.0) process acceptance record (historical)

> **Historical record.** This document records the 2026-12-17 single-server
> 1.0.0.0 development round, which was not deployed. The subsequent authorized
> multi-node deployment, final package 1.0.0.2 and live acceptance are in
> [duckdb-acceptance.md](duckdb-acceptance.md). The 1.0.0.0 package was never
> published; its process-level findings (pinned httpfs, launcher stdin, applied
> marker and install receipt) are retained here for historical traceability.

- Date: 2026-12-17 (Asia/Shanghai)
- Target: `fireflyer@192.168.100.103`; validation copy
  `/home/fireflyer/work/duckdb-validate-20261217`; new package/test/docs and a
  `release.json` entry added to `/home/fireflyer/work/ambari-mpacks` (uncommitted)
- Source pack: canonical `/home/fireflyer/work/ambari-mpacks/mpacks/duckdb`; workspace snapshot `plugins/ambari-mpacks/mpacks/duckdb`
- Package: **1.0.0.0**, `DUCKDB/1.0`, service `DUCKDB`, component
  `DUCKDB_SERVER` cardinality 1
- Upstream: DuckDB **2.0.1** (`v2.0.1`, commit
  `8d78114e90a53823803660bf821f6073ac87da8c`), MIT
- Status: **implemented, statically validated, unit-tested, built and
  process-tested on the target node; added to the canonical repository without
  overwriting existing service files; NOT imported, enabled, bound or added to
  the Ambari cluster.** Browser UI acceptance was not performed.

## Scope delivered

A single-server Ambari service that installs the official DuckDB 2.0.1 Linux
x86_64 CLI and the matching signed `quack` and `httpfs` extensions, renders a
startup SQL file from Ambari settings, runs DuckDB through a small supervisor
under systemd, and serves one persistent database over Quack HTTP.

The service check resolves the assigned `DUCKDB_SERVER` host from Ambari,
checks the Quack HTTP banner, authenticates with the configured token, performs
a remote SQL query through the native Quack protocol, and compares the runtime
identity marker with a digest recomputed from the current Ambari configuration.
The check is therefore able to detect a stopped service, a missing marker, an
authentication failure and saved-but-not-applied configuration.

## Files

- `mpacks/duckdb/mpack.json`, `source.json`, `shared-files.json`,
  `LICENSE`, `NOTICE`, `README.md`
- `extensions/DUCKDB/1.0/metainfo.xml`
- `extensions/DUCKDB/1.0/services/DUCKDB/metainfo.xml`
- `configuration/duckdb-env.xml`, `themes/theme.json`
- `package/scripts/runtime.py`, `launcher.py`, `duckdb_archive.py`,
  `duckdb_config.py`, `server.py`, `service_check.py`
- `tests/test_duckdb.py`
- `plugins/docs/2026-12-17-duckdb-mpack-prompt.md`
- `docs/duckdb-acceptance.md` (this file)
- `release.json`, repository READMEs and package indexes updated separately

Seven shared modules are pinned in `shared-files.json`:
`observations.py`, `managed_runtime.py`, `managed_service.py`,
`managed_service_v2.py`, `managed_topology.py`, `native_config.py` and
`content_formats.py`. Their digests were verified by the tests.

## Upstream artifacts and pins

| Artifact | URL | Size | Digest |
| --- | --- | --- | --- |
| DuckDB CLI archive | `https://install.duckdb.org/v2.0.1/duckdb-cli-linux-amd64.tar.gz` | 24,797,496 | SHA-512 `e7ea23dc…49a77`; SHA-256 `b676268b…b5eca` |
| DuckDB binary | member `duckdb` | 78,117,056 | SHA-256 `47d96c33…62117` |
| Quack extension gzip | `https://extensions.duckdb.org/v2.0.1/linux_amd64/quack.duckdb_extension.gz` | 19,252,446 | SHA-512 `afc476e4…948ce`; SHA-256 `f213adc7…fab9b5` |
| Quack extension binary | extracted | 60,038,054 | SHA-256 `3b6d81cb…1d91a5d` |
| httpfs extension gzip | `https://extensions.duckdb.org/v2.0.1/linux_amd64/httpfs.duckdb_extension.gz` | 8,521,226 | SHA-512 `4d90137a…0b5df`; SHA-256 `c88a9686…db2dc2` |
| httpfs extension binary | extracted | 26,161,078 | SHA-256 `b66f800b…8f7b0` |

The CLI archive's GitHub release asset has the same SHA-512 as the
`install.duckdb.org` URL. `quack` and `httpfs` are both required: the Quack
client transport uses httpfs, and DuckDB otherwise auto-installs httpfs into
the current home. Pinning and explicitly loading httpfs is what made repeated
queries deterministic and fast; see the finding below.

## Static validation

```sh
cd /home/fireflyer/work/duckdb-validate-20261217
/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack --json validate mpacks/duckdb
```

Result:

```json
{"files":15,"name":"duckdb","schema_version":1,"validation":"STATIC","version":"1.0.0.0"}
```

This is static validation only; it does not prove Ambari installability.
The same validation passed after copying the new package, test and acceptance
record into `/home/fireflyer/work/ambari-mpacks`; `python3 -m unittest
tests.test_duckdb` passed 16 tests there and the canonical repository suite ran
405 tests with OK (skipped=1). Existing service definitions and uncommitted
changes were not modified; the integration added only new files and the
`duckdb` entry in `release.json`.

## Unit tests and full suite

Target host (Python 3.10.12):

```text
python3 -m unittest tests.test_duckdb -v
Ran 16 tests ... OK
```

Target node1 container (Rocky Linux 8.10, Python 3.6.8), after
`py_compile` of all package scripts and the test:

```text
python3 -m unittest tests.test_duckdb -v
Ran 16 tests ... OK
```

Full snapshot suite on the target host:

```text
python3 -m unittest discover -s tests
Ran 839 tests in 36.396s
OK (skipped=1)
```

The test file covers:

- mpack/source/release/shared-digest metadata and service/theme/configuration
  consistency;
- platform gates, receipt verification, all three installed files, install
  idempotency and foreign-directory refusal;
- SQL rendering, both extension loads, thread/memory settings, the identity
  marker, token-fingerprint handling and unsafe-setting rejection;
- assigned-host vs executing-host reporting;
- Quack HTTP banner and client query handling, timeout, JSON and token
  redaction;
- saved-configuration drift and restart readiness;
- start port checks only for inactive units.

## Build and determinism

Two builds were made from the final snapshot:

```sh
ambari-mpack --json build --packs duckdb --repository . \
  --output dist-duckdb-final-a --bundle duckdb
ambari-mpack --json build --packs duckdb --repository . \
  --output dist-duckdb-final-b --bundle duckdb
```

Both builds produced the same digests:

| Artifact | Path | Size | SHA-256 |
| --- | --- | --- | --- |
| mpack | `dist-duckdb-final-a/duckdb-1.0.0.0.tar.gz` | 38,096 | `79272d738aea8b1065aae95ca1aba4cef40478afa919c803a90a892e20c209e5` |
| bundle | `dist-duckdb-final-a/duckdb.bundle.tar.gz` | 38,416 | `da0edc333fd32e9d7e3db06a2f6f1d5d2e19fab76945d37bfc3a77fd67ed0610` |

The mpack archive contained 22 entries, including all seven pinned shared
modules and no `__pycache__`, `.pyc`, AppleDouble or `._*` entries. The bundle
contains `bundle.json` and `mpacks/duckdb-1.0.0.0.tar.gz`.

## Real process test on node1

A temporary test under `/var/lib/ambari-duckdb-*` on `ambari-cluster-node1`
used the downloaded DuckDB 2.0.1 binary and pinned extensions, the package's
actual `duckdb_config.py` and `launcher.py`, and a real Quack client. It did not
touch `/opt/ambari-mpacks`, `/etc/ambari-duckdb`, the Ambari cluster or any
existing service.

The final run used the generated startup SQL and the package launcher:

```text
INITIAL_READY {"software_version": "2.0.1", "threads": 4, "version": "v2.0.1"}
SAVED_NOT_APPLIED_DETECTED
RESTART_READY {"software_version": "2.0.1", "threads": 8, "version": "v2.0.1"}
LOGS_REDACTED
INTEGRATION_OK
```

The steps were:

1. Start DuckDB via the package launcher with the generated startup SQL.
2. `runtime._ready()` fetched `/` and executed an authenticated
   `quack_query(...)`; the returned marker digest, token fingerprint, version,
   host, port and thread count matched the current configuration.
3. Compute a new configuration with `threads=8` but do not restart. The same
   readiness/check path failed with `has saved configuration that has not been
   applied`.
4. Stop the launcher, restart with the new startup SQL, and verify the new
   thread count and digest.
5. Check the captured child logs for the token: the token was absent and the
   launcher redacted it where it appeared.

### Pinned httpfs finding

Before httpfs was pinned, each client run used a temporary `HOME`; the Quack
client auto-installed `httpfs` into that home for every query. Repeated-query
testing showed varying 7-9 second successes and 12-second client timeouts, and
one 60-second timeout in the lifecycle test. The host-home test confirmed that
the client had downloaded
`.duckdb/extensions/v2.0.1/linux_amd64/httpfs.duckdb_extension` into the
temporary home.

The final code pins httpfs, installs it under the install prefix, and loads
both extensions explicitly in server and client startup SQL. After that change,
the lifecycle test passed and an 8-iteration run (16 queries, alternating simple
and identity queries) completed every query successfully in 0.20-0.34 seconds.
No per-run extension download is needed.

## Install verification

The actual `duckdb_archive.install()` was exercised on node1 with the three
pinned archives pre-placed in a temporary cache, using patched test paths. It
performed extraction, receipt creation, file checks, binary version checking
and extension loading:

```text
INSTALL {'name': 'duckdb', 'version': '2.0.1', ...,
         'extensions': ['httpfs', 'quack'], 'verified_files': 3}
VERSION v2.0.1 (Cyanoptera) 8d78114e90
EXTENSIONS {'extensions': ['httpfs', 'quack'], 'loaded': 2}
FILES ['.ambari-receipt.json', 'duckdb', 'httpfs.duckdb_extension',
       'quack.duckdb_extension']
IDEMPOTENT 3
```

The install receipt protects the binary and both extension files. A second
install verified the same three files without re-downloading.

## Not executed

- **Ambari import/enable/bind/add-service** and any change to the live cluster.
  The user request asked for development and saving the prompt and plugin code;
  it did not explicitly authorize changing the existing `ambari-cluster`.
  `IMPORT` alone would only register the pack, but this round did not perform
  it.
- Actual systemd unit start/stop through the Ambari agent, real install to
  `/opt/ambari-mpacks/duckdb/2.0.1`, and deployment under a service user. The
  process, launcher, generated SQL, marker and extension loading were tested in
  a temporary node1 path.
- Browser UI acceptance.
- Nexus or other artifact upload.
- Multiple nodes, TLS, per-user SQL authorization, backup/restore or external
  catalogs.

## Deployment notes for a later authorized round

The canonical source is `/home/fireflyer/work/ambari-mpacks/mpacks/duckdb/`
(plus `tests/test_duckdb.py`, `docs/duckdb-acceptance.md`, and the
`release.json` entry), all uncommitted. The validation copy and artifacts are
also on the target host:

- repository copy: `/home/fireflyer/work/duckdb-validate-20261217`
- mpack: `/home/fireflyer/work/duckdb-validate-20261217/dist-duckdb-final-a/duckdb-1.0.0.0.tar.gz`
- bundle: `/home/fireflyer/work/duckdb-validate-20261217/dist-duckdb-final-a/duckdb.bundle.tar.gz`

Before a real import, the operator must choose a **new random token** of
24-128 characters and provide it as the Ambari `duckdb-env/quack_token`
PASSWORD property. No default token is supplied. The token must not appear in
shell history, issue notes, logs or the repository.

The expected sequence is IMPORT -> ENABLE/BIND -> ADD_SERVICE with the
`DUCKDB_SERVER` host assigned -> INSTALL -> start -> SERVICE_CHECK, then
VERSION_CHECK. `IMPORT` does not install software on hosts. The service check
must run on the assigned `DUCKDB_SERVER` host because the local DuckDB client
is installed only there; Ambari's service-check scheduling on another host
would fail with an explicit missing-client error.

## Security and limitations

- The token grants full DuckDB read/write/DDL access; there is no per-user
  authorization. Do not expose Quack beyond a trusted network.
- Quack HTTP is plain HTTP (`disable_ssl=true`); no TLS is provided.
- The service marker exposes only a configuration digest and token SHA-256,
  not the token. Token files and the generated startup SQL are `0600`; the
  systemd unit contains no token.
- The module supports one `DUCKDB_SERVER` only. It is not an HA or replication
  solution.
- The service check uses the local DuckDB CLI. It is not a pure remote HTTP
  probe, because the applied identity is intentionally verified through the
  native protocol. This is a documented single-server limitation.
- No browser UI, backup policy, external catalog credentials or automatic
  data-directory migration is included.

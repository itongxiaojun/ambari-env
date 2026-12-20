# DuckDB + RustFS Iceberg 10k Acceptance

Date: 2026-12-18 (Asia/Shanghai)

Status: **PASS** for the external DuckDB-client test. This extends the
RustFS S3 backend work recorded in
[2026-12-17-rustfs-minimal-plan-acceptance.md](../../docs/2026-12-17-rustfs-minimal-plan-acceptance.md)
and uses the RustFS test bucket/catalog from that work.

User request: “DuckDB + RUSTFS 导入 1万条数据。” The earlier report that the
data was already queryable was verified; this test also created a dedicated
DuckDB-written 10,000-row table so the import direction is persisted in
RustFS.

## 1. Result

| Item | Result |
| --- | --- |
| Engine | DuckDB `v2.0.1` CLI, run on `node1` as an external client |
| Iceberg extension | installed in a temporary DuckDB home; version `f979b5b28a` |
| HTTPFS | loaded from `/opt/ambari-mpacks/duckdb/2.0.1/httpfs.duckdb_extension` |
| S3 endpoint | `http://192.168.100.103:18116`, region `us-east-1`, path-style, HTTP |
| Iceberg REST catalog | `http://192.168.100.103:18116/iceberg`, warehouse `rustfs-iceberg`, SigV4 service `s3` |
| New table | `rustfs-iceberg` / namespace `lakehouse` / table `duckdb_10k` |
| Schema | `id INTEGER`, `name VARCHAR` |
| Rows | **10,000**; `id` min `1`, max `10000`; `count(DISTINCT name) = 10000` |
| Sample | `(1, name_1)`, `(2, name_2)`, `(3, name_3)`; tail `(10000, name_10000)`, `(9999, name_9999)`, `(9998, name_9998)` |
| Fresh-process readback | 10,000 rows after re-attaching the catalog in a new DuckDB process |
| Cross-engine read | Trino via DBX read `iceberg.lakehouse.duckdb_10k` as **10000** |
| DBX query access | existing DBX `ambari-dbx-trino` connection lists `iceberg` → `lakehouse` → `duckdb_10k` / `trino_10k` and queries count **10000**; the four `ambari-dbx-duckdb-node*` connections do not see the Iceberg catalog |
| Existing table read | DuckDB read the pre-existing `rustfs-iceberg` table `lakehouse.trino_10k` as **10000** |
| RustFS object evidence | new table UUID `51c970f6-72d2-42eb-abb1-649b5db1af28`, 3 new objects; `rustfs-iceberg` then had 8 objects total |
| Bucket/IAM changes | none; existing `rustfs-iceberg` test catalog only, root runtime credential used, no new bucket or access key |

The new table is retained for re-checking, matching the prior `trino_10k`,
`hms_10k`, `presto_10k`, `doris_10k`, `hive_iceberg_10k`, `hive_10k` and
`ck_10k` test-table convention.

## 2. How The Test Ran

DuckDB was **not** run inside the Ambari DuckDB service database or through
the DBX DuckDB connections for this test. The test used the standalone
DuckDB CLI shipped with the service package on `node1`:

```sh
docker exec -e HOME=/tmp/duckdb-poc-home ambari-cluster-node1 \
  /opt/ambari-mpacks/duckdb/2.0.1/duckdb -batch -init /tmp/duckdb_iceberg_write.sql
```

The clean DuckDB/extension version check is in
[duckdb-iceberg-version.log](evidence/duckdb-rustfs-iceberg/duckdb-iceberg-version.log).
The Iceberg extension was installed into the temporary home with
`INSTALL iceberg; LOAD iceberg;`. The `iceberg` extension was not installed
into the Ambari DuckDB service instances' persistent home and the service
configuration was not changed.

The S3 credentials came from the protected
`~/.config/rustfs-bigtop.env` file on the target host. They were injected into
a temporary mode-0600 SQL file and never written to the logs or this
repository. The S3/Iceberg SQL template was:

```sql
LOAD '/opt/ambari-mpacks/duckdb/2.0.1/httpfs.duckdb_extension';
LOAD 'iceberg';
CREATE SECRET rustfs_s3 (
    TYPE s3,
    KEY_ID '<RUSTFS_ACCESS_KEY>',
    SECRET '<RUSTFS_SECRET_KEY>',
    REGION 'us-east-1',
    ENDPOINT '192.168.100.103:18116',
    URL_STYLE 'path',
    USE_SSL false
);
ATTACH 'rustfs-iceberg' AS rustfs_iceberg (
    TYPE iceberg,
    URI 'http://192.168.100.103:18116/iceberg',
    AUTHORIZATION_TYPE 'sigv4',
    SECRET rustfs_s3,
    SIGV4_SERVICE 's3',
    SIGV4_REGION 'us-east-1'
);
CREATE TABLE rustfs_iceberg.lakehouse.duckdb_10k (id INTEGER, name VARCHAR);
INSERT INTO rustfs_iceberg.lakehouse.duckdb_10k
    SELECT i, 'name_' || i::VARCHAR FROM range(1, 10001) t(i);
```

The catalog URI and warehouse are the values of the existing Trino `iceberg`
REST catalog on `node4` (`http://192.168.100.103:18116/iceberg` and
`rustfs-iceberg`). The test used the existing RustFS S3 Tables/Iceberg REST
preview and SigV4; no service restart was needed.

## 3. Verification

1. **Read before write.** A DuckDB process attached the catalog and read the
   existing `lakehouse.trino_10k` table as 10,000 rows
   ([duckdb-iceberg-rest-probe.log](evidence/duckdb-rustfs-iceberg/duckdb-iceberg-rest-probe.log)).
   This confirms the catalog, S3 endpoint, SigV4 settings and warehouse were
   usable before the new write.
2. **DuckDB write.** The same process created `lakehouse.duckdb_10k`, inserted
   10,000 generated rows, and returned 10,000 rows with `min(id)=1`,
   `max(id)=10000` and 10,000 distinct names
   ([duckdb-iceberg-write-10k.log](evidence/duckdb-rustfs-iceberg/duckdb-iceberg-write-10k.log)).
3. **Fresh-process readback.** A new DuckDB process re-attached the catalog,
   listed both `duckdb_10k` and `trino_10k`, and counted the new table as
   10,000 rows with the same min/max and sample values
   ([duckdb-iceberg-readback.log](evidence/duckdb-rustfs-iceberg/duckdb-iceberg-readback.log)).
4. **RustFS object state.** The new table data/metadata appeared under table
   UUID `51c970f6-72d2-42eb-abb1-649b5db1af28` (3 objects); the bucket then
   held 8 objects across the pre-existing `trino_10k` table and the new table
   ([rustfs-iceberg-objects-after.log](evidence/duckdb-rustfs-iceberg/rustfs-iceberg-objects-after.log)).
   The pre-import object inventory is in
   [rustfs-object-keys-before.log](evidence/duckdb-rustfs-iceberg/rustfs-object-keys-before.log).
5. **Interoperability.** Trino through the DBX Trino connection read the new
   DuckDB-written table as 10,000 rows
   ([trino-duckdb10k-probe.log](evidence/duckdb-rustfs-iceberg/trino-duckdb10k-probe.log)).
6. **Additional read-only checks.** DuckDB's `httpfs` read the existing
   10,000-row Parquet data for `rustfs-iceberg` and several `rustfs-lakehouse`
   test tables ([rustfs-parquet-counts.log](evidence/duckdb-rustfs-iceberg/rustfs-parquet-counts.log)).

The new table has no application meaning beyond this acceptance test.
`name_1`..`name_10000` are synthetic rows. No pre-existing table was altered.

### 3.1 DBX Query Access

These tables are queryable in DBX **through the existing Trino connection**,
not through the four DuckDB connections:

- Connection: `Ambari - Trino` (`ambari-dbx-trino`).
- Database/catalog: `iceberg`; schema: `lakehouse`; tables: `duckdb_10k` and
  `trino_10k`.
- SQL (with the connection's database set to `iceberg`):
  `SELECT count(*) FROM lakehouse.duckdb_10k;` — verified through DBX as
  `10000`.
- The DBX schema API returned databases `iceberg`, `iceberg_hms`, `system`,
  `tpch`, schema `lakehouse`, and both tables; the query API returned
  `10000` ([dbx-iceberg-visibility.log](evidence/duckdb-rustfs-iceberg/dbx-iceberg-visibility.log)).
- The four DBX `Ambari - DuckDB node*` connections returned only `duckdb`,
  `system`, `temp`; each has `visible_databases=["duckdb"]`. They do not
  expose the RustFS Iceberg catalog.

### 3.2 Performance Microbenchmark (10,000 rows)

This is a small, warm-cache, single-client microbenchmark of the same
`lakehouse.duckdb_10k` table; it is not a scalability or concurrency test.

- **DuckDB path:** DuckDB 2.0.1 CLI with the Iceberg extension, catalog
  attached in one session, `.timer on`; 2 warm-up queries + 7 measured
  queries by median. Times below exclude process startup, extension loading
  and catalog attachment.
- **Trino path:** direct Trino HTTP to coordinator `node4:8086` (not through
  DBX), fully qualified table, 2 warm-up queries + 7 measured queries. The
  table shows both the client end-to-end wall time and the server
  `elapsedTimeMillis` median. DBX adds its own agent/JDBC overhead.
- **Data:** 10,000 rows in one small Parquet data file; same RustFS S3 Tables
  REST catalog for both engines.

| Query | DuckDB median | Trino client wall median | Trino server elapsed median |
| --- | ---: | ---: | ---: |
| `count(*)` | 45.0 ms | 134.8 ms | 125 ms |
| full-scan aggregate (`count`, `min`, `max`, `sum`, `count(DISTINCT)`) | 56.0 ms | 289.0 ms | 278 ms |
| `GROUP BY length(name)` | 52.0 ms | 237.1 ms | 227 ms |

Interpretation:

- On this tiny single-file table, DuckDB's in-process path has lower
  user-visible latency; Trino spends more time in query analysis, planning
  and distributed scheduling. Trino's server-side execution-only
  `wallTimeMillis` medians were `4`, `161` and `111` ms respectively
  (the `count(*)` case is metadata/short-circuit optimized).
- For large tables, many files, concurrent users or federated joins, Trino's
  distributed workers may outperform a single-node DuckDB. That was not
  tested here. Both engines read the same RustFS data; using both for the
  same query does not add throughput.
- Through DBX, the Trino count query returned `execution_time_ms=205` in the
  visibility probe, above the direct-client 135 ms, showing the DBX
  agent/JDBC overhead. The four DuckDB connections are not yet wired to the
  Iceberg catalog, so there is no like-for-like DBX DuckDB latency result.
- Treat these numbers as a 10k-row baseline, not a sizing decision. A larger
  (at least hundreds of thousands to millions of rows), multi-file and
  concurrent-client benchmark is required before choosing an engine.

## 4. Scope, Limits And Follow-Ups

- **External client, not the Ambari DuckDB service.** The test proved a
  standalone DuckDB 2.0.1 client with the Iceberg extension can write and read
  this RustFS S3 Tables table. The four Ambari `DUCKDB` service instances and
  the four DBX DuckDB JDBC connections do **not** have the Iceberg extension
  loaded or a RustFS Iceberg catalog attached, so the table is not visible
  under those DBX DuckDB connections. It is visible and queryable in DBX
  through `ambari-dbx-trino` (section 3.1). Making it visible under the DBX
  DuckDB connections requires adding the extension and a persisted
  attach/bootstrap path to the service/connection; that was not done here.
- **No new buckets or IAM credentials.** The test wrote into the existing
  `rustfs-iceberg` table bucket. It used the existing RUSTFS root runtime
  credential from the protected environment file, not a least-privilege
  component key.
- **RustFS preview and transport.** RustFS S3 Tables/Iceberg REST is a
  preview feature; S3 is plain HTTP on the internal endpoint and no TLS was
  used. Production use requires least-privilege credentials, TLS, catalog
  ownership and maintenance decisions from the RustFS S3 backend record.
- **Catalog choice remains unchanged.** This test used the S3 Tables REST
  catalog with SigV4. The open question of S3 Tables REST versus HMS catalog
  for the other engines remains as recorded in the RustFS acceptance.
- **Temporary client state.** The DuckDB Iceberg extension was installed into
  `/tmp/duckdb-poc-home` inside the `node1` container for this test. That
  home is not part of the service/mpack and may disappear on container
  restart; reproduction requires `INSTALL iceberg; LOAD iceberg;` again.
- **Test data retained.** `lakehouse.duckdb_10k` was intentionally kept for
  re-checking; no cleanup was performed.
- **No Ambari/RustFS service or Nexus changes.** No `.mpack`, Ambari
  configuration, service restart, Nexus artifact, DBX connection, or RustFS
  bucket setting was changed for this test.

## 5. Evidence

| File | Purpose |
| --- | --- |
| [duckdb-iceberg-rest-probe.log](evidence/duckdb-rustfs-iceberg/duckdb-iceberg-rest-probe.log) | DuckDB reads pre-existing `lakehouse.trino_10k` = 10000 |
| [duckdb-iceberg-write-10k.log](evidence/duckdb-rustfs-iceberg/duckdb-iceberg-write-10k.log) | DuckDB creates and inserts 10,000 rows into `lakehouse.duckdb_10k` |
| [duckdb-iceberg-readback.log](evidence/duckdb-rustfs-iceberg/duckdb-iceberg-readback.log) | Fresh-process readback and sample rows |
| [trino-duckdb10k-probe.log](evidence/duckdb-rustfs-iceberg/trino-duckdb10k-probe.log) | Trino reads the DuckDB-created table as 10000 via DBX |
| [dbx-iceberg-visibility.log](evidence/duckdb-rustfs-iceberg/dbx-iceberg-visibility.log) | DBX schema API lists `iceberg.lakehouse.duckdb_10k` under the Trino connection; DuckDB connections show no Iceberg catalog |
| [bench-trino-duckdb.log](evidence/duckdb-rustfs-iceberg/bench-trino-duckdb.log) | 10k-row warm-cache DuckDB vs direct Trino medians |
| [scripts/bench_trino_duckdb.py](evidence/duckdb-rustfs-iceberg/scripts/bench_trino_duckdb.py) | Benchmark harness |
| [rustfs-parquet-counts.log](evidence/duckdb-rustfs-iceberg/rustfs-parquet-counts.log) | DuckDB `httpfs` counts for existing RustFS data |
| [rustfs-object-keys-before.log](evidence/duckdb-rustfs-iceberg/rustfs-object-keys-before.log) | Pre-import RustFS object inventory |
| [rustfs-iceberg-objects-after.log](evidence/duckdb-rustfs-iceberg/rustfs-iceberg-objects-after.log) | Post-import object inventory and new table UUID |
| [duckdb-iceberg-version.log](evidence/duckdb-rustfs-iceberg/duckdb-iceberg-version.log) | DuckDB v2.0.1 and Iceberg extension version |
| [scripts/](evidence/duckdb-rustfs-iceberg/scripts/) | Sanitized probe/write/readback scripts (read credentials from protected env) |

The logs and scripts in this evidence directory were checked for the RUSTFS
access/secret/RPC secrets, Ambari passwords, the DBX password and the Quack
token; none of those values appear in the checked files. Scripts read
credentials from the protected operator environment at runtime and redact
the values from stdout/stderr.

# CloudBerry + DuckDB + RustFS Cross-Engine Acceptance

Date: 2026-12-18 (Asia/Shanghai)

Status: **PASS for bidirectional CSV exchange through RustFS** between DuckDB
2.0.1 and CloudBerry 2.2.0. Native CloudBerry `s3` external tables do **not**
accept Parquet in this installation; PXF is absent, so Parquet/Iceberg delivery
is not available yet. No CloudBerry or DuckDB service configuration was
changed.

User request: “继续验证 CloudBerry + DuckDB + RUSTFS”。

## 1. Result

| Item | Result |
| --- | --- |
| CloudBerry | Apache CloudBerry `2.2.0-incubating` (`PostgreSQL 14.10`, build `13d3c58eaa0`) |
| DuckDB | DuckDB `v2.0.1` CLI, external client, `httpfs`; not the Ambari DuckDB service database |
| Shared storage | RustFS `rustfs-lakehouse`, prefix `cloudberry-s3-poc-20261218/` |
| CloudBerry test DB | `cloudberry_s3_poc` (`s3poc` schema), existing from the CloudBerry/RustFS test |
| DuckDB-written CSV | 4 files under `duckdb-csv/`, 2,500 rows each, total 10,000 rows, 147,820 bytes, each file has a header |
| CloudBerry read of DuckDB CSV | `s3poc.read_duckdb_csv` returns 10,000 rows; four primary segments read 2,500 rows each; DBX query returned `10000` in 60 ms |
| CloudBerry-written CSV | existing 4 files under `csv/`, 10,000 total rows; DuckDB read back `10000` via `read_csv` |
| Join across both CSV sources | CloudBerry join of `s3poc.read_duckdb_csv` and `s3poc.read_csv` returned `10000` |
| DuckDB Parquet output | one file `duckdb-parquet/duckdb_10k.parquet`, 90,486 bytes |
| CloudBerry Parquet attempt | `CREATE READABLE EXTERNAL TABLE ... FORMAT 'PARQUET'` failed: `unsupported format 'PARQUET'`; available formats were `"text"`, `"csv"` and `"custom"` |
| PXF | absent on all four nodes; not installed or tested |
| Service/config changes | none; no Ambari service change/restart, mpack or Nexus change |

The CloudBerry-generated CSV objects and DuckDB-generated CSV/Parquet objects
were retained for re-checking. The test used the protected RustFS root runtime
credential over the lab HTTP endpoint; the S3 config file remains on the four
nodes at `/home/gpadmin/rustfs-s3-poc.conf` (mode `0600`).

## 2. Test Paths

### 2.1 DuckDB → RustFS → CloudBerry

DuckDB 2.0.1 wrote four CSV files with headers to
`cloudberry-s3-poc-20261218/duckdb-csv/`:

```sql
LOAD '/opt/ambari-mpacks/duckdb/2.0.1/httpfs.duckdb_extension';
CREATE SECRET rustfs_s3 (
    TYPE s3,
    KEY_ID '<RUSTFS_ACCESS_KEY>',
    SECRET '<RUSTFS_SECRET_KEY>',
    REGION 'us-east-1',
    ENDPOINT '192.168.100.103:18116',
    URL_STYLE 'path',
    USE_SSL false
);
COPY (SELECT i AS id, 'name_' || i::VARCHAR AS name
      FROM range(1, 2501) t(i))
  TO 's3://rustfs-lakehouse/cloudberry-s3-poc-20261218/duckdb-csv/part_0001.csv'
  (FORMAT CSV, HEADER true);
-- three further 2,500-row COPY statements produce part_0002..0004
```

CloudBerry then created a readable S3 external table over that prefix with
`FORMAT 'CSV' (HEADER)`. The query returned `count(*)=10000`,
`min(id)=1`, `max(id)=10000`, `count(DISTINCT name)=10000`,
`sum(id)=50005000`; the per-segment query returned `2500` rows on each of the
four primary segments. The existing `ambari-dbx-cloudberry` read-only DBX
connection queried `s3poc.read_duckdb_csv` as the `cloudberry_s3_poc` database
and returned `10000` in about 60 ms.

### 2.2 CloudBerry → RustFS → DuckDB

The previous CloudBerry test had written four headerless CSV files under
`cloudberry-s3-poc-20261218/csv/`. DuckDB read them directly with:
`read_csv('s3://.../csv/*.csv', header=false, columns={'id':'BIGINT','name':'VARCHAR'})`.
It returned `10000` rows with the same min/max/distinct/sum values. This proves
both engines can exchange the 10,000-row dataset through RustFS in both
directions.

### 2.3 Combined CloudBerry query

A CloudBerry query joining the DuckDB-written external table
(`s3poc.read_duckdb_csv`) and the CloudBerry-written external table
(`s3poc.read_csv`) on `id` and matching `name` returned `10000` rows. Thus the
serving layer can query both data sources in one MPP query.

### 2.4 Parquet limitation

DuckDB also wrote one 10,000-row Parquet file
`duckdb-parquet/duckdb_10k.parquet` (90,486 bytes). CloudBerry's native S3
external table framework rejected `FORMAT 'PARQUET'` with:

```text
ERROR:  unsupported format 'PARQUET'
HINT:  Available formats for external tables are "text", "csv" and "custom".
```

Therefore CloudBerry cannot consume DuckDB's Parquet/Iceberg data through the
native S3 protocol in this build. PXF is absent on all four nodes; installing
and validating PXF is required to explore Parquet/Iceberg object-store access
as an external table path, and that installation was not authorized or
performed here. CloudBerry's native S3 protocol also has no Iceberg catalog
integration, so DuckDB's `rustfs-iceberg` Iceberg table is not directly
queryable by CloudBerry.

## 3. Scope, Limits And Follow-Ups

- **File-level CSV exchange, not live engine-to-engine federation.** DuckDB
  and CloudBerry do not call each other; they exchange files through RustFS.
  CloudBerry served the resulting CSV tables through the test database and
  DBX API. The Ambari DuckDB service and the four DBX DuckDB connections were
  not used for this test.
- **Only CSV is supported by native CloudBerry S3 external tables.**
  Parquet/Iceberg require PXF or another access layer. PXF is currently absent
  and was not installed.
- **Header handling.** DuckDB writes CSV with a header; CloudBerry's readable
  table used `FORMAT 'CSV' (HEADER)`. CloudBerry's own S3 CSV writer wrote
  headerless files; DuckDB read them with `header=false`. Mixing these options
  would misparse the header row or data.
- **CloudBerry is an external-table/ELT consumer here.** The test did not load
  rows into CloudBerry internal tables; RustFS remains the only location for
  this test data.
- **Credentials and transport.** RustFS root runtime credentials were used
  through HTTP (`encryption=false`); no TLS or least-privilege keys. The
  node-local S3 config is retained at mode `0600`. Production use needs
  least-privilege keys, TLS and rotation.
- **No service or package change.** No Ambari configuration, service restart,
  mpack or Nexus change was made. Test-database objects and RustFS objects are
  retained for re-checking.
- **Further validation needed.** PXF installation/Parquet access, direct
  DuckDB Iceberg via CloudBerry (currently unsupported), larger and concurrent
  datasets, CloudBerry internal-table loading, browser UI usage, and HA/TLS
  readiness were not tested.

## 4. Evidence Index

| File | Purpose |
| --- | --- |
| [cloudberry-duckdb-baseline.log](evidence/cloudberry-duckdb-rustfs/cloudberry-duckdb-baseline.log) | CloudBerry/DuckDB versions and PXF absence |
| [cloudberry-duckdb-csv-write.log](evidence/cloudberry-duckdb-rustfs/cloudberry-duckdb-csv-write.log) | DuckDB CSV write execution |
| [cloudberry-duckdb-csv-objects.log](evidence/cloudberry-duckdb-rustfs/cloudberry-duckdb-csv-objects.log) | Four DuckDB CSV objects |
| [cloudberry-duckdb-csv-read.log](evidence/cloudberry-duckdb-rustfs/cloudberry-duckdb-csv-read.log) | CloudBerry reads DuckDB CSV: count, per-segment reads, samples |
| [cloudberry-duckdb-read-cloudberry-csv.log](evidence/cloudberry-duckdb-rustfs/cloudberry-duckdb-read-cloudberry-csv.log) | DuckDB reads CloudBerry CSV |
| [cloudberry-duckdb-join.log](evidence/cloudberry-duckdb-rustfs/cloudberry-duckdb-join.log) | CloudBerry join across DuckDB and CloudBerry CSV tables |
| [dbx-cloudberry-duckdb-csv-test.log](evidence/cloudberry-duckdb-rustfs/dbx-cloudberry-duckdb-csv-test.log) | DBX query of the DuckDB-generated CloudBerry external table |
| [cloudberry-duckdb-parquet-write.log](evidence/cloudberry-duckdb-rustfs/cloudberry-duckdb-parquet-write.log) | DuckDB Parquet write |
| [cloudberry-read-duckdb-parquet.log](evidence/cloudberry-duckdb-rustfs/cloudberry-read-duckdb-parquet.log) | Native CloudBerry Parquet rejection |
| [cloudberry-duckdb-objects.log](evidence/cloudberry-duckdb-rustfs/cloudberry-duckdb-objects.log) | CSV and Parquet object listings/sizes |
| [scripts/](evidence/cloudberry-duckdb-rustfs/scripts/) | DuckDB, CloudBerry and DBX test scripts/SQL |

The evidence directory does not contain the RUSTFS access key, secret, DBX
password or CloudBerry password. The test scripts read the protected operator
environment at runtime and redact credentials from output.

## 5. Follow-Up: Parquet Via PXF (2026-12-18)

The earlier Parquet limitation was addressed for the read path by installing
PXF 2.2.0 on the four CloudBerry nodes. The DuckDB-written
`duckdb-parquet/duckdb_10k.parquet` was read through
`PROFILE=s3:parquet` as 10,000 rows (`min 1`, `max 10000`, 10,000 distinct
names, `sum 50005000`). This is file-level Parquet access, not Iceberg catalog
access; the native `s3` protocol still rejects Parquet. See
[cloudberry-pxf-rustfs-parquet-acceptance.md](cloudberry-pxf-rustfs-parquet-acceptance.md).

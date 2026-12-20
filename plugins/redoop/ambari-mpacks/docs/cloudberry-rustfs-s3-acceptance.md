# CloudBerry 2.2.0 + RustFS S3 External Table Acceptance

Date: 2026-12-18 (Asia/Shanghai)

Status: **PASS** for native CloudBerry `s3` protocol CSV external-table read
and write. This is the first CloudBerry/RustFS step requested before any
DuckDB-to-CloudBerry integration. PXF is not installed, so Parquet/Iceberg and
PXF behavior were not tested. CloudBerry internal tables were not used.

User request: “那就先测试 CloudBerry + RUSTFS”。

## 1. Result

| Item | Result |
| --- | --- |
| Engine | Apache CloudBerry `2.2.0-incubating` (`PostgreSQL 14.10`, build `13d3c58eaa0`) |
| Topology | coordinator `node1:15432`; four primary segments on `node1`–`node4`; mirror segments present |
| Test database | `cloudberry_s3_poc` (new, retained); schema `s3poc` |
| Test tables | writable external `s3poc.write_csv`; readable external `s3poc.read_csv` |
| RustFS location | `rustfs-lakehouse`, prefix `cloudberry-s3-poc-20261218/csv/` |
| S3 endpoint | `http://192.168.100.103:18116`, path-style, region `us-east-1`, config `version=2` |
| S3 config file | `/home/gpadmin/rustfs-s3-poc.conf` on all four nodes, mode `0600`; contains protected RUSTFS credentials, not reproduced here |
| Write result | `INSERT 0 10000`; 4 CSV objects written; total size `147788` bytes |
| Read result | `count(*) = 10000`; `min(id)=1`, `max(id)=10000`; `count(DISTINCT name)=10000`; `sum(id)=50005000` |
| Per-segment read check | segment IDs `0`–`3` read `2524`, `2544`, `2489`, `2443` rows respectively |
| Per-node S3 check | `gpcheckcloud -c` succeeded from all four nodes before and after the write; each node listed the same 4 files |
| DBX query | existing read-only `ambari-dbx-cloudberry` connection, `database=cloudberry_s3_poc`, returned `rows=10000` with `execution_time_ms=110` |
| Negative check | `gpcheckcloud -c` against a non-existent bucket returned `NoSuchBucket` |
| PXF | `pxf` absent on all four nodes; `gps3ext.so` and `gpcheckcloud` present |
| Service/config changes | no Ambari service change or restart; no mpack/Nexus change; database-level test objects and node S3 config files only |

The S3 objects are retained for re-checking. The 4 file names begin with
`0`, `1`, `2`, and `3`, consistent with the four primary segments; the
per-segment read query independently confirms all four segments read rows.

## 2. What Was Configured

### 2.1 Node-local S3 configuration

The same CloudBerry S3 protocol configuration was placed on all four nodes at
`/home/gpadmin/rustfs-s3-poc.conf`, owned by `gpadmin`, mode `0600`:

- RustFS access/secret from the protected `~/.config/rustfs-bigtop.env` on the
  target host.
- `encryption = false`, `verifycert = false` for the lab's HTTP-only RustFS
  endpoint.
- `version = 2`, `autocompress = false`.

The secret values are not recorded in this repository or any evidence file.
The on-node config files remain required for the test external tables to
work. They should be replaced with least-privilege credentials and TLS before
production use.

### 2.2 Test database objects

In the new `cloudberry_s3_poc` database:

```sql
CREATE SCHEMA s3poc;
CREATE OR REPLACE FUNCTION write_to_s3()
    RETURNS integer AS '$libdir/gps3ext.so', 's3_export' LANGUAGE C STABLE;
CREATE OR REPLACE FUNCTION read_from_s3()
    RETURNS integer AS '$libdir/gps3ext.so', 's3_import' LANGUAGE C STABLE;
CREATE PROTOCOL s3 (writefunc = write_to_s3, readfunc = read_from_s3);
```

The writable external table was created with:

```sql
CREATE WRITABLE EXTERNAL TABLE s3poc.write_csv (id integer, name text)
LOCATION ('s3://192.168.100.103:18116/rustfs-lakehouse/cloudberry-s3-poc-20261218/csv/ region=us-east-1 config=/home/gpadmin/rustfs-s3-poc.conf')
FORMAT 'CSV'
DISTRIBUTED BY (id);
```

The 10,000 rows were inserted through that writable external table. The
readable external table used the same location, config and format without the
writable clause.

## 3. Verification

1. **Baseline.** CloudBerry was `2.2.0-incubating`; the four primary segments
   were up; `pxf` was absent on all four nodes and `gps3ext.so`/`gpcheckcloud`
   were present. This matches the prior feasibility check.
   [baseline log](evidence/cloudberry-rustfs-s3/cloudberry-rustfs-baseline.log)
2. **Connectivity from every segment host.** `gpcheckcloud -c` returned
   `Your configuration works well` on all four nodes before the test prefix had
   any objects, and after the write listed the same four files on all nodes.
   [initial check](evidence/cloudberry-rustfs-s3/cloudberry-rustfs-gpcheckcloud-initial.log),
   [post-write check](evidence/cloudberry-rustfs-s3/cloudberry-rustfs-gpcheckcloud-after-write.log)
3. **Write path.** The writable external table accepted the 10,000-row insert;
   four CSV objects appeared in RustFS.
   [write log](evidence/cloudberry-rustfs-s3/cloudberry-rustfs-write-10k.log),
   [object listing](evidence/cloudberry-rustfs-s3/cloudberry-rustfs-objects-after-write.log)
4. **Readback.** The readable external table returned 10,000 rows, with the
   expected min/max IDs, distinct names, sum and sample rows.
   [read log](evidence/cloudberry-rustfs-s3/cloudberry-rustfs-read-10k.log)
5. **Segment-level read.** A segment-ID aggregation returned non-zero rows for
   all four primary segments, summing to 10,000.
   [segment log](evidence/cloudberry-rustfs-s3/cloudberry-rustfs-segment-query.log)
6. **External client/query service.** The existing DBX CloudBerry connection
   successfully queried `cloudberry_s3_poc` with the table-fetch and count
   query, returning `10000`. No DBX connection configuration was changed.
   [DBX log](evidence/cloudberry-rustfs-s3/dbx-cloudberry-s3-test.log)
7. **Negative path.** A non-existent bucket check failed with
   `NoSuchBucket`, as expected.
   [negative log](evidence/cloudberry-rustfs-s3/cloudberry-rustfs-negative.log)

## 4. Scope, Limits And Follow-Ups

- **Native S3 protocol CSV only.** This pass validated CSV read/write. The
  CloudBerry native `s3` protocol documentation demonstrates CSV external
  tables; Parquet in object storage is documented through PXF. PXF is absent
  on all four nodes, so Parquet/Iceberg support was not tested and cannot be
  claimed.
- **No PXF installation.** PXF was not installed or modified. If Parquet or
  Iceberg external tables are required, installing and validating PXF is a
  separate authorized task.
- **External tables, not internal storage.** No rows were loaded into
  CloudBerry internal tables. This preserves RustFS as the sole data location
  for the test data and avoids changing CloudBerry's primary storage role.
- **HTTP and root credentials.** The test used the RustFS root runtime
  credential over the lab's HTTP endpoint (`encryption=false`). Production
  use requires least-privilege credentials, TLS and credential-rotation
  handling.
- **Test data retained.** `cloudberry_s3_poc` and its external tables and the
  four CSV objects are retained for re-checking; no cleanup was performed.
- **No service or package change.** No Ambari configuration, service restart,
  mpack or Nexus artifact was changed. The node-local S3 config files and
  test-database objects are the only additions.
- **Not tested in this pass.** DuckDB-written files read by CloudBerry,
  CloudBerry writable external tables at larger scale, PXF/Parquet/Iceberg,
  internal-table loading, browser UI display and HA/failover for external
  clients. The DBX result above is an API query against the test database.

## 5. Evidence Index

| File | Purpose |
| --- | --- |
| [cloudberry-rustfs-baseline.log](evidence/cloudberry-rustfs-s3/cloudberry-rustfs-baseline.log) | Version, databases, segments, PXF and S3 extension presence |
| [cloudberry-rustfs-gpcheckcloud-initial.log](evidence/cloudberry-rustfs-s3/cloudberry-rustfs-gpcheckcloud-initial.log) | All four nodes validate empty test prefix |
| [cloudberry-rustfs-protocol.log](evidence/cloudberry-rustfs-s3/cloudberry-rustfs-protocol.log) | Protocol/functions created in test DB |
| [cloudberry-rustfs-create-write-table.log](evidence/cloudberry-rustfs-s3/cloudberry-rustfs-create-write-table.log) | Writable external table created |
| [cloudberry-rustfs-write-10k.log](evidence/cloudberry-rustfs-s3/cloudberry-rustfs-write-10k.log) | 10,000-row insert |
| [cloudberry-rustfs-objects-after-write.log](evidence/cloudberry-rustfs-s3/cloudberry-rustfs-objects-after-write.log) | Four CSV objects and sizes |
| [cloudberry-rustfs-gpcheckcloud-after-write.log](evidence/cloudberry-rustfs-s3/cloudberry-rustfs-gpcheckcloud-after-write.log) | All four nodes see four files |
| [cloudberry-rustfs-read-10k.log](evidence/cloudberry-rustfs-s3/cloudberry-rustfs-read-10k.log) | Readback count, min/max, distinct, sum, samples |
| [cloudberry-rustfs-segment-query.log](evidence/cloudberry-rustfs-s3/cloudberry-rustfs-segment-query.log) | Per-segment read counts |
| [dbx-cloudberry-s3-test.log](evidence/cloudberry-rustfs-s3/dbx-cloudberry-s3-test.log) | DBX read query returned 10000 |
| [cloudberry-rustfs-negative.log](evidence/cloudberry-rustfs-s3/cloudberry-rustfs-negative.log) | Non-existent bucket error |
| [scripts/](evidence/cloudberry-rustfs-s3/scripts/) | Configuration, validation, SQL and DBX probe scripts |

The external references for the S3 protocol and PXF behavior are
[Load Data from Amazon S3](https://cloudberry.apache.org/docs/data-loading/load-data-from-s3/)
and [Reading and Writing Parquet Data in an Object Store](https://cloudberry.apache.org/pxf/access-objectstores/objstore_parquet.md).

## 6. Follow-Up: DuckDB + CloudBerry CSV Exchange (2026-12-18)

A subsequent test verified CSV exchange in both directions through RustFS:
DuckDB 2.0.1 wrote four 2,500-row CSV files with headers that CloudBerry read
(with `FORMAT 'CSV' (HEADER)`) as 10,000 rows across all four primary
segments, while DuckDB read CloudBerry's CSV files. CloudBerry also joined the
two sources. CloudBerry's native `s3` protocol rejected `FORMAT 'PARQUET'`
(`unsupported format 'PARQUET'`; native formats are `text`, `csv`, `custom`);
PXF remains absent. See
[cloudberry-duckdb-rustfs-acceptance.md](cloudberry-duckdb-rustfs-acceptance.md).

## 7. Follow-Up: PXF + RustFS + Parquet (2026-12-18)

PXF 2.2.0-incubating was later installed on all four nodes and a DuckDB-written
Parquet file was read from RustFS through `PROFILE=s3:parquet` as 10,000 rows.
The HAProxy S3 endpoint was returning 502, so PXF used a direct RustFS node;
PXF is not managed by Ambari. See
[cloudberry-pxf-rustfs-parquet-acceptance.md](cloudberry-pxf-rustfs-parquet-acceptance.md).

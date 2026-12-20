# CloudBerry + PXF + RustFS + Parquet Acceptance

Date: 2026-12-18 (Asia/Shanghai)

Status: **PASS** for reading a DuckDB-written Parquet file from RustFS through
CloudBerry 2.2.0 with PXF 2.2.0 (`PROFILE=s3:parquet`), returning all 10,000
rows. This complements the earlier native-`s3`-protocol CSV test, which cannot
read Parquet.

User request: “CloudBerry + PXF + RustFS + Parquet”。

## 1. Result

| Item | Result |
| --- | --- |
| CloudBerry | Apache CloudBerry `2.2.0-incubating` (`PostgreSQL 14.10`, build `13d3c58eaa0`) |
| PXF | `apache-cloudberry-pxf-incubating-2.2.0-1.el8.x86_64` RPM, `/usr/local/cloudberry-pxf` → `...-2.2.0` |
| PXF Java | OpenJDK 17.0.21.1 (`/usr/lib/jvm/java-17-openjdk-...`) |
| PXF base | `/home/gpadmin/pxf-base` (conf, servers, logs, run), owned by `gpadmin` |
| PXF service | running on all four nodes, port `5888` (loopback) |
| S3 server name | `rustfs`; config `pxf-base/servers/rustfs/s3-site.xml`, mode `0600` |
| S3 endpoint used | `node1.ambari-cluster.local:19000`, path-style, region `us-east-1`, HTTP (`ssl=false`) |
| Test database | `cloudberry_s3_poc`; `CREATE EXTENSION pxf` |
| Parquet source | `rustfs-lakehouse/cloudberry-s3-poc-20261218/duckdb-parquet/duckdb_10k.parquet` (90,486 bytes, written by DuckDB 2.0.1) |
| External table | `s3poc.read_duckdb_parquet_pxf (id bigint, name text)` |
| LOCATION | `pxf://rustfs-lakehouse/.../duckdb_10k.parquet?PROFILE=s3:parquet&SERVER=rustfs` |
| FORMAT | `'CUSTOM' (FORMATTER='pxfwritable_import')` |
| Query result | `count(*)=10000`, `min(id)=1`, `max(id)=10000`, `count(DISTINCT name)=10000`, `sum(id)=50005000`; samples `(1,name_1)`..`(3,name_3)` |
| Segment distribution | all 10,000 rows on segment 2 (one Parquet file is read by one segment) |
| Native `s3` protocol | still rejects `FORMAT 'PARQUET'` (`unsupported format 'PARQUET'`); PXF is the working path |
| DBX verification | **not verified**: DBX was down; after a manual start its connection registry was not loaded (`Connection config not found`) |

PXF was installed from the official Apache release. The downloaded archive was
129,754,694 bytes, SHA-256
`5e5a3a763b9936920072feec51c47627ec4fd332e972f7e3ac20d069bdfd68c4`; the
contained RPM (129,738,288 bytes) matched the release's published `.sha512`.

## 2. Installation And Configuration

- The PXF RPM was installed on node1–node4 (`rpm -Uvh`). It installs
  `/usr/local/cloudberry-pxf-2.2.0` and the `/usr/local/cloudberry-pxf`
  symlink.
- `PXF_BASE=/home/gpadmin/pxf-base` was prepared with `pxf prepare` on every
  node. `JAVA_HOME` (Java 17) was added to `pxf-base/conf/pxf-env.sh`.
- The PXF CloudBerry extension files (`pxf.control`, `pxf--*.sql`) were copied
  into `$GPHOME/share/postgresql/extension` on all four nodes because
  `pxf register` could not write there as `gpadmin`, and `pxf` refuses to run
  as root.
- The S3 server `rustfs` was configured in
  `pxf-base/servers/rustfs/s3-site.xml` with RustFS root runtime credentials
  from the protected operator environment, path-style access, region
  `us-east-1`, and HTTP. The file is mode `0600` and its secrets are not in
  this repository.
- PXF was started with `pxf start` as `gpadmin` on all four nodes. The service
  is not managed by Ambari in this environment, so it has no Ambari lifecycle
  or service check.
- In `cloudberry_s3_poc`: `CREATE EXTENSION pxf;` and the external table shown
  above.

### Endpoint note

The original RustFS HAProxy endpoint `http://192.168.100.103:18116` returned
HTTP 502 during this test, while the RustFS processes were running and a
direct node endpoint returned 403 (authentication required, as expected).
PXF was therefore pointed at `node1.ambari-cluster.local:19000` directly.
This bypasses HAProxy and makes node1 a single access point for this PXF
server configuration; it should be moved back to the HAProxy endpoint once
that endpoint is healthy.

### Service state note

CloudBerry and RustFS were found stopped when the test resumed. They were
started through Ambari (CloudBerry request `1065`, RustFS request `1067`) and
the final states were running. DBX was also down; it was started manually, but
its connection registry did not load in time for this test, so the DBX query
path is not claimed here.

## 3. Verification

1. `CREATE EXTENSION pxf` and the external table succeeded
   ([create log](evidence/cloudberry-pxf-rustfs/cloudberry-pxf-create-parquet-table.log)).
2. The first query failed with a Parquet schema type mismatch: the file's
   `id` is `BIGINT` while the table declared `INTEGER`. The table was
   recreated with `id bigint`.
3. The recreated table returned 10,000 rows with the expected aggregates and
   samples ([query log](evidence/cloudberry-pxf-rustfs/cloudberry-pxf-parquet-query.log)).
4. The native `s3` protocol Parquet rejection remains recorded in the previous
   CloudBerry+DuckDB test; PXF is the only working Parquet path in this
   environment.
5. PXF service status was checked on all four nodes
   ([baseline](evidence/cloudberry-pxf-rustfs/pxf-baseline.log)); each reported
   `PXF is listening on port 5888`.
6. The S3 endpoint behavior is recorded in
   [pxf-s3-endpoint-diagnostic.log](evidence/cloudberry-pxf-rustfs/pxf-s3-endpoint-diagnostic.log).

## 4. Scope, Limits And Follow-Ups

- **File-level integration, not engine federation.** PXF reads Parquet files
  from object storage; it does not attach DuckDB's Iceberg catalog. DuckDB's
  Iceberg tables (metadata/manifest based) are not directly readable this way;
  only the underlying Parquet data files are.
- **Single file, single segment.** The 10,000-row test is one Parquet file, so
  only one segment did the work. Multiple files are needed for real
  parallelism.
- **Not an Ambari-managed service.** PXF runs as a separate JVM on each node
  with no Ambari component, service check, restart policy or upgrade path.
  Its lifecycle, monitoring and log rotation are manual.
- **HAProxy endpoint issue.** PXF currently uses a direct RustFS node because
  `18116` returned 502. This is a lab workaround, not a resilient topology.
- **Credentials and transport.** RustFS root runtime credentials over HTTP
  (no TLS). The config is `0600` on each node but contains the secret.
  Production requires least-privilege keys, TLS and rotation.
- **PXF and CloudBerry version coupling.** PXF 2.2.0 matches CloudBerry 2.2.0;
  future upgrades require revalidation.
- **Not tested.** PXF writes, predicate pushdown/column projection on RustFS,
  Iceberg REST catalog via PXF, larger/multi-file datasets, DBX query of the
  PXF table (DBX registry was unavailable), HA/failover, and browser UI.
- **No mpack or Nexus change.** The PXF RPM was installed on the hosts only;
  nothing was added to the `cloudberry` management pack or Nexus.

## 5. Evidence Index

| File | Purpose |
| --- | --- |
| [pxf-baseline.log](evidence/cloudberry-pxf-rustfs/pxf-baseline.log) | PXF RPM/version, Java env, service status on four nodes |
| [pxf-s3-endpoint-diagnostic.log](evidence/cloudberry-pxf-rustfs/pxf-s3-endpoint-diagnostic.log) | HAProxy 502 vs direct RustFS node |
| [cloudberry-pxf-create-parquet-table.log](evidence/cloudberry-pxf-rustfs/cloudberry-pxf-create-parquet-table.log) | Extension and external table creation |
| [cloudberry-pxf-parquet-fix.log](evidence/cloudberry-pxf-rustfs/cloudberry-pxf-parquet-fix.log) | Table recreated with `bigint` |
| [cloudberry-pxf-parquet-query.log](evidence/cloudberry-pxf-rustfs/cloudberry-pxf-parquet-query.log) | 10,000-row Parquet query result |
| [dbx-cloudberry-pxf-test.log](evidence/cloudberry-pxf-rustfs/dbx-cloudberry-pxf-test.log) | DBX attempt failed because its connection registry was not loaded |
| [scripts/](evidence/cloudberry-pxf-rustfs/scripts/) | PXF setup, S3 config, SQL and DBX probe scripts |

# CloudBerry + PXF + RustFS + Parquet Evidence

Date: 2026-12-18 (Asia/Shanghai)

This directory contains sanitized logs, SQL and setup scripts for reading a
DuckDB-written Parquet file from RustFS through Apache CloudBerry 2.2.0 with
PXF 2.2.0. The narrative is in
[../../cloudberry-pxf-rustfs-parquet-acceptance.md](../../cloudberry-pxf-rustfs-parquet-acceptance.md).

Key facts proved by these files:

- PXF `2.2.0-incubating` (official el8 x86_64 RPM) runs on all four nodes with
  Java 17, `PXF_BASE=/home/gpadmin/pxf-base` and port `5888`.
- The S3 server `rustfs` was configured for the RustFS object store and the
  `pxf://` external table `s3poc.read_duckdb_parquet_pxf` read
  `duckdb-parquet/duckdb_10k.parquet` with `PROFILE=s3:parquet`.
- The query returned 10,000 rows: `min(id)=1`, `max(id)=10000`, 10,000 distinct
  names, `sum(id)=50005000`. Because it is one file, all rows were read by
  segment 2.
- The HAProxy S3 endpoint returned 502 during the test, so the PXF S3 config
  used the direct `node1.ambari-cluster.local:19000` endpoint. This is a
  workaround, not a resilient topology.
- The DBX CloudBerry query was **not** verified: DBX was down, and after a
  manual start its connection registry was not loaded (`Connection config not
  found`).

The RustFS access key/secret, CloudBerry password and DBX password are not in
this directory. The `s3-site.xml` on the nodes is mode 0600 and is not copied
here. Scripts read credentials from protected operator files at runtime.

## Files

- [pxf-baseline.log](pxf-baseline.log) — PXF package/version, Java, service
  status on all four nodes.
- [pxf-s3-endpoint-diagnostic.log](pxf-s3-endpoint-diagnostic.log) — HAProxy
  endpoint 502 and direct RustFS node 403 (auth required).
- [cloudberry-pxf-create-parquet-table.log](cloudberry-pxf-create-parquet-table.log)
  — `CREATE EXTENSION pxf` and external table.
- [cloudberry-pxf-parquet-fix.log](cloudberry-pxf-parquet-fix.log) — table
  recreated with `id bigint`.
- [cloudberry-pxf-parquet-query.log](cloudberry-pxf-parquet-query.log) —
  10,000-row result, per-segment count and samples.
- [dbx-cloudberry-pxf-test.log](dbx-cloudberry-pxf-test.log) — failed DBX
  query due to unavailable connection registry.
- [scripts/](scripts/) — PXF setup (RPM/base/S3 server), SQL and DBX probe.

[SHA256SUMS](SHA256SUMS) lists the SHA-256 hashes of all files in this
directory, including this README and the scripts.

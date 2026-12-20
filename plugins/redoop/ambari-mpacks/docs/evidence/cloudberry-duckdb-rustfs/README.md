# CloudBerry + DuckDB + RustFS Evidence

Date: 2026-12-18 (Asia/Shanghai)

This directory contains sanitized logs, SQL and scripts for the bidirectional
CloudBerry 2.2.0 + DuckDB 2.0.1 CSV exchange through RustFS. The narrative is
in
[../../cloudberry-duckdb-rustfs-acceptance.md](../../cloudberry-duckdb-rustfs-acceptance.md).

Key facts proved by these files:

- DuckDB 2.0.1 wrote four 2,500-row CSV files with headers to
  `cloudberry-s3-poc-20261218/duckdb-csv/` (10,000 rows, 147,820 bytes).
- CloudBerry read those files with `s3poc.read_duckdb_csv` and
  `FORMAT 'CSV' (HEADER)`: 10,000 rows, four primary segments reading 2,500
  rows each, and DBX returned `10000`.
- DuckDB read CloudBerry's four headerless `csv/` files with `read_csv` and
  returned 10,000 rows. The CloudBerry join between the DuckDB-written and
  CloudBerry-written external tables returned 10,000 rows.
- DuckDB wrote one 10,000-row Parquet file. CloudBerry's native S3 external
  table rejected `FORMAT 'PARQUET'` with `unsupported format 'PARQUET'`;
  available formats were `"text"`, `"csv"` and `"custom"`.
- PXF is absent on all four nodes. No PXF installation was attempted.
- No Ambari configuration, service restart, mpack or Nexus artifact was
  changed. The CloudBerry test database and all RustFS test objects were
  retained for re-checking.

The RustFS access key/secret, CloudBerry superuser password, DBX password and
other protected values are not in this evidence directory. The scripts read
the operator environment at runtime and redact credential values from output.
DuckDB was run as an external client in the `node1` container with a temporary
HOME; it was not the Ambari DuckDB service database.

## Files

- [cloudberry-duckdb-baseline.log](cloudberry-duckdb-baseline.log) — engine
  versions and PXF absence.
- [cloudberry-duckdb-csv-write.log](cloudberry-duckdb-csv-write.log) — DuckDB
  CSV write run.
- [cloudberry-duckdb-csv-objects.log](cloudberry-duckdb-csv-objects.log) — the
  four DuckDB CSV objects.
- [cloudberry-duckdb-objects.log](cloudberry-duckdb-objects.log) — combined
  DuckDB CSV/Parquet object listing.
- [cloudberry-duckdb-csv-read.log](cloudberry-duckdb-csv-read.log) — CloudBerry
  reads the DuckDB CSVs and shows per-segment counts.
- [cloudberry-duckdb-read-cloudberry-csv.log](cloudberry-duckdb-read-cloudberry-csv.log)
  — DuckDB reads the CloudBerry CSVs.
- [cloudberry-duckdb-join.log](cloudberry-duckdb-join.log) — CloudBerry join
  across both CSV sources.
- [dbx-cloudberry-duckdb-csv-test.log](dbx-cloudberry-duckdb-csv-test.log) —
  DBX query of `s3poc.read_duckdb_csv`.
- [cloudberry-duckdb-parquet-write.log](cloudberry-duckdb-parquet-write.log) —
  DuckDB Parquet write.
- [cloudberry-read-duckdb-parquet.log](cloudberry-read-duckdb-parquet.log) —
  CloudBerry native Parquet rejection.
- [scripts/](scripts/) — DuckDB write/read scripts, CloudBerry SQL, DBX query
  and object-listing probes.

The [scripts](scripts/) directory contains no literal credentials. It reads
`~/.config/rustfs-bigtop.env` and `~/.config/dbx-acceptance.env` at runtime;
the credentials remain in the protected host files and the node-local
`/home/gpadmin/rustfs-s3-poc.conf` outside this evidence directory.

[SHA256SUMS](SHA256SUMS) lists the SHA-256 hashes of all files in this
directory, including this README and the scripts.

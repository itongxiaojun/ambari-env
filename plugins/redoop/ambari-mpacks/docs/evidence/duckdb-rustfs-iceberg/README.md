# DuckDB + RustFS Iceberg 10k Evidence

Date: 2026-12-18 (Asia/Shanghai)

This directory contains sanitized logs, scripts and object listings for the
DuckDB 2.0.1 external-client acceptance. The narrative is in
[../../duckdb-rustfs-iceberg-acceptance.md](../../duckdb-rustfs-iceberg-acceptance.md).

Key facts proved by these files:

- DuckDB `v2.0.1` with the Iceberg extension (`f979b5b28a`) attached the RustFS
  S3 Tables REST catalog at `http://192.168.100.103:18116/iceberg`, warehouse
  `rustfs-iceberg`, using SigV4 service `s3`.
- Before writing, DuckDB read the existing `lakehouse.trino_10k` table as
  10,000 rows.
- DuckDB created `lakehouse.duckdb_10k` (`id INTEGER`, `name VARCHAR`),
  inserted 10,000 rows and read them back as 10,000 rows in a fresh process
  (`id` 1..10000, 10,000 distinct names).
- A new RustFS table prefix
  `tables/51c970f6-72d2-42eb-abb1-649b5db1af28` with 3 objects appeared; the
  bucket then had 8 objects total.
- Trino read the DuckDB-created table through DBX as 10,000 rows. The DBX
  schema API also exposes `iceberg.lakehouse.duckdb_10k` and `trino_10k` under
  the existing `ambari-dbx-trino` connection; the four DBX DuckDB connections
  show only `duckdb`, `system`, `temp` and no Iceberg catalog.
- No bucket, access key, Ambari config or service was changed. The new table
  is retained for re-checking.

The RUSTFS access/secret/RPC secrets, Ambari passwords, DBX password and Quack
token were scanned against the files in this directory; none appear here.
Credentials are read at runtime from the protected operator environment.
The scripts use a temporary mode-0600 SQL file and redact the access key and
secret from stdout/stderr.

## Files

- [duckdb-iceberg-rest-probe.log](duckdb-iceberg-rest-probe.log) — DuckDB
  reads the pre-existing Trino table.
- [duckdb-iceberg-write-10k.log](duckdb-iceberg-write-10k.log) — create and
  insert test.
- [duckdb-iceberg-readback.log](duckdb-iceberg-readback.log) — fresh-process
  readback and samples.
- [trino-duckdb10k-probe.log](trino-duckdb10k-probe.log) — cross-engine query
  through DBX's Trino connection.
- [dbx-iceberg-visibility.log](dbx-iceberg-visibility.log) — DBX connection
  filters and schema/table listing; Trino sees both tables, DuckDB connections
  do not.
- [bench-trino-duckdb.log](bench-trino-duckdb.log) — 10k-row warm-cache
  microbenchmark medians for DuckDB CLI and direct Trino HTTP (2 warm-ups +
  7 measured per query).
- [rustfs-parquet-counts.log](rustfs-parquet-counts.log) — read-only `httpfs`
  counts for existing RustFS test data.
- [rustfs-object-keys-before.log](rustfs-object-keys-before.log) — object
  inventory before the test.
- [rustfs-iceberg-objects-after.log](rustfs-iceberg-objects-after.log) —
  object inventory after the test.
- [duckdb-iceberg-version.log](duckdb-iceberg-version.log) — DuckDB and
  extension versions.

The [scripts](scripts/) directory contains the sanitized probe/write/readback
scripts. They read credentials from the protected host files at runtime and
are included for reproducibility; they are not part of the Ambari plugin or
the service configuration.

[SHA256SUMS](SHA256SUMS) lists the SHA-256 hashes of all files in this
directory, including this README and the scripts.

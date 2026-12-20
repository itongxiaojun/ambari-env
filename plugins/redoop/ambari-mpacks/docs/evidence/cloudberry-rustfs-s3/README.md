# CloudBerry + RustFS S3 External Table Evidence

Date: 2026-12-18 (Asia/Shanghai)

This directory contains sanitized logs, SQL and setup scripts for the first
CloudBerry 2.2.0 + RustFS S3 test. The narrative is in
[../../cloudberry-rustfs-s3-acceptance.md](../../cloudberry-rustfs-s3-acceptance.md).

Key facts proved by these files:

- CloudBerry `2.2.0-incubating` (`PostgreSQL 14.10`, build `13d3c58eaa0`) has a
  coordinator on `node1:15432` and four primary segments on `node1`–`node4`.
- `pxf` is absent on all four nodes; `gps3ext.so` and `gpcheckcloud` are
  present.
- An S3 protocol configuration at `/home/gpadmin/rustfs-s3-poc.conf` (mode
  `0600`, all four nodes) successfully validated the RustFS endpoint
  `http://192.168.100.103:18116` with path-style access, `version=2`,
  `region=us-east-1` and HTTP (`encryption=false`).
- In the new `cloudberry_s3_poc` database, `s3poc.write_csv` wrote 10,000 rows
  and `s3poc.read_csv` read them back as 10,000 rows, with `min(id)=1`,
  `max(id)=10000`, `count(DISTINCT name)=10000` and `sum(id)=50005000`.
- Four CSV objects appeared under
  `rustfs-lakehouse/cloudberry-s3-poc-20261218/csv/`; all four nodes listed
  the same files with `gpcheckcloud`.
- The per-segment read query returned rows for segment IDs `0`–`3`, summing to
  10,000.
- The existing DBX CloudBerry connection queried the test database through the
  DBX query APII and returned `10000`; no DBX connection was changed.
- A non-existent bucket check returned `NoSuchBucket` as expected. PXF and
  Parquet/Iceberg were not tested.

The evidence directory does not contain the RustFS access key/secret or any
other password or token. The scripts read credentials from the protected
operator files at runtime; the node-local S3 config files are not copied here.
The test database, external tables and four RustFS CSV objects were retained
for re-checking.

## Files

- [cloudberry-rustfs-baseline.log](cloudberry-rustfs-baseline.log) — version,
  database list, segment topology and PXF/S3 extension checks.
- [cloudberry-rustfs-gpcheckcloud-initial.log](cloudberry-rustfs-gpcheckcloud-initial.log)
  — pre-write connectivity from all four nodes.
- [cloudberry-rustfs-protocol.log](cloudberry-rustfs-protocol.log) — creation
  of the test schema, functions and `s3` protocol.
- [cloudberry-rustfs-create-write-table.log](cloudberry-rustfs-create-write-table.log)
  — writable external table creation.
- [cloudberry-rustfs-write-10k.log](cloudberry-rustfs-write-10k.log) — 10,000-row
  insert.
- [cloudberry-rustfs-objects-after-write.log](cloudberry-rustfs-objects-after-write.log)
  — RustFS object listing.
- [cloudberry-rustfs-gpcheckcloud-after-write.log](cloudberry-rustfs-gpcheckcloud-after-write.log)
  — post-write connectivity/file listing from all four nodes.
- [cloudberry-rustfs-read-10k.log](cloudberry-rustfs-read-10k.log) — readback
  counts and sample rows.
- [cloudberry-rustfs-segment-query.log](cloudberry-rustfs-segment-query.log) —
  per-segment read counts.
- [dbx-cloudberry-s3-test.log](dbx-cloudberry-s3-test.log) — DBX query API
  result for the test database.
- [cloudberry-rustfs-negative.log](cloudberry-rustfs-negative.log) — expected
  non-existent-bucket failure.
- [scripts/](scripts/) — sanitized setup, validation, SQL and DBX probe
  artifacts.

The [scripts](scripts/) directory reads `~/.config/rustfs-bigtop.env` and
`~/.config/dbx-acceptance.env` at runtime and does not embed secret values.
The on-node S3 configs (`/home/gpadmin/rustfs-s3-poc.conf`) remain on the four
nodes and are intentionally not part of this evidence directory.

[SHA256SUMS](SHA256SUMS) lists the SHA-256 hashes of all files in this
directory, including this README and the scripts.

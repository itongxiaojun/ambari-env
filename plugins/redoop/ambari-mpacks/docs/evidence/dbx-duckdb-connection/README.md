# DBX DuckDB Connection Evidence

Date: 2026-12-18 (Asia/Shanghai)

This directory contains sanitized acceptance logs and final-state captures for
adding the four-node DuckDB 2.0.1 Quack service to DBX 0.6.81. The narrative is
in [../../dbx-duckdb-connection.md](../../dbx-duckdb-connection.md) and the
overall DBX catalogue is in
[../../dbx-ambari-connections-acceptance.md](../../dbx-ambari-connections-acceptance.md).

Key facts proved by these files:

- DBX native DuckDB agent 0.1.46 was installed but failed against the service
  with Quack serialization errors on both `ATTACH` and `quack_query`.
- The working path uses DBX JDBC plugin 0.1.58 and the pinned third-party
  `quack-jdbc-0.14.1.jar` (SHA-256
  `8a4dbe8586c2b083514133b724a9e24251fd8a61ac50dd353c535038640bfb19`,
  300,586 bytes).
- DBX's Java runtime was set to the full system JRE 21
  `/usr/lib/jvm/jre-21/bin/java` because its managed JRE lacked
  `java.net.http`.
- Four connections were tested, saved and verified through DBX:
  `ambari-dbx-duckdb-node1` through `ambari-dbx-duckdb-node4`.
- All four remained functional after a DBX service restart. Existing Presto
  and Trino connections continued to return TPCH nation counts of 25.
- Ambari `DUCKDB` and `DUCKDB_SERVER` remained `STARTED`, with four of four
  host components started.
- A reported sidebar error on 2026-12-18 was caused by DBX's JDBC plugin
  listing tables from every catalog when the `temp` catalog has zero tables. The
  real table is `duckdb.ambari_duckdb_runtime.identity`; the four connections
  now set `visible_databases=["duckdb"]` to hide the internal catalogs.

## Reported `temp` catalog error (2026-12-18)

The user reported `SET schema cannot be set to internal schema "temp"` while
opening the `identity` table shown under the `temp` catalog
([reported screenshot](reported-temp-catalog-error.webp)). The table is not in
`temp`; the DBX JDBC plugin's catalog fallback copied the table list from
`duckdb` into the empty `temp` catalog. The relevant logs are:

- [schema-tables-fallback-probe.log](schema-tables-fallback-probe.log) —
  DBX's API returned the all-catalog table/view list for `database=temp`;
  the same probe shows system views under `database=system`.
- [dbx-temp-identity-probe.log](dbx-temp-identity-probe.log) — a filtered
  query returns `identity` for `database=temp` but not for `database=system`.
- [quack-jdbc-meta-probe.log](quack-jdbc-meta-probe.log) — the driver itself
  returns identity only for `catalog=duckdb`, not `temp`/`system`.
- [dbx-query-contexts.log](dbx-query-contexts.log) — `database=temp` rejects
  the context; `database=duckdb` with `schema=ambari_duckdb_runtime` returns
  the identity row.
- [dbx-jdbc-list-tables-fallback.txt](dbx-jdbc-list-tables-fallback.txt) —
  the v0.6.81 JDBC plugin fallback source excerpt.
- [jdbc-visible-databases-update.log](jdbc-visible-databases-update.log) —
  the four connections re-saved with `visible_databases=["duckdb"]`.
- [jdbc-verify-final-visible-filter.log](jdbc-verify-final-visible-filter.log)
  and [catalog-dry-run-visible-filter.log](catalog-dry-run-visible-filter.log)
  — post-workaround verification.

The logs were checked against the DBX access password, Ambari credentials and
the raw Quack token; none of those secret values appear in this directory. No
token or password is included. The token is stored in DBX's connection
password field and in the target-host operator secret file, not here.

[quack-jdbc-0.14.1-SHA256SUMS](quack-jdbc-0.14.1-SHA256SUMS) is the upstream
release checksum file and is included here as driver provenance.

[SHA256SUMS](SHA256SUMS) lists the SHA-256 hashes of all other files in this
directory (including this README).

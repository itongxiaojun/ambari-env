# DBX DuckDB Connection Acceptance

Date: 2026-12-18 (Asia/Shanghai)

Status: **ACCEPTED_WITH_LIMITATIONS** — four DBX connections through the
Ambari `DUCKDB` service are saved, tested and usable. DBX's native DuckDB
agent does not speak the service's DuckDB 2.0.1 Quack protocol, so the working
path is DBX's optional JDBC plugin plus a pinned third-party JDBC driver.
DuckDB is four independent databases; no single DBX connection aggregates all
four nodes.

## 1. Result

| Item | Result |
| --- | --- |
| DBX | `DBX 0.6.81-beta.20261214.1`, node1, port `4224`; service `active` |
| DBX connections | `ambari-dbx-duckdb-node1`..`ambari-dbx-duckdb-node4` (four) |
| Connection type | `db_type=jdbc` through DBX JDBC plugin `0.1.58` |
| Driver | `quack-jdbc` `0.14.1`, class `com.gizmodata.quack.jdbc.sql.QuackDriver` |
| Driver JAR | `/var/lib/ambari-dbx/data/plugins/jdbc/drivers/quack-jdbc-0.14.1.jar` |
| Driver SHA-256 | `8a4dbe8586c2b083514133b724a9e24251fd8a61ac50dd353c535038640bfb19` (300,586 bytes) |
| DBX Java runtime | `custom`, `/usr/lib/jvm/jre-21/bin/java` (full system JRE 21 with `java.net.http`) |
| Targets | `nodeN.ambari-cluster.local:9494` for N=1..4, independent DBs |
| Username / password | username empty; one shared full-access Quack token stored in DBX's password field (`save_password=true`) |
| Safety flags | `read_only=true`, `is_production=true`, `ssl=false` on all four |
| Sidebar visibility | `visible_databases=["duckdb"]` on all four; internal `system`/`temp` hidden in the DBX tree (2026-12-18 workaround) |
| DBX connection total | 35 (31 existing entries plus these four) |
| Ambari `DUCKDB` service | `STARTED`; `DUCKDB_SERVER` `STARTED`, `started_count=4`, `total_count=4` |
| Browser UI | not separately screenshotted; acceptance is API-level |

Evidence is in [evidence/dbx-duckdb-connection/](evidence/dbx-duckdb-connection/).
The final sanitized DBX state is
[dbx-final-state.json](evidence/dbx-duckdb-connection/dbx-final-state.json).

## 2. Native DBX DuckDB Agent Was Not Compatible

DBX's DuckDB native agent **0.1.46** was installed first through
`/api/agents/installed` and `/api/agents/install` (install evidence:
[agent-install.log](evidence/dbx-duckdb-connection/agent-install.log)). Its
Quack extension loaded, but remote access to the `DUCKDB 2.0.1` server failed
with a serialization error.

- The first native test lacked a writable DuckDB home under
  `/var/lib/ambari-dbx/.duckdb`; the directory was created for the DBX user.
  The next attempt reached the native Quack client (`INSTALL quack; LOAD
  quack`) and failed at `ATTACH` with `Serialization Error: Failed to
  deserialize: expected end of object, but found field id: 2`
  ([duckdb-test-single2.log](evidence/dbx-duckdb-connection/duckdb-test-single2.log)).
- A second native test used `quack_query(...)` directly instead of `ATTACH`
  and failed with the same serialization error
  ([duckdb-test-quack-query.log](evidence/dbx-duckdb-connection/duckdb-test-quack-query.log)).
The native DuckDB agent `0.1.46` remains installed in DBX. It is not used by
the four working connections. It may still be useful for local DuckDB files
compatible with its embedded engine, but that was not part of this acceptance.

## 3. Working Path: DBX JDBC Plugin + quack-jdbc 0.14.1

DBX's optional JDBC plugin was already installed at version `0.1.58` for the
Presto connection. The JAR for `quack-jdbc` `0.14.1` (MIT; project status
experimental/alpha; native-free JDK implementation) was downloaded from the
pinned GitHub release:

- Release: https://github.com/brikk/duckdb-quack-jdbc/releases/tag/v0.14.1
- Artifact: `quack-jdbc-0.14.1.jar`, 300,586 bytes
- SHA-256: `8a4dbe8586c2b083514133b724a9e24251fd8a61ac50dd353c535038640bfb19`
- Release checksum file: [quack-jdbc-0.14.1-SHA256SUMS](evidence/dbx-duckdb-connection/quack-jdbc-0.14.1-SHA256SUMS)
- Import endpoint used: `POST /api/jdbc/drivers` (multipart upload) in DBX
  0.6.81; imported and listed as `quack-jdbc-0.14.1.jar`
  ([jdbc-import.log](evidence/dbx-duckdb-connection/jdbc-import.log)).

The driver is a third-party component, not part of DBX or the Ambari mpack.
Its README verifies Quack v1 for DuckDB 1.5.x and Quack v3 for released
DuckDB 2.0.0/2.0.1. A direct JDBC smoke test against all four nodes returned
`version=v2.0.1`, the expected per-node identity row and the `duckdb`, `system`
and `temp` catalogs before the connections were saved
([quack-jdbc-direct-smoke.log](evidence/dbx-duckdb-connection/quack-jdbc-direct-smoke.log)).

### Java runtime prerequisite

`quack-jdbc` 0.14.1 needs JDK 17+ and `java.net.http`. DBX's managed JRE 21
on node1 is a minimal JRE without that module; the initial JDBC connection
test failed with:

`Missing Java class java.net.http.HttpConnectTimeoutException. Install the required runtime dependency.`

See [jdbc-test-missing-java-net-http.log](evidence/dbx-duckdb-connection/jdbc-test-missing-java-net-http.log).
DBX's application-level Java runtime was set via
`POST /api/agents/java-runtime` to `mode=custom` and the full system JRE 21
path `/usr/lib/jvm/jre-21/bin/java`. The same test then returned
`Connection successful`
([jdbc-test-node1-jdk21.log](evidence/dbx-duckdb-connection/jdbc-test-node1-jdk21.log)).
This is a DBX-wide Java runtime setting, not just a JDBC setting. Presto and
Trino were regression-checked after the change and after a DBX service
restart; both TPCH nation-count queries returned 25
([jdbc-regression-after-restart.log](evidence/dbx-duckdb-connection/jdbc-regression-after-restart.log)).
A temporary systemd environment drop-in used during diagnosis was removed;
the final service unit has no extra drop-in.

## 4. Saved Connections

| DBX ID | DBX name | Endpoint |
| --- | --- | --- |
| `ambari-dbx-duckdb-node1` | Ambari - DuckDB node1 | `node1.ambari-cluster.local:9494` |
| `ambari-dbx-duckdb-node2` | Ambari - DuckDB node2 | `node2.ambari-cluster.local:9494` |
| `ambari-dbx-duckdb-node3` | Ambari - DuckDB node3 | `node3.ambari-cluster.local:9494` |
| `ambari-dbx-duckdb-node4` | Ambari - DuckDB node4 | `node4.ambari-cluster.local:9494` |

Each DBX config contains:

- `db_type=jdbc`
- `host=nodeN.ambari-cluster.local`, `port=9494`, `username=""`
- `connection_string=jdbc:quack://nodeN.ambari-cluster.local:9494`
- `jdbc_driver_class=com.gizmodata.quack.jdbc.sql.QuackDriver`
- `jdbc_driver_paths=["/var/lib/ambari-dbx/data/plugins/jdbc/drivers/quack-jdbc-0.14.1.jar"]`
- the Quack token in the DBX password field (`save_password=true`)
- `read_only=true`, `is_production=true`, `ssl=false`
- `visible_databases=["duckdb"]` (hides DuckDB's internal `system`/`temp`
  catalogs in the sidebar; see section 5.1)
- `color=#d97706`; the note records the JDBC workaround, shared token and
  absence of TLS

The four node connections are independent: each maps to one Ambari host and
one database. No single DBX connection lists the other nodes' catalogs.

The local declarative catalogue
[tools/dbx_ambari_connections.json](../tools/dbx_ambari_connections.json)
now contains all four entries with `password_env=DUCKDB_QUACK_TOKEN` and the
driver fields. The target-host secret file
`~/.config/dbx-service-accounts.env` received that key; no token is stored in
the repository or printed in the logs. A DBX-only dry run of the catalogue
reported all four `tested` and `saved=0 failures=0 apply=False`
([catalog-dry-run.log](evidence/dbx-duckdb-connection/catalog-dry-run.log)).
The full 21-entry catalogue `--apply` was not re-run.

## 5. Verification

For every node, through the saved DBX connection:

| Check | Observed result |
| --- | --- |
| `POST /api/connection/test` | HTTP 200, `"Connection successful"` |
| `/api/schema/databases` | `[{"name":"duckdb"},{"name":"system"},{"name":"temp"}]` |
| `/api/schema/schemas?database=duckdb` | `["ambari_duckdb_runtime","main"]` |
| `/api/schema/tables?...schema=ambari_duckdb_runtime` | one table, `identity` |
| `SELECT version(), current_database()` | `v2.0.1`, `duckdb` |
| `SELECT hostname, port, software_version FROM ambari_duckdb_runtime.identity` | matching node hostname, `9494`, `2.0.1` |
| identity row count | `1` |

All four node-specific results are in
[jdbc-verify-final.log](evidence/dbx-duckdb-connection/jdbc-verify-final.log).
The native queries used the service's own Quack endpoint; the DBX results
confirm that DBX reaches the correct independent node in each case.

The DBX service was restarted after the connections were saved. Once DBX
finished initializing, all four connections still worked and their metadata
and SQL results were unchanged
([jdbc-verify-after-dbx-restart2.log](evidence/dbx-duckdb-connection/jdbc-verify-after-dbx-restart2.log)). During
the immediate startup window, a schema call issued before DBX had loaded its
connection registry returned `Connection config not found`; the connection
list already contained all four entries, and the same calls passed after
startup completed. This is a DBX startup race to account for in automation,
not a loss of saved connections.

The service itself was not restarted or reconfigured for this DBX work. At
acceptance it remained `STARTED` with `DUCKDB_SERVER` `STARTED` on four of four
hosts ([ambari-duckdb-final-state.json](evidence/dbx-duckdb-connection/ambari-duckdb-final-state.json)).
DBX's JDBC plugin and `quack-jdbc` driver were still present after the DBX
restart ([dbx-final-state.json](evidence/dbx-duckdb-connection/dbx-final-state.json),
[dbx-service-runtime.txt](evidence/dbx-duckdb-connection/dbx-service-runtime.txt)).

### 5.1 Reported `temp` phantom table and sidebar workaround (2026-12-18)

After the initial acceptance, the user reported an error when opening the
`identity` table as shown under DBX's `temp` catalog:

`SET schema cannot be set to internal schema "temp"`

The reported screenshot is saved as
[reported-temp-catalog-error.webp](evidence/dbx-duckdb-connection/reported-temp-catalog-error.webp).
The table is not actually in `temp`: it is
`duckdb.ambari_duckdb_runtime.identity`.

**Cause.** The DBX 0.6.81 JDBC plugin (version 0.1.58, source excerpt in
[dbx-jdbc-list-tables-fallback.txt](evidence/dbx-duckdb-connection/dbx-jdbc-list-tables-fallback.txt))
falls back to `getTables(null, schemaPattern, ...)` whenever a real catalog
returns no tables. DuckDB's internal `temp` catalog has no tables, so this fallback returns all
tables from the `duckdb` catalog and attaches them to `temp`. The user-facing
tree therefore showed `identity` under `temp`. Opening that phantom entry made
DBX set the execution context to `temp`, which DuckDB 2.0.1 rejects. A filtered
DBX API query returns `identity` for `database=temp`, while the driver's own
`getTables(catalog=temp)` returns no rows. The `system` catalog has its own
system views; it is also hidden because these internal catalogs are not a
valid execution context for this UI. This is a DBX JDBC metadata
fallback bug, not a DuckDB service or `quack-jdbc` fault:

- The driver's own `getTables(catalog="temp", ...)` returns no tables, while
  `catalog="duckdb"` returns `duckdb.ambari_duckdb_runtime.identity`
  ([quack-jdbc-meta-probe.log](evidence/dbx-duckdb-connection/quack-jdbc-meta-probe.log)).
- DBX's `/api/schema/tables?database=temp` nevertheless returned the all-catalog
  table/view list; a filtered query returned `identity` for `temp` and no
  identity for `system`; `/api/schema/tables?database=system` returned only its
  system views ([schema-tables-fallback-probe.log](evidence/dbx-duckdb-connection/schema-tables-fallback-probe.log),
  [dbx-temp-identity-probe.log](evidence/dbx-duckdb-connection/dbx-temp-identity-probe.log)).
- DBX's query API reproduced the exact error for `database=temp` with any
  schema, while `database=duckdb` + `schema=ambari_duckdb_runtime` returned
  the identity row (`n=1`) ([dbx-query-contexts.log](evidence/dbx-duckdb-connection/dbx-query-contexts.log)).
- The same `catalogHadTables` fallback is still present in upstream DBX
  v0.6.83 and main as inspected on 2026-12-18, so a simple DBX upgrade is not
  a guaranteed fix.

**Workaround applied.** All four DuckDB connections were re-saved with
`visible_databases=["duckdb"]` ([jdbc-visible-databases-update.log](evidence/dbx-duckdb-connection/jdbc-visible-databases-update.log)).
DBX's sidebar then hides the internal `system` and `temp` catalogs. They remain
queryable by fully qualified SQL; the sidebar filter can be cleared from the
connection's filter dialog if someone needs to browse them. The DBX backend
`/api/schema/databases` still returns all three catalog names; this filter is a
frontend visibility setting. A browser page refresh / reconnect is needed to
pick up the updated connection configuration. All four connections still pass
the functional checks after the update
([jdbc-verify-final-visible-filter.log](evidence/dbx-duckdb-connection/jdbc-verify-final-visible-filter.log)),
and the declarative catalogue still tests all four entries
([catalog-dry-run-visible-filter.log](evidence/dbx-duckdb-connection/catalog-dry-run-visible-filter.log)).

For any new user tables, use the correct path:
`duckdb` catalog, then the table's actual schema (normally `main`, or
`ambari_duckdb_runtime` for the service marker). The runtime `identity` table
is not application data. If DBX's JDBC plugin is fixed upstream, the
`visible_databases` filter can be removed.

## 6. Security And Operational Limitations

- **Shared full-access service token.** DuckDB's Quack service has one shared
  token and no per-user SQL roles. The token can read and write the service
  database. DBX `read_only=true` and `is_production=true` are client-side
  protections and are not enforced by DuckDB/Quack. The DBX connections are
  therefore not server-enforced read-only.
- **Token storage and exposure.** The token is stored in DBX's saved password
  field (`save_password=true`). DBX 0.6.81's authenticated
  `/api/connection/list` returned saved password values during the earlier
  acceptance; the shared DBX password is the effective control over the token.
  Do not treat DBX as a secret store. The token was never written to this repo
  or included in logs.
- **No TLS.** Quack HTTP port 9494 is plaintext on the cluster network. Query
  data and the token are not transport-encrypted.
- **Third-party driver.** `quack-jdbc` 0.14.1 is an experimental/alpha,
  MIT-licensed third-party project. Its JAR is pinned by version and SHA-256
  and loaded by DBX's JDBC plugin. Review and re-verify it before a DBX or
  driver upgrade.
- **Native-agent gap.** DBX 0.6.81's latest offered DuckDB agent `0.1.46`
  cannot speak DuckDB 2.0.1's Quack protocol. A future DBX native agent built
  for DuckDB 2.x could support `db_type=duckdb` with all four catalogs attached
  from one connection; this is not available in the current installation.
  The unused native agent is left installed.
- **RustFS Iceberg is not attached to these DuckDB connections.** The
  separate 2026-12-18 external DuckDB-client test created and read back the
  10,000-row RustFS S3 Tables table `lakehouse.duckdb_10k`. The Ambari DuckDB
  service instances and these four DBX DuckDB connections do not have the
  Iceberg extension or the RustFS catalog attached, so the table is not shown
  under these connections. The existing DBX `ambari-dbx-trino` connection
  does expose it at `iceberg.lakehouse.duckdb_10k` and returns 10000 rows. See
  [duckdb-rustfs-iceberg-acceptance.md](duckdb-rustfs-iceberg-acceptance.md).
- **Java runtime scope.** The DBX application Java runtime is now the system
  JRE 21 at `/usr/lib/jvm/jre-21/bin/java`, replacing the managed JRE 21
  selection. This affects all DBX Java agents. Presto and Trino were verified
  successfully; other Java-agent connections should be rechecked after future
  DBX or JRE changes.
- **Installation durability.** The driver JAR is in DBX's data directory and
  the Java runtime is a DBX application setting. A DBX data-directory rebuild
  or upgrade may require reinstalling the driver, re-applying the catalog
  entries and checking the Java runtime. The `quack-jdbc` JAR is not included
  in the local repository; the pinned source and checksum are recorded here
  and the file remains at `/home/fireflyer/work/dbx-duckdb-jdbc/` on the
  target host.
- **No mpack or Nexus change.** This task added DBX runtime state only. It did
  not change the `duckdb` 1.0.0.2 package, the Ambari service configuration,
  or published Nexus artifacts. No browser screenshot was taken for the new
  connections.

## 7. Evidence Index

| File | Purpose |
| --- | --- |
| [agent-install.log](evidence/dbx-duckdb-connection/agent-install.log) | Native DuckDB agent 0.1.46 installed and listed |
| [duckdb-test-single.log](evidence/dbx-duckdb-connection/duckdb-test-single.log) | Native path failed before the DBX `.duckdb` directory existed |
| [duckdb-test-single2.log](evidence/dbx-duckdb-connection/duckdb-test-single2.log) | Native `ATTACH` serialization failure |
| [duckdb-test-quack-query.log](evidence/dbx-duckdb-connection/duckdb-test-quack-query.log) | Native `quack_query` serialization failure |
| [jdbc-test-missing-java-net-http.log](evidence/dbx-duckdb-connection/jdbc-test-missing-java-net-http.log) | Missing `java.net.http` before Java runtime change |
| [jdbc-test-node1-jdk21.log](evidence/dbx-duckdb-connection/jdbc-test-node1-jdk21.log) | JDBC connection test success after full JRE 21 |
| [jdbc-import.log](evidence/dbx-duckdb-connection/jdbc-import.log) | `quack-jdbc-0.14.1.jar` imported into DBX JDBC plugin |
| [quack-jdbc-direct-smoke.log](evidence/dbx-duckdb-connection/quack-jdbc-direct-smoke.log) | Direct JDBC smoke test against all four Quack servers |
| [java-runtime-api.log](evidence/dbx-duckdb-connection/java-runtime-api.log) | DBX runtime/agent API state before the Java runtime change |
| [java-runtime-set-stable.log](evidence/dbx-duckdb-connection/java-runtime-set-stable.log) | Java runtime set to `/usr/lib/jvm/jre-21/bin/java` |
| [jdbc-save-node1.log](evidence/dbx-duckdb-connection/jdbc-save-node1.log) | Node1 test and save |
| [jdbc-save-node2-4.log](evidence/dbx-duckdb-connection/jdbc-save-node2-4.log) | Node2-node4 tests and saves |
| [jdbc-update-notes.log](evidence/dbx-duckdb-connection/jdbc-update-notes.log) | Connection descriptions finalized |
| [jdbc-verify-final.log](evidence/dbx-duckdb-connection/jdbc-verify-final.log) | Final metadata and SQL checks for all four nodes |
| [jdbc-verify-after-dbx-restart2.log](evidence/dbx-duckdb-connection/jdbc-verify-after-dbx-restart2.log) | Persistence and checks after DBX service restart |
| [jdbc-regression-stable-java.log](evidence/dbx-duckdb-connection/jdbc-regression-stable-java.log) | Presto/Trino regression after Java runtime change |
| [jdbc-regression-after-restart.log](evidence/dbx-duckdb-connection/jdbc-regression-after-restart.log) | Presto/Trino regression after DBX restart |
| [catalog-dry-run.log](evidence/dbx-duckdb-connection/catalog-dry-run.log) | Four-entry DBX catalogue dry run |
| [dbx-final-state.json](evidence/dbx-duckdb-connection/dbx-final-state.json) | Sanitized final DBX connections, runtime, plugin and agent state |
| [dbx-service-runtime.txt](evidence/dbx-duckdb-connection/dbx-service-runtime.txt) | DBX service active, driver SHA-256, JDK modules, plugin version |
| [ambari-duckdb-final-state.json](evidence/dbx-duckdb-connection/ambari-duckdb-final-state.json) | Ambari DuckDB service/component final state |
| [quack-jdbc-0.14.1-SHA256SUMS](evidence/dbx-duckdb-connection/quack-jdbc-0.14.1-SHA256SUMS) | Upstream release checksums |
| [reported-temp-catalog-error.webp](evidence/dbx-duckdb-connection/reported-temp-catalog-error.webp) | User-reported `SET schema ... "temp"` screenshot |
| [dbx-jdbc-list-tables-fallback.txt](evidence/dbx-duckdb-connection/dbx-jdbc-list-tables-fallback.txt) | DBX 0.6.81 JDBC plugin catalog fallback source excerpt |
| [quack-jdbc-meta-probe.log](evidence/dbx-duckdb-connection/quack-jdbc-meta-probe.log) | Driver metadata confirms identity is only in catalog `duckdb` |
| [schema-tables-fallback-probe.log](evidence/dbx-duckdb-connection/schema-tables-fallback-probe.log) | DBX API shows all-catalog table/view list under `temp` (and system views under `system`) |
| [dbx-temp-identity-probe.log](evidence/dbx-duckdb-connection/dbx-temp-identity-probe.log) | Filtered DBX API returns `identity` under `temp` |
| [dbx-query-contexts.log](evidence/dbx-duckdb-connection/dbx-query-contexts.log) | Reproduced error and verified correct `duckdb`/`ambari_duckdb_runtime` context |
| [jdbc-visible-databases-update.log](evidence/dbx-duckdb-connection/jdbc-visible-databases-update.log) | Four connections re-saved with `visible_databases=["duckdb"]` |
| [jdbc-verify-final-visible-filter.log](evidence/dbx-duckdb-connection/jdbc-verify-final-visible-filter.log) | Post-workaround metadata/SQL checks for all four nodes |
| [catalog-dry-run-visible-filter.log](evidence/dbx-duckdb-connection/catalog-dry-run-visible-filter.log) | Post-workaround catalogue dry run |

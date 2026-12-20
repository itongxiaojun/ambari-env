# DBX Ambari-Service Connections Acceptance

Date: 2026-12-16 (Trino and Presto added 2026-12-17; DuckDB added
2026-12-18). Scope: onboard Ambari services that DBX 0.6.81 actually supports,
using the user-selected shared single-instance model. This record covers the
eighteen DBX-supported Ambari data services created; no DBX-supported Ambari
data service remains blocked in this deployment. It does not claim a complete
per-user production platform. DuckDB is represented by four connections, one
per independent node; its native-agent incompatibility is documented below.

## 1. Decision And Security Model

The user explicitly selected **Option A: current single shared DBX instance**
after the limitations were presented. Consequences:

- everyone who knows the DBX access password shares the same connections,
  saved SQL, history and AI settings;
- DBX 0.6.81 has no per-user login, so DBX cannot identify or isolate users;
- the DBX "team" model is shared access, not per-user authentication;
- the underlying databases must provide their own least-privilege accounts.

DBX connections were therefore created with read-only database accounts where
the service supports RBAC, and with DBX `read_only` + `is_production`
protection for all connections. No shared database *administrator* account is
used by a saved DBX connection, with one exception: DuckDB's Quack service
exposes only a single shared full-access token. The four DuckDB node
connections necessarily use that token; there are no per-user SQL roles, so
DBX `read_only` + `is_production` is the only write guard for those
connections.

This is still not a complete production security boundary:

- Hive, VictoriaMetrics, etcd, ZooKeeper, HBase, Kafka, Trino and Presto
  currently have service-side authentication disabled or weak (`NONE`,
  `simple`/`authorization=false`, `require_authentication=false`; Kafka has a
  PLAINTEXT listener and no authorizer/ACL; Trino and Presto have no HTTP
  authentication); DBX read-only is the only write guard. DuckDB is a
  different weak case: one shared full-access Quack token, no per-user roles;
- Oracle listener 1521, ClickHouse HTTP 8123, CloudBerry coordinator 15432,
  Trino HTTP 8086, Presto HTTP 8089 and DuckDB Quack HTTP 9494 have no TLS;
  database passwords and query traffic stay on the plaintext cluster network;
- the DuckDB connections depend on a third-party, experimental JDBC driver
  (`quack-jdbc` 0.14.1) because DBX 0.6.81's native DuckDB agent 0.1.46 cannot
  speak the DuckDB 2.0.1 Quack protocol; see
  [dbx-duckdb-connection.md](dbx-duckdb-connection.md);
- DBX 0.6.81 `/api/connection/list` returned saved password values to an
  authenticated session during acceptance, although the current upstream docs
  say secrets are stored separately; do not treat DBX as a secret store. This
  includes the DuckDB Quack token stored in the connection password field;
- DBX itself has one shared access password and no per-user isolation.

## 2. Service Readiness

Database onboarding users were created as `dbx_readonly` in the services that
support them. No DBX connection uses `root`, `admin`, `elastic`, or another
administrator account.

| Ambari service | DBX type | Read-only account | Result |
| --- | --- | --- | --- |
| `TIDB` | `mysql` | `dbx_readonly`; `SELECT, SHOW VIEW` | connection created and tested |
| `DORIS` | `doris` | `dbx_readonly`; `SELECT_PRIV` on `*.*.*` | connection created and tested |
| `HIVE` | `hive` | OS/Hive user `hive`, no password | connection created and tested |
| `VICTORIAMETRICS` | `victoriametrics` | none | connection created and tested |
| `ETCD` | `etcd` | none | connection created and tested |
| `ZOOKEEPER` | `zookeeper` | none | connection created and tested |
| `ELASTICSEARCH` | `elasticsearch` | `dbx_readonly`; role `dbx_read` (`monitor`, `read`, `view_index_metadata`) | connection created and tested; TLS with `/var/lib/ambari-dbx/certs/elasticsearch-node.crt` |
| `NEBULA` | `nebula` | `dbx_readonly`; no graph-space role yet because the graph has no spaces | connection created and tested; grant `GUEST` per future space |
| `MILVUS` | `milvus` | `dbx_readonly` with role `dbx_read` (`ClusterReadOnly`) | connection created and tested after upgrade to 2.6.7; no root account used |
| `HBASE` | `hbase` | none; filtered read-only HBase REST gateway | connection created and tested via `node2.ambari-cluster.local:8080`; DBX scanner browsing works after the 2026-12-16 gateway fix while row writes and table DDL are blocked by the Nginx proxy; HBase authorization is still disabled |
| `KAFKA` | `mq` (Kafka profile) | none; PLAINTEXT listener, no authorizer/ACL | connection created and tested via `node1.ambari-cluster.local:9092`; DBX `read_only` + `is_production` is the only write guard |
| `ORACLE` | `oracle` | `DBX_READONLY`; `CREATE SESSION`, `SELECT ANY TABLE`, `SELECT ANY DICTIONARY`, `SELECT_CATALOG_ROLE` | connection created and tested via `node4.ambari-cluster.local:1521` service `FREEPDB1`; DBX Oracle agent v0.1.86 installed; no TLS |
| `CLICKHOUSE` | `clickhouse` | `ck` read-only profile (existing account) | connection created and tested via `node2.ambari-cluster.local:8123`; service is sharded across node2-4 with no HA |
| `CLOUDBERRY` | `postgres` | `dbx_readonly`; `pg_read_all_data` and `CONNECT` on database `cloudberry` | connection created and tested via coordinator `node1.ambari-cluster.local:15432`; manual `pg_hba` rule for the DBX host |
| `OCEANBASE` | `mysql` (OceanBase profile) | `dbx_readonly@sys`; `SELECT, SHOW VIEW` | connection created and tested via direct observer `node2.ambari-cluster.local:2881`; three-node MySQL-mode cluster, no OBProxy/TLS |
| `TRINO` | `trino` (Trino agent 0.1.99) | `dbx_readonly` nominal only; Trino HTTP authentication is disabled, so the user name is not a privilege boundary | connection created and tested via coordinator `node4.ambari-cluster.local:8086`; DBX Trino agent 0.1.99 with managed JRE 21; catalog browsing and SQL through DBX verified; no TLS/auth |
| `PRESTO` | `prestosql` (external JDBC plugin) | `dbx_readonly` nominal only; Presto HTTP authentication is disabled, so the user name is not a privilege boundary | connection created and tested via coordinator `node4.ambari-cluster.local:8089`; DBX JDBC plugin 0.1.58 + PrestoSQL JDBC driver 350; catalog browsing and SQL through DBX verified; no TLS/auth |
| `DUCKDB` | `jdbc` (external JDBC plugin + `quack-jdbc` 0.14.1; native DuckDB agent 0.1.46 incompatible) | none; one shared full-access Quack token, no per-user roles | four connections `ambari-dbx-duckdb-node1`..`node4` created and tested for independent node1-node4 instances; each maps to one node; DBX `read_only` + `is_production` only write guard; no TLS |

OceanBase was added after the three-node OCEANBASE service acceptance on
2026-12-16. DBX 0.6.81 exposes OceanBase MySQL mode as `db_type=mysql` with
`driver_profile=oceanbase` (its default port 2883 is the OBProxy port); this
connection uses the direct observer on `node2:2881`. The sys-tenant account
`dbx_readonly@sys` has `SELECT, SHOW VIEW`; no root or other administrator
account is used, and the connection has DBX `read_only=true` and
`is_production=true`. The direct observer has no OBProxy or TLS.

Trino was added on 2026-12-17 after the TRINO service re-acceptance. DBX 0.6.81
supports Trino as `db_type=trino` through its Java agent (`driver_store` entry
`trino`, version **0.1.99**, managed JRE 21). The saved `ambari-dbx-trino`
connection targets the coordinator `node4.ambari-cluster.local:8086`, because
Trino workers do not serve client SQL. Trino in this lab has HTTP but no TLS or
authentication; the connection uses the nominal user name `dbx_readonly` with
no password, and relies on DBX `read_only=true` + `is_production=true`. DBX
schema browsing returned catalogs `system` and `tpch` and the TPCH schemas
(including `tiny`); `/api/query/execute` returned 25 for the TPCH nation count
and the three active nodes from `system.runtime.nodes`.

Presto was added later on 2026-12-17. DBX exposes it as `db_type=prestosql`
through its optional JDBC plugin (`jdbc` v0.1.58) and the PrestoSQL JDBC driver
350 (`io.prestosql:presto-jdbc:350`). The saved `ambari-dbx-presto` connection
targets the coordinator `node4.ambari-cluster.local:8089`, because Presto
workers do not serve client SQL. Presto has HTTP but no TLS or authentication,
so the connection uses the nominal user name `dbx_readonly` with no password and
relies on DBX `read_only=true` + `is_production=true`. The connection carries
the JDBC driver class and JAR path explicitly; DBX catalog browsing returned
`system` and `tpch`, the TPCH schemas (including `tiny`), a TPCH nation count of
25, and all four active Presto nodes.

DuckDB was added on 2026-12-18 after the four-node DUCKDB 2.0.1 Quack service
acceptance. DBX 0.6.81's native DuckDB agent **0.1.46** is installed, but its
Quack client failed to deserialize the 2.0.1 server's `ATTACH` and
`quack_query` responses. The four working connections therefore use DBX's
optional JDBC plugin **0.1.58** with the pinned, third-party experimental
`quack-jdbc` **0.14.1** driver; DBX's Java runtime was also moved from its
minimal managed JRE to the full system JRE 21 because the managed JRE lacks
`java.net.http`. The saved connections are
`ambari-dbx-duckdb-node1` through `ambari-dbx-duckdb-node4`, each with
`db_type=jdbc`, host/port `nodeN.ambari-cluster.local:9494`, `read_only=true`,
`is_production=true`, a stored Quack token as the password, and an empty
username. They are four independent databases, not a distributed instance; a
single connection does not aggregate the four nodes. All four were tested with
catalog browsing and SQL, and persisted across a DBX service restart. A
reported `temp` catalog error was traced to the DBX JDBC plugin's all-catalog
fallback when DuckDB's empty `temp` catalog is listed; the four
connections now set `visible_databases=["duckdb"]` to hide those internal
catalogs, and the real table is `duckdb.ambari_duckdb_runtime.identity`.
Limitations and evidence are in
[dbx-duckdb-connection.md](dbx-duckdb-connection.md).

Hive is included because DBX supports the Hive connection type and `hive`/
`hdfs` users authenticate. The Hive service's authentication is `NONE`, so this
is functional but not a hardened production boundary. `MYSQL_SERVER` under
Hive is the metastore component and was not added as a separate connection.

Milvus onboarding was initially blocked on 2.6.3 by upstream
[milvus-io/milvus#44892](https://github.com/milvus-io/milvus/issues/44892):
the new `dbx_readonly` user failed authentication inside Milvus with
`etcdserver: invalid auth token` even though root worked; a controlled restart
and direct pymilvus login reproduced it. The fix is part of PR #45106 in
2.6.6, but the official 2.6.6 RPM asset is corrupt (payload digest mismatch and
truncated payload). With user approval the service was upgraded to 2.6.7,
whose RPM validates; after the upgrade `dbx_readonly` authenticated and the
DBX connection test succeeded. The upgraded service check and VERSION_CHECK
also completed as 2.6.7.

HBase is served by a scan-capable read-only gateway on node2:8080. The
original read-only sidecar (`hbase rest start -p 8080 -ro`) returned
`rest 0.0.3 ... Version: 2.6.3` and passed DBX's connection test, but it
rejected DBX's `PUT /<table>/scanner` request with 403, so the table browser
could not list rows. On 2026-12-16 the sidecar was replaced by a
loopback-only writable HBase REST backend (`127.0.0.1:18080`) behind an Nginx
method/path filter on node2:8080. The filter allows GET/HEAD/OPTIONS and
scanner management (`PUT`/`POST` scanner creation, `GET`/`DELETE` scanner
IDs); row writes, table creation/deletion and other mutating requests are
rejected at the proxy. The backend is not reachable from other cluster hosts.
The DBX `ambari-dbx-hbase` connection was not changed and remains
`read_only=true` + `is_production=true`. The deployed files are
`tools/systemd/dbx-hbase-rest-backend.service`,
`tools/systemd/dbx-hbase-scan-proxy.service` and
`tools/systemd/dbx-hbase-nginx.conf`; setup and verification details are in
[dbx-hbase-scan-gateway.md](dbx-hbase-scan-gateway.md). The old
`dbx-hbase-rest.service` unit was stopped, disabled and removed. The gateway
is deliberately outside Ambari because the BIGTOP HBase stack has
`HBASE_THRIFT` but no `HBASE_REST` component, and node1:8080 is the Ambari
server. It must be adopted into the cluster's configuration management or
replaced by a proper Ambari component; it is not represented in Ambari's
service inventory.

Kafka is supported by DBX through its Message Queue (`mq`) type and Apache
Kafka driver profile; driver `kafka` v0.1.29 was installed. Ambari KAFKA has a
single broker at `node1.ambari-cluster.local:9092` with a PLAINTEXT listener
and no authorizer/ACL or Kafka principal. The saved connection uses
`db_type=mq`, `driver_profile=kafka`,
`external_config.extra.bootstrapServers=node1.ambari-cluster.local:9092`,
`auth.kind=none`, and DBX `read_only` + `is_production`; no admin account is
used. The first pass of this acceptance checked database/query endpoints and
omitted the MQ profile; that omission is corrected here.

Oracle is supported through DBX's Oracle agent driver, version `0.1.86`. The
driver-manager download and the offline import both timed out on the DBX host,
so the official `dbx-agent-oracle-0.1.86-linux-x64.tar.zst` was downloaded
directly, its `agent-registry.json` and 20,840,448-byte binary were checked
(binary SHA-256
`bd478b4d8152daa4148b84b8ea501f12f337f101dcd30abf293f8d34f854cc45`), and the
verified `agent` binary was installed under
`/var/lib/ambari-dbx/data/agents/drivers/oracle/`. The version was recorded in
`/var/lib/ambari-dbx/data/agents/state.json`, DBX was restarted, and
`/api/agents/installed/oracle` reported `installed=true`,
`installed_version=0.1.86`. The saved connection uses the PDB service name
`FREEPDB1` in the `database` field. The read-only account `DBX_READONLY` was
created in `FREEPDB1`; `SYS` and `SYSTEM` are not used. Oracle listener 1521
has no TLS.

ClickHouse uses DBX's native `clickhouse` type; no agent driver was required.
The saved connection points at `node2.ambari-cluster.local:8123` (HTTP) and
uses the existing `ck` user with the read-only profile. ClickHouse is sharded
across node2, node3 and node4 with one replica per shard; the single DBX
connection addresses node2, and cross-shard queries rely on ClickHouse
cluster functions rather than a load balancer. HTTP traffic is plaintext.

CloudBerry uses DBX's native `postgres` type to the coordinator at
`node1.ambari-cluster.local:15432`, database `cloudberry`. The role
`dbx_readonly` was created with `LOGIN`, granted `pg_read_all_data` and
`CONNECT` on `cloudberry`, and is not a superuser. The CloudBerry
`gpinitsystem` output only allowed `gpadmin` in
`/data/cloudberry/coordinator/gpseg-1/pg_hba.conf`, so a narrow rule
`host all dbx_readonly 192.168.48.3/32 scram-sha-256` was appended manually
and the configuration reloaded. The connection succeeded from the DBX host;
`gpadmin` is not used. This `pg_hba` line is outside Ambari-managed
configuration and must be carried into the CloudBerry mpack or host
configuration management.

## 3. DBX Connection Catalogue

The declarative catalogue is
[`tools/dbx_ambari_connections.json`](../tools/dbx_ambari_connections.json).
The idempotent sync tool is
[`tools/dbx_ambari_connection_sync.py`](../tools/dbx_ambari_connection_sync.py). It upserts by id, never deletes
unrelated connections, rejects any enabled entry without `read_only=true` and
`is_production=true`, and prints no passwords.

Usage on the target host:

```sh
DBX_WEB_URL=http://192.168.48.3:4224 \
  python3 tools/dbx_ambari_connection_sync.py          # dry run / test only
DBX_WEB_URL=http://192.168.48.3:4224 \
  python3 tools/dbx_ambari_connection_sync.py --apply  # save
```

The tool reads the DBX access password from `DBX_WEB_PASSWORD` or
`~/.config/dbx-acceptance.env` (`DBX_PASSWORD`), and per-service read-only
credentials from `~/.config/dbx-service-accounts.env`. Neither file is in the
repository. The catalogue contains only environment-variable names, not
secrets.

The sync tool was run against DBX 0.6.81 for the initial fourteen entries:
`saved=14 failures=0`; all fourteen were enabled, tested and saved, with none
skipped. The OceanBase-only dry run and apply then passed (`saved=1
failures=0`), and a full catalogue dry run at that point reported fifteen
tested connections with zero failures. Trino was added on 2026-12-17 with a
Trino-only run (`--only ambari-dbx-trino --apply`), which reported `tested`,
`saved` and `saved=1 failures=0`. Presto was then added with a Presto-only run
(`--only ambari-dbx-presto --apply`) that also reported `tested`, `saved` and
`saved=1 failures=0`. At that point the catalogue had **seventeen** enabled
entries. The full `--apply` was not rerun after Trino and Presto, so the
earlier connections were not rewritten.

DuckDB was added on 2026-12-18 with four node entries. The DuckDB-only
catalogue dry run (`--only "ambari-dbx-duckdb-node1,ambari-dbx-duckdb-node2,ambari-dbx-duckdb-node3,ambari-dbx-duckdb-node4"`)
reported all four `tested` and `saved=0 failures=0 apply=False`; the catalogue
now has **twenty-one** enabled entries. The four connections were saved
through the same DBX API and the dry run confirms the catalogue entries and
the `DUCKDB_QUACK_TOKEN` secret reference reproduce successfully. A full
catalogue `--apply` was not run after DuckDB was added.

Created connections:

- `ambari-dbx-tidb` — Ambari - TiDB
- `ambari-dbx-doris` — Ambari - Doris
- `ambari-dbx-hive` — Ambari - Hive
- `ambari-dbx-victoriametrics` — Ambari - VictoriaMetrics
- `ambari-dbx-etcd` — Ambari - etcd
- `ambari-dbx-zookeeper` — Ambari - ZooKeeper
- `ambari-dbx-elasticsearch` — Ambari - Elasticsearch (TLS)
- `ambari-dbx-nebula` — Ambari - NebulaGraph
- `ambari-dbx-hbase` — Ambari - HBase
- `ambari-dbx-milvus` — Ambari - Milvus
- `ambari-dbx-kafka` — Ambari - Kafka
- `ambari-dbx-oracle` — Ambari - Oracle
- `ambari-dbx-clickhouse` — Ambari - ClickHouse
- `ambari-dbx-cloudberry` — Ambari - CloudBerry
- `ambari-dbx-oceanbase` — Ambari - OceanBase
- `ambari-dbx-trino` — Ambari - Trino
- `ambari-dbx-presto` — Ambari - Presto
- `ambari-dbx-duckdb-node1` — Ambari - DuckDB node1
- `ambari-dbx-duckdb-node2` — Ambari - DuckDB node2
- `ambari-dbx-duckdb-node3` — Ambari - DuckDB node3
- `ambari-dbx-duckdb-node4` — Ambari - DuckDB node4

A Chrome/Playwright login for the first eleven connections showed their names
in the sidebar; screenshot:
`/home/fireflyer/work/dbx-ambari-connections.png`. The ten connections added
after that screenshot (Oracle, ClickHouse, CloudBerry, OceanBase, Trino,
Presto and the four DuckDB nodes) were verified by connection tests and the
DBX `/api/connection/list` response; a new browser screenshot was not taken.
For OceanBase, `/api/connection/list` returned fifteen connections at that
time and the `ambari-dbx-oceanbase` entry with `driver_profile=oceanbase`, host
`node2.ambari-cluster.local`, port `2881`, username `dbx_readonly@sys`, and
both safety flags true.

For Trino, `/api/connection/list` returned the `ambari-dbx-trino` entry with
`db_type=trino`, host `node4.ambari-cluster.local`, port `8086`, username
`dbx_readonly`, no stored password, and both `read_only` and `is_production`
true. Through that saved connection, DBX's metadata API returned catalogs
`system` and `tpch`, the TPCH schema list (including `tiny`), and
`/api/query/execute` returned `nation_count=25` for
`SELECT count(*) FROM tpch.tiny.nation` and the three active Trino nodes.

For Presto, `/api/connection/list` returned the `ambari-dbx-presto` entry with
`db_type=prestosql`, host `node4.ambari-cluster.local`, port `8089`, username
`dbx_readonly`, no stored password, `jdbc_driver_class=io.prestosql.jdbc.PrestoDriver`,
the managed driver JAR in `jdbc_driver_paths`, and both safety flags true.
Through that saved connection, DBX's metadata API returned catalogs `system`
and `tpch`, the TPCH schema list (including `tiny`), `nation_count=25` for the
TPCH nation count, and all four active Presto nodes.

For DuckDB, `/api/connection/list` returned the four
`ambari-dbx-duckdb-node1`..`node4` entries with `db_type=jdbc`, host
`nodeN.ambari-cluster.local`, port `9494`, username empty,
`jdbc_driver_class=com.gizmodata.quack.jdbc.sql.QuackDriver`, the imported
`quack-jdbc-0.14.1.jar` path, and both `read_only` and `is_production` true.
The native DuckDB agent 0.1.46 is installed but is not used by these
connections. Each connection's DBX metadata returned catalogs `duckdb`,
`system` and `temp`, schemas `main` and `ambari_duckdb_runtime`, and the
`identity` table. `/api/query/execute` returned `v2.0.1` and the matching
node's hostname/port/software version. Details are in
[dbx-duckdb-connection.md](dbx-duckdb-connection.md).

## 4. Driver And Endpoint Verification

- Hive driver `v0.1.64`, NebulaGraph driver `v0.1.5`, and Kafka driver
  `v0.1.29` were installed through the DBX driver manager; etcd and ZooKeeper
  drivers were already installed.
- Oracle agent `v0.1.86` was installed from the verified official package
  after the DBX driver-manager download and offline import timed out; the
  binary and recorded state are described above. DBX then reported the driver
  installed at `0.1.86`. ClickHouse and CloudBerry use DBX native types and
  require no agent driver. OceanBase uses DBX's native MySQL protocol with
  `driver_profile=oceanbase`; no agent driver is required.
- Trino agent `0.1.99` (JAR, managed JRE 21) was installed manually on
  2026-12-17 after the DBX driver-manager installation stalled while downloading
  and the web driver-import route rejected the artifact as "not a linux-x64
  native agent". The official `dbx-agent-trino-0.1.99.tar.zst` (9,821,827
  bytes, SHA-256
  `33bd631c184be665a50613c97eeed08afc647003fa2ab40fb435b9794dad6423`)
  was downloaded separately and verified against the official DBX agent
  registry; its `dbx-agent-trino-0.1.99.jar` (11,111,695 bytes, SHA-256
  `2bfb6322f82b92a6427fc48a86f776767a6e4461abd739463e8a267c0ae08d8b`)
  was installed as
  `/var/lib/ambari-dbx/data/agents/drivers/trino/agent.jar`, recorded in
  `/var/lib/ambari-dbx/data/agents/state.json` as version `0.1.99` with JRE
  `21`, and DBX was restarted. `/api/agents/installed/trino` then reported
  `installed=true`, `installed_version=0.1.99`. The saved state backup is
  `state.json.before-trino-0.1.99`. The online registry currently labels this
  agent with `min_app_version=0.6.82`, while the artifact's embedded registry
  says `0.6.80`; DBX 0.6.81's own agent list offered 0.1.99 and the live
  connection worked, but the pairing should be revalidated before a DBX
  upgrade.
- Presto uses DBX's optional JDBC plugin. JDBC plugin `0.1.58` was installed on
  2026-12-17 from the official `dbx-jdbc-plugin-latest.zip` (9,779,274 bytes,
  SHA-256
  `9d9a9179cc1a649ff5769f09592d2c97c18c6925f440d66a08e2ab228a26ea55`)
  through `/api/jdbc/plugin/install-local`; `/api/jdbc/plugin/status` reported
  installed and compatible. The official PrestoSQL JDBC driver 350
  (`io.prestosql:presto-jdbc:350`, 6,656,599 bytes, SHA-256
  `664a23e517c120c1d5a9bb88b215612b117415b9f1649bc22c48298eaf3f979b`)
  was installed through `/api/jdbc/drivers/prestosql`. On DBX 0.6.81 that
  API wrote the JAR as `presto-jdbc-350.jar.tmp`, so it was not listed by
  `/api/jdbc/drivers` and connection tests failed with "Missing Java class
  io.prestosql.jdbc.PrestoDriver"; the file was renamed to
  `presto-jdbc-350.jar`, the bundle manifest updated, and the driver became
  visible. The saved connection pins `jdbc_driver_class` and
  `jdbc_driver_paths` to
  `/var/lib/ambari-dbx/data/plugins/jdbc/drivers/maven/io.prestosql_presto-jdbc_350/jars/presto-jdbc-350.jar`.
- DuckDB uses the same optional JDBC plugin. The native DuckDB agent
  `0.1.46` is installed, but its Quack client failed against the DuckDB
  `2.0.1` service, including both `ATTACH` and `quack_query`. The third-party
  driver `quack-jdbc-0.14.1.jar` (300,586 bytes, SHA-256
  `8a4dbe8586c2b083514133b724a9e24251fd8a61ac50dd353c535038640bfb19`) was
  imported through `/api/jdbc/drivers`; it is loaded from
  `/var/lib/ambari-dbx/data/plugins/jdbc/drivers/quack-jdbc-0.14.1.jar` with
  driver class `com.gizmodata.quack.jdbc.sql.QuackDriver`. The driver needs a
  JDK 17+ runtime with `java.net.http`; DBX's managed JRE 21 lacks that module,
  so DBX's application-level Java runtime was set to the full system JRE 21 at
  `/usr/lib/jvm/jre-21/bin/java`. The temporary systemd environment drop-in
  used during testing was removed; the DBX service unit is otherwise unchanged.
- Read-only users were verified from the DBX host before onboarding:
  - TiDB `dbx_readonly` logged in through `node3:4000`;
  - Doris `dbx_readonly` logged in through `node3:9030`;
  - Elasticsearch `dbx_readonly` authenticated over HTTPS with the node CA;
  - Nebula `dbx_readonly` authenticated on node3:9669; no graph spaces exist
    yet.
  - Milvus `dbx_readonly` authenticated on the upgraded 2.6.7 service;
  - Kafka has no auth principal; the DBX connection uses `auth.kind=none` and
    was tested against the PLAINTEXT bootstrap endpoint.
  - Oracle `DBX_READONLY` logged into `FREEPDB1` through the listener and the
    DBX Oracle agent;
  - ClickHouse `ck` authenticated with its read-only profile;
  - CloudBerry `dbx_readonly` connected to the coordinator over TCP with the
    new `pg_hba` rule.
  - OceanBase `dbx_readonly@sys` logged in through the direct observer on
    `node2:2881`; `SHOW DATABASES` returned 8 databases including `oceanbase`,
    and `DBA_OB_SERVERS` was visible with 3 servers. The account has
    `SELECT, SHOW VIEW` and no administrator role.
  - Trino has no authentication; DBX sends the nominal `dbx_readonly` user and
    the coordinator accepted metadata and SQL through the saved connection.
  - Presto has no authentication; DBX sends the nominal `dbx_readonly` user and
    the coordinator accepted metadata and SQL through the saved connection.
  - DuckDB has no SQL user accounts; its only credential is the shared
    full-access Quack token, so there is no read-only account login to verify.
    A direct JDBC smoke test authenticated with that token through each of the
    four nodes and read `ambari_duckdb_runtime.identity`.
- Each enabled connection was verified with `POST /api/connection/test`; the
  fifteen-entry full catalogue dry run passed before Trino and Presto were
  added. Trino and Presto were separately tested and saved. Through the saved
  Trino connection DBX returned catalogs `system` and `tpch`, TPCH schemas
  (including `tiny`), the TPCH nation count 25, and the three active nodes from
  `system.runtime.nodes`. Through the saved Presto connection DBX returned
  catalogs `system` and `tpch`, TPCH schemas (including `tiny`), the TPCH nation
  count 25, and all four active Presto nodes.
- Four DuckDB connections were separately tested, saved and verified through
  DBX. For each node, `/api/schema/databases` returned `duckdb`, `system` and
  `temp`; `/api/schema/schemas` returned `main` and `ambari_duckdb_runtime`;
  `/api/schema/tables` returned `identity`; and `/api/query/execute` returned
  `v2.0.1`, the matching node hostname and `software_version=2.0.1`, and one
  identity row. All four still worked after a DBX service restart. A
  DuckDB-only catalogue dry run reported all four `tested` with no failures;
  the full catalogue `--apply` was not rerun. Presto and Trino were
  regression-checked after the Java runtime switch and after the DBX restart;
  their TPCH nation queries both returned 25. The four connections now also
  set `visible_databases=["duckdb"]`; this hides DuckDB's internal
  `system`/`temp` catalogs from the sidebar and avoids the DBX JDBC plugin's
  phantom `temp` table entry. Queries remain possible against fully
  qualified system objects; the backend catalog list is unchanged.
- The sync tool saves each connection with `read_only=true` and
  `is_production=true` and does not print secrets.

## 5. Remaining Work / Blockers

1. **HBase scan gateway** — the `dbx-hbase-rest-backend.service` +
   `dbx-hbase-scan-proxy.service` pair on node2 is outside Ambari. The Nginx
   proxy filters the loopback-only writable backend to keep HBase read-only,
   but this is host-local configuration rather than an Ambari component;
   HBase authentication/authorization is still disabled. Formalize the
   gateway in the service/configuration management or replace it with a
   proper component.
2. **Service authentication** — enable authentication/authorization for Hive,
   HBase, VictoriaMetrics, etcd, ZooKeeper, Kafka, Trino, Presto and DuckDB if
   this is to be a true production boundary. DuckDB in particular has only a
   shared full-access token, not least-privilege roles. DBX read-only protects
   against accidental writes but is not a database privilege boundary.
3. **Per-user isolation** — DBX 0.6.81 cannot provide it. The user chose the
   shared instance; revisit an instance-per-user/group deployment or a DBX
   release with native multi-auth if per-user isolation is required.
4. **Password exposure** — DBX's internal connection-list endpoint returned
   saved password values during acceptance. If DBX is shared, read-only account
   credentials are effectively shared with anyone who knows the DBX access
   password.
5. **Ambari password references** — the Ambari REST API returns PASSWORD
   properties as `SECRET:<type>:<version>:<property>` references, not
   plaintext. Comparisons between those references and the mode-0600 operator
   files (and tests that used the references as passwords) did not establish
   credential drift; the apparent mismatch is an API representation issue. The
   DBX connections use read-only accounts, except DuckDB's shared full-access
   Quack token; service owners should manage and rotate administrative
   credentials through Ambari's secret store.
6. **CloudBerry `pg_hba` drift** — the read-only role needs the manual
   `host all dbx_readonly 192.168.48.3/32 scram-sha-256` line in
   `/data/cloudberry/coordinator/gpseg-1/pg_hba.conf`. A reinstall or
   reinitialization can remove it; carry the rule into the CloudBerry mpack or
   host configuration management.
7. **Agent driver installation path** — the DBX driver-manager download/import
   path did not complete for Oracle (timeout) or Trino (download stalled; the
   web import route only accepts linux-x64 native agents and rejected the JAR
   package). Both working agents were installed manually and recorded in DBX
   state. Retest or repair the driver-manager path before relying on it for
   future upgrades.
8. **OceanBase direct observer and sys tenant** — the connection targets one
   direct observer (`node2:2881`), not an OBProxy or load balancer, and has no
   TLS. Its read-only account is a sys-tenant account with cluster-wide
   `SELECT, SHOW VIEW`. A business tenant plus OBProxy/TLS would be required
   before treating this as a production service boundary.
9. **Trino and Presto have no service-side authentication or TLS** — coordinator
   ports 8086 (Trino) and 8089 (Presto) serve plaintext HTTP and accept any user
   name; `dbx_readonly` is a label, not an account or role. DBX `read_only` +
   `is_production` is the only write guard. Add TLS, authentication and real
   read-only roles before exposing the services outside the trusted network.
10. **PrestoSQL JDBC bundle install workaround** — DBX 0.6.81's
    `/api/jdbc/drivers/prestosql` wrote the JAR as `presto-jdbc-350.jar.tmp`;
    it was renamed to `.jar` and the bundle manifest corrected manually. The
    saved connection also pins `jdbc_driver_paths` to that bundle JAR. Recheck
    both after a DBX/JDBC plugin upgrade or driver reinstall, and repair the
    installer so future installs end in `.jar`.
11. **DBX native DuckDB-agent incompatibility and JDBC dependency** — DBX
    0.6.81's native DuckDB agent `0.1.46` failed to speak the DuckDB `2.0.1`
    Quack protocol (`ATTACH` and `quack_query` both hit the serialization
    error in the native-agent tests). The working connections depend on the
    third-party, experimental `quack-jdbc` `0.14.1` driver in DBX's JDBC
    plugin and on DBX's application Java runtime being set to a full JDK/JRE
    17+ with `java.net.http`. DBX upgrades or data-directory rebuilds must
    preserve/revalidate the imported driver JAR and Java runtime setting.
    If DBX ships a DuckDB 2.0-compatible native agent, prefer migrating to it
    and removing the third-party JDBC dependency.
12. **DuckDB shared full-access token, no TLS and no SQL roles** — each of the
    four independent DuckDB instances shares one service-level Quack token
    that grants full access. There are no per-user database roles, no
    server-enforced read-only mode and no TLS on port 9494. DBX's `read_only`
    and `is_production` flags are client-side protections only. The token is
    stored as the DBX connection password and is exposed by DBX's
    connection-list endpoint like other saved credentials. Restrict the
    cluster network, add TLS and role/token separation, or front DuckDB with
    a read-only proxy before exposing it beyond the trusted lab network.
13. **DBX JDBC plugin phantom table under the DuckDB `temp` catalog** —
    DBX 0.6.81 JDBC plugin 0.1.58 falls back to `getTables(null, ...)` when a
    real catalog has no tables. DuckDB's empty internal `temp` catalog
    therefore showed tables from the `duckdb` catalog, and opening the phantom
    `temp.identity` entry produced `SET schema cannot be set to internal
    schema "temp"`. The same fallback is still present in upstream
    DBX v0.6.83 and main as inspected on 2026-12-18. The workaround applied is
    `visible_databases=["duckdb"]` on all four DuckDB connections, hiding the
    internal catalogs from the sidebar; the correct table path is
    `duckdb.ambari_duckdb_runtime.identity`. A future JDBC plugin fix can
    allow removing that filter. Full evidence is in
    [dbx-duckdb-connection.md](dbx-duckdb-connection.md).

All twenty-one enabled connections are functional with read-only DBX guards;
plaintext service transports, service-side authentication, the manual
CloudBerry `pg_hba` rule and per-user isolation remain production gaps. The
OceanBase connection points at one direct observer (`node2:2881`), not an
OBProxy; its read-only account is a sys-tenant account with cluster-wide
`SELECT, SHOW VIEW`, and it has no TLS. The Trino and Presto connections have
no service-side authentication or TLS, so their `dbx_readonly` names are not
privilege boundaries and DBX `read_only` is the only write guard. The four
DuckDB connections use a shared full-access Quack token over plaintext HTTP;
DBX `read_only` is not enforced by the DuckDB service. The DuckDB native
driver limitation and the experimental JDBC dependency are covered in item 11
and [dbx-duckdb-connection.md](dbx-duckdb-connection.md); the four connections
also set `visible_databases=["duckdb"]` to avoid the phantom internal-catalog
tables described in item 13.

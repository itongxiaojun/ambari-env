# DBX + Ambari Data-Service Connection Plan

Date: 2026-12-15. Scope: add only Ambari services that DBX 0.6.81 can connect
to, intended for multi-user production use. This document records discovery
and the initial decisions. The user later selected Option A (shared single
instance); the current implementation, credentials model and blockers are in
[dbx-ambari-connections-acceptance.md](dbx-ambari-connections-acceptance.md).

## 1. Supported Ambari Services

The DBX 0.6.81 connection manifest (`database-drivers.manifest.json`, served
with the frontend) and the current Ambari service/component inventory were
cross-checked. Ambari currently has 26 services; the DBX-supported subset is:

| Ambari service | DBX type | Endpoint(s) found | DBX runtime / support | Current driver |
| --- | --- | --- | --- | --- |
| `DORIS` | `doris` | `node3.ambari-cluster.local:9030` | native / operate | built-in |
| `ELASTICSEARCH` | `elasticsearch` | `node3.ambari-cluster.local:9200` | native / connect | built-in |
| `ETCD` | `etcd` | `node1/node2/node3.ambari-cluster.local:2379` | agent / connect | installed |
| `HBASE` | `hbase` | `node1:9091` is HBase Thrift; DBX manifest default port is 8080 | native / operate | built-in |
| `HIVE` | `hive` | `node1.ambari-cluster.local:10000` (binary transport) | agent / operate | **not installed** |
| `MILVUS` | `milvus` | `node1.ambari-cluster.local:19530` | native / browse | built-in |
| `NEBULA` | `nebula` | `node3.ambari-cluster.local:9669` | agent / browse | **not installed** |
| `TIDB` | `mysql` (no native TiDB type) | `node3.ambari-cluster.local:4000` | native / operate | built-in |
| `VICTORIAMETRICS` | `victoriametrics` | `node1.ambari-cluster.local:8428` | native / browse | built-in |
| `ZOOKEEPER` | `zookeeper` | `node1/node2/node3.ambari-cluster.local:2181` | agent / connect | installed |

Discovery snapshot addition (2026-12-17): `TRINO` was subsequently accepted and
onboarded. DBX 0.6.81 exposes it as `db_type=trino`, an agent type with default
port 8080; the tested connection uses the Trino Java agent 0.1.99 (managed JRE
21) and coordinator `node4.ambari-cluster.local:8086`. `PRESTO` was also
onboarded as `db_type=prestosql` through the optional JDBC plugin 0.1.58 and
PrestoSQL JDBC driver 350, targeting coordinator
`node4.ambari-cluster.local:8089`. Discovery snapshot addition (2026-12-18):
`DUCKDB` was accepted after the four-node DuckDB 2.0.1 Quack service came
online. DBX 0.6.81's native DuckDB agent 0.1.46 cannot speak the 2.0.1 Quack
protocol; four independent connections (`ambari-dbx-duckdb-node1`..`node4`)
use DBX's JDBC plugin 0.1.58 and `quack-jdbc` 0.14.1. Details are in
[dbx-duckdb-connection.md](dbx-duckdb-connection.md). The table above remains
the 2026-12-15 discovery snapshot.

The DBX driver manager currently reports **57 drivers, 2 installed, 55 not
installed**. `etcd` and `zookeeper` are installed; `Apache Hive` and
`NebulaGraph` are available for installation; the etcd v2 profile is a
separate optional driver. The native types (Doris, Elasticsearch, HBase,
Milvus, VictoriaMetrics, MySQL) need no DBX agent driver, but the Hive and
Nebula agents must be installed before those connections can work.

TCP reachability from the DBX host (node1) was confirmed for Hive 10000, Doris
9030, Elasticsearch 9200, HBase Thrift 9091, Milvus 19530, Nebula 9669, TiDB
4000, VictoriaMetrics 8428, etcd 2379 (all three peers) and ZooKeeper 2181 (all
three peers).

### HBase caveat

DBX advertises a native `hbase` type with default port 8080. Ambari's HBase
component inventory has `HBASE_MASTER`, `HBASE_REGIONSERVER` and
`HBASE_CLIENT`; it has no HBase REST component. On node1, port 8080 is the
Ambari server. The cluster has `hbase.thrift.port=9091` and that port is open,
but the DBX HBase connection form did not expose an explicit port in the first
step and its expected protocol (REST vs Thrift) must be confirmed. HBase is
therefore a **supported DBX type but not yet a verified live connection**.
Do not assume it can connect until the protocol/port or an HBase REST endpoint
is resolved.

### Not DBX connection targets

`HDFS`, `YARN`, `MAPREDUCE2`, `TEZ`, `RANGER`, `HAPROXY`, `OPENLDAP`, `SEATA`,
`K8S`, `JUICEFS`, `MINIO`, `RUSTFS`, `KRB5`, `ONLYOFFICE`, `CLOUDEON`, `DBX`
itself and similar infrastructure/management services are not database/query
endpoints in the DBX 0.6.81 manifest. The `MYSQL_SERVER` component under Hive
is the managed Hive metastore database, not a separate user-facing Ambari
service; it is excluded unless metastore access is explicitly requested.

## 2. Blocking Finding: DBX Has a Single Shared Access Password

DBX 0.6.81 browser-static does not provide per-user login or user management:

- the login page has one password field and no username field;
- `POST /api/auth/login` receives only `{"password": ...}`;
- the rendered "More" menu contains bookmarks, SQL files, schema/data compare,
  backup and MCP settings, but no user or team management entry;
- the installed README exposes only `DBX_PASSWORD` and
  `DBX_DISABLE_PASSWORD`;
- the DBX driver/connection data is a single server-side data directory, so
  connections, saved SQL, history and AI settings are shared by everyone who
  knows the instance password.

The upstream project has an open multi-auth integration change for
local/LDAP/SSO/OIDC/proxy authentication (`t8y2/dbx` PR #15069), which
confirms that this 0.6.81 browser-static build is not a native multi-user
identity server. The DBX "Docker/Web team" model is shared access to one
instance, not per-user isolation.

Consequently, "multi-user production" cannot be met safely by simply adding
all connections to the current single DBX instance and sharing its password.

## 3. Service Authentication Is Also Missing

The current cluster has Ambari security `NONE`, and several data services are
configured without authentication:

- Hive: `hive.server2.authentication=NONE`, `hive.server2.use.SSL=false`;
- HBase: `hbase.security.authentication=simple`,
  `hbase.security.authorization=false`;
- VictoriaMetrics: `require_authentication=false`;
- the inspected Doris, TiDB, Elasticsearch, Milvus, Nebula, etcd and ZooKeeper
  service configurations do not expose an enabled authentication setting.

These values make sense for the present lab, but they are not a production
authorization boundary. Adding these services as DBX connections would turn
DBX (and its shared access password) into unrestricted access to cluster data,
with no per-user attribution and no database-side least-privilege boundary.

## 4. Options

### Option A — Shared team DBX instance (current product model)

One DBX access password; all users share connections and history. Use only
read-only database accounts and enable service-side authentication. This is the
lowest-effort option and matches DBX's current team deployment model, but it
does **not** provide per-user identity, per-user history isolation, or reliable
individual audit in DBX. It is acceptable only if the organization explicitly
accepts shared read-only access.

### Option B — One DBX instance per user or per group

Run separate DBX instances with separate data directories, ports and access
passwords behind an SSO/identity-aware reverse proxy. This gives real isolation
of saved SQL, history and credentials. Each user still needs their own
database account, or a group-specific least-privilege account. This requires a
user/group inventory and additional deployment work.

### Option C — Wait for or deploy native DBX multi-auth

Track the upstream multi-auth work and upgrade when a release with tested
local/LDAP/SSO/OIDC/proxy authentication is available. Do not build production
on an unreviewed open PR.

## 5. Recommendation

For true multi-user production, **Option B or C**, not Option A, was the
recommendation. The user explicitly selected Option A on 2026-12-15; the
implementation record and remaining service-side blockers are in
[dbx-ambari-connections-acceptance.md](dbx-ambari-connections-acceptance.md).

Before creating any connection, the following decisions are required:

1. Is shared access to one DBX instance acceptable, or must each user be
   isolated (Option A vs B)?
2. Which users/groups and identity source (LDAP/SSO) are in scope?
3. Are read-only accounts sufficient, or is write access required?
4. Who will enable database/service authentication and create roles/accounts
   for Hive, Doris, TiDB, HBase, etc.? (Hive currently has `NONE`; HBase has
   `authorization=false`; VictoriaMetrics has auth disabled.)
5. May the DBX Hive and Nebula agent drivers be installed, and may an HBase
   REST endpoint or Thrift-compatible connector be added?

After these decisions the next step is to create a connection catalogue with
placeholder secrets, verify each protocol, and only then write connections.

## 6. Evidence

- `docs/dbx-acceptance.md` — existing single-node DBX deployment and service
  lifecycle acceptance.
- Current Ambari service/component inventory, service configs, and DBX driver
  manifest inspected on 2026-12-15.
- Upstream references:
  - <https://github.com/t8y2/dbx/blob/main/crates/dbx-web/src/auth.rs>
  - <https://github.com/t8y2/dbx/pull/15069>
  - <https://dbxio.com/en/docs/what-is-dbx>
  - <https://dbxio.com/en/docs/faq>

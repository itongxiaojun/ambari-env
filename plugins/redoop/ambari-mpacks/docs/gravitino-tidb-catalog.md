<!--
Licensed to the Apache Software Foundation (ASF) under one or more
contributor license agreements. See the NOTICE file distributed with
this work for additional information regarding copyright ownership.
The ASF licenses this file to You under the Apache License, Version 2.0
(the "License"); you may not use this file except in compliance with
the License. You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
-->

# TiDB as a Gravitino Catalog

- Date: 2026-12-19 (Asia/Shanghai)
- Gravitino: `1.3.0`, Ambari package `gravitino/1.0.0.4`, server on `node1.ambari-cluster.local:8090`
- Metalake: `ambari_acceptance`
- Catalog: `tidb_catalog`
- Provider: `jdbc-mysql`
- TiDB: `node3.ambari-cluster.local:4000`, TiDB 8.5.0 cluster (`TIDB` on node3, `TIKV` on node2, `TIDB_PD` on node1)
- Catalog database: the existing `dbx_crud_test` database
- Credentials: existing TiDB test account from the protected `~/.config/dbx-crud-test-tidb.env` (0600). No password is recorded here.

TiDB is MySQL-protocol compatible, so Gravitino's `jdbc-mysql` catalog is the correct provider. The connector jar
`mysql-connector-j-8.0.33.jar` (SHA-256 `e2a3b2fc726a1ac64e998585db86b30fa8bf3f706195b78bb77c5f99bf877bd9`) was placed in
`/opt/ambari-mpacks/gravitino/1.3.0/catalogs/jdbc-mysql/libs/` on node1. The jar is a deployment dependency and is not
part of the Ambari mpack archive.

## Catalog Creation

The catalog was created through the Gravitino REST API:

```http
POST /api/metalakes/ambari_acceptance/catalogs
Accept: application/vnd.gravitino.v1+json
Content-Type: application/json

{
  "name": "tidb_catalog",
  "type": "relational",
  "provider": "jdbc-mysql",
  "comment": "TiDB via the Gravitino JDBC MySQL catalog",
  "properties": {
    "jdbc-url": "jdbc:mysql://node3.ambari-cluster.local:4000/dbx_crud_test",
    "jdbc-user": "<protected>",
    "jdbc-password": "<protected>",
    "jdbc-driver": "com.mysql.cj.jdbc.Driver"
  }
}
```

Observed response (password omitted by the server):

```json
{"code":0,"catalog":{"name":"tidb_catalog","type":"relational","provider":"jdbc-mysql",
 "properties":{"jdbc-url":"jdbc:mysql://node3.ambari-cluster.local:4000/dbx_crud_test",
 "jdbc-driver":"com.mysql.cj.jdbc.Driver","in-use":"true"}}}
```

## Read Verification

List schemas:

```json
{"code":0,"identifiers":[{"namespace":["ambari_acceptance","tidb_catalog"],"name":"dbx_crud_test"}]}
```

List tables in `dbx_crud_test`:

```json
{"code":0,"identifiers":[{"namespace":["ambari_acceptance","tidb_catalog","dbx_crud_test"],"name":"dbx_crud_test"}]}
```

Load table metadata:

```json
{"code":0,"table":{"name":"dbx_crud_test","columns":[
 {"name":"id","type":"integer","nullable":false},
 {"name":"name","type":"varchar(64)","nullable":false},
 {"name":"age","type":"integer","nullable":false}],
 "properties":{"engine":"InnoDB"},
 "indexes":[{"indexType":"PRIMARY_KEY","name":"PRIMARY","fieldNames":[["id"]]}]}}
```

This proves the Gravitino catalog reaches TiDB, lists its schema and table, and reads column/index metadata.

## TiDB Write Limitation Observed

While preparing a dedicated catalog database and user, TiDB returned:

```text
ERROR 1105 (HY000): tikv disk full
```

TiKV reported `leader diskUsage=AlmostFull` even though PD and TiKV metrics showed roughly 28-30 GiB available. The
empty `gravitino_catalog_test` database that was created before the failure was dropped successfully. No TiDB user or
table was created, and no existing TiDB data was changed. The catalog verification therefore uses the existing
`dbx_crud_test` database and its test account. Resolving TiKV's stale/incorrect disk-full state is a separate TiDB
maintenance task.

## Limits

- Gravitino has no authentication in this deployment; the catalog API is reachable anonymously inside the lab network.
- The TiDB catalog connection has no TLS.
- The catalog was verified for metadata reads. Creating or altering TiDB tables through Gravitino was not executed.
- The TiKV disk-full condition prevents new writes from TiDB and must be resolved before write-through tests.

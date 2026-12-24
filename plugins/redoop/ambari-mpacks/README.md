
<!--
Licensed to the Apache Software Foundation (ASF) under one
or more contributor license agreements. See the NOTICE file
distributed with this work for additional information
regarding copyright ownership. The ASF licenses this file
to you under the Apache License, Version 2.0 (the
"License"); you may not use this file except in compliance
with the License. You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
-->

# Ambari Third-Party Management Packs

English | [简体中文](README.zh-CN.md)

> **Consolidated snapshot:** This copy was collected from
> `fireflyer@192.168.100.103` into the `ambari-env` repository on 2026-12-15.
> It contains exactly one package per service: the worktree-only packs `dbxio`,
> `haproxy`, `k8s` and `rustfs`, and the newer `minio` 1.1.0.0. The legacy
> GENERIC/ARM64 `elasticsearch`, `minio-bigtop`, `minio-generic` and
> `rustfs-bigtop` variants were removed. The former `elasticsearch-bigtop`
> package and `ELASTICSEARCH_BIGTOP/1.0` extension were renamed to
> `elasticsearch` and `ELASTICSEARCH/1.0`. See [SOURCES.md](SOURCES.md) for the
> exact package versions, source branches and commits. `release.json` is the
> authoritative index for this copy.

> **REDOOP 9.2.0 variant (branch `redoop/9.2.0-mpacks`):** This tree is a copy
> of the local BIGTOP mpack source prepared for the REDOOP/9.2.0 stack. All 36
> service packs that previously declared `BIGTOP/3.3.0` now declare
> `REDOOP/9.2.0`. The first ten migrated packs use incremented versions:
> `doris` 1.0.2.1, `elasticsearch` 1.1.0.1, `etcd` 1.0.0.2, `juicefs`
> 1.0.0.5, `minio` 1.1.0.2, `nebula` 1.0.0.3, `onlyoffice` 1.0.0.4,
> `seata` 1.0.0.2, `tidb` 1.0.0.4, and `trino` 1.0.2.3. The other 26 packs
> keep their existing versions. MinIO and Trino were imported, enabled,
> installed, started, and service-checked on the REDOOP 9.2.0 Ambari cluster;
> all migrated packs were statically validated and built.

This repository holds independently versioned third-party management packs for
Apache Ambari. It contains service definitions, configuration templates, and
runtime installers; the `ambari-mpack` authoring and HTTP client tool lives in
Ambari core. A pack describes how Ambari manages a service. Importing a pack
does **not** install that service on any host.

## Scope And Compatibility

The current basic acceptance target is Rocky Linux 8 on aarch64 with systemd. The MinIO BIGTOP, Cloudeon platform, Elasticsearch BIGTOP and Seata BIGTOP extensions are additionally validated on Rocky Linux 8 x86_64; the Milvus BIGTOP extension completed a single-node live acceptance on Rocky Linux 8 x86_64 (embedded etcd on 12479 because ETCD owns 2379 and TiDB PD owns 12379); the Nebula BIGTOP extension completed a three-component live acceptance on Rocky Linux 8 x86_64; the etcd BIGTOP extension completed a three-member live acceptance; Doris 4.1.5 selects x86_64 or aarch64 per host and completed a single-FE/single-BE live acceptance on x86_64 (BE HTTP port 8041 because YARN owns 8040); the OnlyOffice extension completed a single-node live acceptance on Rocky Linux 8 x86_64; the TiDB extension (TiDB, TiKV and PD 8.5.0) completed a single-instance live acceptance on Rocky Linux 8 x86_64; the JuiceFS BIGTOP extension completed single-client and two-client shared-volume live acceptance with real FUSE mounts on Rocky Linux 8 x86_64; the Oracle AI Database 26ai extension (Free edition) completed a single-node live acceptance on Rocky Linux 8 x86_64 (one instance; no RAC, Data Guard or TLS); the Trino 483 extension completed a three-node live acceptance on Rocky Linux 8 x86_64 (node4 coordinator, node2/node3 workers, Java 25); the Presto 0.300 extension completed a four-node live acceptance on Rocky Linux 8 x86_64 (node4 coordinator, node1/node2/node3 workers after adding node1, Java 17); the other packages remain aarch64-validated only.
Ubuntu definitions are retained but were not exercised in the current acceptance
run. The component READMEs and [acceptance records](docs/five-component-implementation.md)
describe tested versions, host prerequisites, topology limits, and remaining
security gaps. These basic tests are not a production or HA certification.

The complete store contains one shared package and thirty-nine service packages:

| Package | Role and important prerequisite | Details |
| --- | --- | --- |
| `generic-base` | Shared definitions used by the service packs | [Package](mpacks/generic-base/) |
| `nginx` | OS-managed Nginx, without Hadoop or stack-select | [Package](mpacks/nginx/) |
| `postgresql` | OS-managed PostgreSQL, without Hadoop or stack-select | [Package](mpacks/postgresql/) |
| `rancher` | Rancher v2.16.0 management server deployed with Helm into the existing bigtop K8S cluster; single server and dedicated Traefik ingress, not yet live-tested | [README](mpacks/rancher/README.md) |
| `kyuubi` | Extends the REDOOP 9.2.0 Spark, Hadoop, and ZooKeeper environment | [README](mpacks/kyuubi/README.md) |
| `airflow` | Isolated Python environment and an external PostgreSQL 14-18 database | [README](mpacks/airflow/README.md) |
| `celeborn` | Pinned official binary; basic single-master topology | [README](mpacks/celeborn/README.md) |
| `dolphinscheduler` | Service-specific runtime and configuration | [README](mpacks/dolphinscheduler/README.md) |
| `trino` | Trino 483 service extension for REDOOP/9.2.0; Java 25 prerequisite; one coordinator plus one or more workers (1.0.2.3 requires at least one); Linux x86_64 and aarch64 launchers; 1.0.2.3 validated on node4 coordinator + node2/node3 workers, service/components STARTED, service check passed; HAProxy portal `Trino UI` at `:18123/ui/` (28 links after separate Presto addition), current service config v1 `http-server.process-forwarded=true`; component start/stop, add/remove, service uninstall/re-add tested; Nexus program and plugin published; DBX connection `ambari-dbx-trino` added with Trino agent 0.1.99, catalog browsing and SQL verified, no TLS/authentication | [README](mpacks/trino/README.md) |
| `presto` | Presto 0.300 service extension for REDOOP/9.2.0 on x86_64; Java 17 prerequisite; coordinator (node4) + three workers (node1/node2/node3); TPCH catalog only; final 1.0.0.3 deployed and accepted — node1 added via request 979, four-node STOP/START 989/990, final SERVICE_CHECK 991, VERSION_CHECK 992-995, `system.runtime.nodes` four active nodes; Nexus `ambari-env/presto/1.0.0.3/`; DBX connection `ambari-dbx-presto` added with JDBC plugin 0.1.58 + PrestoSQL JDBC 350, catalog and SQL verified | [README](mpacks/presto/README.md) / [acceptance](docs/presto-acceptance.md) |
| `doris` | Apache Doris 4.1.5 single FE/BE for REDOOP/9.2.0; per-host x86_64 or aarch64 official archive; x86_64 single-FE/single-BE live acceptance completed | [README](mpacks/doris/README.md) |
| `duckdb` | DuckDB 2.0.1 multi-node Quack service for REDOOP/9.2.0 on Rocky Linux 8 x86_64; `DUCKDB_SERVER` cardinality 1+, one independent instance per host, shared token, all-host native query check and per-host applied-configuration marker; final 1.0.0.2 deployed on node1-node4, SERVICE_CHECK 1055 and VERSION_CHECK 1049-1052 passed, data/isolation/restart/drift/restore tested; Nexus plugin and program artifacts published and anonymously verified; 15 static files, 17 package tests, full suite 840 tests OK (1 skipped); DBX connections `ambari-dbx-duckdb-node1..4` added via JDBC plugin 0.1.58 + `quack-jdbc` 0.14.1 (native DuckDB agent 0.1.46 incompatible), API and DBX-restart checks passed, shared full-access token / no TLS; 2026-12-18 external DuckDB 2.0.1 client wrote and read 10,000 rows in RustFS S3 Tables `lakehouse.duckdb_10k` | [README](mpacks/duckdb/README.md) / [acceptance](docs/duckdb-acceptance.md) / [install](docs/duckdb-install.md) / [DBX](docs/dbx-duckdb-connection.md) / [RustFS Iceberg](docs/duckdb-rustfs-iceberg-acceptance.md) |
| `minio` | MinIO RELEASE.2021-04-22T15-44-28Z extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; single-node and multi-node (MNMD) support, 4×1 live acceptance completed | [README](mpacks/minio/README.md) |
| `elasticsearch` | Elasticsearch 8.19.5 extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; single-node or multi-node (shared CA TLS), live acceptance recorded | [README](mpacks/elasticsearch/README.md) |
| `etcd` | etcd 3.5.18 extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; three-member live acceptance completed, HTTP-only lab topology, real multi-member service check | [README](mpacks/etcd/README.md) |
| `seata` | Apache Seata 2.5.0 TC server extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; single-node file mode, console not included | [README](mpacks/seata/README.md) |
| `gravitino` | Apache Gravitino 1.3.0 metadata lake server extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; one `GRAVITINO_SERVER`, JDK 17, HTTP/UI 8090, embedded H2 entity store by default with optional external JDBC; single server without HA, authentication or authorization; deployed on node1 with final SERVICE_CHECK 1097 and VERSION_CHECK 1098 APPLIED, stop/start and H2 metalake retention verified; HAProxy portal entry `Gravitino UI` at 18105/ui verified over HTTP; browser UI click-through pending; 1.0.0.5 adds the 17-field Ambari monitoring configuration for Pinpoint/SkyWalking Java Agents, with SkyWalking end-to-end verified and Pinpoint end-to-end verification blocked by a pre-existing HDFS/HBase outage | [README](mpacks/gravitino/README.md) / [acceptance](docs/gravitino-acceptance.md) / [monitoring acceptance](docs/gravitino-monitoring-acceptance.md) |
| `seatunnel` | Apache SeaTunnel 3.1.0 Zeta hybrid-cluster extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; JDK 17, REST API v2/Web UI on 18081, HTTP Basic Auth, local-file checkpoints, cross-node service check, FakeSource→Console smoke test, and automatic HAProxy route at 18116 | [README](mpacks/seatunnel/README.md) |
| `skywalking` | Apache SkyWalking 11.1.0 OAP plus independent Horizon UI 1.1.0/Node.js 24.24.0 LTS component for REDOOP/9.2.0 on Rocky Linux 8 x86_64; JDK 17; `SKYWALKING_SERVER` and `SKYWALKING_UI` cardinality 1; REST/GraphQL 12800, gRPC 11800, external Elasticsearch 8.19.5 HTTPS. Final `skywalking/1.1.0.1` is deployed on node1 with service/components `STARTED` and effective snapshot `eace2cc8…`. Ambari rejected adding a component to a deployed service, so the service metadata was backed up, stopped/deleted and re-added with both components under the user-approved plan B. `1.1.0.0`'s live OAP template check (420 templates, about 1.52 MB) exceeded a 1 MiB cap; `1.1.0.1` fixes it. Final SERVICE_CHECK 1229, VERSION_CHECK 1230/1231, HAProxy refresh/check 1232/1233 and admin login through portal 18123 passed. 20-file static validation, 25 package tests, 875-test full run (9 failures/6 errors), reproducible builds (mpack `68269585…`, bundle `0797644d…`). Nexus 1.1.0.1 not published; browser click-through not executed. | [README](mpacks/skywalking/README.md) / [UI acceptance](docs/skywalking-ui-acceptance.md) / [UI install](docs/skywalking-ui-install.md) / [UI development](docs/skywalking-ui-development.md) / [1.0.0.1 acceptance](docs/skywalking-acceptance.md) |
| `streampark` | Apache StreamPark 2.1.7 console extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; single-server H2 or multi-server shared MySQL-compatible metadata and workspace, JDK 17, required Ambari admin password; deployed on node1/node2 and live acceptance completed | [README](mpacks/streampark/README.md) |
| `clickhouse` | ClickHouse 26.8.66.20 LTS multi-server extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; `CLICKHOUSE_SERVER` `1+`, required external ZooKeeper, one shard per host and one replica (sharded, not HA); native 9100/HTTP 8123/interserver 9009; native config/users content editors, required admin/read-only/cluster passwords, a per-host configuration digest and real all-node HTTP service check; three-node live acceptance completed | [README](mpacks/clickhouse/README.md) |
| `cloudberry` | Apache CloudBerry (Incubating) 2.2.0 extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; official RPM, optional standby and primary/mirror segments, gpadmin SSH bootstrap, gpinitsystem and gpconfig runtime settings; final 1.0.0.2 fixes OpenSSH host-key generation and coordinator-first STOP ordering; live on ambari-cluster with 4 primary + 4 mirror + standby, checks passing; Nexus published; 1.0.0.3 adds an optional `CLOUDBERRY_PXF` component (PXF 2.2.0 RPM, Java 17, S3 server config, start/stop/status/version), statically validated and built but not live-deployed; 2026-12-18 native `s3` protocol CSV external-table 10,000-row write/read tested in a separate DB with PXF absent; CloudBerry ↔ DuckDB bidirectional CSV exchange verified, native Parquet rejected; PXF 2.2.0 installed separately and RustFS Parquet read verified (10,000 rows) | [README](mpacks/cloudberry/README.md) / [S3 acceptance](docs/cloudberry-rustfs-s3-acceptance.md) / [DuckDB exchange](docs/cloudberry-duckdb-rustfs-acceptance.md) / [PXF Parquet](docs/cloudberry-pxf-rustfs-parquet-acceptance.md) |
| `milvus` | Milvus 2.6.3 Standalone extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64 from the official amd64 RPM; single-node live acceptance completed, embedded etcd port configurable to avoid the ETCD 2379 conflict | [README](mpacks/milvus/README.md) |
| `nebula` | NebulaGraph 3.8.0 extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; metad/storaged/graphd live acceptance completed (glibc detection no longer depends on `platform.libc_ver`); 1.0.0.3 removes stale per-role PID files before start so Ambari Service Auto Start can recover components after host/container restart; Nexus plugin `ambari-env/nebula/1.0.0.3/` published (8 files, anonymous SHA-256 verified) | [README](mpacks/nebula/README.md) / [autostart](docs/nebula-redoop92-autostart.md) / [Nexus](http://192.168.100.103:8081/repository/raw/ambari-env/nebula/1.0.0.3/) / [evidence](docs/evidence/nebula-1.0.0.3/README.md) |
| `juicefs` | JuiceFS 1.4.2 FUSE client extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; metadata engine and object storage remain external; single-client and two-client shared-volume live acceptance completed (SQLite and shared etcd metadata, existing MinIO bucket, FUSE mounts) | [README](mpacks/juicefs/README.md) |
| `onlyoffice` | OnlyOffice document server 9.0.2 extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; Nginx, PostgreSQL, RabbitMQ and Redis are external same-host prerequisites; single-node live acceptance completed on node2 (RabbitMQ from GitHub, msttcore fonts from rpmfind, default optional plugins not installed) | [README](mpacks/onlyoffice/README.md) |
| `tidb` | TiDB, TiKV and PD 8.5.0 extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; PD is required, single-instance live acceptance completed (PD 12379/12380 because ETCD owns 2379/2380) | [README](mpacks/tidb/README.md) |
| `oceanbase` | OceanBase Database Community Edition 4.4.2.3 LTS observer extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; `OCEANBASE_SERVER` `1+`, native `-o` content editor, sys bootstrap, live per-host `DBA_OB_SERVERS`/`GV$OB_PARAMETERS` checks; **final 1.0.0.2 deployed on node2/node3/node4 in three zones with SERVICE_CHECK/VERSION_CHECK `APPLIED`; config drift/stop-start/data retention verified; Nexus `ambari-env/oceanbase/1.0.0.2/` published; browser UI not executed**, no OBProxy/OBAgent/OCP/tenant management/HA | [README](mpacks/oceanbase/README.md) |
| `maxkey` | MaxKey 4.2.0 multi-node IAM/SSO extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; `MAXKEY_SERVER` cardinality `1+`, JDK 21 and nginx per host, external OceanBase through the required `OCEANBASE` service (MySQL protocol; no bundled MySQL), required database/admin passwords and two shared JWT secrets; final **1.1.0.2** fixes first-start marker ordering and the Chrome login-page flicker caused by sub-512-bit JWT secrets (captcha HS512 signing failure and reload loop); live on node1/node3 with both component hosts `STARTED`, final SERVICE_CHECK/VERSION_CHECK `APPLIED`, headless Chrome login-page load without reload loop, Nexus published; interactive admin login and saved-config drift not repeated in the final pass | [README](mpacks/maxkey/README.md) |
| `openldap` | Standalone OpenLDAP 2.6.16 built from the pinned source archive | [README](mpacks/openldap/README.md) |
| `kerberos` | Single-master MIT Kerberos KDC with a service-owned local database (default) or optional OpenLDAP kldap backend; the REDOOP 9.2.0 KERBEROS client remains separate | [README](mpacks/kerberos/README.md) |
| `cloudeon` | Ambari service extension that installs the CloudEon v2.0.0-beta.2 platform server; single server, H2/MySQL, external Kubernetes registration | [README](mpacks/cloudeon/README.md) |
| `dbxio` | DBX Web 0.6.81 extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; single server, port 4224, requires `DBX_PASSWORD` | [README](mpacks/dbxio/README.md) |
| `haproxy` | HAProxy 3.4.9 service extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; single server, managed config editor, stats page, service portal and component endpoint overrides (`component_endpoints`, 1.0.0.10) | [README](mpacks/haproxy/README.md) |
| `k8s` | Kubernetes 1.37.4 extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; single control plane with optional workers | [README](mpacks/k8s/README.md) |
| `rustfs` | RustFS 1.0.7 extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; single-node and multi-node (MNMD) support, 4×1 lab acceptance completed | [README](mpacks/rustfs/README.md) |
| `oracle` | Oracle AI Database 26ai 23.26.4 (Free edition) single-instance extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; one `ORACLE_SERVER`, CDB `FREE`/PDB `FREEPDB1`, listener 1521, no RAC/Data Guard/TLS/APEX; single-node live acceptance completed | [README](mpacks/oracle/README.md) |
| `haiplatform` | Development version `1.0.0.4` for REDOOP/9.2.0 on Rocky Linux 8 x86_64: one `HAIPLATFORM_SERVER` plus external multi-node Kubernetes training/Jupyter/manager node validation and Namespace/RBAC; dedicated private containerd + Docker 29.7.2 + Compose v2.40.3; Nexus image mirror `7589fb1@sha256:cd6870…`; generated `override.toml`/first-run `init.sql`/`docker-compose.yaml`; 18 package tests, local only. Target host `192.168.100.103` became unreachable before final build/import/deployment; no successful `HAIPLATFORM` service is currently deployed | [README](mpacks/haiplatform/README.md) |
| `jumpserver` | JumpServer Community Edition 5.2.1 single-node extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; one `JUMPSERVER_SERVER`, private Docker daemon and official installer, native `config.txt` editor with four required PASSWORD properties, public health/web service check; static validation and build only, **not deployed** | [README](mpacks/jumpserver/README.md) |
| `openbao` | OpenBao 2.7.4 (MPL-2.0) secrets manager extension for REDOOP/9.2.0 on Rocky Linux 8 x86_64; single `OPENBAO_SERVER` host with integrated Raft, HTTP-only lab listener 8200/8201, Shamir initialization, built-in UI and KV-applied marker; final 1.0.0.1 (1.0.0.0 failed live start due init API timeout) deployed on node1 and accepted: 25 package tests on Python 3.10/3.6, SERVICE_CHECK/VERSION_CHECK, stop/start persistence and config-drift detection; HAProxy portal link OpenBao UI at http://192.168.100.103:18115/ui/ added via REFRESH_PROXY_CONFIG 1264/task 3363 and HAPROXY_SERVICE_CHECK 1265/task 3364 (34 links, host nginx publishes 18100-18133); Nexus plugin/program verified; browser UI click-through, multi-node HA, TLS and production secret custody not implemented | [README](mpacks/openbao/README.md) / [acceptance](docs/openbao-acceptance.md) / [install](docs/openbao-install.md) |

The StreamPark implementation, test and packaging record is in [docs/streampark-acceptance.md](docs/streampark-acceptance.md); live multi-server acceptance is complete.
The OpenBao implementation, packaging and single-node acceptance record is in [docs/openbao-acceptance.md](docs/openbao-acceptance.md); installation notes are in [docs/openbao-install.md](docs/openbao-install.md). RustFS 1.0.7 is integrated with OpenBao OIDC for Console SSO and STS permissions via the `rustfs-console` client and RustFS built-in policy names mapped from OpenBao groups; see [docs/openbao-rustfs-oidc-acceptance.md](docs/openbao-rustfs-oidc-acceptance.md) and [docs/openbao-rustfs-oidc-evidence.json](docs/openbao-rustfs-oidc-evidence.json). The pinned SSO console origin is http://192.168.100.103:18134/rustfs/console/.
The ClickHouse implementation, test, packaging and three-node live acceptance record is in [docs/clickhouse-acceptance.md](docs/clickhouse-acceptance.md); the installation guide is [docs/clickhouse-install.md](docs/clickhouse-install.md). The final package is `clickhouse/1.1.0.2`; services `CLICKHOUSE`/`CLICKHOUSE_SERVER` are `STARTED` on node2, node3 and node4 and the final service check is `APPLIED`.
The CloudBerry implementation, test, packaging, temporary-container and live Ambari acceptance record is in [docs/cloudberry-acceptance.md](docs/cloudberry-acceptance.md). The final 1.0.0.2 release is live on `ambari-cluster`; browser UI acceptance is pending. The follow-up CloudBerry + RustFS native `s3` protocol CSV external-table test (10,000 rows written and read, four segments verified, PXF absent) is in [docs/cloudberry-rustfs-s3-acceptance.md](docs/cloudberry-rustfs-s3-acceptance.md). The further CloudBerry + DuckDB + RustFS CSV exchange test is in [docs/cloudberry-duckdb-rustfs-acceptance.md](docs/cloudberry-duckdb-rustfs-acceptance.md): DuckDB writes four 2,500-row CSV splits read by CloudBerry, DuckDB reads CloudBerry's CSV, CloudBerry joins both sources, and native Parquet is rejected. PXF 2.2.0 was then installed on all four nodes and a DuckDB-written Parquet file was read through `PROFILE=s3:parquet` as 10,000 rows; the HAProxy S3 endpoint was unavailable so PXF used a direct RustFS node, and PXF is not Ambari-managed. See [docs/cloudberry-pxf-rustfs-parquet-acceptance.md](docs/cloudberry-pxf-rustfs-parquet-acceptance.md).
The Oracle AI Database 26ai implementation, test, packaging and single-node live acceptance records are in [docs/oracle-acceptance.md](docs/oracle-acceptance.md) (1.0.0.2 behavior) and [docs/oracle-display-name-acceptance.md](docs/oracle-display-name-acceptance.md) (1.0.0.3 display-name update); only the single-instance Free edition path is supported.
The DuckDB 2.0.1 multi-node implementation, install/upgrade notes and four-node live acceptance are in [docs/duckdb-acceptance.md](docs/duckdb-acceptance.md) and [docs/duckdb-install.md](docs/duckdb-install.md). The final package is `duckdb/1.0.0.2`; service `DUCKDB` and component `DUCKDB_SERVER` are `STARTED` on node1-node4, final effective snapshot `5977baa4…`; Nexus `ambari-env/duckdb/1.0.0.2/` and `ambari-env/duckdb/2.0.1/` were published and anonymously verified. This is four independent DuckDB instances, not a distributed database; browser UI acceptance was not performed. The four DBX connections `ambari-dbx-duckdb-node1`..`node4`, the native DuckDB agent incompatibility and the pinned JDBC workaround are recorded in [docs/dbx-duckdb-connection.md](docs/dbx-duckdb-connection.md). The connections hide DuckDB's internal `system`/`temp` catalogs in the DBX sidebar (`visible_databases=["duckdb"]`) to avoid the DBX JDBC plugin's phantom-table fallback and the reported `SET schema ... "temp"` error; see section 5.1 of that record. An external DuckDB 2.0.1 client test created and read back the 10,000-row RustFS S3 Tables/Iceberg table `lakehouse.duckdb_10k`; it used the standalone CLI with the Iceberg extension, not the Ambari service database or DBX connections. The result and limits are in [docs/duckdb-rustfs-iceberg-acceptance.md](docs/duckdb-rustfs-iceberg-acceptance.md).
The JumpServer Community Edition 5.2.1 implementation, tests and build verification are in [docs/jumpserver-acceptance.md](docs/jumpserver-acceptance.md). The first version is single-node and uses a private Docker daemon; no Ambari import, cluster deployment, browser UI or Nexus publication was performed.
The HAI Platform 1.0.0 implementation, tests and live-attempt record are in [docs/haiplatform-acceptance.md](docs/haiplatform-acceptance.md). The source is at version 1.0.0.4 with a single all-in-one server, multi-node Kubernetes node validation, a dedicated private containerd/Docker runtime and the HAI image mirrored to Nexus Docker. Ambari imports/enables and several ADD_SERVICE attempts were performed, but no live deployment succeeded; the target host became unreachable before the final 1.0.0.4 build, deployment, raw Nexus publication and browser UI acceptance.
The OceanBase Community Edition 4.4.2.3 observer implementation, tests, deterministic build, three-node Ambari deployment and acceptance record is in [docs/oceanbase-acceptance.md](docs/oceanbase-acceptance.md). The final active package is `oceanbase/1.0.0.2`: service `OCEANBASE` and component `OCEANBASE_SERVER` are `STARTED` on node2/node3/node4 (three zones), final SERVICE_CHECK 630/task 1170 and VERSION_CHECK 631/tasks 1171–1173 are `APPLIED`; saved-configuration drift, STOP/START recovery and SQL data retention passed; Nexus `ambari-env/oceanbase/1.0.0.2/` was verified by anonymous GET and SHA-256. Browser UI acceptance was not performed.
The MaxKey 4.2.0 implementation, tests, deterministic builds, isolated OceanBase validation, two-node live acceptance and Chrome flicker fix are recorded in [docs/maxkey-acceptance.md](docs/maxkey-acceptance.md). Final package `maxkey/1.1.0.2`; service `MAXKEY` and both `MAXKEY_SERVER` hosts `STARTED`; final SERVICE_CHECK 792 and VERSION_CHECK 793/794 `APPLIED`; Nexus `ambari-env/maxkey/1.1.0.2/` and program artifacts under `ambari-env/maxkey/4.2.0/` verified. Chrome login-page load was verified without a reload loop; interactive admin login and a final saved-config drift/retention pass were not repeated.

The Kerberos KDC lab acceptance record is in [docs/kerberos-acceptance.md](docs/kerberos-acceptance.md). The optional OpenLDAP-backend container acceptance is in [docs/kdc-ldap-acceptance.md](docs/kdc-ldap-acceptance.md).
The MinIO BIGTOP lab acceptance record is in [docs/minio-20210422-acceptance.md](docs/minio-20210422-acceptance.md).
The Cloudeon platform extension lab acceptance record is in [docs/cloudeon-acceptance.md](docs/cloudeon-acceptance.md).
The Elasticsearch BIGTOP lab acceptance record is in [docs/elasticsearch-acceptance.md](docs/elasticsearch-acceptance.md).
The Doris single-FE/single-BE lab acceptance record is in [docs/doris-acceptance.md](docs/doris-acceptance.md).
The etcd, Seata, Milvus, Nebula and JuiceFS implementation, test and packaging records are in [docs/etcd-acceptance.md](docs/etcd-acceptance.md), [docs/seata-acceptance.md](docs/seata-acceptance.md), [docs/milvus-acceptance.md](docs/milvus-acceptance.md) and [docs/nebula-acceptance.md](docs/nebula-acceptance.md) and [docs/juicefs-acceptance.md](docs/juicefs-acceptance.md). The etcd record includes a completed three-member live acceptance; the Seata record includes its live single-node acceptance; The Milvus record includes a completed single-node live acceptance; The Nebula record includes a completed three-component live acceptance; The JuiceFS record includes completed single-client and two-client shared-volume live acceptance with real FUSE mounts. The ONLYOFFICE implementation, test and packaging record is in [docs/onlyoffice-acceptance.md](docs/onlyoffice-acceptance.md); its single-node live acceptance on node2 is complete. The TiDB implementation, test, packaging and single-instance live acceptance record is in [docs/tidb-acceptance.md](docs/tidb-acceptance.md).

`release.json` is the authoritative index of package paths and exact management
definition versions. These versions are **not** observations of installed host
software. `profiles/infrastructure.json` selects only `generic-base`, `nginx`,
and `postgresql` when a smaller bundle is needed. `tooling.lock` records the
compatible authoring tool and manifest schema versions.

## Build A Store Bundle

Use Python 3.10 or newer in an isolated environment and install the compatible
`ambari-mpack` tool from an Ambari core checkout. Check `tooling.lock` before
choosing a tool version. With a virtual environment already activated:

```sh
python3 -m pip install /path/to/ambari/dev-support/mpack
ambari-mpack --help
```

From this repository root, validate a pack and build all versions selected by
`release.json`:

```sh
ambari-mpack --json validate mpacks/nginx
ambari-mpack --json build --all --repository . --output dist --bundle mpackstore
```

The build produces individually versioned archives under `dist/` and the
transport bundle `dist/mpackstore.bundle.tar.gz`. Keep the bundle intact for
distribution. To build only the infrastructure profile, replace `--all` with
`--profile infrastructure` and choose a distinct bundle name. To select specific
packs, use `--packs generic-base,nginx,postgresql` instead. Include every
required dependency in a bundle unless it is already imported on the target
Server. These selection modes read the same exact versions from `release.json`;
building a bundle does not contact an Ambari Server.

## Import And Select Services

Use an Ambari Server that supports the HTTP Management Packs API. In the Ambari
UI, open **Management Packs**, upload `dist/mpackstore.bundle.tar.gz`, and choose
**Import Packages**. Import registers the complete store without enabling
definitions or running package hooks. Then open **Available Services**, select
the desired services, and choose a new cluster or a compatible existing cluster.
The Server resolves required provider packages and extension bindings; selecting
one service does not deploy every service in the bundle.

The equivalent HTTP-only CLI import is:

```sh
ambari-mpack --server "$AMBARI_SERVER_URL" import dist/mpackstore.bundle.tar.gz
ambari-mpack --server "$AMBARI_SERVER_URL" services
```

Set `AMBARI_SERVER_URL` to the target server before running these commands. For
HTTPS with a private CA, pass `--ca-file` to the CLI. The CLI prompts for the
Ambari password in an interactive terminal; do not put it
in a command line or repository file. For automation, provide `AMBARI_PASSWORD`
through a protected environment or secret store. The import command waits for
the operation by default. Keep its exact operation ID and inspect it with
`ambari-mpack --server "$AMBARI_SERVER_URL" operations show OPERATION_ID` if
diagnosis is needed. An interrupted submission can be resumed with `operations
resume SUBMISSION_ID`; do not infer completion from upload success alone.

## Configuration, Updates, And Recovery

The [configuration file guide](docs/content-configuration.md) covers the full
content editors for all ten services and migration from scalar values. Existing
saved content is not silently regenerated from package defaults. An imported
newer package does not automatically replace active definitions or upgrade host
software; activation and deployment are separate operations. Publish a new
package version and update `release.json` when definitions change, rather than
replacing an existing versioned archive.

Package hooks that execute during online activation must declare
`scope: "DEFINITIONS"` and respect their package boundary. This declaration is
not a sandbox for arbitrary code. The PostgreSQL reference's BACKUP creates a
verified, operation-associated archive; RESTORE requires an explicit isolated
target and will not overwrite the source database. Automatic failover,
multi-instance identity, and arbitrary frontend plugins are not provided.

This repository's commands do not directly modify the Ambari Server filesystem
or database. Configure runtime software sources through Ambari repository
records and use authoritative operations and service checks to verify results.

## Repository Guide

- `mpacks/`: versioned package definitions and component-specific READMEs.
- `shared/`: common runtime helpers included by declared package inputs.
- `release.json`, `profiles/`, `tooling.lock`: release selection and tool contract.
- `docs/content-configuration.md`: configuration editing and migration.
- `docs/component-expansion-results.md` and
  `docs/five-component-implementation.md`: acceptance evidence and limitations.
- `docs/component-expansion-plan.md`: possible future services, including
  SeaTunnel, Superset, and an Iceberg catalog service.

Contributors can run `python3 -m unittest discover -s tests -v` for this
repository's focused tests. Adding a service must not duplicate an existing
BIGTOP provider as a side effect.

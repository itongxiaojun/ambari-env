# REDOOP/9.2.0 mpack component testing

Date: 2026-12-20

Cluster: `redoop92` (ID 2), stack `REDOOP/9.2.0`, Ambari
`http://192.168.100.103:28200/`. All tests used the already imported
`redoop/9.2.0` mpack releases. Install archives were pre-seeded from the
internal staging cache where needed; no mpack source code was changed by this
test pass.

## Results

| Component | Result | Version | Topology / hosts | Requests and evidence |
| --- | --- | --- | --- | --- |
| JuiceFS | PASS | 1.0.0.5 | `JUICEFS_CLIENT` on node2; SQLite metadata and `file` storage; single client | ENABLE `38ee5baf-6fe8-44b6-b665-7291be197640`; initial ADD request 75 was aborted after the GitHub archive download timed out; archive was pre-seeded and INSTALL retry request 78/task 204 completed; START 79/task 205; SERVICE_CHECK 80/task 206 completed. Mount `JuiceFS:juicefs-test on /mnt/juicefs`, service `STARTED`. |
| Doris | PASS | 1.0.2.1 | `DORIS_FE` node3, `DORIS_BE` node2, `be_http_port=8041` | ENABLE `86f6ad19-62f3-4c78-83b2-de92b0f8de06`; ADD request 81/tasks 207-208 completed; initial START 84 was aborted while the FE task remained queued; retry START 86/tasks 212-213 completed; SERVICE_CHECK 87/task 214 completed. Service `STARTED`. |
| Elasticsearch | PASS | 1.1.0.1 | single `ELASTICSEARCH_NODE` on node4 | ENABLE `0a40a36b-7546-4ff8-abb0-31d588b53c94`; ADD request 88/task 215 completed. START 91/93/96 failed readiness while the host was at ~96% disk usage and Elasticsearch's disk watermark prevented `.security-7` allocation. `elasticsearch-settings` content was updated in Ambari service config version 2 to set `cluster.routing.allocation.disk.threshold_enabled: false`; START 97/task 221 and SERVICE_CHECK 98/task 222 then completed. Service `STARTED`. |
| etcd | PASS | 1.0.0.2 | three members on node1, node2, node3 | ENABLE `80ef985f-95f1-462b-8b06-60ad0cdf4ce7`; ADD request 99/tasks 223-225 completed; START 102/tasks 226-228 completed; SERVICE_CHECK 103/task 229 completed. Service `STARTED`. |
| NebulaGraph | PASS | 1.0.0.2 | `NEBULA_METAD` node1, `NEBULA_STORAGED` node2, `NEBULA_GRAPHD` node3 | ENABLE `c5f75989-2d24-4f95-80a1-daa22b37a9b1`; ADD request 104/tasks 230-232 completed; START 107/tasks 233-235 completed; SERVICE_CHECK 108/task 236 completed. Service `STARTED`. |
| Seata | PASS | 1.0.0.2 | single `SEATA_SERVER` on node4 | ENABLE `80c489cf-70e5-4684-8a95-758ee2bbdae4`; ADD request 109/task 237 completed; START 112/task 238 completed; SERVICE_CHECK 113/task 239 completed. Service `STARTED`. |
| TiDB | FAILED | 1.0.0.4 | `TIDB_PD` node1, `TIKV` node2, `TIDB` node3; PD client/peer ports 12379/12380 | ENABLE `a8b7985f-f895-4791-ba91-c9f4921d664e`; ADD request 114/tasks 240-242 completed; START 117/tasks 243-245 completed for PD/TiKV but TIDB task 245 failed; SERVICE_CHECK 118 failed. Retries 119/121/123/126/131 failed with the same TiDB listener/bootstrap failure. PD and TiKV data were reset, PD/TiKV were started sequentially (requests 129/130), and TIDB was retried; it still failed. TiDB logs show bootstrap requests to TiKV (`node2.redoop92.local:20160`) ending in `context deadline exceeded`; `TIDB` host component remains `INSTALLED`, while `TIDB_PD` and `TIKV` are `STARTED`. |
| OnlyOffice | BLOCKED (not deployed) | 1.0.0.4 | intended single `ONLYOFFICE_SERVER`; external prerequisites | Hosts lack `nginx`, `rabbitmq-server`, `redis` and `msttcore-fonts-installer`; node1 has `postgresql-server` only. The mpack explicitly does not install or configure these external same-host dependencies, and its live acceptance is not completed. No ONLYOFFICE service was added to the cluster. |

## Final cluster state

Services `STARTED`: `DORIS`, `ELASTICSEARCH`, `ETCD`, `JUICEFS`, `NEBULA`,
`SEATA` (plus the previously tested `MINIO`, `TRINO` and the base services).
`TIDB` is `INSTALLED` with `TIDB_PD`/`TIKV` `STARTED` and `TIDB` `INSTALLED`.
Host components at the end of this pass: 55 `STARTED`, 33 `INSTALLED`.
`ONLYOFFICE` was not added.

The host root filesystem was approximately 96% used during the pass; this was
the reason for the Elasticsearch watermark configuration workaround. TiDB
failure should be retried after freeing disk/I/O pressure and after confirming
TiKV region request latency; the mpack code itself was not changed in this
pass.

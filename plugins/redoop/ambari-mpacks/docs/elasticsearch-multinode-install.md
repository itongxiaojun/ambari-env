# Elasticsearch 1.1.0.0 Multi-Node Install And Migration Notes

This note covers the `elasticsearch/1.1.0.0` package (extension
`ELASTICSEARCH/1.0`, service `ELASTICSEARCH`, component
`ELASTICSEARCH_NODE`, cardinality `1+`). The package is also single-node
capable; a single assigned host keeps the original single-node discovery mode.

## Artifacts

The package is published under `raw/ambari-env/elasticsearch/1.1.0.0/` with a
matching `SHA256SUMS`; the verified Elasticsearch 8.19.5 Linux x86_64 archive
is published under `raw/ambari-env/elasticsearch/8.19.5/` together with its
official `.sha512`. The management pack does not bundle or redistribute the
Elasticsearch binary.

## Topology Rules

- 1 host: single-node mode (`discovery.type: single-node`), existing behavior.
- 2 hosts: rejected.
- 3 or more hosts: multi-node mode; all nodes use `node.roles:
  [master, data, ingest]` and a common `cluster.name`.
- Every node must resolve every other node's FQDN; 9200/9300 must be free on
  every node; `vm.max_map_count >= 262144`; the ES data filesystem needs enough
  free space for replicas. A four-node lab with one replica per shard needs at
  least two nodes for data availability; three master-eligible nodes are needed
  for a master quorum if one node is lost.
- A new multi-node cluster bootstraps once from the configured
  `bootstrap_host` using a transient `cluster.initial_master_nodes` command
  option. It is removed automatically after the node has bootstrapped. Joining
  or restarting nodes must not set it. Adding a node to an existing cluster
  never bootstraps a second cluster.

## Required TLS Bundle

Multi-node mode requires a shared CA and one CA-signed certificate per host.
The package provides the operator helper
`tools/elasticsearch_tls_bundle.py`. It writes a base64 JSON document suitable
for the Ambari PASSWORD property `elasticsearch-env/tls_bundle`; the CA
private key stays only in the helper's work directory.

```sh
python3 tools/elasticsearch_tls_bundle.py \
  --hosts node1.example.com,node2.example.com,node3.example.com,node4.example.com \
  --work /secure/operator/es-tls-ca \
  --output /secure/operator/elasticsearch-tls-bundle.b64
```

`--work` should be a protected operator-controlled directory. Reuse it when
issuing a replacement certificate for an existing host or a certificate for a
new host. The bundle contains all node private keys because Ambari delivers
one service configuration set to every agent; protect the Ambari PASSWORD
value and the output file accordingly. To retain an existing HTTP certificate
on a host during a migration, add:

```sh
--preserve-http node3.example.com /secure/node3-http.crt /secure/node3-http.key
```

The helper produces certificates with the host's DNS or IP subject alternative
name, server/client extended key usage and a shared CA. The package validates
the CA signature, hostname and certificate/key match before writing a node's
files. `tls_bundle` is optional for single-node mode; without it a single node
uses the original self-signed identity.

## Deployment Summary

1. Store the Ambari PASSWORD values (`admin_password`, `tls_bundle`) in a
   protected `ADD_SERVICE` request or the Ambari UI. Do not put them in shell
   history, logs, repository files or the bundle.
2. Import the management pack archive, bind `ELASTICSEARCH/1.0` to the target
   stack, and add `ELASTICSEARCH` with one `ELASTICSEARCH_NODE` on each selected
   host. Set `elasticsearch-env` at least with `cluster_name`,
   `http_port`, `transport_port`, `data_directory`, `heap_size`,
   `admin_password`, `bootstrap_host` and `tls_bundle`. Leave `node_host` empty;
   it is derived from Ambari topology.
3. `INSTALL` downloads or verifies the pinned archive on every host (the
   verified `/var/cache/ambari-mpacks/elasticsearch-8.19.5.tar.gz` can be
   pre-seeded). `START` configures and starts each node; the service check must
   be run after all assigned nodes have joined.
4. For a migration from another single-node installation, point
   `data_directory` at its existing data, keep the same `cluster_name` and
   administrator password, stop the old process, and copy its
   `administrator.json` receipt into `/var/lib/elasticsearch/ambari/` if the
   legacy path differs. Do not copy data directories between nodes.
5. The service check verifies all assigned hosts, their HTTPS endpoints, one
   shared cluster UUID, an elected master, roles, exact version, green health
   with no unassigned shards and an execution-owned cross-node write/read/cleanup
   in multi-node mode. A missing node or a saved-but-unapplied configuration
   must fail the check.
6. On full-service stop/start the existing cluster UUID and data must persist.
   The package never deletes data, certificates, the keystore or receipts on
   stop, uninstall or definition retirement.

## Operational Notes

- Version `1.1.0.0` is a new release; do not overwrite an imported archive.
  Publish a higher mpack version for further definition changes.
- The service uses a transient local `bootstrap.options` only on the bootstrap
  host while no data exists. Its absence is verified after bootstrap.
- Elasticsearch's native disk watermarks still apply. A lab host that is nearly
  full may reject replica allocation and report `yellow`; on a brand-new
  cluster it can also prevent the security index/primary shards from allocating
  at all (observed as a red cluster during the 2026-12-16 disposable bootstrap
  test). Fix capacity or explicitly lower the watermark as an operator
  decision. In the 2026-12-16 acceptance the lab root filesystem was ~89% full,
  so the clusters' persistent watermarks were raised to low 92%/high 95%/flood
  97% for the test only.
- A browser UI acceptance was not part of the live evidence; use the Ambari
  REST/CLI plus the service check output in `docs/elasticsearch-acceptance.md`.

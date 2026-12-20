# DuckDB 2.0.1 Ambari management pack install notes

This note records the verified `duckdb` **1.0.0.2** deployment path on the
`ambari-cluster` lab (`BIGTOP/3.3.0`, `security_type=NONE`, Rocky Linux 8.10
x86_64 containers with systemd). The complete acceptance record is
[duckdb-acceptance.md](duckdb-acceptance.md).

The final package is `duckdb` **1.0.0.2**, extension `DUCKDB/1.0`, service
`DUCKDB`, component `DUCKDB_SERVER` cardinality **1+**. Each assigned host runs
an independent DuckDB 2.0.1 database under systemd and exposes it on the native
Quack HTTP protocol, default port `9494`. This is not a distributed SQL
database: there is no shared table, replication, failover or HA. All assigned
hosts use the same Ambari `quack_token`.

## 1. Published artifacts

| Artifact | Location / digest |
| --- | --- |
| Final management pack | `http://192.168.100.103:8081/repository/raw/ambari-env/duckdb/1.0.0.2/duckdb-1.0.0.2.tar.gz` (38,819 bytes; SHA-256 `a1bda53f7f47c0a60ba5d6fddc2d541e5a2475a8ae610b4343cc4e4c2791a8e7`) |
| Final bundle | `http://192.168.100.103:8081/repository/raw/ambari-env/duckdb/1.0.0.2/duckdb.bundle.tar.gz` (39,200 bytes; SHA-256 `abb9ce71ffb283433d8c9c06eacd3e11bc5bdef9097c2707c42da1e36254699b`) |
| Plugin docs | `.../duckdb/1.0.0.2/`: `README.md`, `INSTALL.md`, `duckdb-acceptance.md`, `LICENSE`, `NOTICE`, `SHA256SUMS` |
| DuckDB CLI archive | `http://192.168.100.103:8081/repository/raw/ambari-env/duckdb/2.0.1/duckdb-cli-linux-amd64.tar.gz` (24,797,496 bytes; SHA-256 `b676268be4d39e4e41a904442c9796c9914e645cc085c7505f048f2c992b5eca`; SHA-512 `e7ea23dc7f13bb9bc09e59b4ac0af2722de5d4ed3b95e3c6d9d83b8c94cf0880ab8c0467ada60ef1ddc7e3438eeb1ec8325351c4e3b1def7bd87a6a8dfa49a77`) |
| Quack extension | `.../duckdb/2.0.1/quack.duckdb_extension.gz` (19,252,446 bytes; SHA-256 `f213adc7c1a810599604f39f1d9a4bdbc70f366dd159883092ef72d223fab9b5`; SHA-512 `afc476e447f95226eec6187d164525175075786c835ea938794aefb1358948ce694ea969d4762c591a10e0c020d3451e1f3468f44bf2b7eae3e74fc1743e6b52`) |
| httpfs extension | `.../duckdb/2.0.1/httpfs.duckdb_extension.gz` (8,521,226 bytes; SHA-256 `c88a9686336b93d2cde3ef574ad7101f1c7be5396a2af8a6eb53c9cad1db2dc2`; SHA-512 `4d90137ad04136b2b816b75fbc8da2f2713b674517510eee2348d0b8a1f2943ba3bc690f77d2dee3d70ec102bdae930e3ce44b1c8021425d2dc92be792b0c5df`) |
| Program docs | `.../duckdb/2.0.1/`: `README.md`, `LICENSE`, `NOTICE`, per-file `.sha256`/`.sha512`, `SHA256SUMS`, `SHA512SUMS` |

The program directory contains the exact upstream binaries. The management pack
always verifies the pinned digests whether it downloads from the official HTTPS
URLs or uses a pre-staged cache. The Nexus raw repository is HTTP, while the
package's download URLs must be HTTPS; operators must download the Nexus copies
and pre-seed the host caches as described below. The install-time URL settings
remain empty in the accepted deployment.

The actual DuckDB 2.0.1 release is tag `v2.0.1`, commit
`8d78114e90a53823803660bf821f6073ac87da8c`, reported version
`v2.0.1 (Cyanoptera) 8d78114e90`, MIT licensed. The extensions are the matching
`linux_amd64` `quack` and `httpfs` builds. `httpfs` is loaded explicitly by the
Quack client so it never auto-downloads into a per-request home.

## 2. Preconditions and cache

1. Confirm the cluster is `ambari-cluster` on `BIGTOP/3.3.0`, each assigned
   host is Rocky Linux 8 x86_64 with systemd and Python 3.6.8, and the `DUCKDB`
   service does not already exist.
2. Confirm port `9494` is free on every assigned host and the `duckdb` service
   user/group does not own an unrelated data directory.
3. Use `listen_host=0.0.0.0` only in a trusted lab network. The Quack token
   grants full SQL access to every assigned instance.
4. Provide `quack_token` as an Ambari PASSWORD property: 24-128 characters from
   `A-Z a-z 0-9 . _ ~ -`; do not use a default. The token is shared by all
   assigned hosts.
5. Optional: pre-seed the three verified files under `/var/cache/ambari-mpacks/`
   on every assigned host. This avoids four independent slow downloads. The
   cache filenames are:

   | Upstream artifact | Cache filename |
   | --- | --- |
   | `duckdb-cli-linux-amd64.tar.gz` | `duckdb-cli-2.0.1.tar.gz` |
   | `quack.duckdb_extension.gz` | `duckdb-quack-2.0.1.ext.gz` |
   | `httpfs.duckdb_extension.gz` | `duckdb-httpfs-2.0.1.ext.gz` |

   Verify the SHA-512 values listed above and make the files root-readable.
   The install action re-verifies the cache and records `verified_files=3`.

Use a protected credential environment such as `~/.config/ambari-mpack.env`
(`0600`). Do not put the Ambari password or Quack token in shell arguments,
repository files, logs or chat output.

## 3. Fresh install

The live deployment first installed **1.0.0.1** and then upgraded to the final
**1.0.0.2** (section 4). The steps below are the equivalent fresh-install path
for the published 1.0.0.2 artifact; the evidence IDs in this section are the
measured initial 1.0.0.1 installation, retained for traceability. The final
1.0.0.2 state and final check are recorded in section 4 and the acceptance
record.

### 3.1 Validate and store the pack

```sh
set -a; . ~/.config/ambari-mpack.env; set +a
ambari-mpack --json validate /path/to/duckdb-1.0.0.2-source/mpacks/duckdb
ambari-mpack --json import /path/to/duckdb-1.0.0.2.tar.gz --store-only
```

The store-only IMPORT registers the release but leaves the effective snapshot
unchanged. Wait for the returned operation phase `SUCCEEDED`, then record its
operation/generation. In the accepted run the release was imported at
generation 241 and the effective snapshot remained
`b52f01604564f63383652464173f21f7b42bfe9aaa1d7dc9e21ba95b520a17bb`.

### 3.2 Enable and bind the extension

Create an ENABLE plan with the standard `POST /api/v1/mpack_plans` endpoint and
submit it through `POST /api/v1/mpack_operations` with an idempotency key.
The final accepted binding was:

```json
{
  "schema_version": 1,
  "action": "ENABLE",
  "archive_digests": [],
  "release_ids": ["duckdb/1.0.0.2"],
  "bindings": [{"stack_name": "BIGTOP", "stack_version": "3.3.0",
                "extension_name": "DUCKDB", "extension_version": "1.0"}],
  "activate": true,
  "maintenance": false
}
```

Record the effective snapshot. In the accepted cluster the first ENABLE was
for 1.0.0.1, operation `9d091d54-b3e5-4b84-ab23-65c7e26f26a0`, generation 240,
effective snapshot
`b52f01604564f63383652464173f21f7b42bfe9aaa1d7dc9e21ba95b520a17bb`.
The final 1.0.0.2 artifact was activated by the UPDATE in section 4 rather
than by a second ENABLE.

### 3.3 Add the service

Use the classic `POST /api/v1/clusters/ambari-cluster/services` endpoint. Do
not wrap the body in `RequestInfo`, and do not send `Accept: application/json`
to classic Ambari endpoints; use `Accept: */*`. Replace `<token>` with the
protected Ambari PASSWORD value. The accepted topology assigned all four hosts:

```json
{
  "operation_type": "ADD_SERVICE",
  "stack_name": "BIGTOP",
  "stack_version": "3.3.0",
  "services": [{"name": "DUCKDB", "provision_action": "INSTALL_ONLY"}],
  "components": [{
    "name": "DUCKDB_SERVER",
    "hosts": [
      {"fqdn": "node1.ambari-cluster.local"},
      {"fqdn": "node2.ambari-cluster.local"},
      {"fqdn": "node3.ambari-cluster.local"},
      {"fqdn": "node4.ambari-cluster.local"}
    ]
  }],
  "provision_action": "INSTALL_ONLY",
  "configurations": [{
    "duckdb-env": {
      "properties": {
        "server_hosts": "",
        "listen_host": "0.0.0.0",
        "quack_port": "9494",
        "database_file": "duckdb.duckdb",
        "data_directory": "/var/lib/ambari-duckdb",
        "threads": "4",
        "memory_limit": "2GB",
        "quack_token": "<token>",
        "binary_url": "",
        "quack_extension_url": "",
        "httpfs_extension_url": ""
      }
    }
  }]
}
```

`server_hosts` is derived from the assigned `DUCKDB_SERVER` topology. Leave it
empty; a non-empty value must exactly match the assigned host list. The accepted
ADD_SERVICE request was **1015**; INSTALL tasks **2331-2334** completed on node1
through node4, each with `outcome=APPLIED`, receipt `verified_files=3`, and
`extensions=["httpfs","quack"]`.

### 3.4 Start and verify

Set the service desired state to `STARTED`. Ambari runs `configure` and `start`
on every assigned host. The first accepted start was request **1018**, tasks
**2335-2338**, while 1.0.0.1 was active; each node reported its own per-host
configuration digest and the same token SHA-256, with
`configuration_applied=true`. The final 1.0.0.2 start was request **1054**,
tasks **2403-2406** (section 4).

Run the service-level check and a `VERSION_CHECK` on each host:

```text
POST /api/v1/clusters/ambari-cluster/requests
{"RequestInfo":{"context":"DUCKDB Service Check","command":"DUCKDB_SERVICE_CHECK"},
 "Requests/resource_filters":[{"service_name":"DUCKDB"}]}
```

```text
POST /api/v1/clusters/ambari-cluster/requests
{"RequestInfo":{"context":"DUCKDB VERSION_CHECK node1","command":"VERSION_CHECK"},
 "Requests/resource_filters":[{"service_name":"DUCKDB",
  "component_name":"DUCKDB_SERVER",
  "hosts":"node1.ambari-cluster.local"}]}
```

The service check must run on a `DUCKDB_SERVER` host. It authenticates to
**every** assigned host, verifies the Quack banner and a real
`quack_query(...)`, and compares each node's applied configuration digest and
token fingerprint with the current Ambari configuration. A check scheduled on a
host without `DUCKDB_SERVER` fails explicitly. The check does not inspect only
the local process. In the accepted run, service checks were scheduled on
node2, node3 and node4 at different times, and every check verified all four
hosts.

The service check intentionally does **not** create or share user tables. A
separate acceptance can create per-node tables to test writes and persistence.

## 4. Upgrade from 1.0.0.1 to 1.0.0.2

Version **1.0.0.1** was deployed during acceptance but was not published to
Nexus. An immediate stop/start exposed a transient port bind race on one node;
1.0.0.2 adds a bounded 30-second bind retry when starting an inactive unit. The
final live package is 1.0.0.2.

1. Stop `DUCKDB` and wait for all four host components to report `INSTALLED`.
2. Import the new archive with `--store-only` (accepted: generation 241).
3. Create an UPDATE plan through `POST /api/v1/mpack_plans`. In the accepted run
   the target was the **installed** release, not the new one:

   ```json
   {
     "schema_version": 1,
     "action": "UPDATE",
     "archive_digests": ["a1bda53f7f47c0a60ba5d6fddc2d541e5a2475a8ae610b4343cc4e4c2791a8e7"],
     "release_ids": ["duckdb/1.0.0.1"],
     "bindings": [{"stack_name": "BIGTOP", "stack_version": "3.3.0",
                   "extension_name": "DUCKDB", "extension_version": "1.0"}],
     "activate": true,
     "maintenance": true
   }
   ```

   The accepted plan was `990b123b-29b2-4c08-985f-4b5f25bc4738`, digest
   `79ddc383d71c56587e8310b0051a7c048b2ecf4cf60da020bdca609961de02ac`.
   The CLI update path uses a 60-second HTTP timeout; on this store (many
   releases) the plan took longer, so use a REST client with a longer timeout.
4. Submit the plan as operation `672d2ce8-06ea-4e50-a5a5-6bdb464dedd8` with an
   `Idempotency-Key`. It succeeded at generation 242; effective snapshot
   `5977baa440c71399f50a468feb40a502486d901f5256bb23836785c3d261b943`.
5. Start the service and repeat the service check, per-host version checks and
   data validation. The final service check was request **1055**, task **2407**,
   and verified all four hosts with `threads=4`.

Downgrading is not automatic. Rollback would require re-importing/binding the
older release and restarting; it was not executed.

## 5. Operations, data and limitations

- The service writes one independent database per assigned host under
  `data_directory` (`/var/lib/ambari-duckdb/duckdb.duckdb` by default). Stopping
  the service preserves the database and WAL. Each node's tables are local to
  that node; nodes do not share tables.
- Changing `threads`, `memory_limit`, `listen_host`, `quack_port` or the token
  in Ambari requires a restart on every existing node. The service check reports
  `saved configuration that has not been applied; restart the service` for a
  node whose startup SQL predates the current configuration. During acceptance,
  `threads` was changed 4→8 and detected before restart; it was subsequently
  restored to 4.
- `stop` and removal of the service definition do not delete database files.
  Analyze and clean data separately.
- No built-in distributed query, shared-table layer, replication, failover,
  backup scheduling, TLS, Kerberos/LDAP, SQL roles/authorization, or browser UI
  is included. Any client with the token has full SQL access to every assigned
  host.
- Use `listen_host=127.0.0.1` for local-only access; the accepted lab uses
  `0.0.0.0` on a trusted network. Do not expose port `9494` to untrusted
  networks.

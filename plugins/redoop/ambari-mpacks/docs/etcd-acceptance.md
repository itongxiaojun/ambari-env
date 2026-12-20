# etcd 3.5.18 Service Extension Acceptance Record

This record covers the `ETCD` service extension in `mpacks/etcd`, including the
IPv4 URL fix that produced management-pack version `1.0.0.1`, static
validation, unit tests, packaging and a live three-member `BIGTOP/3.3.0`
cluster acceptance. Live acceptance was performed on `2026-12-14` through the
Ambari server and the cluster nodes described below.

## Environment And Baseline

| Item | Value |
| --- | --- |
| Date | 2026-12-14 |
| Target host | `fireflyer@192.168.100.103` |
| Worktree | `/home/fireflyer/work/ambari-mpacks-worktrees/etcd` |
| Branch | `agent/20261214-etcd` |
| Baseline commit | `4f8d8f5` (previous agent implementation of `1.0.0.0`) |
| Fix commit | `57b1683` (`etcd: resolve member URLs to IPv4 for 1.0.0.1`) |
| Main repository | `/home/fireflyer/work/ambari-mpacks` not modified |
| Ambari | `http://127.0.0.1:28080`, cluster `ambari-cluster`, ID `2` |
| Stack | `BIGTOP/3.3.0` |
| Target nodes | `ambari-cluster-node1/2/3`, Rocky Linux 8.10 x86_64 containers, systemd PID 1 |
| Node FQDNs | `node1.ambari-cluster.local`, `node2.ambari-cluster.local`, `node3.ambari-cluster.local` |
| Node IPv4 | `192.168.48.3`, `192.168.48.4`, `192.168.48.5` |
| Tool | `/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack` |
| Source software | etcd `3.5.18` from the official GitHub release |
| Source archive SHA-256 | `6ddde039a7a506badf34e7edfb38e1ea90e36f05c8cfceba602045df623d86fa` |
| Source archive SHA-512 | `1e421e5818c68047fe7242fc8ca6a3335cb5a9d7b33dfa1a7cdae6f40814b28584c423716987f669de0097b4aa693d5de29f9879724d7fa43bf856624b6b58f8` |
| Source archive size | 20,498,865 bytes |

The Ambari API checks used the protected environment file through variables;
no credentials were printed or written to this record. Only the `ETCD`
service, its three components and the etcd management-pack operations were
changed. No other cluster service, security mode, data directory or Ambari
core file was modified.

### History Of The 1.0.0.0 Attempt

Management-pack `1.0.0.0` had already been imported and enabled, and its three
`ETCD` components were installed. Its START request `140` failed:

- node1, task `317`: etcd rejected `http://node1.ambari-cluster.local:2380`
  with `expected IP in URL for binding`; listen/advertise URLs used the FQDN.
- node2, task `318`: the host lacked `python3-pyyaml`. The cluster operator
  installed it with
  `yum --disablerepo=BIGTOP-3.3.0-repo-1 install python3-pyyaml` because the
  `BIGTOP-3.3.0-repo-1` repository returned 404.
- node3, task `319`: configure had been APPLIED, but the START did not finish.

The already-imported `1.0.0.0` release and files were left unchanged. The fix
is published as a new immutable management-pack version, `1.0.0.1`.

## Fix: Member URLs Use Resolved IPv4

etcd 3.5.18 requires an IP address in listen/advertise URLs for binding. It
does not accept a member FQDN there. The service extension now resolves each
assigned member host before generating URLs:

- `name` in each member document remains the configured FQDN.
- The name side of each `initial-cluster` entry remains the configured FQDN.
- `listen-peer-urls`, `listen-client-urls`, `initial-advertise-peer-urls`,
  `advertise-client-urls` and the URL side of `initial-cluster` use the
  member's resolved IPv4.
- An IPv4 literal is accepted directly. A hostname is resolved with
  `socket.getaddrinfo(..., AF_INET, SOCK_STREAM)` and must resolve to exactly
  one unique IPv4 address. Unresolvable hosts, zero addresses and several
  addresses raise `ConfigurationError` instead of guessing.
- The tests replace the resolver with a deterministic
  `node1/2/3.ambari-cluster.local -> 192.168.100.11/12/13` mapping and also
  exercise duplicate, multiple, empty and unresolvable results. They do not
  depend on real DNS.

The previous uncommitted implementation and the final implementation both
added the resolution helper; the final version validates each resolver result
as IPv4, rejects ambiguous results and is covered by focused tests.

## Version Discipline

| Item | Value |
| --- | --- |
| Previously imported/enabled version | `1.0.0.0` (not overwritten) |
| New management-pack version | `1.0.0.1` |
| `mpacks/etcd/mpack.json` | `"version": "1.0.0.1"` |
| `release.json` etcd entry | `"version": "1.0.0.1"` |
| Extension/service definition | `ETCD/1.0`, service version `3.5.18` (unchanged) |
| Old archive retained | `/home/fireflyer/work/etcd-dist-1.0.0.0/etcd-1.0.0.0.tar.gz` |

The package README and repository READMEs were synchronized to describe the
IPv4 behavior and the completed live acceptance.

## Static Validation

```sh
ambari-mpack --json validate mpacks/etcd
```

Result:

```json
{"files":18,"name":"etcd","schema_version":1,"validation":"STATIC","version":"1.0.0.1"}
```

Static validation is not a deployment or compatibility certification.

## Unit And Repository Tests

```sh
python3 -m unittest tests.test_etcd -v
```

Result: 31 tests passed, 0 skipped (`OK`). The focused suite includes the new
`test_member_address_resolution_is_ipv4_only_and_deterministic` test and
asserts both that member names stay FQDNs and that every URL uses the mapped
IPv4 address.

```sh
python3 -m unittest discover -s tests
```

Result: 131 tests ran, `OK (skipped=1)`. The single skip is the existing
`test_expansion.ExpansionTests.test_airflow_install_and_dependency_repair_use_only_the_isolated_environment`,
skipped with `The pinned upstream constraints are not locally available`; it is
not an etcd test. The etcd tests did not skip.

## Packaging

```sh
ambari-mpack --json build --packs etcd --repository . \
  --output /home/fireflyer/work/etcd-dist-1.0.0.1 --bundle etcd
```

Artifacts:

| Artifact | Size | SHA-256 |
| --- | --- | --- |
| `/home/fireflyer/work/etcd-dist-1.0.0.1/etcd-1.0.0.1.tar.gz` | 48,788 bytes | `180e728385eb02a3c16e2472af7730325bc79d7cbbaad3523cfc30470ba074f5` |
| `/home/fireflyer/work/etcd-dist-1.0.0.1/etcd.bundle.tar.gz` | 49,130 bytes | `1284950de2c6965cea81cd83e50b1c563890261f37540bbd4b14b0d8ada1843f` |

A second build into `/tmp/etcd-rebuild-1.0.0.1.5pLNb4` produced the same
archive and bundle SHA-256 values:

```text
180e728385eb02a3c16e2472af7730325bc79d7cbbaad3523cfc30470ba074f5  etcd-1.0.0.1.tar.gz
1284950de2c6965cea81cd83e50b1c563890261f37540bbd4b14b0d8ada1843f  etcd.bundle.tar.gz
```

Build result:

```json
{"archives":[{"digest":"180e728385eb02a3c16e2472af7730325bc79d7cbbaad3523cfc30470ba074f5","name":"etcd","path":"/home/fireflyer/work/etcd-dist-1.0.0.1/etcd-1.0.0.1.tar.gz","version":"1.0.0.1"}],"bundle":{"digest":"1284950de2c6965cea81cd83e50b1c563890261f37540bbd4b14b0d8ada1843f","path":"/home/fireflyer/work/etcd-dist-1.0.0.1/etcd.bundle.tar.gz"},"schema_version":1}
```

The archive was inspected for unexpected `._*`, `__pycache__` or `*.pyc`
entries; none were present.

## Live Deployment

### IMPORT of 1.0.0.1

```sh
ambari-mpack --json --server "$AMBARI_SERVER_URL" \
  --username "$AMBARI_USERNAME" \
  import /home/fireflyer/work/etcd-dist-1.0.0.1/etcd-1.0.0.1.tar.gz
```

| Field | Value |
| --- | --- |
| Operation ID | `303bd86a-59bd-4b7e-a42c-e5bf6c70eaa9` |
| Plan ID | `3331f2b2-2690-47d7-a81e-27fcd70e0009` |
| Plan digest | `aaacf87fad102ded288fb67a519576ec7d56c590db94105bcba572d7fafb75d8` |
| Generation | 28 |
| Phase | `SUCCEEDED` |
| Effective snapshot | `62652b04ce681af80b396de4a9da0e0dda7775d89b56815bdf3d999e934cdf54` |
| Error | none (`error_code: null`) |

### UPDATE of the enabled ETCD definition

```sh
ambari-mpack --json --server "$AMBARI_SERVER_URL" \
  --username "$AMBARI_USERNAME" \
  update etcd/1.0.0.0 \
  --file /home/fireflyer/work/etcd-dist-1.0.0.1/etcd-1.0.0.1.tar.gz \
  --stack BIGTOP/3.3.0 --maintenance
```

| Field | Value |
| --- | --- |
| Operation ID | `1b552175-2829-4141-8930-e3d5fa32085b` |
| Plan ID | `fe93f0ee-2691-4297-b20f-946f785d9e26` |
| Plan digest | `8679adcbe35e5ac7f593d150907f704b9eba114ee58c37ca83abc762459554b0` |
| Generation | 29 |
| Phase | `SUCCEEDED` |
| Effective snapshot | `31bd6bc230e0d809fbacd2d535bacdc09ab3730188a7ab13b7b866af15332b70` |
| Error | none (`error_code: null`) |

`GET /api/v1/mpack_services` and the corresponding CLI catalog view timed out
on this environment (a known issue in the task brief); the service catalog
could not be read directly. The ETCD resolution to `1.0.0.1` is established by
the later task observations: START and SERVICE_CHECK both report
`definition_snapshot` equal to the UPDATE effective snapshot
`31bd6bc230e0d809fbacd2d535bacdc09ab3730188a7ab13b7b866af15332b70`.
The `1.0.0.0` release was retained and not overwritten.

### START

`PUT /api/v1/clusters/ambari-cluster/services/ETCD` with
`{"ServiceInfo":{"state":"STARTED"}}`.

| Field | Value |
| --- | --- |
| Request ID | `156` |
| Request result | `COMPLETED` |
| Final service state | `STARTED` |
| Definition snapshot | `31bd6bc230e0d809fbacd2d535bacdc09ab3730188a7ab13b7b866af15332b70` |

| Host | Task ID | Task status | Execution ID | Outcome |
| --- | --- | --- | --- | --- |
| `node1.ambari-cluster.local` | 339 | `COMPLETED` | `ebb6ab5d-9faf-4703-894a-35870665b5d0` | `APPLIED` |
| `node2.ambari-cluster.local` | 340 | `COMPLETED` | `03f2483b-33c7-4119-aafc-e175713794c8` | `APPLIED` |
| `node3.ambari-cluster.local` | 341 | `COMPLETED` | `9c291d81-1718-4a25-8a40-1d8d2a933e9a` | `APPLIED` |

Each task observation reported `configuration_applied: true`,
`listeners: true`, `restarted: true`, systemd
`ambari-etcd.service` `active_state: active` and
`cluster_health: deferred_to_service_check`. The start design intentionally
leaves quorum verification to the service check.

### SERVICE_CHECK

`POST /api/v1/clusters/ambari-cluster/requests` with command
`ETCD_SERVICE_CHECK` for service `ETCD`.

| Field | Value |
| --- | --- |
| Request ID | `157` |
| Request result | `COMPLETED` |
| Task | 342 on `node2.ambari-cluster.local` |
| Task role | `ETCD_SERVICE_CHECK` |
| Execution ID | `850c76d1-3d1d-4c69-99d5-483511b9ed4a` |
| Definition snapshot | `31bd6bc230e0d809fbacd2d535bacdc09ab3730188a7ab13b7b866af15332b70` |
| Outcome | `APPLIED` |

Key `structured_out` observations:

```json
{
  "software_observation": {
    "action": "check",
    "definition_snapshot": "31bd6bc230e0d809fbacd2d535bacdc09ab3730188a7ab13b7b866af15332b70",
    "execution_id": "850c76d1-3d1d-4c69-99d5-483511b9ed4a",
    "outcome": "APPLIED",
    "task_id": 342,
    "observations": {
      "check": {
        "service": "ETCD",
        "version": "3.5.18",
        "hosts": [
          "node1.ambari-cluster.local",
          "node2.ambari-cluster.local",
          "node3.ambari-cluster.local"
        ],
        "quorum": {
          "available": true,
          "degraded_hosts": [],
          "healthy": 3,
          "leader_host": "node3.ambari-cluster.local",
          "leader_id": 17256827771345554801,
          "required": 2,
          "total": 3
        },
        "read_write": {
          "cleanup": true,
          "key": "/ambari-mpack/etcd/checks/850c76d1-3d1d-4c69-99d5-483511b9ed4a-4e7cd420cbcf362f",
          "verified": true
        },
        "configuration": {
          "markers_verified": true,
          "prefix": "/ambari-mpack/etcd/ambari-etcd-22fba9145bffbe7d/applied/"
        },
        "software": {
          "version": "3.5.18",
          "binaries": {
            "etcd": "741c620c3116c402b0d4ac5731ee0eaad8c3283872442bbce2ee8046287b70c2",
            "etcdctl": "d55d2aa8fd57d64bb4515262ff993ab346561badc41981d3fb59679be0198511",
            "etcdutl": "7e480995147d9674abb4dd446c12d3d6bde3332e175d3f131be9f2d535acd0fa"
          }
        }
      }
    }
  }
}
```

The applied-configuration digests for the three members were reported as:

```text
node1.ambari-cluster.local  84665ad81b85adf42a2e66674fd0e1e4b6bf4c15f5d90400eeef6c6223af8a94
node2.ambari-cluster.local  87ec3c4254a3a98ba80a2453ebde49abff8c154f99abac5fe8af43c9ae38b04b
node3.ambari-cluster.local  8cf1e347e1002d42b217b219ac95ccc94bbe6adfeb8a1c199495cd3d92c58a63
```

## Final Cluster State

Ambari service `ETCD` is `STARTED`; all three `ETCD` host components are
`STARTED` with `desired_state=STARTED`:

| Host | ETCD state | Desired state | `ambari-etcd.service` | Main PID |
| --- | --- | --- | --- | --- |
| `node1.ambari-cluster.local` | `STARTED` | `STARTED` | `active`, `running`, `enabled` | 596633 |
| `node2.ambari-cluster.local` | `STARTED` | `STARTED` | `active`, `running`, `enabled` | 361003 |
| `node3.ambari-cluster.local` | `STARTED` | `STARTED` | `active`, `running`, `enabled` | 299535 |

The rendered configuration on every node uses the member FQDN as `name` and
IPv4 addresses in every URL. For example, node1:

```yaml
name: 'node1.ambari-cluster.local'
listen-peer-urls: 'http://192.168.48.3:2380'
listen-client-urls: 'http://192.168.48.3:2379,http://127.0.0.1:2379'
initial-advertise-peer-urls: 'http://192.168.48.3:2380'
advertise-client-urls: 'http://192.168.48.3:2379'
initial-cluster: 'node1.ambari-cluster.local=http://192.168.48.3:2380,node2.ambari-cluster.local=http://192.168.48.4:2380,node3.ambari-cluster.local=http://192.168.48.5:2380'
initial-cluster-state: 'existing'
```

`etcdctl member list -w table`:

```text
+------------------+---------+----------------------------+--------------------------+--------------------------+------------+
|        ID        | STATUS  |            NAME            |        PEER ADDRS        |       CLIENT ADDRS       | IS LEARNER |
+------------------+---------+----------------------------+--------------------------+--------------------------+------------+
| 1e45c11be98af66c | started | node1.ambari-cluster.local | http://192.168.48.3:2380 | http://192.168.48.3:2379 |      false |
| 3315497bf2aca44f | started | node2.ambari-cluster.local | http://192.168.48.4:2380 | http://192.168.48.4:2379 |      false |
| ef7c916d6d25cd71 | started | node3.ambari-cluster.local | http://192.168.48.5:2380 | http://192.168.48.5:2379 |      false |
+------------------+---------+----------------------------+--------------------------+--------------------------+------------+
```

`etcdctl endpoint status -w table --cluster` reported version `3.5.18` for all
three endpoints, raft term 3, raft index 19 and node3 as leader. The
`etcdctl member list -w json` identities were:

```json
{"header":{"cluster_id":9602073987788641354,"member_id":17256827771345554801,"raft_term":3},"members":[{"ID":2181361920157349484,"name":"node1.ambari-cluster.local","peerURLs":["http://192.168.48.3:2380"],"clientURLs":["http://192.168.48.3:2379"]},{"ID":3680929067146454095,"name":"node2.ambari-cluster.local","peerURLs":["http://192.168.48.4:2380"],"clientURLs":["http://192.168.48.4:2379"]},{"ID":17256827771345554801,"name":"node3.ambari-cluster.local","peerURLs":["http://192.168.48.5:2380"],"clientURLs":["http://192.168.48.5:2379"]}]}
```

`etcdctl endpoint health --cluster` reported all three endpoints healthy.

## Not Executed In This Acceptance

- STOP, degraded-member service-check/recovery, and restart-only-on-saved-change
  scenarios on this live cluster.
- Live port-conflict, invalid-configuration, download-digest-failure,
  data-directory/ownership-conflict and no-quorum failure injection.
- `VERSION_CHECK` against the live service.
- Browser UI acceptance.
- BIGTOP/3.6.0, ARM64, TLS/mTLS, RBAC and more than three members.
- Nexus upload and `git push`.

The package limits remain documented in `mpacks/etcd/README.md`: HTTP-only lab
transport, no authentication/TLS/RBAC, one or three members only, and strict
all-member health in the service check. The service check reports a degraded
member with quorum still available as `member_health` and still fails the check
for that member.

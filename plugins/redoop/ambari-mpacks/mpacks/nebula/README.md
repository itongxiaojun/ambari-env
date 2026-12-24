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

# NebulaGraph 3.8.0 Service Extension for REDOOP 9.2.0

This schema-1 mpack adds NebulaGraph 3.8.0 to an Apache Ambari REDOOP/9.2.0
cluster on Rocky Linux 8 x86_64. The management pack version is `1.0.0.3`, the
extension is `NEBULA/1.0`, the service definition version is `1.0`, and the
service `NEBULA` contains three independent component roles:

| Component | Role | Cardinality | Process |
| --- | --- | --- | --- |
| `NEBULA_METAD` | Meta service | 1 or 3 | `/opt/ambari-mpacks/nebula/3.8.0/bin/nebula-metad` |
| `NEBULA_STORAGED` | Storage service | 1+ | `/opt/ambari-mpacks/nebula/3.8.0/bin/nebula-storaged` |
| `NEBULA_GRAPHD` | Graph service | 1+ | `/opt/ambari-mpacks/nebula/3.8.0/bin/nebula-graphd` |

The first target topology is one Meta, one Storage and one Graph host. The
Storage cluster identity is stored at `/var/lib/nebula/storage/cluster.id`, so a
reused Meta cluster rejects a Storage host that still carries another cluster
identity instead of silently joining it. The
configuration code accepts one or three Meta hosts and builds the same sorted
`meta_server_addrs` list for every node. Three-Meta Raft configuration is
implemented, but a three-Meta or multi-Storage/Graph live acceptance has not yet
been run; this README does not claim verified HA.

## Software And Sources

| Input | Pinned value |
| --- | --- |
| NebulaGraph | `3.8.0`, Apache-2.0, official GitHub release `v3.8.0` |
| Server archive | `nebula-graph-3.8.0.el8.x86_64.tar.gz`, SHA-256 `f994f7e4cddf03cc3c3f40d34a9c43644705fd60337015d12144a0f11f442957` |
| Service check client | `nebula-console-linux-amd64-v3.8.0`, SHA-256 `8beb952e0b9a0e6bd47479d57680550dc36a4046c58fc5e28f74da3df4c4dfd1` |
| Reference RPM | `nebula-graph-3.8.0.el8.x86_64.rpm`, SHA-256 `2a3db5b777d792b9f6d54e8e2a4d11a31a16e9fbf8ea2e4d7dd631c9ae699ef4` (recorded, not installed) |
| Target platform | Rocky Linux 8.x x86_64, systemd, glibc 2.28+ |
| Target stack | REDOOP/9.2.0 |

The pack downloads the pinned server tar archive and console binary from their
official HTTPS release URLs. Both SHA-256 and SHA-512 values are pinned in
`source.json` and in the runtime scripts; the archive is verified by SHA-512 and
the extracted required files are receipt-checked. Optional `source_url` and
`console_url` settings allow an HTTPS mirror only when it has the same pinned
digests. The pack does not bundle either binary.

The tar package is preferred over the RPM because the official RPM only contains
the same `/usr/local/nebula` files and shell wrappers, not systemd units. The
pack installs the tar under `/opt/ambari-mpacks/nebula/3.8.0` and manages its own
`ambari-nebula-*.service` units. It refuses to run if `/usr/local/nebula`, a
foreign Nebula systemd unit, or a foreign Nebula process is found.

## Topology, Ports, And Paths

`meta_server_addrs` is always generated from the assigned `NEBULA_METAD` hosts in
sorted order; it is identical on Meta, Storage and Graph hosts. Each host uses
its own Ambari-assigned hostname for `local_ip`; `127.0.0.1` and hard-coded
invented FQDNs are not written into the configuration.

Official NebulaGraph 3.8.0 default ports are used:

| Service | RPC | Adjacent ports | HTTP |
| --- | --- | --- | --- |
| Meta | 9559 | 9560 (Raft) | 19559 |
| Storage | 9779 | 9778 (admin), 9780 (Raft) | 19779 |
| Graph | 9669 | — | 19669 |

The HTTP ports are used by the native `/flags` observation. The pack sets
`ws_ip` to the assigned hostname rather than `0.0.0.0`. All ports are editable
through `nebula-env`; the Raft/admin ports follow the RPC port and are validated
for collisions within a role and for co-located roles on one host.

| Path | Purpose |
| --- | --- |
| `/opt/ambari-mpacks/nebula/3.8.0/` | Extracted, pinned server distribution |
| `/opt/ambari-mpacks/nebula/3.8.0/bin/nebula-console` | Pinned service-check client |
| `/etc/nebula/ambari/nebula-metad.conf` | Native Meta configuration |
| `/etc/nebula/ambari/nebula-storaged.conf` | Native Storage configuration |
| `/etc/nebula/ambari/nebula-graphd.conf` | Native Graph configuration |
| `/var/lib/nebula/meta` | Persistent Meta data |
| `/var/lib/nebula/storage` | Persistent Storage data and its `cluster.id` identity |
| `/var/lib/nebula/run` | Runtime PID files |
| `/var/lib/nebula/ambari` | Root-only applied marker, password state and ownership record |
| `/var/log/nebula` | Service logs |
| `/etc/systemd/system/ambari-nebula-{metad,storaged,graphd}.service` | Service units |

Stopping a component stops only its unit. It does not delete data, the applied
marker, the root-password state, or the ownership record. Removing the service
definition from Ambari does not automatically delete these paths.

## Configuration

`nebula-env` holds the managed basic settings: the three derived host lists,
the six RPC/HTTP ports, the mandatory root password, and optional source mirrors.
The three native files are editable complete content properties:

- `nebula-metad-conf/content`;
- `nebula-storaged-conf/content`;
- `nebula-graphd-conf/content`.

They retain placeholders such as `{{meta_server_addrs}}`, `{{local_ip}}`,
`{{data_path}}` and the role-specific port placeholders. Unknown, malformed or
empty placeholders and empty content are rejected. Lines must be comments or
`--flag=value`; duplicate flags are rejected. The daemon mode, PID path, log
path, topology addresses, listeners, data path and Graph authentication flags
are managed by basic settings: a saved content value that conflicts with them
fails configuration validation instead of being silently accepted.

A failed validation or write leaves the previous file intact. A successful write
is atomic; the previous complete file is retained as
`<file>.ambari-before`. Each component writes only its own native file. Saving a
configuration version does not restart a component. The applied marker is not
updated by `configure`; it is written after a successful start. The service
check compares the saved/rendered configuration with the marker and with the
running `/flags` output on every assigned component host, so a saved but
unapplied change is reported until the component is restarted.

`nebula-env/root_password` is mandatory. It must contain 12 to 24 ASCII
characters from letters, digits and `._~!@#$%^&*()+-=`; `nebula` and a small weak
password set are rejected. Authorization is always enabled in the managed Graph
configuration (`enable_authorize=true`, `auth_type=password`).

The upstream default root password is used only during the first Graph start to
establish the configured password. The start action authenticates with the
stored password, the configured password, or the upstream initial password in
that order, changes the root password with `ALTER USER`, verifies the new login,
and stores it in a root-only `0600` file. The password is entered into the
console through a private pseudo-terminal and statements that contain a new
password are placed in a temporary root-only script; the password is never
passed in command arguments, environment variables, logs, observations or the
bundle. A repeated start reuses the existing password state. Changing
`root_password` in Ambari changes the live password on the next Graph start.

The pack creates no business users or application passwords. Add them with
nGQL through an authenticated client and manage their secrets outside this mpack.

## Storage Registration And Lifecycle

The startup order is expressed in `role_command_order.json`:
`NEBULA_METAD` → `NEBULA_GRAPHD` → `NEBULA_STORAGED`. The Graph start action
authenticates, verifies the Meta quorum and leader, and runs the official
`ADD HOSTS "<assigned-host>":<storage-port>` statement for every assigned but
unregistered Storage host. Each Storage start also verifies and registers its
own host before starting its unit. `ADD HOSTS` is idempotent: already-registered
hosts are not added again. This pack never runs `DROP HOSTS`.

Before starting the systemd unit, the START action removes a per-role PID file
when its recorded PID is dead or `/proc/<pid>/comm` is not the role binary. This
allows Ambari's native Service Auto Start (`cluster-env.recovery_type=AUTO_START`
with component `recovery_enabled=true`) to recover a NEBULA component after a
host or container restart even if an unrelated process reused the old PID. A
PID file whose live process is still the role binary is never removed.

Lifecycle actions use the Ambari management-pack execution protocol and report
structured observations:

| Action | What it does and verifies |
| --- | --- |
| INSTALL | Checks Rocky 8 x86_64, glibc, systemd, CPU/memory/disk/open-file limits and ownership; installs the pinned server tar and console; verifies the 3.8.0 binaries and console digest; creates owned data/log directories |
| CONFIGURE | Validates topology, ports, placeholders and native flags; atomically writes the local component file and unit; reloads systemd; does not start or restart |
| START | Starts only the local unit; waits for the native `/flags` view and RPC listener; on Graph, changes the root password, verifies Meta quorum, registers Storage hosts and waits for the Graph host to be online; on Storage, waits for its host to be `ONLINE`; then writes the applied marker |
| STOP | Stops only the local unit and verifies the systemd state; retains all data and state |
| STATUS | Requires the local unit to be active and its RPC port to listen; reports the applied marker state |
| SERVICE_CHECK | Verifies the local applied marker and local files, every assigned host's `/flags` view, Meta/Storage/Graph `SHOW HOSTS` membership/status/version, the Meta leader, and a unique-space nGQL insert/fetch/drop operation |
| VERSION_CHECK | Reports the installed 3.8.0 binary build, the console digest/version, and the local role |

The service check creates a uniquely named space derived from the Ambari
execution ID, creates a tag, inserts and fetches one vertex, then drops that
space. It never reads or modifies user graph spaces. The drop is attempted even
when the insert or fetch fails. A failed drop is reported as a service-check
failure. The check must run on a host with at least one assigned NEBULA
component; it checks all other assigned hosts over the network rather than
checking only the local host.

## Security And Support Boundary

This is a lab service definition, not production hardening, backup/restore,
upgrade, scale-in, or HA certification. It supports only Rocky Linux 8 x86_64 and
REDOOP/9.2.0; other stack versions and ARM64 are not validated. TLS/SSL, LDAP/Cloud
authentication, Studio, Analytics, Operator/Kubernetes, full-text indexes and
backup platforms are outside the first release. Only the RocksDB storage engine
is the tested path.

NebulaGraph 3.8.0 exposes unauthenticated GET/PUT `/flags` HTTP endpoints. This
pack binds the HTTP service to the assigned cluster hostname instead of
`0.0.0.0` and uses GET `/flags` only for observation, but the network must still
be trusted and firewalled. The service-check client and component RPC ports are
plaintext. Use a protected network and firewall rules appropriate for the
environment.

The service user is `nebula`; data and log directories are `0750` and owned by
that user. Native configuration files are root-owned with group read access.
The applied marker, ownership record and password state are root-only. The root
password state is a protected file, not a production secret store. Three-Meta
configuration is implemented but its live quorum/failure acceptance is pending.

## Local Validation

From the store repository, using a Python 3.10+ authoring environment:

```sh
ambari-mpack --json validate mpacks/nebula
python3 -m unittest tests.test_nebula -v
ambari-mpack --json build --packs nebula --repository . \
  --output dist-nebula --bundle nebula
```

The pack has no `generic-base` dependency because it is a REDOOP 9.2.0 extension. The
implementation and packaging evidence is recorded in
[docs/nebula-acceptance.md](../../docs/nebula-acceptance.md).
Live cluster import, enable, service addition and deployment are pending the
main controller's integration and explicit deployment authorization.

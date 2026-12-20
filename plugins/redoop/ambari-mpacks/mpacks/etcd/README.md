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

# etcd 3.5.18 Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a standalone `ETCD` service to a compatible
REDOOP 9.2.0 cluster on Rocky Linux 8 x86_64. It installs the pinned official etcd
release, manages one or three members, enables its systemd unit and provides a
service check that verifies every assigned member.

This package has live acceptance on a three-member REDOOP/9.2.0 cluster,
including IMPORT, an in-place management-pack update to `1.0.0.2`, START and
the multi-member service check. See
[docs/etcd-acceptance.md](../../docs/etcd-acceptance.md).

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `etcd` version `1.0.0.2` |
| Extension / service definition | `ETCD/1.0`; service definition version 1.0 |
| Service / component | `ETCD` / `ETCD` |
| Software | etcd `3.5.18` |
| Software license | Apache-2.0 |
| Source archive | official GitHub release `etcd-v3.5.18-linux-amd64.tar.gz` |
| Source archive SHA-256 | `6ddde039a7a506badf34e7edfb38e1ea90e36f05c8cfceba602045df623d86fa` |
| Source archive SHA-512 | `1e421e5818c68047fe7242fc8ca6a3335cb5a9d7b33dfa1a7cdae6f40814b28584c423716987f669de0097b4aa693d5de29f9879724d7fa43bf856624b6b58f8` |
| Source archive size | 20,498,865 bytes |
| etcd binary SHA-256 | `741c620c3116c402b0d4ac5731ee0eaad8c3283872442bbce2ee8046287b70c2` |
| etcdctl binary SHA-256 | `d55d2aa8fd57d64bb4515262ff993ab346561badc41981d3fb59679be0198511` |
| etcdutl binary SHA-256 | `7e480995147d9674abb4dd446c12d3d6bde3332e175d3f131be9f2d535acd0fa` |
| Runtime platform | Rocky Linux 8, x86_64, systemd |
| Target stack | REDOOP/9.2.0; other stack versions are not validated by this pack |
| Topology | exactly one or three members; no two-member or five-plus topology |
| Config types | `etcd-env` (basic settings), `etcd-conf` (complete etcd YAML) |

The archive is the official release asset published by etcd for tag
`v3.5.18` (commit `5bca08ec10d2ffcc658a5002381a3e5600d7132f`). The release
contains `etcd`, `etcdctl`, `etcdutl`, README files and documentation. The
binary digests above were measured from that archive. The release archive does
not contain an upstream LICENSE file; the package LICENSE/NOTICE identify
etcd's Apache-2.0 license and upstream source.

## Install And Verification

`INSTALL` performs these steps on each assigned `ETCD` component host:

1. Require Rocky Linux 8 x86_64 and systemd.
2. Refuse to proceed if an unmanaged etcd is found at common system paths or
   unit locations (`/usr/bin/etcd`, `/usr/local/bin/etcd`, `/etc/systemd/system/etcd.service`,
   `/etc/etcd/etcd.conf`, and similar) or if `etcd` is found on `PATH`.
3. Create or reuse the configured `etcd_user` system account and group and
   create `/etc/etcd/ambari` with owner `etcd_user`, mode `0750`.
4. Create or validate `data_dir` with owner `etcd_user`, mode `0700`, and an
   ownership marker; an existing nonempty directory without the marker is
   rejected instead of adopted.
5. Refuse to start installation if client or peer TCP ports are already used
   while the unit is inactive.
6. Download the archive or use a configured mirror, verify both pinned digests,
   extract into a temporary directory and atomically rename it to
   `/opt/ambari-mpacks/etcd/3.5.18`.
7. Verify the installed binaries against the pinned SHA-256 values and confirm
   the reported versions are `3.5.18`, then write
   `/etc/etcd/ambari/install-receipt.json` with the source URL, archive digests
   and binary digests.

A verified cache at `/var/cache/ambari-mpacks/etcd-3.5.18.tar.gz` is used if it
already exists; its SHA-256 and SHA-512 are checked. The optional
`etcd-env/source_url` may point to an HTTP or HTTPS mirror of the same archive.
The digest never changes and the URL must not contain credentials, a query or
a fragment. Installation is idempotent, uses a lock and does not take over
unmanaged data or binaries. The OS packages `python3-dbus`,
`python3-gobject-base`, `python3-pyyaml` and `ca-certificates` are declared in
the service definition; PyYAML is used for native YAML validation.

## Configuration

Settings in `etcd-env`:

| Property | Purpose |
| --- | --- |
| `etcd_hosts` | Derived from the assigned `ETCD` component hosts; leave empty. Only one or three hosts are accepted. |
| `etcd_user` | Service account and group, default `etcd`; root is rejected. |
| `data_dir` | Persistent member data directory, default `/var/lib/etcd`. |
| `client_port` | Client listener port, default `2379`. |
| `peer_port` | Peer listener port, default `2380`; must differ from `client_port`. |
| `cluster_token` | Optional cluster token; empty derives a stable token from the assigned hosts and ports. |
| `source_url` | Optional HTTP(S) mirror of the pinned archive. |
| `conf_content` | Legacy compatibility input for a complete etcd YAML document. Prefer `etcd-conf/content`; if both are set they must match. |

`etcd-conf` holds the complete native etcd 3.5 YAML document in its `content`
property. It supports these placeholders, rendered per host:

`{{name}}`, `{{member_name}}`, `{{hostname}}`, `{{data_dir}}`,
`{{client_port}}`, `{{peer_port}}`, `{{etcd_user}}`,
`{{listen_client_urls}}`, `{{listen_peer_urls}}`,
`{{advertise_client_urls}}`, `{{advertise_peer_urls}}`,
`{{initial_cluster}}`, `{{cluster_token}}` and
`{{initial_cluster_state}}`.

The following YAML keys are managed by Ambari and must match the assigned
topology: `name`, `data-dir`, `listen-peer-urls`, `listen-client-urls`,
`advertise-client-urls`, `initial-advertise-peer-urls`, `initial-cluster`,
`initial-cluster-token` and `initial-cluster-state`. Other etcd settings are
editable. A missing managed key is appended to a block-style document; a
conflicting value, duplicate key, non-mapping document, empty content,
unknown/unresolved placeholder or invalid YAML fails before the current file is
replaced. The configuration is written with a temporary file and atomic rename,
and the immediately preceding file is retained as `etcd.yaml.ambari-before`.
User-saved content is never replaced by package defaults.

The member name is the assigned host FQDN. Each host gets that same name in
its YAML document and as its entry in the sorted, comma-separated
`initial-cluster`. This makes member names unique and keeps `--name` and the
peer URL list consistent. etcd rejects hostnames in listen and advertise URLs
(`expected IP in URL for binding`), so those URLs use the member's resolved
IPv4 address while the member name and the `initial-cluster` name side of
each entry remain the configured FQDN. A host must resolve to exactly one
IPv4 address; an unresolvable name or several addresses fail configuration
instead of guessing. If `cluster_token` is empty, the package derives a
stable token for the assigned host/port set; set an explicit token only when
all members are intended to share that value.

The `initial-cluster-state` value is not user managed. It is `new` while the
member directory has no data and `existing` after a member directory contains
data. The applied-configuration digest covers the Ambari inputs and topology
but excludes this derived bootstrap state, so the first bootstrap does not
look like a stale configuration after the member starts.

`etcd-conf` is the preferred editor. The legacy `etcd-env/conf_content`
property remains accepted as a content source; if both values are set they
must be identical, and `etcd-conf/content` is the value used by the editor.
TLS/mTLS, discovery, proxy mode, nonempty `wal-dir` and `force-new-cluster` are
rejected by this package version. A `wal-dir` value must remain empty.

## Paths And Lifecycle

| Path | Purpose |
| --- | --- |
| `/opt/ambari-mpacks/etcd/3.5.18/` | Verified etcd, etcdctl, etcdutl, READMEs and archive receipt |
| `/etc/etcd/ambari/etcd.yaml` | Rendered native etcd YAML document |
| `/etc/etcd/ambari/runtime.json` | Protected runtime identity, ports, member name and digest |
| `/etc/etcd/ambari/launcher.py` | Protected systemd launcher and applied-marker helper |
| `/etc/etcd/ambari/started.json` | Local runtime digest written at process start |
| `/etc/etcd/ambari/install-receipt.json` | Software source and binary digest receipt |
| `/etc/systemd/system/ambari-etcd.service` | systemd service unit, enabled at boot |
| `/var/lib/etcd` | Member data directory (configurable via `data_dir`) |
| `/var/cache/ambari-mpacks/etcd-3.5.18.tar.gz` | Optional pre-seeded verified archive cache |

The lifecycle implements `install`, `configure`, `start`, `stop`, `status`,
`service_check` and the `VERSION_CHECK` custom command. `configure` validates
the candidate document, writes runtime and unit files, reloads/enables systemd
and then atomically replaces the configuration. `start` runs configure first,
keeps an already-active member only when the saved configuration is applied and
the local listeners are open, otherwise stops and starts the unit. It waits for
the local client and peer TCP listeners, not for cluster quorum; it reports
`cluster_health: deferred_to_service_check`. This is intentional so a
three-member Ambari START does not deadlock while members are starting. A
failed start reports systemd state and leaves the data directory intact.

`stop` stops the unit and never deletes data. `status` reports a non-running
component when the unit is inactive. The launcher writes the local
`started.json` digest, forks a marker helper and then replaces itself with
`etcd --config-file /etc/etcd/ambari/etcd.yaml`. The helper writes the applied
marker to the etcd key `/ambari-mpack/etcd/<cluster_token>/applied/<member-name>`
after the cluster can accept a quorum write. That marker contains only the
host/name, software version and configuration digest. The service check
compares all member markers with the expected per-member digests, detects
"saved but not restarted" configuration and reports the responsible hosts.
Default etcd logs go to stderr and therefore to the systemd journal; use
`journalctl -u ambari-etcd` on the member. There is no separate log directory.

## Service Check

The service check resolves the `etcd_hosts` topology from Ambari and checks all
assigned members, not only the host running the check. It verifies the local
software receipt and binary digests, then for every assigned host checks the
etcd client endpoint health and endpoint status, the member list and member
URLs, the absence of learner members, the `3.5.18` version, a live quorum and a
consistent leader. It performs a read/write round trip using a unique key under
`/ambari-mpack/etcd/checks/`, verifies the value and deletes the key, reporting
cleanup status. It then compares every member's applied-configuration marker
with the digest computed from the saved Ambari configuration. Missing markers
are retried briefly; stale markers fail immediately and identify the host.

A three-member cluster with one member stopped has quorum available but the
check fails at `member_health` and reports `quorum.available: true` plus the
degraded host. A stopped single member or disabled cluster fails at the
connectivity/quorum stage. A failed read/write or cleanup is reported as its
own stage. The check never treats "local process is running" as cluster health.

## Topology And Security Boundary

Only one or three members are supported by this version. The component
cardinality is `1+` so the Add Service wizard can select a valid topology, but
the service scripts reject two members and any count other than one or three.
Data placement and member names are derived from the assigned hosts. There is
no two-member, five-member, cross-cluster, gateway or Kubernetes-managed mode.
A two-member selection fails the configuration/validate path instead of
silently creating an unsupported cluster.

This package is a laboratory implementation. It uses plain HTTP for client and
peer traffic, has no authentication, authorization, TLS, mTLS, RBAC or
certificate rotation. The client listen list contains the member's resolved
IPv4 address and, unless that address is itself a loopback address,
`127.0.0.1`; the peer listener uses the member's resolved IPv4 address. Do not
expose etcd on an
untrusted network or treat this as a production security configuration. The
content validator intentionally rejects TLS-related settings in this version.
No credentials are stored in `etcd-env`, the bundle or the markers. The service
uses the dedicated `etcd_user` account and a systemd unit with
`LimitNOFILE=65536` and `CAP_NET_BIND_SERVICE` for low configured ports.
Environment, firewall and SELinux settings are not changed.

## Differences From The Old Reference Implementation

The old reference definition was an etcd 3.4 draft with a download from a
placeholder URL and no digest check. This package changes that behavior:

- Software is pinned to etcd `3.5.18` and verified by SHA-256 and SHA-512 at
  install time; `etcd`, `etcdctl` and `etcdutl` are all installed and version
  checked.
- The service account, configuration directory, data directory ownership and
  systemd unit are created; `daemon-reload` and enable are performed. Python 3
  syntax is used throughout.
- The old member name list (`default0`, `default1`, ...) with a single `default`
  name is replaced by per-host unique names that exactly match
  `initial-cluster` and peer URLs.
- Placeholders are rendered explicitly, unknown/residual placeholders fail, and
  the native YAML document is validated and written atomically with the old
  file retained on failure.
- Bootstrap state is derived from the member data instead of always forcing
  `new`; no data is deleted on stop or restart.
- The empty service check is replaced by a multi-member health, membership,
  quorum, version, read/write and applied-configuration check.
- `VERSION_CHECK` reports the installed software version, and
  `tests/test_etcd.py` plus `docs/etcd-acceptance.md` record the test and
  implementation evidence.

## Upgrade, Reinstall, Uninstall And Recovery

Management-pack versions are immutable once imported/dispersed. Change the
definition, increment the management-pack version, rebuild and republish; do not
overwrite an imported version. Reinstall verifies the existing archive receipt
and binaries and recreates only managed missing state. Stop and definition
removal do not delete the data directory or the service account; that is left
for an explicit operator action.

The package does not implement etcd snapshot backup, snapshot restore,
maintenance or compaction jobs. Use the installed `etcdutl`/`etcdctl` and the
etcd recovery documentation for backup and recovery; stop the member before a
restore and preserve the data directory if you need to roll back manually. A
changed `etcd_user` is aligned on the existing managed data directory; a data
directory without this package's ownership marker is never adopted.

## Tests

```sh
python3 -m unittest tests.test_etcd -v
```

The focused tests cover topology/member mapping, placeholder rendering, YAML
and managed-key validation, legacy content, configuration digests, data
directory ownership and conflicts, digest/archive installation, launcher
markers, state transitions, start/stop behavior, service check success and
failure paths, read/write cleanup and metadata/shared-file consistency. Live
cluster acceptance is recorded separately in
[docs/etcd-acceptance.md](../../docs/etcd-acceptance.md); the unit tests do not
perform Ambari operations.

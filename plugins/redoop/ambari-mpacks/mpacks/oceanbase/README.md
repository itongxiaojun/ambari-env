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

# OceanBase Community Edition 4.4.2.3 Observer Service Extension for REDOOP 9.2.0

This management pack adds an `OCEANBASE` service to a compatible
REDOOP/9.2.0 cluster on Rocky Linux 8 x86_64. It installs the pinned OceanBase
Community Edition 4.4.2.3 LTS EL8 x86_64 RPM payload on every assigned host,
bootstraps the sys tenant with the observer MySQL-protocol interface, runs one
observer per host under systemd, and checks every assigned host with a real SQL
connection and live parameter comparison.

**Current package status: `DEPLOYED / ACCEPTED_WITH_LIMITATIONS`.** The final
release `oceanbase/1.0.0.2` is active in Ambari and deployed as a three-node,
three-zone `OCEANBASE` service on `node2`, `node3` and `node4` of
`ambari-cluster` (REDOOP/9.2.0). Static validation, 15 package tests, the 628
test repository suite, deterministic builds, successful API/CLI
`SERVICE_CHECK`/`VERSION_CHECK` on every assigned host, saved-configuration
drift failure, stop/start recovery and user-data retention are recorded in
[docs/oceanbase-acceptance.md](../../docs/oceanbase-acceptance.md). Browser UI
acceptance was not performed. Release history: `1.0.0.0` failed its first
three-node START because the initial bootstrap query used a 60-second read
timeout; `1.0.0.1` raised the bootstrap timeout and completed the live
deployment; `1.0.0.2` is the final documentation registration and default
verified-Nexus-mirror update with the same runtime.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `oceanbase` version `1.0.0.2` |
| Extension / service definition | `OCEANBASE/1.0`; service definition version 1.0 |
| Service / component | `OCEANBASE` / `OCEANBASE_SERVER`; cardinality `1+` |
| Software | OceanBase Database Community Edition `4.4.2.3` LTS (`v4.4.2_CE_BP3`) |
| Software license | Mulan Public License v2 (MulanPubL-2.0), not Apache-2.0 |
| Source RPM / default source | `oceanbase-ce-4.4.2.3-103000052026090811.el8.x86_64.rpm`, 178,018,816 bytes, SHA-256 `bbdb9d3887fee13a8d93da8b6c588babebfa5c9a44a814e3a6d51c27be59161e`; default internal Nexus mirror `http://192.168.100.103:8081/repository/raw/ambari-env/oceanbase/1.0.0.2/`, upstream official OceanBase mirror |
| Observer binary pin | `bin/observer`, 871,526,336 bytes, SHA-256 `626ee6592a8afb1e477c28430f341131c984b6b652ee9ba0ebacab913a3691fb` |
| Runtime platform | Rocky Linux 8.10, x86_64, systemd |
| Target stack | REDOOP/9.2.0; other stack versions are not declared by this pack |
| Topology | one observer per assigned host; zone assignment is derived from the sorted assigned host list as `zone1`, `zone2`, ... |
| Config types | `oceanbase-env` (topology, ports, capacities, paths, credential, source) and `oceanbase-observer-conf` (complete native observer `-o` options content with managed placeholders) |
| Default ports | MySQL protocol `2881` (`-p`), RPC `2882` (`-P`) |
| Data / log / runtime config | `/var/lib/ambari-oceanbase/data/store` (data), `/var/lib/ambari-oceanbase/oceanbase/log` (log), `/etc/ambari-oceanbase` (runtime documents and rendered options) |
| Ambari-managed unit | `ambari-oceanbase.service` |
| Ambari OS user | `oceanbase` system account (created by the service definition) |
| Included scope | observer install/configure/start/stop/status/version_check/service_check, sys tenant bootstrap, root password initialization, multi-observer membership |
| Excluded scope | OBProxy, OBAgent, OCP/OCP Express, ODC, OBAgent, tenant/unit management, backup, TLS, CDC/Binlog, scale-out/scale-in, upgrade path, production HA support |

The RPM is downloaded at install time from the verified internal Nexus raw
mirror by default (the official OceanBase HTTPS URL or another HTTP(S) mirror
may be restored through `source_url`) and verified against its pinned size and
SHA-256 before extraction. The payload is unpacked from the relocatable RPM into
`/var/lib/ambari-oceanbase/oceanbase`; the observer binary is verified again
against its own pinned SHA-256. No distribution RPM is installed and no system
`/home/admin/oceanbase` directory is created or taken over. A pre-existing
unmanaged observer installation or `oceanbase.service` unit causes install to
fail rather than take it over.

## Topology and bootstrap

- `OCEANBASE_SERVER` has cardinality `1+`. Every assigned host runs one observer;
  the Ambari host list is resolved to exactly one IPv4 address per host. An
  ambiguous or IPv6-only hostname fails.
- Zones are derived deterministically from the sorted assigned host list. Adding
  or removing hosts after bootstrap is not supported by this release and fails
  the live membership check; it is not advertised as reassignable.
- The first host in the sorted list performs one-time cluster bootstrap:
  `ALTER SYSTEM BOOTSTRAP ZONE 'zone1' SERVER 'ip:2882', ...` with the assigned
  hosts, waits for the peer ports, sets the sys root password with `ALTER USER`
  and then verifies all hosts through `DBA_OB_SERVERS`. Other hosts wait until
  the cluster is visible and authenticated. Repeated START calls detect the
  bootstrapped state and do not bootstrap again.
- A single observer works for lab/dev use but has no redundancy. A multi-zone
  SMALL cluster can be requested through the 1+ cardinality. The acceptance
  record covers both a direct single-node runtime smoke and the final
  three-observer/three-zone deployment on `node2`, `node3` and `node4`; other
  host counts, scaling in place and production HA scenarios are not covered.
- `root_password` is a mandatory Ambari PASSWORD property (12 to 128 characters,
  lowercase, uppercase and a digit, no line breaks). It is used only during the
  request, never written to package files, runtime documents, logs or
  observations. Changing the property after bootstrap does not rotate the
  database password: START/CHECK report the authentication drift and require an
  explicit manual rotation.
- Data directories are marked and never adopted when non-empty without the
  package's ownership marker. STOP, definition removal and reinstall never
  delete data; a repeated INSTALL with a valid receipt is idempotent.

## Configuration and validation

`oceanbase-env` contains ports, capacities, cluster identity, data path, source
URL and the sys root password. `oceanbase-observer-conf/content` is the complete
native observer `-o` option content, one `key=value` entry per line. It renders
the managed placeholders `{{memory_limit}}`, `{{system_memory}}`,
`{{datafile_size}}`, `{{log_disk_size}}`, `{{cpu_count}}` and
`{{min_full_resource_pool_memory}}`. `min_full_resource_pool_memory` is
validated as a capacity but passed to OceanBase as an integer byte count
(`__min_full_resource_pool_memory`) because the observer rejects `1G` for that
hidden parameter. Topology and identity options (`cluster`, `cluster_name`,
`cluster_id`, `appname`, `zone`, ports, `data_dir`, `local_ip`, `devname`,
`log_dir`) are managed by `oceanbase-env` and rejected in content. Unknown or
missing placeholders, duplicate options, invalid values and unmanaged options
fail before any file is replaced.

`configure` writes `/etc/ambari-oceanbase/observer-options.conf`,
`/etc/ambari-oceanbase/runtime.json` and the systemd unit atomically with
root-owned modes and reloads systemd. Saved content is not treated as loaded
until a restart. The service check verifies both the local start marker and the
live `GV$OB_PARAMETERS` values for every assigned server (including `cluster`
and `cluster_id`), so changing configuration without restarting is detected.

## Paths, logs and lifecycle

- Software / data: `/var/lib/ambari-oceanbase` (root-owned ownership marker; the
  service account can traverse it and create observer runtime directories).
- Observer home: `/var/lib/ambari-oceanbase/oceanbase`; package files remain
  root-owned, while `etc`, `log`, `run`, `audit` and `wallet` are service-owned.
- Data store: `/var/lib/ambari-oceanbase/data/store/{clog,slog,ilog,sstable}`.
- Runtime documents: `/etc/ambari-oceanbase` (mode 0750).
- Logs: `/var/lib/ambari-oceanbase/oceanbase/log` (OceanBase observer logs).
- Systemd unit: `/etc/systemd/system/ambari-oceanbase.service`.
- Custom command: `VERSION_CHECK`, implemented as `scripts/server.py` action
  `version`. It verifies the installed binary digest and, when the observer is
  active, queries `SELECT VERSION()` from the MySQL protocol endpoint.
- STOP accepts systemd's `failed` state after terminating the observer, clears
  the failed unit state with `ResetFailedUnit`, and records that data is
  preserved. A failed unit does not prevent a later START.

## Service check

`service_check.py` resolves the assigned `observer_hosts` from Ambari
configuration and connects with the configured credential to every assigned
host on `mysql_port` (never just the command host). It verifies:

1. `SELECT VERSION()` contains `OceanBase_CE-v4.4.2.3`;
2. `oceanbase.DBA_OB_SERVERS` contains exactly the assigned IP/RPC-port/zone
   set, every server is `ACTIVE`, the SQL port matches, the build version
   matches, and at least one root-server replica exists;
3. `oceanbase.GV$OB_PARAMETERS` for every assigned server matches the rendered
   option content plus `cluster` and `cluster_id` (capacity and boolean values
   are normalized before comparison);
4. when run on an assigned host, its install receipt, binary digest, systemd
   unit state and start marker match the current configuration.

Failure messages name the assigned host and the class of drift (membership,
version, active state, missing parameter, or saved configuration not applied)
without echoing the password.

## Limitations and security boundary

- This is a lab-scoped observer-only package, not a production OceanBase
  deployment. OBProxy/connection routing, OBAgent monitoring, OCP, multi-tenant
  management, backups, TLS, arbitration and HA guarantees are not included.
- The sys tenant only is bootstrapped; no business tenants, users or databases
  are created by the package.
- The observer is run as the `oceanbase` system account; the RPM payload and
  binary remain root-owned and are verified by digest. The data directory and
  runtime home are owned by the service account.
- Credentials, root passwords and key material are never placed in the
  management pack, generated unit, runtime document or structured observation.
- The pack's own scripts and documentation are Apache-2.0. OceanBase software is
  licensed under MulanPubL-2.0 and is downloaded from the official mirror; see
  `NOTICE`.

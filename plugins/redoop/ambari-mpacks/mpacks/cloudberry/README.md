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

# Apache CloudBerry 2.2.0 Management Pack

This pack adds Apache CloudBerry (Incubating) 2.2.0 to `REDOOP/9.2.0` on
Rocky Linux 8 x86_64. It manages one coordinator, an optional standby
coordinator and one or more segment hosts with optional primary/mirror
segments. Management-pack version `1.0.0.3` is the current release; it adds an optional `CLOUDBERRY_PXF` component. The initial
`1.0.0.0` import failed on hosts without OpenSSH host keys; `1.0.0.1` generates
missing host keys before validating `sshd`; `1.0.0.2` stops the coordinator
before the no-op segment and standby tasks, avoiding Ambari's post-stop wait
deadlock. The pack installs the official
CloudBerry RPM and creates a real `gpinitsystem` cluster; it does not use a
placeholder process.

## Distribution And Platform

| Item | Value |
| --- | --- |
| Upstream release | Apache CloudBerry (Incubating) `2.2.0` (tag `2.2.0-incubating`) |
| Source commit | `13d3c58eaa0c07afab350dcafbbae7ef610aa862` |
| Official asset | `apache-cloudberry-db-incubating-2.2.0-1.el8.x86_64.tar.gz`, 23,207,917 bytes |
| Archive SHA-512 | `6ee0f38519a6eea5b4ff9d9b8f4e208b85f9dbf29d4665ecd6691c05f3c0274bfddd342abc0b885d6bea66ba2266c5bea1b852985e5eaa4a00afb0b4ebf31e3b` |
| RPM | `apache-cloudberry-db-incubating-2` 2.2.0-1.el8 x86_64 |
| RPM SHA-512 | `8b4027ce9e226fecb597d9a88f4aee6d3f9b8236413142fe8d287efc6d8ee7d3ad423ff40a39e7fab66b938ca215a78bed5feb57e6473d66bbbc041ba0a5f765` |
| License | Apache-2.0 (the management-pack code remains Apache-2.0; the upstream software is not relicensed) |
| Platform | Rocky Linux 8.10 x86_64 with systemd |
| Stack | `REDOOP/9.2.0` |

`install` downloads the tar archive to
`/var/cache/ambari-mpacks/cloudberry-2.2.0-el8-x86_64.tar.gz`, verifies its
pinned SHA-512, extracts the RPM and its checksum metadata inside a temporary
directory, verifies the RPM against the pinned digest, and installs it with
dnf. The installed files are under `/usr/local/cloudberry-db-2.2.0` with the
usual `/usr/local/cloudberry-db` symbolic link. The install receipt is
`/var/lib/cloudberry/install.json`. An operator may preload the cache or set
`binary_url` to an HTTPS mirror, but the same SHA-512 is always required.
A different installed CloudBerry RPM is rejected, not replaced. `postgres
--version` reports the PostgreSQL base version; the package version is checked
through RPM and through `gpinitsystem -v` (2.2.0-incubating build 13d3c58eaa0).

`openssh-server` and `openssh-clients` are required (`osSpecifics`). `sshd` is
enabled and started. SELinux, firewalld, transparent huge pages, sysctl and
`systemd-logind` are not rewritten by this package; the target hosts already
have large shared-memory limits, `vm.overcommit_memory=1`, a high open-file
limit and SELinux disabled. A host with different prerequisites must be
reviewed before deployment.

## Components And Topology

- `CLOUDBERRY_COORDINATOR` (cardinality 1, MASTER) — the coordinator.
- `CLOUDBERRY_STANDBY_COORDINATOR` (cardinality 0-1, MASTER) — optional warm
  standby coordinator.
- `CLOUDBERRY_SEGMENT` (cardinality 1+, SLAVE) — segment hosts. Each host gets
  `segments_per_host` primary instances and, when `mirror_mode` is not `none`,
  the same number of mirror instances.
- `CLOUDBERRY_PXF` (cardinality 0+, SLAVE, optional) — Apache CloudBerry PXF
  2.2.0 on segment hosts, used for external tables such as S3/Parquet. It is
  assigned only to hosts that are CloudBerry segment hosts.

The recommended lab topology is coordinator `node1`, standby `node2`, and
segments on `node1`–`node4`, with `segments_per_host=1` and
`mirror_mode=spread`. The runtime resolves the assigned hostnames from Ambari
and uses their short names for CloudBerry; the short names must resolve on all
cloudberry hosts. Segments, coordinator and standby may share a host; the
coordinator and standby must be different hosts. `gpinitsystem` requires at
least two primary segments. With `mirror_mode=spread`, the number of distinct
segment hosts must be greater than `segments_per_host`; otherwise the
configuration is rejected before start. `mirror_mode=none` omits the mirror
block and is intended for very small or non-redundant clusters.

The pack does not enable or deploy FTS/ETCD (`gpinitsystem -U` is never
passed). It does not use, modify or reuse the cluster's existing ETCD service.

## Accounts, SSH And Data Directories

The runtime creates a `gpadmin` group and user (default UID/GID `2000`,
configurable). Existing accounts with a different UID/GID or a non-login shell
are rejected. The `gpadmin` password comes from the required Ambari PASSWORD
property `gpadmin_password` and is applied through `chpasswd` standard input.
It is never written to files, logs, command arguments, the observation result
or this repository.

The coordinator bootstraps passwordless SSH itself. `gpadmin` keys are
generated on every host; the coordinator's public key is installed on the
standby/segments, then `gpssh-exkeys` exchanges the host keys for n→n access.
The initial key copy uses `SSH_ASKPASS` with the password in a protected
environment variable and no password in argv. Password authentication and
public-key authentication must be enabled in `sshd_config`; the script checks
this. `sshd` is enabled and started. The n→n keys allow a service check to run
from any CloudBerry host and reach the coordinator. No root SSH key is used.

Data directories, owned by `gpadmin`, are:

- coordinator/standby parent: `/data/cloudberry/coordinator` (instance
  `gpseg-1` below it);
- primary base: `/data/cloudberry/primary`;
- mirror base: `/data/cloudberry/mirror`.

State is under `/var/lib/cloudberry`; configuration is under `/etc/cloudberry`.
Existing nonempty data directories owned by another account, or existing
`gpseg*` directories before initialization, are rejected. STOP and definition
retirement never remove data. Installation and configuration are idempotent;
a failed `gpinitsystem` is left in place for inspection and no automatic backout
is run.

## Configuration

`cloudberry-env` holds topology, ports, directories, credentials, UID/GID,
`segments_per_host`, `mirror_mode`, `database_name`, `segment_prefix` and the
optional `binary_url`. Default ports are coordinator/standby `15432`, primary
base `20000`, mirror base `21000`, replication base `22000` and mirror
replication base `23000`. These defaults avoid the existing `5432`, `9000`,
`8030`, `8040` and other listeners on the target nodes. Port ranges must not
overlap; primary/mirror/replication ports are checked independently of the
existing services.

`cloudberry-gpinitsystem` is the complete native `gpinitsystem_config` text.
Managed double-brace placeholders are rendered from `cloudberry-env`:
`SEG_PREFIX`, `PORT_BASE`, `DATA_DIRECTORY`, `COORDINATOR_HOSTNAME`,
`COORDINATOR_DIRECTORY`, `COORDINATOR_PORT`, `TRUSTED_SHELL`, `DATABASE_NAME`
and the mirror block. The rendered file is validated against the env values
and must not contain unresolved active placeholders in non-comment lines.
This file is used only for initial creation. If it is changed after the
cluster exists, START and SERVICE_CHECK report that reinitialization is
required rather than silently rebuilding or rewriting the cluster.

`cloudberry-gucs` is a PostgreSQL-style `name = value` text file (one setting
per line, comments allowed). It is applied across the coordinator, standby and
segments with `gpconfig -c`, with obsolete managed keys removed using
`gpconfig -r`, followed by a cluster restart. Instance-specific keys such as
`port`, `data_directory`, `listen_addresses`, `gp_role`, `gp_contentid` and
`gp_dbid` are rejected. The default file contains examples only and changes no
settings. Only role-independent single values are supported; parameters that
require different coordinator and segment values (for example
`max_connections`) are not supported by this interface and are rejected by the
runtime value verification. `gpconfig` can return exit status 0 after a
validation error, so the pack also inspects its output and verifies the
post-restart runtime values of both coordinator and segment instances.

The package keeps digests of the gpinitsystem and GUC content in
`/var/lib/cloudberry/init.json` and `/var/lib/cloudberry/applied.json`.
A saved GUC change is not considered applied until START has run `gpconfig`, a
restart has completed, and the runtime value verifies. SERVICE_CHECK fails with
a clear configuration error when saved and applied identities differ.

## PXF Component

`CLOUDBERRY_PXF` installs the pinned Apache CloudBerry PXF `2.2.0` el8 x86_64
RPM from `pxf_rpm_url` (HTTP(S)); the RPM SHA-512 is fixed in the package code.
It runs as `gpadmin` with Java 17 and a writable base directory
(`pxf_base_dir`, default `/var/lib/cloudberry/pxf`). The component writes:

- `$PXF_BASE/conf/pxf-env.sh` (managed Java, port and JVM settings, mode 0640);
- `$PXF_BASE/servers/<pxf_s3_server_name>/s3-site.xml` with the S3 endpoint,
  path-style/SSL settings and credentials (mode 0600, never logged);
- the PXF extension SQL/control files into `$GPHOME/share/postgresql/extension`.

The standard Ambari actions are `INSTALL`, `CONFIGURE`, `START`, `STOP`,
`STATUS` and `VERSION_CHECK`. PXF has no service check. The S3 credentials are
PASSWORD configuration properties (`s3_secret_key`); use a dedicated
least-privilege key in production. PXF is not required for the database itself;
leaving the component unassigned keeps the previous CloudBerry behavior.

A live component-model change on an already deployed service requires an
explicit Ambari migration (remove/re-add or an approved upgrade path); this
release records the component implementation and static validation, not a live
PXF-component deployment.

## Lifecycle

`install` verifies the archive, installs the RPM, creates `gpadmin`, prepares
the data/state/config directories, enables SSH and verifies the package.
`configure` writes the complete gpinitsystem and GUC content, host files and the
`gpadmin` environment, sets the OS password, and ensures SSH. `start` on the
coordinator verifies the topology and SSH, initializes a fresh cluster with
`gpinitsystem -a -c ... -h ... [-s <standby>] [--mirror-mode=spread]`, sets the
configured database superuser password through SQL standard input, applies and
verifies GUCs, and records the applied marker. If the cluster exists, it uses
`gpstart -a`. `stop` on the coordinator uses `gpstop -a`; other components do
not delete data and their stop is a no-op. START and STOP order both put the
coordinator first. The coordinator's `gpstop -a` stops all instances; the
segment and standby no-op stop tasks then complete because their local
instances are already stopped.
`status` uses native `pg_ctl status` and postmaster checks, not log keywords.
`VERSION_CHECK` verifies the installed RPM, receipt and binaries.

The upstream `gpinitsystem` default superuser password is the known value
`gparray`. The pack does not pass the managed password on the `gpinitsystem -e`
command line; it changes the password immediately after successful
initialization using `psql` standard input. A short window exists between
`gpinitsystem` completion and that statement, and this is recorded as a known
limitation. Use the service only on a trusted network.

## Service Check

SERVICE_CHECK runs on an assigned CloudBerry host. It resolves the assigned
topology from Ambari, verifies the local software receipt, reads the applied
marker on the coordinator (via SSH when the check host is not the
coordinator), verifies the running `version()` identifies Apache Cloudberry
2.2.0, reads `gp_segment_configuration`, checks coordinator/standby/primary/
mirror counts, host placement, ports, status and mirror synchronization, runs
`gpstate -f` when a standby is configured, verifies each GUC with
`gpconfig -s` against the saved value, and executes an operation-owned
`DISTRIBUTED BY` table write/read/delete inside a transaction. The table name
is derived from the execution id; the transaction rolls back on error and the
successful path drops its own table. It never logs or passes the database
password. The version output is `PostgreSQL 14.10 (Apache Cloudberry
2.2.0-incubating build ...)`; the check uses that real identity, not a
`gp_version()` function (which does not exist in this release).

## Security, Failure And Scope Limits

The pack does not provide TLS, Kerberos/database authentication integration,
FTS/ETCD, backup/restore, `gpexpand`, automatic standby activation or automatic
failover, monitoring, firewalling, SELinux policy, production HA certification,
or migrations between major CloudBerry versions. It uses the upstream
`gpinitsystem` network trust model. `gpadmin` is the database superuser; the
managed password is reused for the operating-system account and the database
role. A failure in password-change, GUC validation or runtime verification is
reported with the stage and host and does not silently claim success. Failure
of `gpinitsystem` leaves logs under `/home/gpadmin/gpAdminLogs` and
`/var/lib/cloudberry/logs` for diagnosis.

The current package has completed static validation, unit tests, packaging and
single-node plus three-node temporary-container integration (including
standby and mirrored segments). Ambari cluster acceptance is recorded
separately in `docs/cloudberry-acceptance.md` and remains pending. Importing
the pack is not deployment. Browser UI acceptance and production certification
have not been performed.

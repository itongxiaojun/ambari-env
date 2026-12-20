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

# Oracle AI Database 26ai 23.26.4 Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a single-instance `ORACLE` service to a
compatible REDOOP 9.2.0 cluster on Rocky Linux 8 x86_64. It installs the pinned
Oracle AI Database 26ai 23.26.4 Free edition EL8 RPMs after SHA-256
verification, creates the vendor `FREE` container database and `FREEPDB1`
pluggable database, and checks the database with Oracle's listener and SQL
interfaces.

The Ambari display name is **Oracle AI Database 26ai**. The software installed
by this pack is the **Free edition** of Oracle AI Database 26ai 23.26.4; the
Oracle Free Use Terms and Conditions and the Free-edition limits below still
apply.

This is a **single-instance, lab-scoped Free edition service** on the
`REDOOP/9.2.0` / Rocky Linux 8 x86_64 / systemd baseline. RAC, Data Guard,
multiple instances, client load balancing, TLS/TCPS, wallets, APEX, ORDS,
Enterprise Manager and production support are not implemented.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `oracle` version `1.0.0.3` |
| Extension / service definition | `ORACLE/1.0`; service definition version 1.0 |
| Service / component | `ORACLE` / `ORACLE_SERVER` |
| Component cardinality | `1` |
| Software | Oracle AI Database 26ai `23.26.4` (Free edition) |
| Software license | Oracle Free Use Terms and Conditions; not Apache-2.0, no paid support or patches |
| Main RPM | `oracle-ai-database-free-26ai-23.26.4-1.el8.x86_64.rpm`, 1,528,894,184 bytes, SHA-256 `2d8e6e9e1a8b65b1f7f77295db4856a81262f9e77efe235ee3edd3f714e1bae1` |
| Preinstall RPM | `oracle-ai-database-preinstall-26ai-1.0-1.el8.x86_64.rpm`, 30,036 bytes, SHA-256 `050f1c3f3214f5979519147d08661d5670317288bd9a09d0863f3419206158e4` |
| Source pages | <https://www.oracle.com/database/free/get-started/>, <https://docs.oracle.com/en/database/oracle/oracle-database/26/xeinl/> |
| Runtime platform | Rocky Linux 8, x86_64, systemd; RHEL 8/OL8 are upstream-supported; this pack targets Rocky 8 and records its live validation separately |
| Target stack | REDOOP/9.2.0; other stack versions is not validated |
| Topology | one `ORACLE_SERVER` on one host; no RAC or multi-instance topology |
| Config types | `oracle-env` (protected initialization inputs) and `oracle-conf` (complete native sysconfig content) |

The main RPM is downloaded from
`https://download.oracle.com/otn-pub/otn_software/db-free/oracle-ai-database-free-26ai-23.26.4-1.el8.x86_64.rpm`.
The preinstallation RPM is downloaded from
`https://yum.oracle.com/repo/OracleLinux/OL8/appstream/x86_64/getPackage/oracle-ai-database-preinstall-26ai-1.0-1.el8.x86_64.rpm`.
A cached file is accepted only when its size and SHA-256 still match.

Oracle Free is limited to **2 CPUs, 2 GB of RAM (SGA and PGA) and 12 GB of
user data**. Oracle does not release patches and does not provide Oracle Support
for the Free edition. The installation uses approximately 9 GB under
`/opt/oracle`. The Oracle binaries are not redistributed in this management
pack or bundle.

## Installation

`INSTALL` performs these actions on the assigned `ORACLE_SERVER` host:

1. Requires Rocky Linux 8 x86_64, systemd, a running Ambari management-pack
   execution identity and the configured `ORACLE_SERVER` host.
2. Requires `accept_free_terms=true` and checks the configured 1521 listener
   port, `/dev/shm`, memory, swap, `/opt` free space and the host sysctl values.
   It requires at least 16 GiB free on `/`.
3. Refuses an unmanaged Oracle installation (existing `/etc/oraInst.loc`,
   Oracle Home, `/etc/sysconfig/oracle-free-26ai.conf`, the vendor init script,
   `/etc/oratab` entries, or a matching Oracle RPM without this pack's receipt).
4. Downloads and verifies the pinned preinstallation and main RPMs. It then
   invokes `dnf -y install --nogpgcheck` for those verified local RPMs; the
   hashes are the integrity boundary because the local RPMs are not imported
   through an Oracle repository key.
5. Verifies the installed RPM identity, the Oracle Home, `sqlplus`, `lsnrctl`,
   the init script and the sysconfig file, then writes a root-owned installation
   receipt under `/var/lib/ambari-mpacks/oracle`.
6. Records the sysctl, memory, swap and `/dev/shm` values before and after
   installation. The Oracle preinstallation RPM runs its vendor verification
   script, which can adjust kernel, PAM and limits settings on the host.

The pack creates `/var/cache/ambari-mpacks/oracle` for the two verified RPMs and
does not remove the cache automatically. The local DNF package installation may
pull additional system dependencies from the enabled Rocky Linux repositories.

**Host side effects:** the preinstallation RPM is not just a package list. In
this Rocky container it creates `/opt/oracle`, the `oracle` user and Oracle
groups, and runs `oracle-ai-database-preinstall-26ai-verify`, which applies
`sysctl --system`, PAM and limits changes. Existing host values are retained in
the receipt for audit and rollback. Do not run this pack on a host where those
shared-kernel changes have not been approved.

## Configuration

`oracle-env` holds:

- `oracle_sys_password`: mandatory PASSWORD value, 12–30 characters with upper,
  lower case, a digit and only letters, digits, underscore, dot and hyphen; the
  vendor configure script rejects `@`, `/`, `+`, `=`, comma, colon and braces.
  There is no default
  and no generated fallback.
- `accept_free_terms`: must be `true` before installation.
- `source_url` and `preinstall_url`: optional HTTPS mirrors of the pinned RPMs.

`oracle-conf/content` is the complete native
`/etc/sysconfig/oracle-free-26ai.conf` document. It must contain all seven
keys, unquoted and using LF line endings:

```text
LISTENER_PORT=1521
CHARSET=AL32UTF8
DBFILE_DEST=/opt/oracle/oradata
DB_DOMAIN=
CONFIGURE_TDE=false
ENCRYPT_TABLESPACES=
SKIP_VALIDATIONS=false
```

`CHARSET` must be `AL32UTF8`, `UTF8`, `WE8MSWIN1252` or `WE8ISO8859P1`.
`DBFILE_DEST` must be an absolute path below `/opt/oracle`. TDE, tablespace
encryption and `SKIP_VALIDATIONS=true` are rejected in this version.

The selected values are **initial database creation settings**. Oracle's
vendor script uses them when `/etc/init.d/oracle-free-26ai configure` runs the
first time. After that, changing the content and restarting Oracle does not
change the database character set, DB domain, datafile destination or TDE.
The runtime compares the saved values with the applied state recorded after
database creation and returns an explicit incompatibility error instead of
pretending a restart applied them. Changing `oracle_sys_password` after database
creation is also rejected; an operator must rotate the Oracle password through
Oracle, then update this pack. The password is never written to the sysconfig
file, state file, installation receipt, logs or structured observations.

The pack does not support runtime listener-port changes or database-file moves
in this release. Recreating the database with the new creation settings would
require an explicitly authorized maintenance procedure.

## Lifecycle

The first `START` runs the Oracle vendor configuration script as root with the
password supplied on standard input. The script creates the `FREE` CDB and
`FREEPDB1` PDB and starts the listener. This can take several minutes; the
Ambari command and observer allow 7200 seconds. The runtime then calls
`systemctl start oracle-free-26ai.service` (the vendor SysV init script is
exposed as this generated systemd unit), checks that the database is `OPEN`,
the PDB is `READ WRITE`, the listener reports the configured port and service,
and returns only after that verification. If the instance is
running but the listener is down, `START` explicitly starts `LISTENER` and
rechecks it. The vendor unit is enabled after the first successful start.
`START` does not reconfigure a database that already exists from this pack.

`STOP` calls `systemctl stop oracle-free-26ai.service`, falls back to the native
shutdown script if PMON remains, waits for PMON to exit, confirms the listener
is down and leaves all files and data in place. `STATUS` uses Oracle SQL and
listener state plus PMON; it does not treat a systemd active state alone as
proof that the database is usable. `VERSION_CHECK` verifies the pinned RPM,
Oracle Home and the running `V$VERSION` banner. The database compatibility
view `V$INSTANCE.VERSION` reports `23.0.0.0.0`; the 26ai release is carried by
the banner (`Oracle AI Database 26ai Free Release 23.26.4.0.0`) and the RPM.
`VERSION_CHECK` fails when a configured database is not running instead of
reporting only the installed RPM as the running version. The runtime uses the
Ambari mpack definition snapshot and execution ID; it does not invent execution
identities.

The pack does not create a web UI and does not declare Quick Links. The Free
edition does not include APEX, ORDS or Enterprise Manager Express.

## Service Check

`SERVICE_CHECK` resolves the host assigned to `ORACLE_SERVER` and refuses to
report success when it is running on a different host. It verifies:

- the pinned RPM, Oracle Home and vendor init script;
- the applied state, including the creation settings and the password
  fingerprint (not the password itself);
- `V$INSTANCE` / `V$DATABASE` / `V$PDBS`: instance `FREE` is `OPEN`, database
  `FREE` is `READ WRITE`, PDB `FREEPDB1` is `READ WRITE`;
- the listener reports the configured port, instance `FREE READY` and service
  `FREEPDB1`;
- the reported `V$VERSION` banner identifies the 26ai 23.26.4 release;
- the database character set, DB domain and datafile directory match the saved
  settings.

A successful structured observation includes the version banner, instance
SID, PDB status, listener port, `datafile_dest`, the sysconfig content digest
and the applied configuration digest. It reports
`password_fingerprint_checked: true` and
`password_authentication_checked: false`, because the check uses local Oracle
OS authentication as the `oracle` user. It does not send or echo a database
password and does not prove that the SYS password works over Oracle Net; the
applied-state fingerprint detects a changed Ambari PASSWORD property. A later
version can add an optional least-privilege network monitoring account and
wallet.

There is no TLS on the default listener. The service is intended for the
cluster-internal network; the host port 1521 is not automatically published.
Do not expose it externally or describe this pack as production-secure.

## Files and Paths

- Oracle Base: `/opt/oracle`
- Oracle Home: `/opt/oracle/product/26ai/dbhomeFree`
- Data: `/opt/oracle/oradata/FREE` (under the configured `DBFILE_DEST`)
- Diagnostics: `/opt/oracle/diag`
- Native sysconfig: `/etc/sysconfig/oracle-free-26ai.conf`
- Native init script: `/etc/init.d/oracle-free-26ai`
- RPM cache: `/var/cache/ambari-mpacks/oracle`
- Installation receipt and applied state: `/var/lib/ambari-mpacks/oracle`
- Runtime logs: `/var/log/ambari-mpacks/oracle`

The installation receipt, applied state and RPM cache contain no database
password. They are root-owned with restrictive permissions. The Oracle data
directory and its files remain after STOP or management-pack removal.

## Validation and Acceptance

The package is validated with:

```sh
cd plugins/ambari-mpacks
ambari-mpack --json validate mpacks/oracle
python3 -m unittest tests.test_oracle -v
python3 -m unittest discover -s tests
ambari-mpack --json build --packs oracle \
  --repository . --output dist-oracle --bundle oracle
```

Use a disposable Rocky Linux 8.10 x86_64 environment before installing on a
shared cluster. The real Oracle run requires the 1.5 GB RPM and a database
creation step; static validation and unit tests alone do not prove that the
RPM installs or that the database starts.

The 1.0.0.2 deployment and behavior acceptance record is in
[docs/oracle-acceptance.md](../../docs/oracle-acceptance.md). The display-name
update in 1.0.0.3 is recorded in
[docs/oracle-display-name-acceptance.md](../../docs/oracle-display-name-acceptance.md).
The management pack code is original Apache-2.0 work; Oracle software remains
under Oracle's Free Use Terms and Conditions and is not included in the bundle.

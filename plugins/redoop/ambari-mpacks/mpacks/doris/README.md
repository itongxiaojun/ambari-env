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

# Apache Doris Basic Package

This pack adds Apache Doris 4.1.5 to REDOOP/9.2.0 with exactly one FE and one
BE, which may share a host. Management-pack version 1.0.2.1 replaces the
historical 1.0.1.0 definition, which pinned Doris 4.1.4 for ARM64 only; the old
release record is retained and is not overwritten.

## Distribution And Platform

Doris 4.1.5 is installed from the official multi-architecture distributions.
The package selects one archive for the actual host architecture and verifies
that archive's own pinned SHA-512:

| Host architecture | Archive | Compressed size | SHA-512 source |
| --- | --- | --- | --- |
| x86_64 | `apache-doris-4.1.5-bin-x64.tar.gz` | 4,323,043,285 bytes | `source.json` `binaries.x86_64` |
| aarch64 | `apache-doris-4.1.5-bin-arm64.tar.gz` | 4,414,472,687 bytes | `source.json` `binaries.aarch64` |

Both URLs are the official `apache-doris-downloads.oss-accelerate.aliyuncs.com`
release objects. The source tag is `4.1.5-release` and the source commit is
`d1cbb760d2680b17f8971c3bf396e94f1adbf32b`. A host never downloads, caches,
verifies or installs the archive of the other architecture. An
operator-preloaded `/var/cache/ambari-mpacks/doris-4.1.5.tar.gz` is accepted
only after the SHA-512 of the selected host architecture is verified and only
for that same architecture. A `binary_url` override still uses the pinned
SHA-512 for the host architecture.

Each assigned host needs Java 17 (`java-17-openjdk-devel`; the `java_home` default `/usr/lib/jvm/jre-17-openjdk` resolves through the Rocky Linux alternatives link to the installed JDK), `python3-PyMySQL`,
`python3-dbus` and `python3-gobject-base`. The package preflights free space on
the software filesystem (the compressed archive when it is not already cached,
plus an expanded-size allowance) and at least 2 GiB free under `/var/lib`.
Each FE and BE hostname must resolve to exactly one IPv4 address; that address
is written as a `/32` `priority_networks` CIDR so the assigned host and
listeners match the cluster assignment. An ambiguous or IPv6-only hostname is rejected. The BE
startup requirements `vm.max_map_count >= 2000000` and disabled swap are
checked and fail with a readable error instead of a silent unit failure. The
generated systemd units set `LimitNOFILE=655350` and `LimitNPROC=65536`.

The shared installation lives at `/opt/ambari-mpacks/doris/4.1.5`. Each host
keeps separate writable FE and BE runtime trees under `/var/lib/doris`, with
configuration, logs, PID paths and start script; immutable libraries stay
linked to the verified archive. FE metadata is under `/var/lib/doris/fe/meta`
and BE storage under `/var/lib/doris/be/storage`. STOP and definition
retirement never remove those directories. An empty FE metadata directory is
marked before first start; a foreign nonempty directory, an identity mismatch,
or a different pinned archive fails without adopting it. Installing a different
mpack version or architecture over retained FE metadata is not a supported
upgrade or migration path.

## Configuration

The full native `fe.conf` and `be.conf` are exposed as editable content
properties in `doris-fe` and `doris-be`. Content is validated, written to a
temporary file, fsynced and atomically renamed; an empty content value, an
unresolved `{{...}}` placeholder or an invalid property document fails and
leaves the previous file in place. Management identity and listener fields
(host binding through `priority_networks`, ports, `meta_dir`,
`storage_root_path`, `LOG_DIR`, `JAVA_HOME`, `JAVA_OPTS`, `mem_limit`) remain
in `doris-env` and cannot be overridden by the content editor. On Java 17 the
FE start script uses `JAVA_OPTS_FOR_JDK_17`; the `fe_heap_size` basic setting
therefore rewrites the `-Xmx` and `-Xms` tokens of that line (or adds the line
when it is absent) while preserving the upstream JVM options.

Saved configuration is not treated as loaded. After a successful start the
pack records the SHA-256 of the installed native configuration and its role,
host and software version under `/var/lib/doris/<role>/applied.json`. STATUS
reports `configuration_applied`; START restarts an active unit whose saved
configuration is not applied; SERVICE_CHECK rejects a stale configuration on the host where it executes and
reads `SHOW FRONTEND CONFIG` and `SHOW BACKEND CONFIG` through the native
MySQL protocol to compare the managed ports, metadata and storage paths of
both components, so a save-without-restart does not pass merely because the
old process is still running.

Default ports are FE HTTP `8030`, RPC `9020`, MySQL-compatible query `9030`,
edit-log `9010`; BE service `9060`, HTTP `8040`, heartbeat `9050`, BRPC
`8060`. All eight must be distinct when FE and BE share a host. START checks
that the selected component's ports are free before starting an inactive or
restarted unit.

## Lifecycle And Service Check

FE starts first. After the FE is reachable, the pack connects with the
explicitly configured root password. A fresh FE still has the upstream empty
root password, which the package replaces during the supervised bootstrap with
the Ambari PASSWORD property value using the built-in root identity; the
password is never written to configuration, receipts, logs or structured
output. The FE identity marker records only a SHA-256 of the expected password
and its initialization phase. If the retained credential no longer
authenticates, or a foreign nonempty metadata directory exists, start fails
instead of silently resetting or adopting it.

BE is registered through the native MySQL-compatible protocol by the exact
assigned host and heartbeat port (`ALTER SYSTEM ADD BACKEND "<host>:<port>"`);
an existing assignment that names another host or heartbeat port is rejected.
Repeated start and registration are idempotent.

SERVICE_CHECK resolves the Ambari-assigned FE and BE hosts, verifies exactly one
FE (alive, master, expected listener ports) and one BE (alive, expected
heartbeat/HTTP/BE/BRPC ports), verifies both native version strings contain
4.1.5, authenticates as root through the FE, checks the applied configuration,
and creates an operation-owned database and table, inserts and reads a row, then
drops only that owned database. Foreign results and cleanup failure remain
unresolved and are reported with host, port and stage. STATUS and STOP operate
on systemd state; STOP retains FE metadata and BE storage.

The first release is a single FE and single BE topology. It does not support
FE or BE replication, additional FE/BE nodes, Observer or Broker roles, cloud
mode, TLS-based authentication, automatic capacity expansion, schema upgrades,
or recovery from lost FE metadata. Keep the MySQL-compatible port on a trusted
network; a freshly started FE has an upstream empty root password until the
supervised bootstrap completes. The current 1.0.2.1 package has passed static
validation, unit tests and packaging only; live deployment acceptance on
x86_64 or aarch64 remains pending.

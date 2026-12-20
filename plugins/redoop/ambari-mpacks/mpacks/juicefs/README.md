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

# JuiceFS 1.4.2 Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a `JUICEFS` service extension to a
compatible REDOOP 9.2.0 cluster on Rocky Linux 8 x86_64. It installs the official
community JuiceFS 1.4.2 client, formats a volume only when the metadata engine
does not already contain it, and manages one FUSE mount per
`JUICEFS_CLIENT` host. JuiceFS metadata engines and object storage are external
dependencies; this package does not install or manage Redis, MySQL, PostgreSQL,
TiKV, etcd, S3, MinIO or HDFS.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `juicefs` version `1.0.0.5` |
| Extension / service definition | `JUICEFS/1.0`; service definition version 1.0 |
| Service / component | `JUICEFS` / `JUICEFS_CLIENT` |
| Software | JuiceFS `1.4.2` community edition |
| Software license | Apache-2.0 |
| Official archive | `juicefs-1.4.2-linux-amd64.tar.gz` and its release `checksums.txt` |
| Runtime platform | Rocky Linux 8, x86_64, systemd, fuse3 |
| Target stack | `REDOOP/9.2.0`; other stack versions are not declared by this pack |
| Topology | one or more client hosts sharing one volume; no gateway, HA or enterprise edition |

The `JUICEFS_CLIENT` component is declared with category `SLAVE` rather than
`CLIENT`. The Ambari client-component state machine does not allow component
custom commands such as `VERSION_CHECK` after the component has been started;
the `SLAVE` category selects the daemon state machine while the component still
mounts the shared volume as a JuiceFS client.

The official archive is pinned to SHA-256
`79648a0a67145bf42ca4e8336578c13a5bbc9a0bd34df340b3b93dac1e975247`
and SHA-512
`6911e13b9f1297ff9fb27b279e6701bc9ca05c64e07e6114e21ba66c0e9ce41262f6e18e43805d48b45869dae02b621667498594507cdfc0398290e413c078f6`.
The release `checksums.txt` is pinned to SHA-256
`b2ce3a5fa0cb2a2f45c58c0cc41f01f9cc9b0f990fdf8a6a4c8eaff4d0aa4baa`
and lists the Linux amd64 archive above. The extracted `juicefs` binary is
pinned to SHA-256
`6d450d3c151b6affede364d9a198d2505111b0612a5fb4d31613444c635174cc`;
it reports `juicefs version 1.4.2+2026-10-22.46af7af`.

## Install

`INSTALL` installs the `fuse3` package and the runtime helpers through
`osSpecifics`, then downloads the pinned archive over HTTPS and verifies both
pinned digests before extracting it into
`/opt/ambari-mpacks/juicefs/1.4.2`. Only the archive's root-level regular files
(`juicefs`, `LICENSE`, `README.md`, `README_CN.md`) are accepted. The installer
writes a receipt containing the archive and binary digests. Repeating `INSTALL`
verifies the existing receipt and never overwrites a distribution with a
different digest.

For an offline rollout, pre-seed
`/var/cache/ambari-mpacks/juicefs-1.4.2-linux-amd64.tar.gz`; the installer
still verifies the pinned SHA-256 and SHA-512. The optional `source_url`
property may point to an HTTPS mirror of the same archive and does not relax
verification.

## FUSE Prerequisites And Container Evidence

JuiceFS uses a FUSE mount, not a fake daemon. The target Rocky Linux 8
containers were checked read-only before implementation:

- `/dev/fuse` exists as character device `10,229` with mode `0666`.
- `/proc/filesystems` advertises `fuse`.
- The container runs as root with `cap_sys_admin` in its capability set,
  `Seccomp: 0` and `NoNewPrivs: 0`; a transient `tmpfs` mount and unmount in
  `/tmp` succeeded.
- PID 1 is `systemd` and `systemctl is-system-running` returns `running`.
- `fuse3`/`fusermount3` and `juicefs` were not yet installed. The `fuse3`
  package (`3.3.0-19.el8`) is available in the Rocky 8 base repository, and
  `osSpecifics` installs it.

This is evidence that the container is not intrinsically blocked from FUSE.
Single-client live acceptance now covers the Ambari deployment, a real JuiceFS
FUSE mount, read/write/delete probes and `SERVICE_CHECK`; see
`docs/juicefs-acceptance.md`. Multi-client shared-volume acceptance and the
wider failure-path matrix remain pending.

The runtime refuses to start when `/dev/fuse`, the `fuse` filesystem, a
setuid-root `fusermount3`, the `juicefs` service user, `/dev/fuse` read/write
access or systemd is missing. When `allow_other` is configured, it also
requires and maintains `user_allow_other` in `/etc/fuse.conf`; other existing
lines in that file are preserved. `allow_other` is enabled by default so users
other than the service account, including the Ambari service check, can access
the mount.

## Configuration

Service-specific settings live in `juicefs-env`:

| Property | Purpose |
| --- | --- |
| `client_hosts` | Derived from assigned `JUICEFS_CLIENT` hosts; leave empty |
| `metadata_url` | JuiceFS metadata engine URL without credentials; supports the 1.4.2 schemes `redis`, `rediss`, `unix`, `mysql`, `postgres`, `sqlite3`, `tikv`, `etcd`, `badger` and `fdb` |
| `metadata_password` | Ambari PASSWORD; supplied through `META_PASSWORD` for `redis`, `rediss`, `unix`, `mysql` and `postgres` |
| `volume_name` | 3-63 lowercase letters, digits and hyphens |
| `storage` | `file`, `s3`, `minio` or `hdfs` |
| `bucket` | Endpoint/bucket URL for `s3`/`minio`, HDFS address for `hdfs`, or an absolute directory under `/var/lib/juicefs/` for `file` |
| `access_key` | Ambari PASSWORD; S3/MinIO access key or HDFS username |
| `secret_key` | Ambari PASSWORD; S3/MinIO secret key |
| `mount_point` | Empty local directory under `/mnt/`, `/srv/` or `/var/lib/juicefs/`; default `/mnt/juicefs` |
| `cache_dir` | Local cache under `/var/lib/juicefs/` or `/var/cache/juicefs/`; default `/var/lib/juicefs/cache` |
| `hadoop_conf_dir` | HDFS client configuration directory exposed through `HADOOP_CONF_DIR`; used only with `storage=hdfs` |
| `adopt_existing_volume` | Refuse a pre-existing unowned volume unless explicitly set to `true` |
| `source_url` | Optional HTTPS mirror of the pinned archive |

`juicefs-options` is a full content editor for extra FUSE mount options. The
default document contains `allow_other`. Allowed tokens are `allow_other`,
`default_permissions`, `noatime`, `nodiratime`, `sync`, `async`, `kernel_cache`,
`auto_cache`, `use_ino`, `nonempty`, `writeback_cache`, `async_dio`, `dirsync`
and bounded `max_read=N`, `max_write=N`, `max_readahead=N`. Read-only options,
root-only options, identity overrides and credential-bearing options are
rejected. Unknown values, residual placeholders and malformed addresses fail
configuration.

Credentials never appear in the `juicefs` command line, the systemd unit or the
runtime logs. The protected `/etc/juicefs/ambari/runtime.json` (0600, owned by
`juicefs`) holds the credentials. The launcher exports them through
provider-specific environment variables (`AWS_ACCESS_KEY_ID`/
`AWS_SECRET_ACCESS_KEY`, `MINIO_ACCESS_KEY`/`MINIO_SECRET_KEY`,
`HADOOP_USER_NAME`/`HADOOP_CONF_DIR`) and `META_PASSWORD`, then replaces itself
with the JuiceFS mount process. The object storage credentials are deliberately
not written into the JuiceFS volume metadata by this package; they are
supplied again from the protected runtime environment on every mount. The
metadata URL and bucket URL must not contain passwords, userinfo tokens or
insecure TLS switches.

SQLite, badger, unix-socket metadata and `file` object storage are local and
cannot be shared by multiple `JUICEFS_CLIENT` hosts. The package rejects local
metadata engines and `file` storage when more than one client host is
assigned, and rejects localhost metadata URLs for multi-host service
definitions.

## Paths And Lifecycle

| Path | Purpose |
| --- | --- |
| `/opt/ambari-mpacks/juicefs/1.4.2/juicefs` | Verified JuiceFS binary |
| `/opt/ambari-mpacks/juicefs/1.4.2/ambari-check/probe.py` | Root-owned read/write probe helper |
| `/etc/juicefs/ambari/runtime.json` | Protected runtime configuration and credentials |
| `/etc/juicefs/ambari/started.json` | Applied runtime digest, mount point and volume identity |
| `/etc/juicefs/ambari/volume.json` | Owned volume UUID/storage/bucket record |
| `/etc/juicefs/ambari/launcher.py` | Protected systemd launcher |
| `/etc/systemd/system/ambari-juicefs.service` | systemd unit |
| `/var/lib/juicefs/cache` | Local data cache |
| `/var/lib/juicefs/...` | SQLite/badger metadata and `file` storage when selected |

The lifecycle implements `install`, `configure`, `start`, `stop`, `status`,
`service_check` and `VERSION_CHECK`. `format` is performed only by `start`,
only after `juicefs status` proves that the configured volume does not exist,
and always with `--no-update`; `--force` is never used. An existing volume must
match name, storage and bucket, and must either have this pack's volume record,
carry the matching shared ownership tag described below, or be explicitly
adopted. A volume that already exists and has a different name, storage, bucket
or UUID is refused rather than reformatted. Re-running `start` on an active,
applied, mounted service does not remount it. `stop` stops the unit and unmounts
only this service's JuiceFS FUSE mount; it never calls `destroy`, `gc`, `rmr`
or any object deletion, and never deletes the metadata engine or object data.
A saved configuration that has not been restarted or remounted is detected by
the runtime digest marker and by the service check.

For a multi-host deployment the ownership record is shared through the volume
metadata. `start` publishes the reserved tier tag
`ambari-mpacks-juicefs-volume=<volume UUID>` with `juicefs config --tag`, and
each other client verifies that tag before adopting the shared volume. A client
that finds the volume without either a local record or the tag waits up to 30
seconds for a concurrently starting client to publish it. The tag is written
only when more than one client host is assigned; single-host volumes are not
changed. JuiceFS applies the tier tag to objects uploaded by the volume, so
operators should not rely on a conflicting custom tag; this pack does not
expose a tag property.

`stop` waits for the systemd stop job to settle instead of giving up during the
shorter D-Bus observation window, continues to unmount the FUSE mount when
systemd reports an error, and falls back to a lazy kernel unmount for a stale
mount left by a killed process.

## Service Check

The service check resolves the assigned `JUICEFS_CLIENT` hosts from Ambari
topology and requires the executing host to be one of them. It verifies the
protected runtime matches the saved Ambari configuration and the applied
marker, the systemd unit is active, the mount point is a real
`fuse.juicefs`/`FuiceFS:<volume>` FUSE mount, `allow_other` is effective when
configured, `juicefs status` returns the configured volume UUID/name/storage/
bucket, and every assigned client host has an active mount session in the
metadata engine. It then runs a read/write/read-back/cleanup probe as the
`juicefs` service user in a service-owned, execution-specific file; the probe
never reads or removes business data and reports cleanup separately.

Because Ambari runs one service-check command on one eligible host, the
read/write probe is local to the executing host; the other assigned hosts are
verified through the metadata engine's active sessions. Run the service check
with a host filter for each client host when per-host read/write evidence is
required.

## Security And Known Limits

This is a lab implementation. The service is not a gateway, not a
high-availability component, does not provide snapshots/backup scheduling, and
does not implement JuiceFS Enterprise features. TLS, Kerberos-secured HDFS,
non-x86_64 platforms and other stack versions are not claimed. The community JuiceFS
binary is used as published; the pack does not patch it. The pack does not
change Ambari core, cluster security mode, SELinux or firewall settings. It
does not install the metadata engine or object storage itself.

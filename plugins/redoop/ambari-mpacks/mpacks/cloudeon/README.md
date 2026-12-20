# Cloudeon Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a `CLOUDEON` service to a compatible
REDOOP 9.2.0 cluster on Rocky Linux 8 x86_64. It installs the CloudEon platform
server (with its embedded UI/API) as an Ambari-managed host process. It is an
**Ambari service extension**, not a CloudEon `cloudeon-stack` component plugin.

## Baseline

| Input | Selected value |
| --- | --- |
| Upstream project | CloudEon (`dromara/CloudEon`) |
| Software | CloudEon `v2.0.0-beta.2` assembly |
| Software license | Apache-2.0 (verify the assembly's LICENSE/NOTICE and third-party dependencies) |
| Management pack | `cloudeon` version `1.0.0.2` |
| Extension / service definition | `CLOUDEON/1.0`; service version `2.0.0-beta.2` |
| Service / component | `CLOUDEON` / `CLOUDEON_SERVER` |
| Initial target | Rocky Linux 8, x86_64, REDOOP/9.2.0, systemd |
| Topology | one `CLOUDEON_SERVER` master component |
| Database | embedded H2 (single server) or external MySQL |
| Kubernetes | required for CloudEon's managed workloads, but **not provisioned or registered by this package** |

CloudEon is installed natively from the pinned assembly. The assembly is
downloaded from `source_url` and verified against the SHA-256 in the service
definition before extraction. The artifact is not embedded in this repository.

## Package Boundary

This package implements the Ambari service plugin that installs the Cloudeon
platform itself. It does **not** implement:

- `cloudeon-stack/EDP-2.0.0` internal component plugins (service-info.yaml,
  K8s templates or component images);
- installing CloudEon-managed big-data services (Spark, HDFS, Etcd, etc.);
- creating or modifying a Kubernetes cluster;
- registering a Kubernetes cluster into CloudEon's database;
- Ambari/Kerberos/Ranger integration for CloudEon.

Kubernetes cluster registration remains a post-install CloudEon UI/API step.
Installing the server and seeing the UI is not evidence that CloudEon can
manage a Kubernetes cluster. Do not report the platform as fully operational
until that dependency is separately verified.

## Configuration

`cloudeon-env` contains the basic settings:

| Property | Purpose |
| --- | --- |
| `server_host` | Derived from the assigned `CLOUDEON_SERVER` host; leave empty |
| `server_port` | HTTP API/UI port, default 7700 |
| `data_directory` | Persistent data directory, default `/var/lib/ambari-cloudeon` |
| `db_mode` | `h2` (default) or `mysql` |
| `mysql_host` / `mysql_port` | External MySQL endpoint when `db_mode=mysql` |
| `mysql_database` / `mysql_user` | External database and user |
| `mysql_password` | Ambari PASSWORD property; empty default; required for MySQL |
| `jvm_min_mb` / `jvm_max_mb` | JVM heap in MiB, default `1024` / `2024` |
| `source_url` | HTTP(S) mirror of the pinned assembly; SHA-256 is always enforced |

The installed CloudEon `conf/application.yaml` is used unchanged. Its Spring
profiles are selected through `DB_ACTIVE` and `PROFILE_ACTIVE=prod`; MySQL
connection variables are injected into the protected runtime environment from
the `cloudeon-env` settings. The H2 profile uses `<cloudeon.home.path>/db`,
which this service points at `<data_directory>/db` through a symlink so that
the database survives code reinstalls. The H2 console is disabled at startup.

The upstream software contains lab default database and administrator
credentials. Change the CloudEon administrator credential after installation
and do not expose the H2 console as a production database. H2 is intended for
a single-server lab deployment; use MySQL and appropriate network/credential
isolation for anything beyond that boundary.

## Paths

| Path | Purpose |
| --- | --- |
| `/opt/ambari-mpacks/cloudeon/2.0.0-beta.2` | Extracted CloudEon assembly (server JAR, UI, stack definitions, scripts) |
| `/opt/ambari-mpacks/cloudeon/2.0.0-beta.2/.ambari-cloudeon-receipt.json` | Source/JAR identity written after a verified install |
| `/etc/ambari-cloudeon/runtime.json` | Protected runtime command/environment document (mode 0600) |
| `/etc/ambari-cloudeon/launcher.py` | Installed launcher used by systemd |
| `/etc/ambari-cloudeon/started.json` | Runtime digest written at process start |
| `/etc/systemd/system/ambari-cloudeon.service` | Ambari-managed systemd unit |
| `/var/lib/ambari-cloudeon/db` | H2 database files when `db_mode=h2` |
| `/var/lib/ambari-cloudeon/tmp` | Runtime temporary directory and task logs |
| `/opt/ambari-mpacks/cloudeon/2.0.0-beta.2/log` | Server-owned log directory (journal is the primary server output) |

## Lifecycle And Checks

The service uses the repository's management-pack execution protocol and
records a bounded `software_observation` for each action.

| Action | Behaviour |
| --- | --- |
| INSTALL | installs OS packages, creates the `cloudeon` account, downloads and checksum-verifies the assembly, extracts it to the pinned home, writes the receipt, creates the data directory and `db` link |
| CONFIGURE | verifies the installation, writes the protected runtime document and systemd unit, reloads systemd |
| START | starts the unit when needed, avoids restarting an active healthy instance with an applied configuration, and waits for `/actuator/health` |
| STOP | stops the unit; does not delete data |
| STATUS | requires the systemd unit to be active |
| SERVICE_CHECK | resolves the assigned `CLOUDEON_SERVER` host, checks `/actuator/health` and the embedded UI on that host, and verifies the local receipt, saved-configuration digest, started marker and unit state when run on the assigned host |
| VERSION_CHECK | verifies the installation receipt, the server JAR digest and the pinned version |

`configuration_sha256` in `runtime.json` is derived from the runtime-relevant
`cloudeon-env` settings. `started.json` contains a digest of the whole runtime
document written by the launcher. The service check compares both, so saving a
configuration that has not been applied or restarting without the new runtime
is detected on the assigned host. Credentials are never included in structured
observations; the runtime document containing any MySQL password is mode 0600.

## Validation

From the store repository, with the matching Python 3.10+ `ambari-mpack` tool:

```sh
ambari-mpack --json validate mpacks/cloudeon
ambari-mpack --json build --packs cloudeon --repository . \
  --output dist-cloudeon --bundle cloudeon
python3 -m unittest tests.test_cloudeon -v
python3 -m unittest discover -s tests
```

Importing a pack registers definitions only. Import, enable/bind, adding the
service to a cluster and starting it are separate operations. See the
repository's main README for the management-pack lifecycle.

## Security And Support Boundary

This is a laboratory service definition. Only Rocky Linux 8 x86_64 with
systemd is selected for validation. It is single-server only; no HA,
multi-replica, rolling upgrade, backup automation or production hardening is
provided. CloudEon `v2.0.0-beta.2` is a beta release. The service never
modifies existing Kubernetes clusters, existing CloudEon Docker containers,
existing MySQL data, or other Ambari services.

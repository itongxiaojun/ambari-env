# JumpServer Community Edition 5.2.1 — Ambari Service Extension Acceptance Record

- Date: 2026-12-16 (Asia/Shanghai)
- Target host used for verification: `fireflyer@192.168.100.103` (`fireflyer-0003`)
- Management pack: `jumpserver` `1.0.0.0`
- Service / extension / component: `JUMPSERVER` / `JUMPSERVER/1.0` / `JUMPSERVER_SERVER`
- Software: JumpServer Community Edition `5.2.1` (images tagged `v5.2.1-ce`)
- Status: **IMPLEMENTED_PENDING_ACCEPTANCE** — static validation, unit tests and deterministic build completed; **no Ambari IMPORT, ENABLE, ADD_SERVICE, deployment, service check, version check, browser UI or Nexus publication was executed**.

## 1. Implemented Scope

The pack adds one single-node component. It installs the pinned official
JumpServer installer and a private Docker daemon inside the assigned host, then
uses the official `jmsctl.sh` to pull the five JumpServer CE application images
(plus PostgreSQL and Redis), migrate the database and run the Compose project
`jms`. The native `/etc/ambari-jumpserver/config/config.txt` is rendered from
`jumpserver-conf/content` and `jumpserver-env`; four secrets are Ambari
PASSWORD properties (never plain text in the content template).

The pack provides:

- `jumpserver-env` and `jumpserver-conf` configuration types and a
  configuration theme;
- native config validation, exact managed placeholders, extra-key support and
  preservation of installer-added keys such as `HOST_IP`/`CURRENT_VERSION`;
- pinned installer/Docker/Compose download with size and SHA-256 verification,
  an artifact cache and optional URL mirror overrides;
- private Docker daemon configuration with `storage-driver=native`,
  containerd snapshotter, dedicated socket and ownership markers;
- `install`, `configure`, `start`, `stop`, `status`, `service_check` and
  `VERSION_CHECK` actions using `ManagedServiceV2` and `mpack_definition_snapshot`/
  `mpack_execution_id` execution identity;
- public service checks against `/api/health/`, `/web/health/` and the web UI,
  plus local checks for the receipt, Docker unit, Docker config application,
  images, containers, managed config values and start marker;
- configuration-drift detection: a saved but not restarted config or a changed
  file fails the service check.

## 2. Source / Reference Verification

- `redoop/redoop-services` branch `dataops` at commit
  `3d3dfcf6bde4adefa0603ddd7f251945215e747b` was checked locally. Its
  `stacks/XIAOMATECH/1.0/services/` directory does **not** contain a
  `JUMPSERVER`, `JUMP`, or JumpServer service; no reference implementation was
  fabricated. The upstream installer and JumpServer 5.2.1 documentation were
  used instead.
- The JumpServer web Nginx configuration was inspected from
  `jumpserver/docker-web` at `v5.2.1`: `/` rewrites to `/ui/`, `/web/health/`
  returns `{"status":"ok"}`, and `/api/` is proxied to Core.
- The Core health API was inspected from `jumpserver/jumpserver` `v5.2.1`
  (`apps/jumpserver/api/health.py`): it returns `status`, `db_status` and
  `redis_status`.
- The installer and Docker/Compose versions and digests were taken from
  `jumpserver-installer-v5.2.1` and the official releases:
  - installer `4ae7b278569039fb6cb8829aa001919de3cbae13b65184f632a5eae5a81dd548`
    (132,403 bytes);
  - Docker `803d433f226db4776e1768fd319fc6c6e4935a456acf84fcc0080818b854bc8f`
    (85,700,518 bytes);
  - Compose
    `dba9d98e1ba5bfe11d88c99b9bd32fc4a0624a30fafe68eea34d61a3e42fd372`
    (76,593,282 bytes).
- Initial administrator `admin` / `ChangeMe` is hard-coded by JumpServer's data
  migration. It cannot be changed through `config.txt`; this pack does not use
  it for checks and documents that it must be changed in the UI after
  deployment.

## 3. Environment Probes (Not Deployment)

These probes were made to validate the design; they did **not** register or
start a JumpServer service in Ambari and did not modify existing cluster
services.

- `ambari-cluster-node1..node4` are privileged Rocky Linux 8.10 containers with
  systemd and private cgroup namespaces. They have no Docker installed and no
  `/var/run/docker.sock`.
- Node1 has `127.0.0.1:5432`, `*:8080` (Ambari) and `*:9000` (MinIO) in use;
  `80`, `443`, `2222` and `5001` were free. Node2 has nginx on `80`. A future
  deployment must select free ports/hosts; the pack preflights ports when no
  JumpServer containers are running.
- Docker 29.7.2 was launched temporarily inside node1 with a private data root.
  Classic `overlay2` failed with `driver not supported`; the containerd
  overlayfs snapshotter failed extracting a whiteout from layers. A Docker
  daemon with `storage-driver=native` and `features.containerd-snapshotter=true`
  started, loaded a locally supplied image and ran a container successfully.
  This is why the package defaults to the native snapshotter; its disk
  footprint is larger than overlay2.
- Docker Compose v2.40.3 plugin discovery with a private `DOCKER_CONFIG`
  directory was verified inside node1:
  `DOCKER_CONFIG=/tmp/... docker compose version` reported
  `Docker Compose version v2.40.3`.
- From node1, direct GitHub/download.jumpserver.org HTTPS connections failed
  and Docker Hub pulls were intermittent; `docker.m.daocloud.io`,
  `docker.1ms.run` and the internal Nexus at `192.168.100.103:8081` were
  reachable. Consequently the pack exposes `installer_url`, `docker_url`,
  `compose_url` and `registry_mirrors`, and verifies pinned sizes/digests even
  when a mirror is used. No internal URL has been hard-coded.
- Temporary Docker data, test containers and downloaded probes were removed
  after verification. They were not used to change Ambari cluster service
  state. The package itself was validated from
  `/tmp/ambari-mpacks-jumpserver` only.

## 4. Verification Results

Tooling note: the `ambari-mpack` editable install in
`/home/fireflyer/work/ambari-mpack-venv` currently points at a source path that
no longer exists. The checks below used the same tool with
`PYTHONPATH=/opt/jenkins_home/workspace/Ambari-Metrics-3.1.0-rpm/dev-support/mpack/src`.
No target repository file was changed; the source tree was copied to
`/tmp/ambari-mpacks-jumpserver`, where only the temporary release index was
updated to include `jumpserver`.

| Check | Command | Result |
| --- | --- | --- |
| Static validation | `ambari-mpack --json validate mpacks/jumpserver` | `{"files":16,"name":"jumpserver","schema_version":1,"validation":"STATIC","version":"1.0.0.0"}` |
| Package tests | `python3 -m unittest tests.test_jumpserver -v` | 36 tests, OK |
| Full target suite | `python3 -m unittest discover -s tests` | 418 tests, OK (skipped=1) |
| Python 3.6 compatibility | Inside `ambari-cluster-node1` (Python 3.6.8): `python3 -m unittest tests.test_jumpserver` and `py_compile` for all package scripts | 36 tests OK; all scripts compiled |
| Deterministic build | `ambari-mpack --json build --packs jumpserver --repository . --output <dir> --bundle jumpserver` twice | identical SHA-256 values (below) |

Final build outputs (two independent builds produced identical digests):

```text
jumpserver-1.0.0.0.tar.gz
  SHA-256 7fec05732c31bceb374e9628d67886f5fd65e5bd941c42ab532eba536c818f5e
jumpserver.bundle.tar.gz
  SHA-256 4de37a102fcca76020a795e7cbe9cbbea36d30099b11d74b55e9a01f45587e69
```

The mpack archive contains the extension metadata, service metadata, both
configuration XML files, configuration theme, a Quick Link pointing at
`http://jumpserver_server_host:<http_port>/`, all service scripts, the eight
shared runtime modules injected by `shared-files.json`, LICENSE, NOTICE,
README, `mpack.json` and `source.json` (24 members). It contains no
`__pycache__`, `._*`, `.DS_Store` or `.pyc` members. The bundle contains
`bundle.json` and the mpack archive.

The package tests cover:

- metadata and pinned source/manifest consistency;
- default rendering, required keys, extra keys and deterministic digests;
- secret policies, distinct secrets, and that secrets are not in the
  `jumpserver-conf` editor template or Docker config;
- port, path, URL, registry-mirror and image-prefix validation;
- unknown/missing placeholders, plain-text managed secrets, duplicate keys,
  unsupported external DB/Redis, CE/xpack and OpenBao restrictions;
- preserving installer/runtime keys and removing obsolete managed keys;
- refusing a changed `volume_dir`/`docker_dir` after installation;
- Docker config content, ownership enforcement and refusal to adopt an
  unowned `/etc/docker/daemon.json`;
- container-state and image-inventory parsing, health/web parsing and
  redirects, remote service-check host resolution, saved-but-not-restarted
  detection, port preflight, install ordering, install idempotency, start
  restart selection and stop failure when containers remain;
- structurally safe error descriptions and start markers without secrets.

## 5. Not Executed / Pending Authorization

The following remain unverified and must not be reported as complete:

- Ambari management-pack IMPORT, ENABLE/BIND, ADD_SERVICE, INSTALL, START,
  STOP and service check against the live cluster;
- browser UI acceptance, actual JumpServer administrator login, password change,
  asset/session checks, or any PAM workflow;
- actual image pulls, database migration and container startup on a node;
- HTTPS, SSO/LDAP/RADIUS/MFA, OpenBao, object storage, Elasticsearch/Loki,
  backups, upgrades or HA/multi-node behavior;
- Nexus publication of the package and external artifacts.

A first live attempt requires explicit authorization and free resources. The
operator must supply the four secrets, choose an assigned host with free ports,
and arrange access to the pinned installer/Docker/Compose artifacts (an
internal mirror URL or pre-staged `/var/cache/ambari-jumpserver/` files) and
container image pulls. The expected registration/release path for a future
deployment is `mpacks/jumpserver` version `1.0.0.0`; once imported, that version
must not be overwritten.

## 6. Known Limitations

- Single node, Community Edition only, no HA; the whole JumpServer stack is one
  Docker Compose project inside one Ambari component.
- Docker-in-Docker adds a private daemon and root-level network/storage
  footprint inside the node container. `native` snapshotter was chosen for
  functional portability in this environment, not for disk efficiency.
- The initial `admin` / `ChangeMe` credential is a known risk until changed.
  Automatic administrator password rotation is not implemented and the service
  check never authenticates with the administrator password.
- HTTP is the default; the optional HTTPS path uses a self-signed localhost
  certificate and is not production TLS.
- A host with an existing unmanaged `/etc/docker/daemon.json`,
  `/opt/jumpserver`, or a foreign JumpServer installer link is rejected by
  design; migration of such an installation is out of scope.
- `volume_dir` and `docker_dir` are immutable after install. Changing them
  requires a manual data migration that this pack does not perform.
- The pack has no custom Ambari `uninstall` action; removing the service
  definition does not delete container data or the private Docker daemon.

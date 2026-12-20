# JumpServer Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a `JUMPSERVER` service to a compatible
REDOOP 9.2.0 cluster on Rocky Linux 8 x86_64. It deploys JumpServer Community
Edition v5.2.1 as a small multi-node service: one dedicated
`JUMPSERVER_DATA` host provides PostgreSQL and Redis, and one or more
`JUMPSERVER_SERVER` hosts run the JumpServer application stack against that
shared database/cache and a shared session volume.

## Baseline

| Input | Selected value |
| --- | --- |
| Upstream project | JumpServer Community Edition (`jumpserver/jumpserver`) |
| Software version | `5.2.1` (container image tag `v5.2.1-ce`; ansible-executor tag `v5.2.1`) |
| Software license | GPL-3.0-only; this pack does not redistribute JumpServer or its installer |
| Management pack | `jumpserver` version `1.1.0.3` |
| Extension / service definition | `JUMPSERVER/1.0`; service version `5.2.1` |
| Service / components | `JUMPSERVER` / `JUMPSERVER_SERVER` (1+), `JUMPSERVER_DATA` (1) |
| Initial target | Rocky Linux 8, x86_64, REDOOP/9.2.0, systemd |
| Topology | one `JUMPSERVER_DATA` master and one or more `JUMPSERVER_SERVER` masters; the data host must be separate from every server host |
| Runtime | private Docker daemon on every host; PostgreSQL 18.7 and Redis 8.10.3 on the data host; JumpServer CE application containers on every server host |
| Shared storage | `volume_dir` on a shared filesystem such as JuiceFS or NFS for all `JUMPSERVER_SERVER` hosts |
| Initial administrator | JumpServer creates `admin` / `ChangeMe`; **change this immediately after deployment** |

The pack downloads three pinned artifacts at install time and verifies their
size and SHA-256 before use:

| Artifact | Pinned value | Default source |
| --- | --- | --- |
| JumpServer installer | `jumpserver-installer-v5.2.1.tar.gz`, 132,403 bytes, SHA-256 `4ae7b278…a81dd548` | Nexus `ambari-env/jumpserver/1.1.0.0/` |
| Docker static binaries | `docker-29.7.2.tgz`, 85,700,518 bytes, SHA-256 `803d433f…a854bc8f` | Nexus `ambari-env/jumpserver/1.1.0.0/` |
| Docker Compose | v2.40.3 `docker-compose-linux-x86_64`, 76,593,282 bytes, SHA-256 `dba9d98e…b3e42fd372` | Nexus `ambari-env/jumpserver/1.1.0.0/` |

The three URLs can be replaced with `installer_url`, `docker_url` and
`compose_url`. The pinned digests never change. Downloaded files are cached
under `/var/cache/ambari-jumpserver/` and revalidated on reuse. The official
upstream URLs remain recorded in `source.json`; the runtime defaults point to
the internal Nexus mirror. An operator can pre-stage the same filenames under
the cache directory to install without outbound access; the pinned digests
still have to match.

## Topology and Shared State

```text
                    JUMPSERVER_DATA (one host)
                    PostgreSQL 25432 / Redis 26379
                              |
                 +------------+------------+
                 |                         |
      JUMPSERVER_SERVER node 1    JUMPSERVER_SERVER node 2
      private Docker              private Docker
      JumpServer CE containers    JumpServer CE containers
      HTTP 19080, SSH 19022       HTTP 19080, SSH 19022
                 \                         /
                  shared volume_dir (JuiceFS/NFS)
```

- The data host runs only the shared PostgreSQL and Redis containers from the
  pinned official installer's Compose files. It stores the database and cache
  data locally under `data_volume_dir`; that tier is a single point of failure
  in this version.
- Every server host runs the complete Community Edition application stack
  (Core, Celery, Koko, Chen, Kael, Web and ansible-executor) with its own
  private Docker daemon. Server hosts do **not** start local PostgreSQL or
  Redis containers. `DB_HOST`/`REDIS_HOST` are rendered to the data host and
  `DB_PORT`/`REDIS_PORT` to the published data ports.
- `SECRET_KEY`, `BOOTSTRAP_TOKEN`, `DB_PASSWORD` and `REDIS_PASSWORD` are
  identical across all nodes. The access and service ports are global service
  settings; each node must have those ports free.
- `JUMPSERVER_DATA` must be assigned to a host that is not in the
  `JUMPSERVER_SERVER` host list. The runtime rejects a co-located assignment
  rather than starting a second conflicting database/cache stack.
- The service creates a shared install lock under `volume_dir`, so two
  `JUMPSERVER_SERVER` installs do not run `jmsctl install` migrations at the
  same time. Start actions for the server nodes may run concurrently.
- A load balancer and a stable VIP are **not** created by this pack. Each
  server node is a separate UI/SSH endpoint; an operator may put an external
  load balancer in front of them. The nodes share database, cache and session
  data, so the application state is common; there is no automatic failover,
  leader election or data-tier HA.

## Package Boundary

The pack implements:

- `JUMPSERVER` service definitions with the `JUMPSERVER_SERVER` (`1+`) and
  `JUMPSERVER_DATA` (`1`) components and role ordering for install, start,
  stop and service check;
- a private Docker daemon installed under `/opt/ambari-jumpserver/docker/`
  on every component host, each with its own socket and data root;
- shared PostgreSQL/Redis on the data host and native `config.txt` rendering
  on each server host, using the pinned official installer;
- server install serialization, data-port readiness checks and shared-volume
  mount validation;
- `install`, `configure`, `start`, `stop`, `status`, `service_check` and
  `VERSION_CHECK` through the Ambari management-pack execution protocol;
- cluster-wide service checks for every `JUMPSERVER_SERVER` endpoint and the
  data host's ports, plus local receipt, image, container, configuration-digest
  and start-marker checks when the check runs on a component host.

It does **not** implement load balancing, automatic failover, PostgreSQL/Redis
replication or high availability, TLS certificate management, SSO/LDAP/RADIUS,
MFA, OpenBao/Vault, object storage, Elasticsearch/Loki, recording transcoding,
backups, upgrades, or automatic rotation of the JumpServer administrator
password. It is a laboratory multi-node integration, not a production
hardening pack.

## Configuration

`jumpserver-env` contains the deployment settings:

| Property | Default | Purpose |
| --- | --- | --- |
| `http_port` | `80` | Host HTTP port for UI, API and `/api/health/` on every server node; always required by the service check |
| `https_port` | `0` | `0` disables HTTPS. A nonzero value uses the installer's self-signed localhost certificate; not production TLS |
| `ssh_port` | `2222` | Koko SSH/SFTP host port on every server node |
| `web_proxy_port` | `5001` | Koko web proxy host port on every server node |
| `db_expose_host` | `0.0.0.0` | IPv4 bind address for the data host's PostgreSQL port |
| `db_expose_port` | `25432` | Published PostgreSQL port on the data host; every server node connects to it |
| `redis_expose_port` | `26379` | Published Redis port on the data host; every server node connects to it |
| `volume_dir` | `/var/lib/ambari-jumpserver/data` | JumpServer data root. For more than one server host it must be a shared mount below `/mnt` or `/data`; single-server use may use the local path. Editable only at install |
| `data_volume_dir` | `/var/lib/ambari-jumpserver/data` | Local PostgreSQL/Redis data root on the data host; editable only at install |
| `docker_dir` | `/var/lib/ambari-jumpserver/docker` | Private Docker data root on each host; editable only at install |
| `image_pull_prefix` | empty | Optional JumpServer `IMAGE_PULL_PREFIX` for an internal registry |
| `registry_mirrors` | empty | Optional comma-separated HTTPS Docker registry mirrors (maximum five) |
| `installer_url` / `docker_url` / `compose_url` | empty (Nexus default) | Optional HTTP(S) mirrors of the pinned artifacts |
| `secret_key` | empty, required | JumpServer `SECRET_KEY`; 32–128 safe characters |
| `bootstrap_token` | empty, required | JumpServer `BOOTSTRAP_TOKEN`; 16–128 safe characters |
| `db_password` | empty, required | Shared PostgreSQL password; 12–128 safe characters |
| `redis_password` | empty, required | Shared Redis password; 12–128 safe characters |

The four secret properties must be distinct. They are Ambari PASSWORD
properties, are passed to the runtime only through the protected request file,
and never appear in the rendered `jumpserver-conf` editor, observations,
logs, receipts, markers or packed source. The native config file containing
them is mode 0600.

`jumpserver-conf/content` is the complete native `config.txt`. It must keep
its managed values as the exact `{{...}}` placeholders supplied by
`jumpserver-env`:

```text
VOLUME_DIR={{volume_dir}}
DOCKER_DIR={{docker_dir}}
SECRET_KEY={{secret_key}}
BOOTSTRAP_TOKEN={{bootstrap_token}}
DB_HOST={{db_host}}
DB_PORT={{db_port}}
DB_PASSWORD={{db_password}}
REDIS_HOST={{redis_host}}
REDIS_PORT={{redis_port}}
REDIS_PASSWORD={{redis_password}}
HTTP_PORT={{http_port}}
HTTPS_PORT={{https_port}}
KOKO_SSH_PORT={{ssh_port}}
KOKO_WEB_PROXY_PORT={{web_proxy_port}}
IMAGE_PULL_PREFIX={{image_pull_prefix}}
```

Required fixed settings include PostgreSQL as the database engine, Community
Edition (`USE_XPACK=0`), all local CE components enabled, and OpenBao/Vault/SSH
CA disabled. Additional non-managed keys are allowed and are included in the
configuration digest. Unknown or missing placeholders, duplicate keys,
invalid formatting, plain-text secrets in managed fields and unsupported
values are rejected. Installer-generated keys such as `HOST_IP`,
`CURRENT_VERSION` and `SERVER_HOSTNAME` are preserved outside the content
editor.

The rendered managed configuration is hashed into `configuration_sha256`.
Saving the configuration does not restart the containers; the service check
compares the saved configuration with the digest recorded at the last start and
fails with "saved but not restarted" until `start` applies it.

## Paths

| Path | Purpose |
| --- | --- |
| `/opt/ambari-jumpserver/installer-5.2.1` | Extracted pinned official installer (Compose templates and `jmsctl`) |
| `/opt/ambari-jumpserver/docker/bin` | Private `docker`, `dockerd`, `containerd`, `runc` binaries |
| `/usr/local/libexec/docker/cli-plugins/docker-compose` | Pinned Compose plugin installed system-wide for the upstream `jmsctl` scripts |
| `/etc/ambari-jumpserver/docker` | Private Docker CLI config and Compose CLI plugin |
| `/etc/ambari-jumpserver/config/config.txt` | Native JumpServer configuration on server hosts (mode 0600) |
| `/etc/ambari-jumpserver/data/redis/redis.conf` | Redis configuration used by the data host |
| `/etc/docker/daemon.json` | Docker daemon config with a package ownership marker |
| `/etc/systemd/system/ambari-jumpserver-docker.service` | Private Docker daemon unit |
| `/var/run/ambari-jumpserver-docker.sock` | Private Docker socket |
| `volume_dir` | Shared JumpServer data/session root on server hosts |
| `data_volume_dir` | Local PostgreSQL/Redis data root on the data host |
| `/var/lib/ambari-jumpserver/docker` | Private Docker data root |
| `/var/lib/ambari-jumpserver/` | Install receipts, start markers and configuration-key state |
| `/var/log/ambari-jumpserver/` | Mode-0600 installer and Compose logs |
| `/var/cache/ambari-jumpserver/` | Verified artifact download cache |

The total service directory `/opt/ambari-jumpserver`, the Docker daemon
configuration and the systemd unit carry ownership markers. Existing
unmanaged Docker configuration, an existing `/etc/docker/daemon.json`, an
existing `/opt/jumpserver` installation or conflicting installer links are
rejected instead of being adopted. `volume_dir`, `data_volume_dir` and
`docker_dir` cannot be changed after installation because a new path would
hide existing data.

## Lifecycle And Checks

| Action | Behaviour |
| --- | --- |
| INSTALL | Validates platform/topology. The data component installs Docker/installer, pulls the PostgreSQL and Redis images, starts them and writes its receipt. A server component waits for the data ports, installs Docker/installer, writes config, serializes and runs `jmsctl.sh install`, verifies its six application image tags and writes its receipt. Repeat calls with valid receipts and images are idempotent |
| CONFIGURE | Validates and atomically writes the server's `config.txt` (or the data host's Docker/Redis files), Docker daemon configuration and Docker unit; does not start or restart running application data |
| START | The data component ensures PostgreSQL/Redis are running. Each server component waits for the data ports, ensures the Docker daemon is running and the latest config is applied, runs `jmsctl.sh start` or `restart`, waits for health/web endpoints and healthy containers, and writes its start marker |
| STOP | Server components run `jmsctl.sh stop` (Compose down), refuse to report success if their containers remain, remove their start markers and never delete shared data. The data component's stop is ordered after server stops and preserves `data_volume_dir` |
| STATUS | Read-only; requires the private Docker daemon and all expected containers for the local component role to be running |
| SERVICE_CHECK | Loops over every `JUMPSERVER_SERVER` host for `/api/health/`, `/web/health/` and UI HTML; checks the data host's PostgreSQL and Redis ports; when running on a server or data host, also verifies that local component's receipt, Docker unit/config application, images, containers, configuration and start marker |
| VERSION_CHECK | Runs on each component host, verifying its install receipt, Docker daemon and pinned image identities and reporting software version `5.2.1` |

The service check does not authenticate to JumpServer and never sends an
administrator password. The default `admin` / `ChangeMe` credential exists
only until the operator changes it in the JumpServer UI; exposing the service
before that change is unsafe.

The data component's install starts PostgreSQL and Redis during the install
phase because the server components need them for `jmsctl install` migrations.
The server installs take a shared file lock on `volume_dir` around
`jmsctl install`; the data host is stopped only after all server nodes.
`JUMPSERVER_DATA` is a single host, so the database/cache tier has no
replication or automatic failover.

Changing `db_password` or `redis_password` after the data component has been
installed is refused by the current definition because changing an existing
PostgreSQL role or Redis password requires a coordinated manual rotation. The
server-side configuration digest will still signal that a saved change has
not been applied.

The pinned Compose plugin is installed both in the private CLI configuration and
at `/usr/local/libexec/docker/cli-plugins/docker-compose`. The upstream
`2_install_docker.sh` script assigns `DOCKER_CONFIG=/etc/docker/daemon.json`
internally; if that value is inherited as an exported CLI configuration
directory, `docker compose` cannot find its plugin and the installer tries to
download Compose from GitHub. The runtime removes `DOCKER_CONFIG` from the
`jmsctl` environment, so the installer uses the system plugin and skips its
download.

The Docker daemon uses `storage-driver=vfs` with
`features.containerd-snapshotter=false`. This avoids the unsupported
overlay-on-overlay mount and whiteout extraction failures observed inside the
Rocky 8 container nodes, and it also avoids a Docker 29 containerd-image-store
problem observed on the target nodes: a single-architecture manifest image
(for example `postgres:18.7-trixie` or `redis:8.10.3-trixie`) can be pulled
but its container creation hangs, while a multi-architecture index image
creates normally. Vfs copies image layers instead of sharing an overlay
snapshotter, so it is slower and uses more disk than overlay2 or the native
snapshotter. It is a lab workaround, not a general Docker recommendation.

## Validation

From a management-pack repository with the matching `ambari-mpack` tool:

```sh
ambari-mpack --json validate mpacks/jumpserver
ambari-mpack --json build --packs jumpserver --repository . \
  --output dist-jumpserver --bundle jumpserver
python3 -m unittest tests.test_jumpserver -v
python3 -m unittest discover -s tests
```

Importing a management pack registers definitions only. Import, enable/bind,
adding the service to a cluster, installing and starting it are separate
operations. See `docs/jumpserver-acceptance.md` for the executed live
deployment and the remaining limitations.

## Security And Support Boundary

- Community Edition only. Multiple application nodes share PostgreSQL, Redis
  and session data, but this pack does not create a load balancer, stable VIP,
  leader election or automatic failover.
- The data tier is one host with local volumes. Back up PostgreSQL, Redis and
  the shared volume according to operational policy; this pack does not
  schedule backups.
- The private Docker daemon runs as root inside each component node and uses a
  dedicated socket. The JumpServer containers retain the upstream default
  Compose capabilities (`privileged` for Koko/Celery) and must not share a
  Docker daemon with untrusted workloads.
- The service listens on HTTP by default. HTTPS uses a self-signed localhost
  certificate generated by the upstream installer and is not suitable for
  production.
- The initial `admin` / `ChangeMe` credential must be changed manually. This
  version does not rotate it and does not use it for health checks.
- The pack downloads GPL-3.0 JumpServer software and images at install time;
  it does not bundle or relicense them.
- Only Rocky Linux 8 x86_64 with systemd/REDOOP 9.2.0 is selected. Do not
  claim other stacks, architectures or operating systems without testing.

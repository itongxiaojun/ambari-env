# HAI Platform Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a `HAIPLATFORM` service to a compatible
REDOOP 9.2.0 cluster on Rocky Linux 8 x86_64. It runs the pinned official HAI
Platform all-in-one image on one `HAIPLATFORM_SERVER` host with a private
Docker daemon, and uses an existing Kubernetes cluster through a supplied
kubeconfig for task pods.

**Current state:** `IMPLEMENTED_PENDING_ACCEPTANCE`. Static validation passes
(14 declared files), the package unit tests pass, and the plugin code has not
been imported or deployed to the Ambari cluster yet.

## Baseline

| Input | Selected value |
| --- | --- |
| Upstream project | HAI Platform (`opendeepinfra/hai-platform`) |
| Upstream documentation | <https://www.haiplatform.org/start/install.html> |
| Source commit | `7589fb175ff6858e6a9ba66837e2f8cff647ce51` |
| Software version | `1.0.0` (`HAI_VERSION=7589fb1`) |
| Software license | LGPL-3.0-only; this pack does not redistribute the software |
| Management pack | `haiplatform` version `1.0.0.4` |
| Extension / service definition | `HAIPLATFORM/1.0`; service version `1.0.0` |
| Service / component / cardinality | `HAIPLATFORM` / `HAIPLATFORM_SERVER` / `1` |
| Image (Nexus mirror) | `192.168.100.103:8083/opendeepinfra/hai-platform@sha256:cd68706dd9718d432f2f27c38f01faf2b8d9623bd13b577af4bd4dfad84e102c` (tag `7589fb1`; source `registry.cn-hangzhou.aliyuncs.com/opendeepinfra/hai-platform`) |
| Docker / Compose | static Docker `29.7.2`, Compose plugin `v2.40.3` (pinned by size and SHA-256) |
| Target platform | Rocky Linux 8.10 x86_64, systemd; REDOOP/9.2.0 |
| Runtime | private containerd daemon + private Docker daemon (containerd snapshotter, native) + one all-in-one HAI Platform container |
| External prerequisites | a Kubernetes cluster plus live kubeconfig; a shared filesystem mounted at the same path on the server host and every Kubernetes node |

The official `latest` tag in the registry is an older 2023 image
(`HAI_VERSION=adfc9fd`). This pack pins the 2026 `7589fb1` image and pulls it
from the lab Nexus Docker connector (`192.168.100.103:8083`) under `opendeepinfra/hai-platform`;
the Aliyun source reference is recorded in `source.json`. The manifest digest
is preserved across the mirror (`@sha256:cd68706d…`). `image_ref` can be pointed
to another registry only with the **same** digest; `insecure_registries`
must include that HTTP registry for the private Docker daemon, and Kubernetes
worker nodes must also be configured to pull from it.

The pack starts its own containerd service (`ambari-haiplatform-containerd`)
under `/var/lib/ambari-haiplatform/containerd` and points the private Docker
daemon at that socket explicitly. This keeps the private Docker image store and
container runtime independent of the Kubernetes node's system containerd, so a
Kubernetes containerd restart cannot interrupt HAI Platform operations. Images
are stored through the containerd native snapshotter instead of Docker's
layer-duplicating vfs graph driver; this also avoids whiteout extraction failures
when the private daemon runs inside an overlayfs container filesystem.

## Prerequisites

1. **Kubernetes cluster and kubeconfig.** HAI Platform creates task pods,
   ConfigMaps, Services and StatefulSets in Kubernetes. Supply a kubeconfig
   file on the `HAIPLATFORM_SERVER` host through `kubeconfig_path` (default
   `/etc/kubernetes/admin.conf`); it must authorize namespace creation and
   workload management. The file is copied to
   `<shared_fs_root>/hai-platform/kubeconfig/config` with mode `0600` and is
   mounted read-only into the platform container and task manager pods. The
   pack does not install or configure Kubernetes.
2. **Shared filesystem.** Set `shared_fs_root` to a path mounted at the same
   absolute path on the server host and every Kubernetes node (for example a
   JuiceFS or NFS mount such as `/mnt/juicefs`). The platform uses
   `<shared_fs_root>/hai-platform` for PostgreSQL data, Redis data, logs,
   workspace and the kubeconfig copy. The pack never deletes this directory.
3. **Kubernetes node names.** `training_nodes`, `jupyter_nodes` and
   `manager_nodes` must use Kubernetes node hostnames. If omitted,
   `training_nodes` and `manager_nodes` fall back to the assigned
   `HAIPLATFORM_SERVER` host.
4. **Host tools.** Rocky Linux 8 x86_64 with systemd, iptables and the package
   list declared in the service `metainfo.xml`. The pack downloads its own
   private Docker binaries and Compose plugin; it does not depend on a system
   Docker daemon or write `/etc/docker/daemon.json`.
5. **Ports.** `http_port` (default `28190`), `studio_port` (`28191`),
   `postgres_port` (`35432`) and `redis_port` (`36379`) must be distinct and
   free on the server host, except for ports owned by the previous instance of
   this same pack during a restart.

## Topology

```text
          HAIPLATFORM_SERVER (one Ambari host)
          private Docker daemon (ambari-haiplatform-docker.service)
          +---------------------------------------------------+
          | HAI Platform all-in-one container                 |
          |  HTTP gateway: http_port -> 80   (query/operating/ |
          |                                  ugc/monitor_v2)  |
          |  Studio:      studio_port -> 8080                 |
          |  PostgreSQL:  postgres_port -> 5432               |
          |  Redis:       redis_port -> 6379                  |
          +---------------------------------------------------+
                  |  kubeconfig + task namespace
                  v
          External Kubernetes cluster
          task manager pods + training pods
                  |
                  v
          shared filesystem root / hai-platform
          (db, redis, log, workspace, kubeconfig)
```

The service definition is intentionally single-server: one all-in-one
container provides PostgreSQL, Redis, the HTTP gateway, API servers,
scheduler, launcher, k8swatcher and Studio. Horizontal platform-server
replication and HA are not part of this version.

### Multi-node compute topology

The platform-server container is single, but the compute and manager tier is
multi-node. `training_nodes`, `jupyter_nodes` and `manager_nodes` are comma-separated
**Kubernetes node hostnames** and are not limited to the server host. At install and
start the pack uses the pinned image's `kubectl` with the managed kubeconfig to:

1. create the task Namespace and a `cluster-admin` ClusterRoleBinding for its
   `default` ServiceAccount (the same RBAC setup as upstream `hai-up.sh`);
2. verify every configured training, Jupyter and manager node exists and is
   `Ready` in Kubernetes;
3. fail with a bounded error naming the missing or not-ready nodes.

The all-in-one entrypoint labels the configured training and Jupyter nodes with
the platform group labels. Task manager pods are constrained to `manager_nodes`
and can be spread across more than one worker node. All training pods use the
shared filesystem through hostPath at the same absolute path, so the shared mount
must exist on every Kubernetes node. Kubernetes control-plane taints are not
automatic; do not put a tainted control-plane node into `training_nodes` unless the
task profile tolerates it. The Ambari component remains one `HAIPLATFORM_SERVER`
because upstream HAI Platform provides one platform-server StatefulSet/pod.

## Package Boundary

The pack implements:

- the `HAIPLATFORM/1.0` service definition, the `HAIPLATFORM_SERVER`
  component, `VERSION_CHECK` and service check;
- pinned downloads of Docker `29.7.2` and Compose `v2.40.3`, a private Docker
  daemon and a private Compose plugin (no global `/etc/docker/daemon.json`);
- pinned image pull and digest verification for the HAI Platform image;
- generation and atomic mode-0600 writes of native `override.toml`,
  first-run `init.sql` and `docker-compose.yaml`;
- lifecycle actions `install`, `configure`, `start`, `stop`, `status`,
  `service_check` and `VERSION_CHECK`;
- service checks that verify Studio, all four HTTP API prefixes, PostgreSQL
  and Redis ports, and (on the server host) the container image, container
  state, configuration files, kubeconfig copy, start marker and configuration
  drift;
- Kubernetes Namespace/ClusterRoleBinding creation and Ready-node validation for
  every configured training, Jupyter and manager node through the pinned image's
  kubectl;
- unit tests under `tests/test_haiplatform.py`.

It does **not** implement Kubernetes installation, node labeling by an
external controller, GPU driver installation, ingress/LoadBalancer creation,
TLS, authentication proxy or SSO, backup/restore, HA/failover, database
credential rotation after first initialization, or automatic migration of an
existing database seeded by another deployment. `node_gpus` only declares
scheduling capacity in the seeded `host` table; it does not prove a GPU
driver or device plugin is healthy.

## Configuration

The full property list is in
[`haiplatform-env.xml`](extensions/HAIPLATFORM/1.0/services/HAIPLATFORM/configuration/haiplatform-env.xml).
Important properties:

| Property | Default | Notes |
| --- | --- | --- |
| `server_address` | empty, required | Hostname/IPv4 of the HAI Platform server reachable from the Kubernetes nodes; no scheme or port |
| `ingress_host` | `haiplatform.local` | DNS name required by HAI Platform; not an IP address |
| `shared_fs_root` | `/mnt/juicefs` | Shared filesystem root below `/mnt`, `/data` or `/var/lib/ambari-haiplatform`; install-only |
| `kubeconfig_path` | `/etc/kubernetes/admin.conf` | Source kubeconfig on the server host |
| `http_port` / `studio_port` | `28190` / `28191` | Published host ports for API gateway and Studio |
| `postgres_port` / `redis_port` | `35432` / `36379` | Published host ports for PostgreSQL and Redis |
| `postgres_user` | `root` | SQL superuser inside the container |
| `postgres_password`, `redis_password`, `admin_token`, `bff_admin_token` | empty, required | Four distinct PASSWORD properties, 12–128 safe characters; never returned in observations |
| `admin_user` / `admin_uid` | `haiadmin` / `10020` | Seeded platform user; `bff_admin`/`10000` is reserved |
| `training_group` / `jupyter_group` | `training` / `jupyter_cpu` | Kubernetes/HAI scheduler groups; must differ when both are used |
| `training_nodes` / `jupyter_nodes` / `manager_nodes` | empty | Comma-separated Kubernetes node hostnames; training falls back to the server host |
| `node_gpus` | `0` | GPU count seeded for each host in the platform database |
| `has_rdma_hca_resource` | `0` | `1`/`true` requests `rdma/hca`; keep `0` without the device plugin |
| `task_namespace` / `mars_prefix` | `hai-platform` / `hai` | Task namespace and Kubernetes node-group label prefix |
| `image_ref` | pinned digest above | Must include `@sha256:<64 hex>`; changing it requires rerunning `install` |
| `train_image` | empty (uses `image_ref`) | Pinned digest of the seeded `hai_base` training image |
| `docker_url` / `compose_url` | empty | Optional HTTP(S) overrides for the pinned Docker/Compose artifacts |
| `registry_mirrors` | empty | Optional comma-separated HTTPS registry origins for the private Docker daemon |
| `insecure_registries` | `192.168.100.103:8083` | Comma-separated HTTP registry host:port entries for the private Docker daemon; needed for the lab Nexus Docker connector |

Topology, user and secret properties are marked `editable-only-at-install`:
the platform database is seeded only when it is empty, so changing them later
does not rewrite existing rows or rotate credentials. Use HAI Platform's own
API/administrative procedures for post-install changes.

## Paths and Security

| Path | Purpose |
| --- | --- |
| `/opt/ambari-haiplatform/docker/bin` | Private `docker`/`dockerd`/`containerd`/`runc` binaries |
| `/etc/ambari-haiplatform/docker` | Private Docker daemon config, CLI config and Compose plugin |
| `/etc/systemd/system/ambari-haiplatform-docker.service` | Private Docker daemon unit |
| `/var/lib/ambari-haiplatform` | Install receipt, Docker state, start marker and config ownership markers |
| `/var/cache/ambari-haiplatform` | Verified Docker/Compose download cache |
| `/var/log/ambari-haiplatform` | Mode-0600 lifecycle logs |
| `/etc/ambari-haiplatform/override.toml` | Generated HAI Platform override (mode 0600) |
| `/etc/ambari-haiplatform/init.sql` | Generated first-run seed containing user tokens (mode 0600) |
| `/etc/ambari-haiplatform/docker-compose.yaml` | Generated Compose file with service environment (mode 0600) |
| `<platform_path>/kubeconfig/config` | Managed copy of the kubeconfig (mode 0600) |
| `<platform_path>/workspace`, `log`, `db`, `redis` | Shared platform data; preserved by stop/uninstall |

Secrets are accepted only through Ambari PASSWORD properties, written only
into mode-0600 files and container environment, and never included in
structured observations or error messages. The kubeconfig is copied with mode
0600; its contents are never returned. The container runs as root, matching
the upstream all-in-one image.

## Lifecycle and Checks

| Action | Behaviour |
| --- | --- |
| INSTALL | Validates the host/configuration, creates the shared layout, renders/copies config, installs the private Docker/Compose binaries, starts the private Docker daemon, pulls and verifies the pinned image, writes the install receipt. Does not start the container |
| CONFIGURE | Re-renders `override.toml`, `init.sql`, `docker-compose.yaml`, copies the kubeconfig and validates all managed paths/digests. Saving configuration alone does not recreate the container |
| START | Ensures configuration files, Docker daemon and image; checks ports; runs `docker compose up -d` (or force-recreates an existing container); waits for the container, Studio, API prefixes, PostgreSQL and Redis; writes the start marker |
| STOP | Runs `docker compose down --remove-orphans` (or removes only this package's container if the Compose file is missing), verifies it is no longer running, removes the start marker and preserves all shared data |
| STATUS | Requires the install receipt, active private Docker daemon and a running container; reports whether the running container's config label matches the current generated configuration |
| SERVICE_CHECK | Checks PostgreSQL/Redis ports, Studio HTTP 200–399, all four API prefixes (`/query/`, `/operating/`, `/ugc/`, `/monitor_v2/`) and, when run on the server host, the receipt, shared layout, configuration files, kubeconfig hash, Docker applied hash, image identity, container labels and start marker |
| VERSION_CHECK | Verifies the install receipt, active private Docker daemon, image ID and software version |

The running container carries labels `ambari.haiplatform.config_sha256` and
`ambari.haiplatform.image_ref`. Changing configuration and starting again
force-recreates the container; changing only the saved configuration makes
the service check report `configuration is saved but not restarted`.

## Validation Performed

From the repository root:

```sh
ambari-mpack --json validate mpacks/haiplatform
python3 -m unittest tests.test_haiplatform -v
python3 -m unittest discover -s tests
```

The current snapshot passed `ambari-mpack validate`, the package tests and
identical deterministic builds (see the repository acceptance record for exact
numeric results). Import/enable/deployment and Nexus publication are tracked in
that record; this README does not claim them until the final state is recorded.

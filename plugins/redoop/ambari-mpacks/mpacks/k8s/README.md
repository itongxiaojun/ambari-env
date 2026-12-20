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

# Kubernetes 1.37.4 Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a `K8S` service to a compatible REDOOP 9.2.0
cluster on Rocky Linux 8 x86_64. It installs a real single-control-plane
Kubernetes cluster with kubeadm, a pinned containerd runtime and the default
Flannel CNI. Worker nodes are optional at the Ambari service level and join
later with a kubeadm bootstrap token.

It is not an Ambari-on-Kubernetes pack, a CloudEon pack, an application
platform, or a registration adapter for an existing kind/Kubernetes cluster.
The `K8S` service owns the Kubernetes installation it creates.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `k8s` version `1.0.0.25` |
| Extension / service definition | `K8S/1.0`; service definition version 1.0 |
| Service / components | `K8S` / `KUBE_MASTER`, `KUBE_NODE`, `KUBE_CLIENT` |
| Software | Kubernetes `v1.37.4` |
| Control plane | Single control plane; kubeadm static control-plane components and a dedicated local etcd |
| Runtime | containerd `2.4.3` static build (Rocky 8 glibc 2.28 compatible), runc `1.6.0` |
| CNI | Flannel `0.28.11` with the Flannel CNI plugin `1.10.0-flannel1`; CNI plugins `1.10.0` |
| Runtime platform | Rocky Linux 8, x86_64, systemd, cgroup v2 |
| Initial target | REDOOP/9.2.0; other stack versions are not validated by this pack |
| Topology | One `KUBE_MASTER`, optional `KUBE_NODE` workers, one `KUBE_CLIENT` co-located with the master |
| Local etcd | Data under `/var/lib/k8s-etcd`; client `12379` and peer `12380` by default, configurable in `k8s-env` |

This release models one Ambari component per host role, not one component per
kubeadm static pod: the reference's separate API server, controller manager,
scheduler and etcd components are represented by the `KUBE_MASTER` control-plane
component and its kubeadm-managed static pods.

`KUBE_CLIENT` is required because Ambari runs the service check on a client
component. In this release it must be assigned to the same host as
`KUBE_MASTER`. The `KUBE_NODE` cardinality is `0+` so the control plane can be
installed and started first, which is necessary before a worker can obtain a
join token. A service check requires at least one worker and fails until one
has joined.

### Host requirements and coexistence

- The node hosts must resolve names through a real upstream DNS server. Inside
  a container, `/etc/resolv.conf` must not point at a loopback resolver such as
  Docker's embedded `127.0.0.11`: the CoreDNS `loop` plugin then restarts
  CoreDNS and cluster DNS never becomes ready.
- A separate `ETCD` Ambari service may run on the same hosts. This pack keeps
  its kubeadm etcd data in `/var/lib/k8s-etcd` and listens on `12379`/`12380`
  by default, so it does not use the ETCD service's `/var/lib/etcd` or ports
  `2379`/`2380`. Change the two ports only when they are free on every host.
- Inside an overlayfs-root container a nested overlayfs mount is not available.
  `containerd_snapshotter=auto` probes this and selects the `native` snapshotter
  instead; the pack also writes the matching containerd transfer
  `unpack_config`.
- In a privileged container the host kernel modules cannot be loaded with
  `modprobe`; the pack skips a module that is already visible under
  `/sys/module`. The host must already provide `overlay`, `br_netfilter` and
  `vxlan` (needed by the Flannel VXLAN backend).
- kubeadm's `SystemVerification` preflight cannot read a kernel config in a
  container, and its default `2379`/`2380` port check conflicts with the
  separate ETCD service. The pack passes those two checks as warnings; it
  performs its own kernel prerequisites check and validates the configured API
  and etcd ports before init. kubeadm wait timeouts are raised and the
  control-plane images are pulled before init on slow node storage.

The Kubernetes binaries are downloaded from `dl.k8s.io` and verified against
the SHA-256 values in `source.json`. containerd, runc, the CNI plugins and the
default Flannel image references are also pinned. The Kubernetes registry
image references and their manifest-list digests are recorded in
`source.json`; kubeadm resolves the release tags when it pulls them. The
matching CNI manifest is embedded in the `k8s-flannel` configuration type with
both Flannel images pinned by digest.

## Install And Join

The cluster is installed in two phases so that a worker can be added after the
control plane is running. The management pack owns the join credential: when
the K8S service is added, its service advisor generates a persistent
`bootstrap_token` value (a kubeadm token) and stores it in `k8s-env` as a
PASSWORD property. `KUBE_MASTER` registers the same token in the cluster with
TTL 0 (never expires) at init and again whenever it starts, so workers can be
added later without creating a token or editing configuration. The token is
kept across worker joins and is never cleared by the service actions.

1. In the Ambari Add Service wizard, assign `KUBE_MASTER` and `KUBE_CLIENT` to
   the same Rocky 8 x86_64 host. Do not assign a worker yet. Complete the
   install and start the service. This runs `kubeadm init`, starts containerd
   and kubelet, and applies the Flannel manifest.
   If the Add Service wizard offers a "Run Service Check" option, leave it
   unchecked for this phase; the service check is expected to fail until a
   worker joins.

2. Add `KUBE_NODE` to one or more worker hosts and install/start those
   components. A worker uses the stored persistent token. No per-worker token
   creation or configuration edit is needed.
3. `bootstrap_ca_cert_hash` is optional. When it is empty, `kubeadm join`
   trusts the cluster CA through the JWS signed with the bootstrap token in the
   public `cluster-info` ConfigMap; when it is set, the CA is additionally
   pinned against that hash. It is not required for a worker to join.
4. Run the service check. It resolves the assigned master and worker hosts
   from Ambari topology, checks the API, etcd, control-plane pods, node
   readiness, kube-proxy, CoreDNS, Flannel, the applied configuration markers,
   and runs two short-lived BusyBox Pods that exercise Pod-to-Pod traffic,
   cluster DNS and TCP reachability of the Kubernetes API Service.

The control plane starts successfully before any worker exists, but CoreDNS
has no schedulable worker placement and the service check intentionally fails
until at least one `KUBE_NODE` has joined. Do not place a sole worker on the
tainted control-plane host; this release does not remove the control-plane
taint.

The join token is persistent: do not clear it after a join. To rotate it,
set a new kubeadm token in `bootstrap_token` and restart `KUBE_MASTER`; its
start action registers the new token with TTL 0, after which the old
`bootstrap-token-*` Secret can be deleted. A service created by a pack
version without the advisor can be migrated by setting `bootstrap_token` once
to the value from `kubeadm token create --ttl 0 --print-join-command` and
restarting `KUBE_MASTER`. Treat the token as a sensitive cluster join
credential; the service actions redact it from their logs and never write it
into the bundle.

For a host without outbound HTTPS, pre-seed the verified download cache at
`/var/cache/ambari-mpacks/k8s` using these exact names and the digests in
`source.json`: `kubeadm-v1.37.4`, `kubelet-v1.37.4`, `kubectl-v1.37.4`,
`runc-1.6.0.amd64`, `containerd-static-2.4.3-linux-amd64.tar.gz` and
`cni-plugins-linux-amd64-v1.10.0.tgz`. The installer still verifies every
cache entry. Control-plane, Flannel and the probe image must be available from
the selected registry or preloaded into containerd; this pack does not include
an image tar bundle.

## Headlamp Web UI

Headlamp is available through two `KUBE_MASTER` custom commands:
`HEADLAMP_DEPLOY` and `HEADLAMP_UNDEPLOY`. This Ambari mpack lifecycle does
not allow adding a new component to an already deployed service without a
cluster migration, so Headlamp is intentionally shipped as part of the K8S
plugin instead of a separate `HEADLAMP` component. The commands run on the
control-plane host and manage Kubernetes resources in a dedicated namespace;
the K8S service check does not depend on Headlamp.

After `KUBE_MASTER` is STARTED, run `HEADLAMP_DEPLOY` from the KUBE_MASTER
component's custom commands in Ambari. The command applies the pinned
manifests, waits for the Deployment, and checks the NodePort HTTP endpoint.
Run `HEADLAMP_UNDEPLOY` to remove the namespace and its resources. Neither
command changes or restarts the control plane.

- Headlamp version: `v0.46.0`
- Image: `ghcr.io/headlamp-k8s/headlamp:v0.46.0@sha256:8a0ef97527544baa2b35825940ddf4db6e2d09c30cd5aa31fd269ff604cc8b75`
- Namespace / Deployment / Service: `headlamp` / `headlamp` / `headlamp`
- Service: NodePort, port `80` -> `4466`; NodePort from `k8s-env/headlamp_node_port` (default `30080`)
- Login account: ServiceAccount `headlamp-admin` in namespace `headlamp`
- The Deployment is scheduled on the control-plane node and tolerates its
  taint, so it does not depend on worker scheduling.

The shipping default is now `headlamp_auto_login=true`: the URL opens directly
into the cluster with the `headlamp-admin` ServiceAccount (cluster-admin). Set
`k8s-env/headlamp_auto_login=false` if you want token login instead. With the
false setting, print a token on the `KUBE_MASTER` host without putting it in a
URL:

```sh
kubectl --kubeconfig /etc/kubernetes/admin.conf -n headlamp get secret headlamp-admin-token \
  -o jsonpath='{.data.token}' | base64 -d
```

The browser stores the token in an HttpOnly session cookie. Ambari and the
Headlamp URL never carry the token; every new browser or expired session needs
a fresh paste. The token is unrelated to `k8s-env/bootstrap_token`, which is
the kubeadm worker join credential.

`headlamp_auto_login=true` adds `-unsafe-use-service-account-token`; anyone
who can open the URL then uses the `headlamp-admin` ServiceAccount, which this
pack binds to `cluster-admin`. Use it only on a trusted network or behind an
authenticating proxy. Set it to false for standard token login.

The service exposes a NodePort. A browser outside the Docker network needs a
host-level TCP forward to the control-plane host; that forward is outside the
mpack and not created by any K8S service action. For the current lab this is
`192.168.100.103:28090` -> `192.168.48.4:30080`, making the UI available at
`http://192.168.100.103:28090/`. The internal endpoint is
`http://<KUBE_MASTER>:<headlamp_node_port>/`.

The K8S service declares an Ambari Quick Links entry using
`k8s-env/headlamp_external_host` and `k8s-env/headlamp_external_port`
(defaults `192.168.100.103` and `28090`). After the mpack definition is
updated, the K8S service Summary page should show a `Headlamp Web UI` link in
the Quick Links panel.

## Configuration

`k8s-env` contains the cluster-level settings:

| Property | Purpose |
| --- | --- |
| `control_plane_endpoint` | Hostname or IPv4 control-plane endpoint; empty means the assigned `KUBE_MASTER` host. No scheme or port. |
| `pod_network_cidr` | Pod CIDR passed to kubeadm and substituted into `k8s-flannel` (`{{POD_NETWORK_CIDR}}`), default `10.245.0.0/16`. |
| `service_network_cidr` | Service CIDR, default `10.254.0.0/16`. |
| `etcd_client_port` | Local kubeadm etcd client port, default `12379`; immutable after initialization. |
| `etcd_peer_port` | Local kubeadm etcd peer port, default `12380`; immutable after initialization. |
| `cluster_dns_domain` | Cluster DNS domain, default `cluster.local`. |
| `image_repository` | Optional registry repository prefix; empty means `registry.k8s.io`. |
| `containerd_snapshotter` | `auto` (default), `overlayfs` or `native`; `auto` probes whether overlayfs can be mounted and falls back to `native` for node containers on an overlay root. |
| `bootstrap_token` | Password-typed kubeadm bootstrap token for joining an unjoined `KUBE_NODE`. |
| `bootstrap_ca_cert_hash` | `sha256:<64 lowercase hex>` CA hash from the join command. |

The defaults avoid the current host's `10.244.0.0/24` CNI bridge and `172.24`-`172.31`
Docker bridges. An operator must still check the target's container hosts and any
orchestrator networks; the node preflight cannot see bridge networks on a host
outside its network namespace.

Local etcd data is stored under `/var/lib/k8s-etcd` and listens on the
configurable `etcd_client_port`/`etcd_peer_port` defaults `12379`/`12380`.
These defaults avoid the separate `ETCD` Ambari service, which owns
`/var/lib/etcd` and ports `2379`/`2380` on the same hosts in this test
environment. The ports are part of the immutable control-plane identity, so
change them before initialization only.

`k8s-flannel` is a complete native Kubernetes manifest with a
`{{POD_NETWORK_CIDR}}` placeholder. Its `Network` value must match
`k8s-env/pod_network_cidr`; every image reference in the manifest must be
pinned with an `@sha256:` digest. The shipped default uses the Flannel image
and CNI plugin digests recorded in `source.json`.

The network, service CIDR, etcd ports, DNS domain, image repository and
control-plane endpoint are **immutable after initialization**. The service validates and
rejects a changed value at configure/start/check time. To make such a change,
build a new cluster; the pack does not reset or delete the existing one.
Saving a changed `k8s-flannel` manifest is detected as "saved but not applied";
restarting or starting `KUBE_MASTER` applies it and updates the applied digest.
A restart of the master is therefore the supported way to apply CNI manifest
changes. Kubelet/containerd configuration files are regenerated by the pack
from the pinned defaults and are not independently editable in Ambari.

## Paths And Lifecycle

| Path | Purpose |
| --- | --- |
| `/usr/local/bin/kubeadm`, `kubelet`, `kubectl`, `containerd` | Verified binaries |
| `/usr/local/sbin/runc` | Verified OCI runtime |
| `/opt/cni/bin` | CNI plugin binaries |
| `/etc/containerd/config.toml` | Managed containerd 2.x configuration; systemd cgroup driver and `/opt/cni/bin` |
| `/etc/systemd/system/kubelet.service`, `kubelet.service.d/10-kubeadm.conf` | Kubelet unit and kubeadm flags drop-in |
| `/etc/kubernetes/admin.conf` | kubeadm admin kubeconfig, root-only |
| `/etc/ambari-k8s` | Pack ownership, runtime, initialized/applied markers and rendered Flannel manifest (0700) |
| `/var/lib/kubelet` | Kubelet state |
| `/var/lib/k8s-etcd` | Local kubeadm etcd data, separate from the `ETCD` service at `/var/lib/etcd` |
| `/var/log/ambari-k8s` | Root-only command diagnostics |
| `/var/cache/ambari-mpacks/k8s` | Verified download cache |

The lifecycle implements `install`, `configure`, `start`, `stop`, `status`,
`service_check` and `VERSION_CHECK` for the components. `install` installs and
verifies the binaries, OS prerequisites, containerd configuration, units and
kernel/network prerequisites, but does not start the cluster. `start` starts
containerd and kubelet; `KUBE_MASTER` runs `kubeadm init` once, `KUBE_NODE`
runs `kubeadm join` once. Subsequent starts reuse the existing cluster and do
not reinitialize etcd, delete data or rotate certificates.

Stopping a component stops kubelet and leaves containerd, etcd data, cluster
objects, certificates, kubeconfigs and host files in place. Removing the
definition does not delete them. The pack has no automatic reset, drain,
upgrade, backup, restore, certificate rotation or node removal implementation.

## Security And Known Limits

- API server authentication and RBAC come from kubeadm; the pack does not
  configure an insecure API port, static token file, anonymous administrator
  or unlimited alpha features.
- The control-plane CA and component keys are generated by kubeadm on
  `KUBE_MASTER`; `/etc/kubernetes/admin.conf` is forced to mode 0600. The
  bootstrap token is a short-lived kubeadm token in a PASSWORD property. It is
  used in a root-only join configuration file and removed after `kubeadm join`.
  The token and join configuration are not logged or returned in structured
  observations.
- Kubernetes control-plane images are resolved from the pinned release tags;
  registry manifest-list digests are recorded in `source.json` but the
  runtime does not perform a digest check of every pulled image. Flannel and
  the BusyBox network-probe image are digest-pinned, and the CNI config
  validator rejects unpinned image references.
- The pack does not disable SELinux or firewalld, does not disable swap,
  does not change cluster security mode and does not modify existing Ambari
  services. Preflight fails on swap or cgroup v1. Kubeadm may report
  preflight warnings for host settings that it does not repair.
- This is a laboratory first release. It has no HA control plane, no external
  etcd, no second event etcd component, no autoscaling, no node drain, no
  production upgrade path and no production security certification. It is
  not a replacement for a supported Kubernetes distribution.
- Only Rocky Linux 8 x86_64 with systemd and cgroup v2 is selected for
  validation. The target's Ambari nodes are privileged Rocky 8.10 containers
  with systemd; nested deployment must be validated on an authorized test
  cluster before it is described as accepted.

Validation status for this revision is `IMPLEMENTED_PENDING_ACCEPTANCE`.
Static validation, unit tests and packaging do not install Kubernetes.

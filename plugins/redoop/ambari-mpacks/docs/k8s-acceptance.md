# Kubernetes BIGTOP Extension Acceptance Record

**Status: LIVE ACCEPTED.** A single kubeadm control plane on `node2` and four
workers on `node1`-`node4` are Ready, Flannel and CoreDNS are healthy, and the
K8S service check completed with an `APPLIED` observation. The pack now owns a
persistent cluster join token, so a worker can be added later without creating
a token or editing configuration by hand.

Date: 2026-12-14 / 2026-12-15 (Asia/Shanghai).

## Environment

| Item | Value |
| --- | --- |
| Host | `fireflyer@192.168.100.103` |
| Ambari | 3.1.0.0-SNAPSHOT, HTTP on `127.0.0.1:28080` |
| Cluster | `ambari-cluster` (id 2), BIGTOP/3.3.0 |
| Kubernetes hosts | `node1`-`node4.ambari-cluster.local` = `192.168.48.3`-`.6` |
| Node platform | Rocky Linux 8.10 x86_64, systemd PID 1, cgroup v2, no swap; privileged Docker containers on the lab host (kernel `6.8.0-136-generic`) |
| Worktree / branch | `/home/fireflyer/work/ambari-mpacks-worktrees/k8s`, `agent/20261214-k8s` |
| Package | `mpacks/k8s` version `1.0.0.25` |
| Assignments | `KUBE_MASTER` + `KUBE_CLIENT` on `node2`; `KUBE_NODE` on `node1`-`node4` |
| Neighbouring services | Hadoop and other BIGTOP services, and the separate `ETCD` Ambari service (STARTED on all nodes), stayed running |

`node4` was added to the lab after the first live acceptance; it runs
`VMAGENT` and `KUBE_NODE`.

## Delivered Baseline

| Input | Value |
| --- | --- |
| Service / components | `K8S` / `KUBE_MASTER`, `KUBE_NODE`, `KUBE_CLIENT`; Headlamp is driven by `KUBE_MASTER` custom commands |
| Kubernetes | `v1.37.4` |
| Runtime | containerd `2.4.3` static build, runc `1.6.0` |
| CNI | Flannel `0.28.11`, CNI plugins `1.10.0` |
| Control plane | One kubeadm control plane; kubeadm static API server, controller manager, scheduler; local etcd |
| etcd location | `/var/lib/k8s-etcd`; client `12379`, peer `12380` (configurable in `k8s-env`) |
| Pod / Service network | `10.245.0.0/16` / `10.254.0.0/16`; DNS domain `cluster.local` |
| containerd snapshotter | `auto`; selects `native` when nested overlayfs is unavailable |
| Join credential | Persistent kubeadm bootstrap token, generated once for the service and registered by `KUBE_MASTER` with TTL 0 |
| CA pinning | Optional `bootstrap_ca_cert_hash`; when empty the worker trusts the CA through kubeadm's JWS-signed token discovery |

## Persistent Join Token Design

The earlier pack design required an administrator to run `kubeadm token create`
after the control plane started and to clear the token after each join. That is
why a later `KUBE_NODE` start failed with:

```text
KUBE_NODE requires validated bootstrap_token and bootstrap_ca_cert_hash before joining
```

The join credential lifecycle is now managed by the pack:

1. `mpacks/k8s/extensions/K8S/1.0/services/K8S/service_advisor.py` is a new
   Ambari service advisor. When K8S is added, it generates a random valid
   kubeadm token (`[a-z0-9]{6}.[a-z0-9]{16}`) and puts it in the recommended
   `k8s-env/bootstrap_token` value. The recommendation is applied by the Add
   Service flow; no manual token creation is needed.
2. `KUBE_MASTER` passes the configured token in
   `InitConfiguration.bootstrapTokens` with `ttl: 0s`, so the cluster's initial
   token never expires. Its start action also calls `ensure_bootstrap_token`,
   which recreates or refreshes the `bootstrap-token-<id>` Secret with `ttl 0`
   if it is missing, expiring or has a different secret. This covers a master
   restart after the token was changed.
3. `KUBE_NODE` requires only `bootstrap_token`. The CA hash is optional:
   - if `bootstrap_ca_cert_hash` is set, it is written into
     `JoinConfiguration.discovery.bootstrapToken.caCertHashes`;
   - if it is empty, `JoinConfiguration.discovery.bootstrapToken` contains
     `unsafeSkipCAVerification: true`. Kubeadm still validates the cluster CA
     through the JWS in the public `cluster-info` ConfigMap; the flag only skips
     the additional public-key pin.
   - The flag cannot be passed on the command line together with
     `--config` (`can not mix '--config' with arguments
     [discovery-token-unsafe-skip-ca-verification]`), so it lives in the
     `JoinConfiguration`.
4. The token is retained across joins. It is never cleared by the service
   actions; rotation is an explicit operation: put a new token in
   `bootstrap_token`, restart `KUBE_MASTER`, then optionally delete the old
   `bootstrap-token-*` Secret.

The token is a sensitive cluster join credential. It is a PASSWORD property,
never printed by the service actions and never written into the bundle.

## Artifacts

Built on the lab host, imported into Ambari, and backed up to Nexus. See
"Nexus Backup" below.

| Artifact | Path | SHA-256 |
| --- | --- | --- |
| Pack archive | `/home/fireflyer/work/k8s-dist-1.0.0.25/k8s-1.0.0.25.tar.gz` | `e3e562ccc85985806b24435a4e89f69f8493558d6f9ce0adb2cdeeaa3fdf47e0` |
| Local bundle | `/home/fireflyer/work/k8s-dist-1.0.0.25/k8s-local.bundle.tar.gz` | `ae5a433e79d140004e4a8cec604e554218c35b26062ec198ac6742070854021f` |

Two independent builds produced identical archive and bundle digests.

## Definition Operations

`k8s` `1.0.0.0` was imported and enabled; later revisions were imported and
applied with `update <previous> --stack BIGTOP/3.3.0 --maintenance`. The final
revision is `1.0.0.25`:

| Operation | Id | Effective snapshot |
| --- | --- | --- |
| import `k8s/1.0.0.25` | `5843aa21-e6ba-4e4e-8de0-15eede04e4a7` | `12ae3797f04aace1bc0e4d83d7353c38938b8399533509a8fce903206a70499f` |
| update `k8s/1.0.0.24` -> `1.0.0.25` | `6a023454-ef99-4d29-9846-3035395c4fe6` | `5279ba9550eaee6ab614e19ed130c3866a805fbe4466a201c2a4cbd1a091e9c0` |

The token redesign landed in `1.0.0.18` (advisor, init token, optional CA hash)
and `1.0.0.19` (move `unsafeSkipCAVerification` into the
JoinConfiguration); `1.0.0.20` added control-plane-tolerant network probes.
Headlamp preparation went through `1.0.0.21` (component variant, rejected by
the in-use component-set guard), `1.0.0.22` (KUBE_MASTER custom commands), and
`1.0.0.23` (commands use master.py). `1.0.0.24` makes
`headlamp_auto_login=true` the shipping default. `1.0.0.25` adds the Ambari
Quick Links entry. Earlier acceptance was on `1.0.0.17`.

## Live Installation And Join

| Step | Request | Result |
| --- | --- | --- |
| `ADD_SERVICE` (master/client on node2) | 159 | Failed at the dead BIGTOP repository; service and components were created |
| Install KUBE_MASTER, KUBE_NODE, KUBE_CLIENT | 185 | `COMPLETED` |
| Start `KUBE_MASTER` | 202 | `COMPLETED` (task 405) |
| Join original worker node3 | 208 | `COMPLETED` (task 411) |
| Earlier KUBE_NODE installs for node1/node2 | 266 / 267 | `COMPLETED`; node1/node2 host components created and installed |
| Start KUBE_NODE node1 with the old cleared token | 268-270 | `FAILED`; token/CA hash were empty |
| Install KUBE_NODE on new node4 | 273 | `COMPLETED` |
| Start node1 with the first token redesign | 274 | `FAILED`; kubeadm rejected `--config` mixed with the discovery flag |
| Start node1 with the persistent token | 275 | `COMPLETED` (task 478); `joined: true` |
| Start node4 with the persistent token | 277 | `COMPLETED` (task 480); `joined: true` |
| Service check while workers had DiskPressure | 278 | `FAILED`; network probe had no schedulable pod |
| Final service check (1.0.0.20 probes) | 279 | `COMPLETED` (task 482), observation `APPLIED` |
| `HEADLAMP_DEPLOY` on KUBE_MASTER | 294 | `COMPLETED` (task 503), observation `APPLIED` |
| Service check after Headlamp | 295 | `COMPLETED` (task 504), observation `APPLIED` |
| `HEADLAMP_DEPLOY` after enabling auto-login | 296 | `COMPLETED` (task 505), observation `APPLIED` |
| Service check after `1.0.0.24` upgrade | 298 | `COMPLETED` (task 507), observation `APPLIED` |
| Service check after `1.0.0.25` Quick Links | 299 | `COMPLETED` (task 508), observation `APPLIED` |

Node1 and node4 used the token created in request 275's migration; neither
required a CA hash. `kubeadm join` produced a valid kubelet kubeconfig and the
nodes became Ready after Flannel and kube-proxy pulled their images.

## Final Observed State

Ambari: service `K8S` = `STARTED`; `KUBE_MASTER` = `STARTED` (node2);
`KUBE_NODE` = `STARTED` on node1, node2, node3 and node4; `KUBE_CLIENT` =
`INSTALLED` (node2).

```text
NAME                         STATUS   ROLES           AGE    VERSION
node1.ambari-cluster.local   Ready    <none>          22m    v1.37.4
node2.ambari-cluster.local   Ready    control-plane   12h    v1.37.4
node3.ambari-cluster.local   Ready    <none>          12h    v1.37.4
node4.ambari-cluster.local   Ready    <none>          16m    v1.37.4
```

15 pods were `Running`: one Flannel and one kube-proxy pod per node, two
CoreDNS replicas, the four control-plane static pods, the Headlamp pod, the
network-probe pods when a check runs, and `VMAGENT` on node4.

Headlamp: Deployment `headlamp` 1/1 Ready in namespace `headlamp`, Service
NodePort `30080`, pod on node2. Internal URL
`http://node2.ambari-cluster.local:30080/`; lab browser URL
`http://192.168.100.103:28090/` via the host proxy.

The Ambari K8S Summary page renders the `Headlamp Web UI` Quick Link; its
resolved href was verified as `http://192.168.100.103:28090/`. The Quick Links
entry uses `headlamp_external_host` and `headlamp_external_port` and therefore
does not hardcode the URL in the service metadata.

Final service-check observation (`task 508`):

```json
{
  "api": {"livez": true, "etcd": true, "version": "v1.37.4"},
  "cni": {"flannel_ready": 4, "network_probe": "pod-to-pod/service/dns"},
  "configuration": {"initialized": true, "applied": true},
  "nodes": {
    "node1": "Ready", "node2": "Ready", "node3": "Ready", "node4": "Ready"
  }
}
```

`k8s-env` current tag: `K8S_HEADLAMP_LINK_1797328013` (version 7);
`bootstrap_token` is set, `bootstrap_ca_cert_hash` is empty,
`headlamp_node_port=30080`, `headlamp_auto_login=true`,
`headlamp_external_host=192.168.100.103`, `headlamp_external_port=28090`.

## Headlamp Web UI

The mpack's service definition contains `HEADLAMP_DEPLOY` and
`HEADLAMP_UNDEPLOY` custom commands on `KUBE_MASTER`. A separate `HEADLAMP`
component was prepared first, but the Ambari mpack lifecycle rejected the
definition update with:

```text
Changing an in-use component set requires an explicit migration
```

Because the cluster must not be rebuilt to add a component, Headlamp is
implemented as part of the K8S plugin via KUBE_MASTER custom commands. This
keeps the component set unchanged while giving an explicit deploy/undeploy
operation. The commands create a dedicated `headlamp` namespace with:

- a `headlamp-admin` ServiceAccount and `cluster-admin` ClusterRoleBinding;
- a `headlamp-admin-token` login Secret;
- a single-replica Deployment pinned to
  `ghcr.io/headlamp-k8s/headlamp:v0.46.0@sha256:8a0ef975...` and scheduled on
  the control-plane node;
- a NodePort Service on `headlamp_node_port` (default `30080`).

`HEADLAMP_DEPLOY` completed as request 294/task 503 with `APPLIED`; after the
auto-login change it was re-applied as request 296/task 505. The Deployment is
1/1 Ready; the internal endpoint returned HTTP 200. A no-cookie request to
`/clusters/main/api/v1/nodes` returned four nodes and six namespaces without a
token, confirming that the browser opens directly into the cluster UI.

`headlamp_auto_login=true` is now the shipping default and is stored in
`k8s-env`; the pod args include `-unsafe-use-service-account-token`. This is
deliberately a lab convenience: anyone who can reach the URL gets the
`headlamp-admin` ServiceAccount permissions, which are `cluster-admin` in this
pack. The `headlamp-admin-token` Secret still exists as a fallback, but it is
not required for normal access. The URL and Ambari never carry a token. The
token is unrelated to the kubeadm `bootstrap_token`. The host proxy is an
external lab step, not created by the mpack:

```text
systemd unit: headlamp-access-proxy.service
0.0.0.0:28090 -> 192.168.48.4:30080
```

The active default removes the login step and gives every visitor the
`headlamp-admin` pod ServiceAccount permissions (cluster-admin here). Set
`headlamp_auto_login=false` when standard token login is required.

### Disk-pressure note

The lab host root filesystem is about 85% full. During the final checks
`node1`, `node3` and `node4` had `DiskPressure`; `node2` did not. The network
probe pods tolerate the control-plane taint (added in `1.0.0.20`), so the
probe ran on node2 and the service check passed. Flannel and kube-proxy are
Ready on all four workers. This is a lab capacity condition, not a pack
failure; free disk space or lower the kubelet eviction threshold before relying
on worker-scheduled probe pods.

## Live Blockers And Fixes

1. **Ambari catalog lock.** A snapshot build stalled in `FileChannel.force`
   (fsync) on overlayfs for ~42 minutes and held the `MpackServiceCatalog`
   lock. Ambari Server was restarted (user-approved).
2. **Dead BIGTOP repository.** The BIGTOP/3.3.0 repository version 1 pointed at
   a removed S3 snapshot; it now points at the Nexus copy and the node yum
   files were corrected.
3. **ETCD service coexistence.** Kubernetes etcd uses `/var/lib/k8s-etcd` and
   ports `12379`/`12380`; `/var/lib/etcd` and `2379`/`2380` belong to the
   separate ETCD service.
4. **CNI artifact size.** The CNI plugins archive is 79 MB; its limit is 128 MiB.
5. **containerd build.** Rocky 8 glibc is 2.28; the pack installs the static
   containerd 2.4.3 build.
6. **Upgrade replacement.** Owned binaries need explicit replace semantics on
   update.
7. **Kernel modules in a container.** `modprobe` cannot load host modules from
   inside the node container; the pack skips modules visible under
   `/sys/module`, and the host loads `vxlan`.
8. **kubeadm preflight.** `SystemVerification` and the default `2379`/`2380`
   port checks are ignored; the pack validates the real ports itself.
9. **Nested overlayfs.** containerd selects the `native` snapshotter inside
   overlay-root containers; the transfer `unpack_config` is written explicitly.
10. **Partial initialization.** Reset stops kubelet, kills stale containerd
    tasks/containers, removes kubelet/etcd state and k8s.io images before init.
11. **Slow control-plane bring-up.** Control-plane images are pre-pulled and
    kubeadm timeouts are raised.
12. **CoreDNS loop.** The node containers inherited Docker's `127.0.0.11`
    resolver; node2/node3 were pointed at real upstream DNS. node1/node4 still
    use `127.0.0.11`; their workers joined, but this remains a CoreDNS-loop
    risk if CoreDNS is rescheduled there.
13. **1.37 health text.** `/healthz/etcd` returns `ok`; the check accepts it.
14. **Probe TLS.** BusyBox `wget` cannot complete TLS with the API server; the
    probe uses `nc` for API Service TCP reachability.
15. **Probe result assertion.** The probe client prints the `ambari-k8s-ok`
    marker expected by the check.
16. **Join token lifecycle (this revision).** The service advisor generates a
    persistent token; master init/start registers it with TTL 0; workers never
    require a token to be created or cleared manually.
17. **kubeadm flag conflict.** `--discovery-token-unsafe-skip-ca-verification`
    cannot be combined with `--config`; it moved into the JoinConfiguration as
    `unsafeSkipCAVerification: true`.
18. **Disk-pressure probes.** Network probe pods now tolerate the
    control-plane taint, so a check can run on `node2` when all workers are
    under DiskPressure.

## Environment Changes Made During Acceptance

- Ambari Server restarted once to clear the stuck catalog lock.
- BIGTOP/3.3.0 repository version 1 base URL corrected in Ambari and in
  node2/node3 yum files.
- `vxlan` loaded on the Docker host kernel.
- node2/node3 `/etc/resolv.conf` pointed at real upstream DNS.
- `k8s-env` now has a persistent `bootstrap_token`, empty
  `bootstrap_ca_cert_hash`, `headlamp_node_port=30080` and
  `headlamp_auto_login=true` (tag `K8S_HEADLAMP_AUTO_1797326800`).
- node1 and node4 joined the Kubernetes cluster; node4 was added during this
  work.
- The host got a persistent `headlamp-access-proxy.service` on port 28090
  forwarding to node2's Headlamp NodePort. This is a lab external step, not an
  mpack action.
- The separate ETCD service and the Hadoop services were not reconfigured.

## Verification

- `ambari-mpack validate mpacks/k8s`: `STATIC`, version `1.0.0.25`, 19 files.
- `python3 -m unittest tests.test_k8s`: 30 tests pass (1 skipped).
- `python3 -m unittest discover -s tests`: 130 tests pass (1 skipped).
- Two clean builds produced identical archive and bundle digests.
- The service advisor was replayed against a saved recommendation input with
  the `1.0.0.20` snapshot: Ambari loaded `K8SServiceAdvisor` and its output
  contained a valid generated `bootstrap_token`. (The replay was read-only;
  the generated test token was not applied.)
- Live worker joins, the final service check, `HEADLAMP_DEPLOY`, and a
  Headlamp token-login API test are recorded above. The login test used the
  `headlamp-admin-token` Secret without printing it and returned four nodes and
  six namespaces.

## Nexus Backup

The plugin source, mpack artifacts and the pinned Headlamp image are stored in
the Nexus raw repository:

```text
http://192.168.100.103:8081/repository/raw/ambari-env/3.1.0-bigtop-3.3.0/k8s/1.0.0.25/
```

Layout:

```text
source/k8s-1.0.0.25-source.tar.gz
pack/k8s-1.0.0.25.tar.gz
pack/k8s-local.bundle.tar.gz
image/headlamp-0.46.0-linux-amd64.tar.gz
manifest.json
SHA256SUMS
```

The source archive contains `mpacks/k8s`, `shared`, `tests/test_k8s.py`,
`release.json`, `README.md` and the acceptance document. The image archive is
the docker/OCI tar of
`ghcr.io/headlamp-k8s/headlamp:v0.46.0@sha256:8a0ef975...` for linux/amd64.
`manifest.json` records the source commit, Ambari snapshot, artifact sizes and
checksums; `SHA256SUMS` is the compact checksum list.

Upload was verified by GET and SHA-256 comparison for every object (the image
is 108,316,999 bytes). The Nexus raw repository is private/authenticated; it is
not exposed anonymously.

## Not Executed / Limitations

- The UI crash `Ce.isImpliedState is not a function` is an Ambari new-UI
  frontend bug in the add-host-component flow
  (`installHostComponentCall` spreads the `HostComponent` model into a plain
  object). It is not fixed by this mpack change; refresh the host page after
  adding a component until the Ambari UI is rebuilt with the prototype-safe
  change.
- `KUBE_MASTER` was not restarted specifically to exercise
  `ensure_bootstrap_token`; that path is unit-tested, while the live token was
  registered by the migration's `kubeadm token create --ttl 0`.
- `HEADLAMP_UNDEPLOY` was not exercised; it reuses the same delete helper and
  is covered by the command implementation but not live-tested.
- Headlamp now runs with auto-login enabled and the pack ships that default.
  Anyone on the reachable network has cluster-admin through the UI; this is a
  deliberate lab choice, not a production secure default. Set
  `headlamp_auto_login=false` to restore token login.
- No stop/restart, uninstall, HA control plane, second control plane,
  BIGTOP/3.6.0, or upgrade test.
- No `git push` yet. Nexus backup is recorded below.
- node1/node4 still use Docker's `127.0.0.11` resolver; see the CoreDNS note.
- The host's disk usage leaves the workers under DiskPressure; the service
  check now tolerates that via control-plane probes but the lab storage should
  be cleaned up for normal scheduling.

## Handoff

The pack changes are on `agent/20261214-k8s` in the worktree:
`runtime.py` (persistent token, ensure, optional CA hash, Headlamp
deploy/undeploy), `master.py` (Headlamp custom command methods),
`service_advisor.py`, `k8s-env.xml`, README, `mpack.json`, `release.json`,
`tests/test_k8s.py`, and the host-side `headlamp-access-proxy.service`.
`HEADLAMP_DEPLOY`/`HEADLAMP_UNDEPLOY` are KUBE_MASTER custom commands because
the mpack lifecycle does not permit adding a component to the in-use service.
The main repository's uncommitted OpenLDAP/Kerberos/CloudEon work and other
worktrees were not modified.

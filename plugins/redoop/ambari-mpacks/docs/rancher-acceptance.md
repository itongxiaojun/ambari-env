# Rancher 1.0.0.0 Bigtop Extension Acceptance Record

## Status

**IMPLEMENTED_PENDING_ACCEPTANCE** — implementation, static validation, unit
tests and deterministic packaging are complete. The management pack has **not**
been imported into Ambari, started, or exercised against the live Kubernetes
cluster. No Kubernetes Namespace, Helm release, Secret or Ambari service was
created on `ambari-cluster`.

Date: 2026-12-16 (Asia/Shanghai). Target host:
`fireflyer@192.168.100.103`.

## Scope interpretation

The request used the established repository shorthand "开发 rancher 插件" and
linked the Ambari management-pack template and tutorial. In this record the
"Rancher plugin" therefore means an **Ambari management pack / service
definition for Rancher**, not a Rancher UI extension and not an Ambari pack
for Apache Ranger (`RANGER`).

The service installs Rancher v2.16.0 with the official Rancher Helm chart into
the Kubernetes cluster owned by the existing `K8S` Ambari service. It does not
create a new Kubernetes cluster and does not use Rancher's single-node Docker
installation.

## Environment checked

| Item | Observed value |
| --- | --- |
| Ambari | `http://192.168.100.103:28080`, cluster `ambari-cluster` |
| Stack / security | `BIGTOP/3.3.0`, `security_type=NONE` |
| K8S service | `STARTED`; service `K8S`, managed by the existing Ambari pack |
| Kubernetes | `v1.37.4`, containerd 2.4.3 |
| Kubernetes nodes | `node2` control-plane; `node1`, `node3`, `node4` workers; all Ready |
| K8S admin kubeconfig | `/etc/kubernetes/admin.conf` on `node2` (root, 0600) |
| Existing ingress/storage | No `IngressClass`, no `StorageClass`; only Headlamp NodePort 30080 |
| Existing Rancher | None found in the Ambari service list or Kubernetes inspection |
| Rancher service present | No `RANCHER` in the 34-service Ambari list |
| Target runtime | Rocky Linux 8.10 x86_64 containers; node2 Python 3.6.8, `/usr/local/bin/kubectl`, curl and OpenSSL present |
| Rancher chart compatibility | Rancher 2.16.0 chart has `kubeVersion: < 1.38.0`; target Kubernetes 1.37.4 |

The `K8S` service is required; its `KUBE_MASTER` and `KUBE_CLIENT` are
co-located on `node2`. This pack expects `RANCHER_SERVER` on that host and
never bootstraps Kubernetes.

## Chosen design

| Decision | Value |
| --- | --- |
| Package / extension | `rancher` 1.0.0.0 / `RANCHER/1.0` |
| Service / component | `RANCHER` / `RANCHER_SERVER`, cardinality 1 |
| Rancher | v2.16.0, official Helm chart 2.16.0 |
| Release | Helm release `rancher` in `cattle-system`, one replica |
| Ingress | Dedicated `rancher-ingress` Helm release and Namespace; Traefik v3.8.2, chart 43.3.0; IngressClass `rancher-traefik` |
| Why not ingress-nginx | Rancher chart 2.16 explicitly notes ingress-nginx was retired in March 2026 and should be migrated away from |
| TLS | Rancher chart `ingress.tls.source=secret`, `privateCA=true`; CA Secret `tls-ca`, leaf Secret `tls-rancher-ingress` |
| Exposure | HTTPS only on configurable NodePort 30443; Traefik HTTP entry point disabled |
| Configuration | `rancher_hostname`, `bootstrap_password` (Ambari PASSWORD), `https_node_port` |
| Applied marker | ConfigMap `ambari-rancher-state` in `cattle-system` |
| Host tooling | Helm 3.22.1 and both charts downloaded with SHA-256 verification; installed under `/opt/ambari-mpacks/rancher` |
| Ownership | Namespace/Secret labels plus preflight refusal to adopt existing Helm releases, resources or IngressClass |

Rancher, Traefik and Helm are **not bundled**; `source.json` records their
official URLs and SHA-256 digests. Rancher/Helm are Apache-2.0; Traefik is
MIT. See `mpacks/rancher/NOTICE` and `README.md`.

## Implemented behavior

- `install` verifies Rocky Linux 8 x86_64, host packages, kubeconfig,
  Kubernetes 1.30–1.37.x, and downloads verified Helm/chart artifacts. It does
  not mutate Kubernetes.
- `configure` validates the three properties and rejects immutable hostname or
  one-time bootstrap password changes after an applied marker exists.
- `start` refuses unmanaged adoption, creates namespaces and TLS Secrets,
  installs/upgrades Traefik and Rancher with Helm, waits for `/ping` and
  `/rancherversion`, and writes the applied ConfigMap only after verification.
- `stop` scales the Rancher Deployment to zero without deleting Helm releases,
  namespaces, Secrets, certificates or Rancher data. Traefik stays up.
- `status` requires the Rancher Deployment to have one available replica.
- `VERSION_CHECK` requires `/rancherversion` to report v2.16.0.
- `SERVICE_CHECK` verifies the assigned host, applied digest, Helm chart
  versions, Deployment availability, ingress class/Service/Ingress/TLS,
  private CA and the TLS endpoint. A saved but unapplied configuration
  (for example a changed NodePort) is a failure.
- The bootstrap password is supplied through a mode-0600 Helm values file and
  Helm's Secret; it is excluded from the runtime configuration digest. The
  post-bootstrap Rancher administrator password is owned by Rancher, not
  Ambari. The service check uses only unauthenticated endpoints.

## Validation completed

Executed against a temporary copy at `/tmp/rancher-validate` on
`fireflyer@192.168.100.103`; the live Ambari repository and cluster were not
modified.

1. Static validation:

   ```text
   ambari-mpack --json validate mpacks/rancher
   {"files":15,"name":"rancher","schema_version":1,"validation":"STATIC","version":"1.0.0.0"}
   ```

2. Package unit tests, host Python 3.10.12:

   ```text
   python3 -m unittest tests.test_rancher
   Ran 31 tests
   OK
   ```

3. Node runtime Python 3.6.8, inside `ambari-cluster-node2`:

   ```text
   python3 -m unittest tests.test_rancher
   Ran 31 tests
   OK
   ```

   Python 3.6 AST syntax checks also passed for all five package scripts and
   the test module. The first Python 3.6 run exposed an OpenSSL 1.1.1 issue
   with duplicate default CA extensions; the CA/server generation was changed
   to an explicit minimal OpenSSL configuration and the suite then passed.
   That fix is included in this version.

4. Deterministic packaging twice:

   ```text
   archive b4dd0e17e0a361cd7e19163a77eb05123a32e238a46e29abbcb6ac70b90336cb
   bundle  09dcd6bdfbf8c7587a2883ea06de50078d2161fb0b6efe6430233f4c2799e574
   ```

   The archive is 22 entries and contains the expected scripts, shared modules,
   metadata, README, LICENSE and NOTICE; it contains no `__pycache__` or
   `.pyc` entries.

No full-repository test run was performed for this addition. No Nexus upload,
Ambari import/start, Rancher login, NodePort probe or Rancher backup/restore
test was performed.

## Not executed / pending live acceptance

- `ambari-mpack build` was run only on the temporary copy of this package, not
  published to Nexus.
- No IMPORT, ENABLE/BIND, ADD_SERVICE, START, STOP, SERVICE_CHECK or
  VERSION_CHECK was requested from Ambari.
- No Rancher deployment or Helm release exists. The expected Helm values were
  rendered locally with Helm 3.22.1, but no server-side dry-run or live rollout
  was performed.
- Browser login, Rancher UI, bootstrap password consumption, first-login
  server-url establishment, Rancher API authentication and downstream cluster
  import are unverified.
- The lab nodes are containers behind the Docker host. A host-level TCP forward
  from `192.168.100.103:<https_node_port>` to the Kubernetes node and a DNS or
  `/etc/hosts` entry for `rancher_hostname` are required for workstation
  access. The pack does not create that external forward.
- Rancher/Helm/Traefik image pulls, Docker Hub availability and cluster
  scheduling were not measured.

## Limits and risks to review before deployment

- This is a single-replica Rancher management server on a single-control-plane
  kubeadm cluster; it is not Rancher-supported HA. Rancher's chart README lists
  RKE1/RKE2/K3s/hosted clusters for its support SLA; the kernel-lab kubeadm
  topology is a community/lab deployment.
- One Rancher release and one Rancher instance only. No multi-cluster
  provisioning, downstream cluster lifecycle, Rancher Prime features, SUSE
  support, LDAP/SSO/SAML, OIDC, TLS at an external load balancer, cert-manager,
  Let's Encrypt, air-gapped registry mirroring or backup/restore automation.
- The bootstrap password remains in the cluster bootstrap Secret and Helm
  release history. It is a bootstrap credential only. Rotating the real
  administrator password is a Rancher UI action outside Ambari.
- Certificate regeneration rotates the private CA and affects trust for
  downstream agents. No automated CA distribution or certificate monitoring is
  included. CA private keys exist only in cluster Secrets.
- The chart's lifecycle hooks and future upgrades were not exercised. No
  Rancher version upgrade path is implemented; a new mpack/definition version
  would be required.
- The pack deliberately does not adopt an existing Rancher installation. A
  manual Rancher install in these namespaces or an existing `rancher-traefik`
  IngressClass must be removed or migrated with an explicitly reviewed plan.

## Next step if deployment is authorized

1. Copy `mpacks/rancher` and `tests/test_rancher.py` into a target worktree
   based on the live Ambari store, apply the `release.json` and README entries,
   and rerun the target repository tests.
2. Run static validation and build, then import/enable the pack and add the
   `RANCHER` service on node2 with single `RANCHER_SERVER`, a resolvable
   hostname and a strong bootstrap password.
3. Verify START, TLS, SERVICE_CHECK/VERSION_CHECK, first login, stop/start
   retention and the saved-but-not-applied case; record operation/request/task
   IDs and the actual Rancher version.
4. Configure an explicit host-level `30443` forward and DNS entry before
   claiming browser UI acceptance.

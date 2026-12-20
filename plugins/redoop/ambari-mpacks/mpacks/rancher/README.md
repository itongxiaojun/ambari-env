# Rancher v2.16.0 Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a `RANCHER` service to a compatible REDOOP 9.2.0
cluster on Rocky Linux 8 x86_64. It installs Rancher v2.16.0 with its official
Helm chart into the Kubernetes cluster that is already owned by the `K8S`
Ambari service. It also installs a dedicated Traefik ingress controller and a
self-signed private CA.

The service manages Rancher with one replica for a lab or three replicas with
required pod anti-affinity for a multi-node management plane. Rancher server
replicas are scheduled by Kubernetes across three distinct nodes; the Ambari
service still has one `RANCHER_SERVER` deployment coordinator, not one host
daemon per Kubernetes node. The pack does not create a new Kubernetes cluster,
use Rancher's single-node Docker installation, provide full Kubernetes
control-plane HA, or adopt an existing Rancher deployment. `RANCHER` is
separate from the Apache Ranger `RANGER` service.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `rancher` version `1.1.0.0` |
| Extension / service definition | `RANCHER/1.0`; service definition version 1.0 |
| Service / component | `RANCHER` / `RANCHER_SERVER`, cardinality 1 |
| Software | Rancher `v2.16.0` (official Helm chart 2.16.0) |
| Deployment | Helm release `rancher` in namespace `cattle-system`; 3 replicas by default (or 1), required node anti-affinity for 3 |
| Kubernetes | Existing Ambari-managed `K8S` service, Kubernetes 1.30-1.37.x, kubeconfig `/etc/kubernetes/admin.conf` |
| Ingress | Dedicated Helm release `rancher-ingress` in namespace `rancher-ingress`; Traefik v3.8.2 (chart 43.3.0), IngressClass `rancher-traefik`, one HTTPS NodePort |
| TLS | Rancher-generated private CA and server certificate, stored only in Kubernetes Secrets `tls-ca` and `tls-rancher-ingress` |
| Bootstrap password | Ambari PASSWORD property `rancher-env/bootstrap_password` (required) |
| Target platform | Rocky Linux 8, x86_64 |
| Default hostname | `rancher.ambari-cluster.local` |
| Default HTTPS NodePort | `30443` (configurable in the Kubernetes NodePort range) |
| Required service | `K8S` |
| Multi-node | `rancher_replicas=3`: three Rancher pods on three distinct Kubernetes nodes; the base K8S control plane remains a single control-plane lab cluster |

NodePort exposure is intentional in this lab-oriented integration. Rancher's
HTTPS endpoint is available at `https://<rancher_hostname>:<https_node_port>/`.
The initial administrator login must use that URL so Rancher can establish its
server URL; add the hostname to client DNS or `/etc/hosts` first. HTTP is not
exposed by this release.

## Prerequisites

- The `K8S` Ambari service must be installed and started, with a Ready control
  plane and at least one schedulable worker. This pack expects the Kubernetes
  admin kubeconfig at `/etc/kubernetes/admin.conf` on the assigned host.
- Assign `RANCHER_SERVER` to the host that already has the K8S client role
  (the K8S master/client host). The script verifies that the assigned host is a
  Ready Kubernetes node; do not assign it to an arbitrary worker.
- The Kubernetes nodes must be able to pull the Rancher, Rancher assets and
  Traefik images from their registries. Air-gapped image mirroring is not
  implemented in this release.
- The Kubernetes cluster must be between 1.30 and 1.37.x. The chart allows
  older/unlisted versions, but this definition deliberately rejects them.
- `rancher_replicas=3` requires at least three schedulable Kubernetes nodes.
  Node anti-affinity is required, so the third replica remains pending if only
  two nodes are usable. `rancher_replicas=1` is available for a single lab
  server but is not the default multi-node configuration.
- The assigned host needs outbound HTTPS access to get.helm.sh,
  releases.rancher.com and traefik.github.io. The Helm binary, charts and all
  digests are pinned in `source.json`.

## Install And Start

1. Add `RANCHER` through the Ambari Add Service wizard. Assign the single
   `RANCHER_SERVER` coordinator to the K8S master/client host. Set a strong
   one-time `bootstrap_password` (12 to 128 characters), a resolvable
   `rancher_hostname`, and `rancher_replicas=3`.
2. `INSTALL` installs the host packages, downloads Helm 3.22.1 and the pinned
   Rancher and Traefik charts, verifies their SHA-256 digests, and verifies the
   kubeconfig and Kubernetes version. It does not create any Kubernetes
   resource.
3. `START` creates the namespace ownership labels, private CA/TLS Secrets and
   two Helm releases. It waits for both releases and for Rancher's
   unauthenticated `/ping` and `/rancherversion` endpoints. The applied marker
   is written only after those checks pass.
4. Open `https://<rancher_hostname>:<https_node_port>/`. The Ambari Quick Link
   uses the same hostname and NodePort. Sign in with the bootstrap password and
   set the real administrator password in Rancher.

The service check verifies the assignment, the applied configuration digest,
the Helm releases, the Traefik IngressClass/Service, the Rancher Ingress and
Deployment, the private CA, the Rancher version endpoint and the TLS handshake.
It does not call a password-protected Rancher API or prove that the initial
login was completed.

## Lifecycle

- `install`: install host packages and pinned Helm tooling/charts; no cluster
  mutation. Idempotent.
- `configure`: validate hostname, bootstrap password, NodePort and topology;
  read the applied marker for change policy. Does not mutate the cluster.
- `start`: preflight adoption, ensure namespaces/TLS, install or upgrade both
  Helm releases, wait for readiness, then write the applied ConfigMap.
- `stop`: scale the Rancher Deployment to zero. It does not uninstall the Helm
  releases, delete Namespaces, Secrets, certificates, Rancher resources or
  Kubernetes data. Traefik remains available.
- `status`: the Rancher Deployment must have the configured replica count
  available; the default is three replicas.
- `VERSION_CHECK`: require Rancher's `/rancherversion` endpoint to report
  `v2.16.0`.
- `SERVICE_CHECK`: the checks listed above; it requires the configured number
  of Ready Rancher pods on distinct Kubernetes nodes for 3 replicas, and fails
  when saved configuration differs from the applied configuration digest.

## Configuration

| Property | Default | Meaning |
| --- | --- | --- |
| `rancher_hostname` | `rancher.ambari-cluster.local` | FQDN used by the Rancher Ingress and the generated server certificate. Immutable after first successful start. |
| `bootstrap_password` | empty | Required Ambari PASSWORD property. Used only for Rancher's first administrator login. Never written to observations, logs or the repository. |
| `rancher_replicas` | `3` | Number of Rancher server replicas: `3` for the multi-node deployment with required anti-affinity, or `1` for a single lab server. |
| `https_node_port` | `30443` | NodePort of the dedicated Traefik HTTPS entry point. 30000-32767; must be free. |

The bootstrap password is intentionally immutable in Ambari after the first
successful start. Rotate the administrator credential in the Rancher UI. A
saved change to `rancher_hostname` or `bootstrap_password` is rejected by
`configure` with a configuration error. Changes to `https_node_port` are
applied by the next `start`; until then, `SERVICE_CHECK` reports that the
configuration is saved but not applied.

The implementation keeps the private CA key only in the `tls-ca` Kubernetes
Secret and the server private key only in the `tls-rancher-ingress` Secret.
There are no long-lived certificate private keys under `/etc` or `/var/lib`.
If either certificate is missing, expired within 30 days, or no longer matches
the hostname, `START` regenerates both the CA and the server certificate. That
rotates the trust anchor; downstream Rancher agents registered with the old CA
must be updated separately.

## Ownership And Recovery

Namespaces and Secrets created by this pack carry
`ambari.apache.org/managed-by=rancher`. The deployment state is the
`ambari-rancher-state` ConfigMap in `cattle-system`.

The pack refuses to adopt an existing Rancher installation, an existing Helm
release, an existing `rancher-traefik` IngressClass, or a non-empty unmanaged
`cattle-system`/`rancher-ingress` namespace. Namespaces owned by this pack from
an interrupted first start are recoverable by rerunning `START`; Helm upgrades
are idempotent. An occupied NodePort is rejected before a Service is created.

`STOP` is reversible. Uninstalling the service definition does not delete the
Kubernetes resources automatically. This release does not implement uninstall
or data-backup commands; use the Rancher backup mechanism for Rancher data.

## Security And Scope

- Rancher UI/API authentication is owned by Rancher. The Ambari bootstrap
  password is a one-time Secret and is not the long-term administrator
  credential. The service check only uses Rancher's unauthenticated `/ping` and
  `/rancherversion` endpoints.
- The generated private CA is self-signed and is not a public trust anchor.
  Browsers need the CA certificate (or an explicit self-signed exception) to
  trust the endpoint. The private key is not printed or copied to the Ambari
  host filesystem by this pack.
- Only HTTPS is exposed. The underlying Traefik HTTP entry point is disabled.
- No Rancher Prime features, SUSE support entitlement, LDAP/SSO/SAML, Rancher
  backup/restore, Kubernetes control-plane HA, full Rancher-supported HA,
  external TLS termination, cert-manager, Let's Encrypt, air-gapped images or
  multi-cluster provisioning are implemented. The 3-replica mode is an
  application-level multi-node deployment on this lab cluster.
- The required Kubernetes platform is kubeadm-managed and single-control-plane;
  this is a lab/community topology, not a Rancher-supported HA management
  cluster.
- Rancher/Helm/Traefik images and charts are installed from upstream official
  URLs, not bundled. See `NOTICE` and `source.json`.

## Validation

Static validation, unit tests and packaging can be run from the management
pack repository:

```sh
ambari-mpack --json validate mpacks/rancher
python3 -m unittest tests.test_rancher -v
```

Recorded on 2026-12-16 against a temporary copy on
`fireflyer@192.168.100.103`: static validation passed with 15 files; 35 tests
passed with the host Python 3.10.12 and again inside `ambari-cluster-node2`
with Python 3.6.8; two builds were identical. The build digests are recorded
in `docs/rancher-acceptance.md` outside this self-referential package.

This first version is **IMPLEMENTED_PENDING_ACCEPTANCE**: live Kubernetes
import/start, browser login and service-check acceptance have not been
executed. No Rancher Helm release or Kubernetes namespace was created. The
acceptance record is
[`../../docs/rancher-acceptance.md`](../../docs/rancher-acceptance.md).

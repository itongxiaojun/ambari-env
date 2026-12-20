# Cloudeon Ambari Service Store Acceptance Record

This record covers the live run of `mpacks/cloudeon` on the lab cluster. It is
lab evidence, not an upstream Apache release certification. The service installs
the CloudEon platform server/UI only; it does not register a Kubernetes cluster
or install CloudEon's managed big-data services.

## Environment

| Item | Value |
| --- | --- |
| Date | 2026-12-14 |
| Host | `fireflyer@192.168.100.103` |
| Ambari | 3.1.0.0-SNAPSHOT, HTTP on `127.0.0.1:28080` |
| Cluster | `ambari-cluster`, BIGTOP/3.3.0, hosts `node1`-`node3` |
| Service host | `node1.ambari-cluster.local` |
| Platform | Rocky Linux 8.10 x86_64 containers with systemd |
| Software | CloudEon `v2.0.0-beta.2` assembly |
| Deployment topology | One `CLOUDEON_SERVER`; H2 database; no Kubernetes registration |
| Cluster security type | `NONE` throughout |
| Install source | Nexus raw mirror; the pinned SHA-256 was checked during install |

The existing cluster services were not changed. The pre-existing host-side
`cloudeon` container, `cloudeon-mysql` container and `cloudeon-k8s` kind cluster
were not used as the installed service, not restarted, and not modified.

## Built Artifacts

| Artifact | SHA-256 |
| --- | --- |
| `cloudeon-1.0.0.0.tar.gz` | `0408089cdb4e865fdb9054d1fac566317b9367c1c2453d12502534bd0d6282e3` |
| `cloudeon.bundle.tar.gz` (1.0.0.0) | `b4352d44102c31a494720c1d5e278a5699f77a7c753c75733e1a83af4a0331c3` |
| `cloudeon-1.0.0.1.tar.gz` | `7833381893b23a57f7241a8993d96bd6440c51c4a351c242a4e958ed0851246a` |
| `cloudeon.bundle.tar.gz` (1.0.0.1) | `450c984ac8675ee1493b2e8e5acf203e72b19a1b9605cc3caf98f181b27b2192` |
| `cloudeon-1.0.0.2.tar.gz` | `97a421cba87e18dc572748355b340e5adf6e406ec86d311746de29226985159f` |
| `cloudeon.bundle.tar.gz` (1.0.0.2) | `65c06b9edaa75253a4f804c6cbd0184a94c2a8fa0433f7671ef5db2f4987274f` |

The final archives are in
`/home/fireflyer/work/ambari-mpacks/dist-cloudeon-1.0.0.2/`. The final 1.0.0.2
build was repeated in a separate output directory and produced identical
archive and bundle digests.

`ambari-mpack` 0.1.0 static validation for 1.0.0.2 reported
`files: 15, validation: STATIC`. The focused test module has 9 tests; the full
repository suite ran 120 tests with one skipped. The final archive contains no
`._*` AppleDouble files or `__pycache__` entries.

## Source Provenance

| Item | Value |
| --- | --- |
| Upstream project | `dromara/CloudEon` |
| Software version | `v2.0.0-beta.2` |
| Source display URL | `http://192.168.100.103:8081/repository/raw/ambari-env/cloudeon/cloudeon-assembly-v2.0.0-beta.2-release.tar.gz` |
| Assembly SHA-256 | `7cc622ea959f99e5f1bfb1ca7ecb71ca55aac269b2d0481ad87962a56f0bfba6` |
| Assembly SHA-512 | `1f6b4a5087e3ecbf13ecf7f6e04d0a94d4d7042a8e2b2b6d4f83aae682141bcc4a148a1c0112af25fcea7f112caaf405e10ea2e776cacecf631855400b3cd5ca` |
| Installed server JAR SHA-256 | `c1b5ca655cc86112b885c9f065e6d1da48619d4951a869ecb7eccb5718573baf` |
| Installed server JAR | `/opt/ambari-mpacks/cloudeon/2.0.0-beta.2/lib/cloudeon-server-v2.0.0-beta.2.jar` |

The install observation is in Ambari task 253; it reports archive SHA-256 and
SHA-512, the JAR digest and software version. The software is an operator-built
assembly corresponding to the CloudEon `v2.0.0-beta.2` release. Its LICENSE
file is Apache-2.0. The exact assembly is pinned by digest rather than by a
public upstream release URL.

## Definition Operations

| Operation | Identity | Result | Effective snapshot |
| --- | --- | --- | --- |
| IMPORT 1.0.0.0 | `6a30451d-9e9e-4bca-bc90-456eb9176835` | SUCCEEDED | `84872c0f08c7cafb095f3b8237083693b6706df6fbd78b7d5d79ff509c477a3f` |
| ENABLE for cluster 2 | `18f69b0f-e177-434a-8ddc-95e85cc22843` | SUCCEEDED | `860b094db7a65780a2d8e7e664334da47bb1ea1fc12ec4c3a94fdecc42f02d08` |
| UPDATE to 1.0.0.1 | `d8efb099-305b-4eb7-82e2-2dad61578c26` | SUCCEEDED | `3acf4959222dd2682b85c6f915e6cb2ba734bb99b0070699cfa76d909abdc0bd` |
| UPDATE to 1.0.0.2 | `49874eb5-20e2-4a7e-93f1-7569b81770cc` | SUCCEEDED | `9428fd6fca2658a09ce7243a79f7444f9150405b4e6e34a2a28fc76dcaf6048b` |

The imported inventory still contains releases 1.0.0.0, 1.0.0.1 and 1.0.0.2.
The live cluster service resolved through snapshot
`9428fd6fca2658a09ce7243a79f7444f9150405b4e6e34a2a28fc76dcaf6048b` after
the final update. The update to 1.0.0.1 used the maintenance policy because the
definition was already in use.

## Live Lifecycle Evidence

| Step | Ambari request / task | Observed result |
| --- | --- | --- |
| Add `CLOUDEON` and install | Request 84, INSTALL task 253 | COMPLETED; service `INSTALLED`; observation reports version `2.0.0-beta.2`, archive SHA-256/SHA-512 and JAR SHA-256 |
| START | Request 87, task 254 | COMPLETED; service `STARTED`; `ambari-cloudeon.service` active |
| SERVICE_CHECK | Request 89, task 256 | COMPLETED; host `node1.ambari-cluster.local`, port 7700, health `UP`, UI true, local verification true, software version `2.0.0-beta.2` |
| VERSION_CHECK | Request 90, task 257 | CUSTOM_COMMAND COMPLETED; observation identifies snapshot `9428fd6f...`, version `2.0.0-beta.2`, archive and JAR digests |
| Save configuration | Service config version 2; config tag `CLOUDEON_ACCEPTANCE_1797258677` | Saved without restart; `jvm_max_mb` changed from `2024` to `2048`; config version 3 |
| SERVICE_CHECK before restart | Request 91, task 258 | FAILED as expected: `Cloudeon has saved configuration that has not been applied on node1.ambari-cluster.local; restart the service` |
| STOP | Request 92, task 259 | COMPLETED; service `INSTALLED`; data directory remained |
| SERVICE_CHECK while stopped | Request 93, task 260 | FAILED as expected: health endpoint `node1.ambari-cluster.local:7700` unreachable |
| START to apply configuration | Request 94, task 261 | COMPLETED; runtime command contains `-Xmx2048M`; service `STARTED` |
| SERVICE_CHECK after restart | Request 95, task 262 | COMPLETED; health `UP`, UI true, local verification true |
| Final state | API query | Service and `CLOUDEON_SERVER` `STARTED`; `/actuator/health` reports `UP`, H2 database `UP` |

`/var/lib/ambari-cloudeon/db` remains on the server host across stop/start. The
H2 schema was initialized on first start and the service came back with the
existing database after the restart.

## Local macOS Access

The Ambari-managed Cloudeon server listens on `node1.ambari-cluster.local:7700`
inside the Ambari node container; that port is not published on the Docker
host. For local macOS access, a separate lab reverse proxy was started on the
host:

| Item | Value |
| --- | --- |
| Proxy container | `cloudeon-ambari-proxy` (`nginx:alpine`) on Docker network `ambari-cluster-net` |
| Proxy configuration | `/home/fireflyer/cloudeon-proxy/default.conf` |
| Proxy upstream | `http://ambari-cluster-node1:7700` |
| Published host port | `192.168.100.103:17700 -> container port 80` |
| Restart policy | `unless-stopped` |
| macOS URL | `http://192.168.100.103:17700/` |

Verified from macOS: `/actuator/health` returned HTTP 200 with `status=UP`, and
`/` returned HTTP 200 with `Content-Type: text/html`. This proxy is not part of
the Ambari management pack and does not change the Ambari service. The Ambari
quick link still uses the internal assigned host `node1.ambari-cluster.local:7700`.
The initial CloudEon administrator account is the upstream default; change it
after the first login.

## Failures Encountered And Resolved

| Version | Failure | Resolution |
| --- | --- | --- |
| 1.0.0.0 | INSTALL request 81 / task 252 failed while extracting the assembly: `Archive member leaves the pinned Cloudeon distribution`; the archive top-level prefix includes `cloudeon-assembly-v2.0.0-beta.2`. | Corrected the archive prefix, removed the failed service record, and published 1.0.0.1. |
| 1.0.0.1 | SERVICE_CHECK request 88 / task 255 failed with `ModuleNotFoundError: No module named 'dbus'` in the Ambari service-check interpreter. | Changed the local unit check to `/usr/bin/systemctl is-active`, then published 1.0.0.2. |

The final install used the install path that was already validated in 1.0.0.1;
1.0.0.2 differs in the service-check implementation. The final live service was
then checked through the 1.0.0.2 snapshot as listed above.

## Scope And Limitations

- Only Rocky Linux 8 x86_64 with systemd is selected for validation. This is a
  single-server lab topology, not HA or production certification.
- H2 was exercised. External MySQL mode was not exercised.
- CloudEon's Kubernetes cluster registration was not performed. The platform can
  start without a registered Kubernetes cluster; it is not claimed to manage a
  Kubernetes cluster yet. Registering the existing host-side `cloudeon-k8s`
  cluster is a separate post-install action.
- The browser UI was not clicked through. API/service-check and HTTP 200 for the
  embedded UI were verified; browser UI acceptance was not executed.
- Service removal/uninstall, engine-upgrade of the platform, port-conflict
  recovery and HA were not exercised in this final run.
- The upstream CloudEon administrator and H2 defaults remain upstream defaults.
  Change them after installation. The service disables the H2 web console at
  startup and protects the runtime document, but this is not a production
  hardening statement.

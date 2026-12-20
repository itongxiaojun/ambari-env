# HAI Platform 1.0.0 Management Pack — Implementation and Validation Record

Date: 2026-12-16 (Asia/Shanghai); updated 2026-12-17 (Asia/Shanghai)
Package source: `haiplatform` `1.0.0.4` (last host-built and Ambari-imported release: `1.0.0.3`)
Status: **DEPLOYMENT_IN_PROGRESS_BLOCKED** — target host `192.168.100.103` became unreachable during final image-storage validation. No live acceptance claim is made.

## Current state and live attempts (2026-12-17 04:09 CST)

This section supersedes the initial `1.0.0.0` static-only status recorded later in this file.

- **Host blocker.** The target host stopped answering ICMP, SSH and Nexus HTTP at about 2026-12-17 03:28 CST and was still down at 04:09 CST; the Cloudflare SSH route also failed. Ambari and the cluster were therefore not reachable for the final round. The host was healthy long enough earlier to import/enable packages, exercise several ADD_SERVICE attempts and recover Kubernetes; it has since been rebooted by others at least once (Kubernetes nodes were all `Ready` again at 02:57 CST using `/etc/kubernetes/admin-ip.conf`).
- **Current package code.** The local `mpacks/haiplatform` source is version `1.0.0.4`. It adds: fixed comma-separated multi-node training/Jupyter/manager node validation and Kubernetes Namespace/ClusterRoleBinding creation; a dedicated `ambari-haiplatform-containerd` service for the private Docker daemon; a containerd/Nexus capable `insecure_registries` configuration; and the Nexus mirror default `192.168.100.103:8083/opendeepinfra/hai-platform@sha256:cd68706d…`. Version `1.0.0.4` also switches the private Docker image store to the containerd `native` snapshotter with native unpacking after the `overlayfs` whiteout failure observed in nested overlayfs. Local package tests (18) pass; `1.0.0.4` has **not** yet been host-validated, built, imported or installed because the host is down. The latest host-validated build remains `1.0.0.3` (mpack SHA-256 `cd3d8c0fe44ab2e0a737a1a97e46afd823970c0e54857590da620d497931db4f`, bundle SHA-256 `84ae94fe2cb2a22b802c1a66a95daa6f516dd8bf55294b1338e55ca7a07e8922`, 14 declared files, 18 tests, deterministic double build).
- **Ambari package operations.** `haiplatform/1.0.0.0`, `1.0.0.1`, `1.0.0.2` and `1.0.0.3` were imported; each prior release was unbound/uninstalled when superseded. The current binding is `HAIPLATFORM/1.0` to `BIGTOP/3.3.0` from enabled release `haiplatform/1.0.0.3` (enable operation `c7b71f3c-1667-41c5-88a0-adcee338ba94`, effective snapshot `350963fa120c382de6b62f45ce200c7b53ad022b627daa7c27aabdac2f16dbe2`). Import `1.0.0.3` operation was `1973f3ad-4be3-4f51-9a7d-1ec665831073`.
- **Cluster service status.** The `HAIPLATFORM` service was deleted after the failed attempts and returned HTTP 404; no service is currently deployed. ADD_SERVICE requests `723` (`1.0.0.0`), `726` (`1.0.0.1`), `729` (`1.0.0.2`) and `736` (`1.0.0.3`) all failed before live acceptance. Their failure causes were, respectively: Docker archive extraction (`File exists` / directory handoff bug); Kubernetes control-plane unavailability during kube access validation; `ensure_directory` refusing the `/var/run` symlink for containerd state; and containerd overlayfs failing to convert the layer whiteout `usr/lib/python3/dist-packages/.wh.requests` while unpacking the HAI image. The later `1.0.0.4` code addresses these paths but has not been re-run.
- **Nexus image mirror.** The official HAI image was copied to Nexus Docker connector `192.168.100.103:8083/opendeepinfra/hai-platform:7589fb1`; an anonymous `skopeo inspect` verified digest `sha256:cd68706dd9718d432f2f27c38f01faf2b8d9623bd13b577af4bd4dfad84e102c`. The plugin default image reference was changed to that Nexus mirror. The raw `ambari-env/haiplatform/` plugin/program artifact publication is still pending; it requires the host to be reachable.
- **Kubernetes/Nexus prerequisites touched during attempts.** Node1/node3/node4 were given `/etc/containerd/certs.d/192.168.100.103:8083/hosts.toml` and `config_path = '/etc/containerd/certs.d'` so the Kubernetes runtime can pull HTTP images from Nexus. Node2's dedicated HAI containerd was configured to use `/run/ambari-haiplatform-containerd`; `/etc/kubernetes/admin-ip.conf` was created as the IP-based kubeconfig because the hostname-based kubeconfig did not resolve inside the HAI container. The host NFS export `/data/ambari-haiplatform` and node mounts were set up earlier, but after the host reboot the mounts and Kubernetes health must be rechecked before any further deployment.
- **Nexus Docker copy evidence.** The source copy completed with Skopeo and the target manifest was readable anonymously. The host source image was removed from the host Docker daemon after the copy to relieve disk pressure; the Nexus copy is the retained artifact.
- **Not executed.** Final `1.0.0.4` validation/build/import/enable; successful `ADD_SERVICE`, install, start, `SERVICE_CHECK`, `VERSION_CHECK`; multi-node HAI task submission; Nexus raw plugin publication; browser UI acceptance (the GUI was never used for this service).

## Historical initial validation (package `1.0.0.0`)

The remainder of this file records the earlier static-only state and is retained for traceability. It is not the current acceptance status.


## 1. Implemented files

- `mpacks/haiplatform/mpack.json`, `source.json`, `LICENSE`, `NOTICE`, `README.md`
- `mpacks/haiplatform/shared-files.json`
- `mpacks/haiplatform/extensions/HAIPLATFORM/1.0/metainfo.xml`
- `mpacks/haiplatform/extensions/HAIPLATFORM/1.0/services/HAIPLATFORM/metainfo.xml`
- `mpacks/haiplatform/extensions/HAIPLATFORM/1.0/services/HAIPLATFORM/configuration/haiplatform-env.xml`
- `mpacks/haiplatform/extensions/HAIPLATFORM/1.0/services/HAIPLATFORM/package/scripts/server.py`
- `mpacks/haiplatform/extensions/HAIPLATFORM/1.0/services/HAIPLATFORM/package/scripts/service_check.py`
- `mpacks/haiplatform/extensions/HAIPLATFORM/1.0/services/HAIPLATFORM/package/scripts/runtime.py`
- `mpacks/haiplatform/extensions/HAIPLATFORM/1.0/services/HAIPLATFORM/package/scripts/haiplatform_config.py`
- `mpacks/haiplatform/extensions/HAIPLATFORM/1.0/services/HAIPLATFORM/quicklinks/quicklinks.json`
- `mpacks/haiplatform/extensions/HAIPLATFORM/1.0/services/HAIPLATFORM/themes/theme.json`
- `tests/test_haiplatform.py`
- `release.json` entry `haiplatform` → `1.0.0.0`
- `docs/2026-12-16-haiplatform-mpack-prompt.md` (in repository `plugins/docs/`)

The shared runtime files are not vendored in the source package; `shared-files.json`
references them and the build tool injects them into the archive.

## 2. Pinned software inputs

| Input | Value |
| --- | --- |
| HAI Platform source commit | `7589fb175ff6858e6a9ba66837e2f8cff647ce51` (`HAI_VERSION=7589fb1`) |
| HAI Platform image | `registry.cn-hangzhou.aliyuncs.com/opendeepinfra/hai-platform@sha256:cd68706dd9718d432f2f27c38f01faf2b8d9623bd13b577af4bd4dfad84e102c` |
| License | LGPL-3.0-only; pack does not redistribute software |
| Docker static archive | `docker-29.7.2.tgz`, SHA-256 `803d433f226db4776e1768fd319fc6c6e4935a456acf84fcc0080818b854bc8f`, 85,700,518 bytes |
| Docker Compose plugin | `v2.40.3`, SHA-256 `dba9d98e1ba5bfe11d88c99b9bd32fc4a0624a30fafe68eea34d61a3e42fd372`, 76,593,282 bytes |
| Default external endpoints | `server_address` required; HTTP `28190`, Studio `28191`, PostgreSQL `35432`, Redis `36379` |
| Topology | one `HAIPLATFORM_SERVER`; Kubernetes + kubeconfig + shared filesystem are external prerequisites |

Note: registry tag `latest` is an older 2023 image (`HAI_VERSION=adfc9fd`); it was not selected. The package pins tag `7589fb1` by immutable digest.

## 3. Commands and results

Validation was run against a clean temporary copy of the local `plugins/ambari-mpacks`
snapshot on `fireflyer@192.168.100.103` at
`/home/fireflyer/work/haiplatform-verify`. A dedicated worktree was also created at
`/home/fireflyer/work/ambari-mpacks-worktrees/haiplatform` on branch
`agent/20261216-haiplatform` from `main`; the package, test and `release.json` entry were
copied there and the package validation/tests were re-run successfully. The worktree is
uncommitted and not merged into the main work area; existing worktrees and uncommitted
changes in `/home/fireflyer/work/ambari-mpacks` were not modified.

### Static validation

```text
$ ambari-mpack --json validate mpacks/haiplatform
{"files":14,"name":"haiplatform","schema_version":1,"validation":"STATIC","version":"1.0.0.0"}
```

### Package unit tests

```text
$ python3 -m unittest tests.test_haiplatform -v
Ran 17 tests in ...s
OK
```

Coverage in `tests/test_haiplatform.py`:

- metadata, release index, shared-file digests, environment/theme/quicklinks consistency;
- defaults, derived paths, node/group fallbacks, configuration validation and rejection;
- rendered `override.toml`, first-run `init.sql`, `docker-compose.yaml` and stable digest;
- secret placement/protection and no-secret observation error path;
- kubeconfig validation and copy/digest drift;
- Docker configuration/unit paths and pinned flags; receipt consistency;
- container port ownership, HTTP/API/DB probes, start marker and container inspection.

### Deterministic builds

```text
$ ambari-mpack --json build --packs haiplatform --repository . \
    --output /home/fireflyer/work/haiplatform-build1 --bundle mpackstore
```

Result:

| Artifact | SHA-256 |
| --- | --- |
| `haiplatform-1.0.0.0.tar.gz` | `61a44f7f7a1a34bd33d803897a905c7870422229170ed0a2aa541879cf87b52d` |
| `mpackstore.bundle.tar.gz` | `fc92243b6fe3f50ba09222c603c73ddfaf9cc9cdddf26a794d9935936509642f` |

A second build to `/home/fireflyer/work/haiplatform-build2` produced the same two
SHA-256 values. The mpack archive contains 22 members: the package files plus the
8 shared runtime files injected from `shared-files.json`.

### Python 3.6 syntax check

The four service scripts were copied into `ambari-cluster-node1` and compiled
with `/usr/libexec/platform-python -m py_compile` (Python 3.6.8) successfully.

### Full repository test suite

```text
$ python3 -m unittest discover -s tests -q
Ran 743 tests in 224.868s
OK (skipped=1)
```

Run on the clean temporary snapshot (`/home/fireflyer/work/haiplatform-verify`, with
macOS AppleDouble `._*` files removed). This includes the unrelated packages in the
snapshot; no package failures were observed in this clean run.

## 4. Not executed / remaining acceptance work

- Ambari Management Pack import (`IMPORT` registers definitions only).
- `enable`/`bind` to `ambari-cluster` and querying `/api/v1/mpack_services`.
- Adding `HAIPLATFORM` to `ambari-cluster` with `ADD_SERVICE` (requires explicit user authorization and explicit configuration values, including the four PASSWORD properties).
- Real Docker pull/build of the HAI image on the target host, private Docker daemon startup, compose start, Studio/API login, HAI task submission, and all positive/negative lifecycle checks.
- Docker/Kubernetes/共享文件系统健康前置核对: the ambient cluster's `K8S` service and `coredns` state must be checked before deployment; `kubeconfig_path` and `shared_fs_root` must be supplied and validated.
- Browser UI acceptance and Nexus publication.

Do not treat static validation or unit tests as proof that the package is deployable in the current Ambari cluster; the package remains pending live acceptance.

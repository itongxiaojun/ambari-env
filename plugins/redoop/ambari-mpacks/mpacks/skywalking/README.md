# Apache SkyWalking Ambari Management Pack

Apache SkyWalking 11.1.0 OAP and Horizon UI 1.1.0 components for Apache Ambari
on `BIGTOP/3.3.0` clusters, packaged as `skywalking` 1.1.0.1.

- Extension: `SKYWALKING/1.0`
- Service: `SKYWALKING`
- Components:
  - `SKYWALKING_SERVER` (OAP, MASTER, cardinality 1)
  - `SKYWALKING_UI` (Horizon UI, MASTER, cardinality 1)
- OAP software: Apache SkyWalking 11.1.0, Apache-2.0
- UI software: Apache SkyWalking Horizon UI 1.1.0, Apache-2.0
- Node runtime for the UI: Node.js 24.24.0 LTS, MIT, pinned linux-x64 archive
- Platform: Rocky Linux 8 x86_64, systemd
- JDK for OAP: 11, 17, 21 or 25 (JDK 17 is preferred and declared as the package dependency)

## What It Manages

### OAP (`SKYWALKING_SERVER`)

The official `apache-skywalking-apm-11.1.0-bin.tar.gz` distribution, pinned by
SHA-512 in `source.json`, is installed under
`/opt/ambari-mpacks/skywalking/11.1.0`. Runtime metadata is under
`/etc/skywalking/ambari`; working data is `/var/lib/skywalking`, logs are
`/var/log/skywalking`, and the process runs as `ambari-skywalking-oap.service`.

The listener, storage endpoint, credentials, paths and JVM sizing are Basic
Settings (`skywalking-env`). Extra `SW_*` environment variables
(`skywalking-oap-env`) and extra JVM options (`skywalking-jvm`) are native
content editors.

SkyWalking 11.1.0 has no embedded H2/JDBC storage. This pack configures the
`elasticsearch` storage provider and expects an existing Elasticsearch or
OpenSearch service. For HTTPS storage, set `storage_truststore_path` to a JKS
under `/etc/skywalking/ambari` and set its password; the password is written
only to the protected `es-secrets.properties` file.

### Horizon UI (`SKYWALKING_UI`)

The OAP binary distribution no longer contains a UI. In the 1.1.0 series Horizon
UI is a separate component in the same service, with its own process and systemd
unit:

- Installed and verified from the official
  `apache-skywalking-horizon-ui-1.1.0-bin.tar.gz` archive under
  `/opt/ambari-mpacks/skywalking-ui/1.1.0`.
- Node.js 24.24.0 LTS is installed from its pinned official linux-x64 archive
  under `/opt/ambari-mpacks/nodejs/24.24.0`. No `npm install` or `pnpm install`
  runs; the UI archive's bundled `node_modules` is used as released.
- Horizon UI runs as `ambari-skywalking-ui.service` with `WorkingDirectory`
  equal to the extracted UI home and `HORIZON_CONFIG` pointing at
  `/etc/skywalking-ui/horizon.yaml`.
- Default listener is `0.0.0.0:8081`. The lab node1 currently uses 8081 for the
  Pinpoint collector; choose a free `ui_port` (for example 18082) before
  deploying the UI on node1.
- OAP URLs default to
  `http://<SKYWALKING_SERVER host>:<rest_port>` for query and
  `http://<SKYWALKING_SERVER host>:17128` for admin. `ui_oap_query_url` and
  `ui_oap_admin_url` override those base URLs.
- The UI has no default account. It requires a local administrator and an
  Argon2id password hash generated from the installed Horizon UI `argon2`
  module. Only the hash is stored; never enter a plaintext password in
  `ui_admin_password_hash`. The installation guide in the repository and the
  Nexus `INSTALL.md` contain the generation command.
- `ui_templates_mode` is `live` by default and uses OAP 11.1.0's admin
  `/ui-management/templates` API. Set it to `readonly` to render only bundled
  templates without writing to OAP storage.

| Property | Default | Meaning |
| --- | --- | --- |
| `ui_port` | `8081` | UI listener port; must not collide with `rest_port`, `grpc_port`, OAP admin `17128`/`17129` |
| `ui_oap_query_url` | empty | OAP query base URL override; empty derives `http://<server host>:<rest_port>` |
| `ui_oap_admin_url` | empty | OAP admin base URL override; empty derives `http://<server host>:17128` |
| `ui_admin_username` | `admin` | Local Horizon UI administrator username |
| `ui_admin_password_hash` | empty | Required Argon2id password hash (type PASSWORD); no plaintext password is stored |
| `ui_templates_mode` | `live` | `live` uses OAP's `ui-management` template API; `readonly` uses bundled templates only |
| `ui_session_ttl_minutes` | `60` | BFF session lifetime, 1-10080 minutes |
| `ui_cookie_secure` | `false` | Set true when served behind HTTPS |
| `ui_source_url` | empty | Optional HTTPS mirror of the pinned Horizon UI archive |
| `ui_node_source_url` | empty | Optional HTTPS mirror of the pinned Node.js archive |

The official Horizon UI 1.1.0 archive contains one dangling pnpm workspace
symlink, `node_modules/.pnpm/node_modules/@skywalking-horizon-ui/bff ->
../../../../../apps/bff`, whose target is not in the distribution. The package
verifies the official SHA-512 and skips exactly that member during extraction;
every other archive member and escaping link remains rejected. This exception is
The official Horizon UI 1.1.0 archive contains one dangling pnpm workspace
symlink, `node_modules/.pnpm/node_modules/@skywalking-horizon-ui/bff ->
../../../../../apps/bff`, whose target is not in the distribution. The package
verifies the official SHA-512 and skips exactly that member during extraction;
every other archive member and escaping link remains rejected. This exception is
recorded in `source.json`.

`1.1.0.1` corrects the UI service/version check path after live mode has seeded
the OAP template store. OAP `/ui-management/templates` returned 420 bundled
templates (about 1.52 MB) in the lab, which exceeded the 1 MiB cap used for
small health probes. `1.1.0.0` therefore failed the post-start UI service check
(and would fail a later UI start/restart) even though the UI itself served
`/api/health` and authenticated logins. `1.1.0.1` applies that cap only to small
probes and lets the admin-template probe read the full response.

## Quick Links

The current package replaces the previous OAP health link with an Ambari Quick
Link named **SkyWalking UI** for component `SKYWALKING_UI`, URL `/`, and port
property `skywalking-env/ui_port` (default 8081). OAP `/healthcheck` remains
the internal service-check and startup probe.

HAProxy with `ambari_source=local` discovers this link from the active
definition snapshot. The SkyWalking route group stays one group, so adding the
UI does not by itself create an additional portal port. The deployment must
refresh HAProxy, and the Quick Link is only resolvable after the UI component
is installed and assigned. No HAProxy refresh is part of this development phase.

## Topology And Limits

- One OAP host and one UI host; the UI component requires the OAP component.
  They may be co-located or on separate cluster hosts.
- One OAP server, no OAP HA or cluster mode (`SW_CLUSTER=standalone`).
- One Elasticsearch endpoint, not a multi-node list.
- No TLS, authentication or authorization on OAP endpoints.
- No agents are installed by this package.
- The UI is a single instance. Its local login sessions are stored in the BFF
  process; multi-UI-instance session sharing, UI HA, LDAP, SSO, AI assistant,
  MCP management, login audit and debug wire log are not configured by this
  component.
- The service check runs on assigned component hosts. On the OAP host it
  verifies the local OAP unit, applied-configuration marker, health and gRPC
  port; on the UI host it verifies the local UI Node/UI receipts, generated
  configuration, marker, unit and `/api/health`. Both paths also verify the OAP
  endpoints configured for the UI.
- The UI archive expands to roughly 244 MB and the Node archive installs about
  208 MB; reserve adequate disk for `/opt/ambari-mpacks`, `/var/cache/ambari-mpacks`
  and service logs.

## Build And Validate

From this repository:

```sh
ambari-mpack --json validate mpacks/skywalking
python3 -m unittest tests.test_skywalking -v
ambari-mpack --json build --packs skywalking --repository . --output dist --bundle mpackstore
```

Importing the pack only registers the definitions. Enabling, binding, adding the
service, adding the new `SKYWALKING_UI` component to an existing service and
refreshing HAProxy are separate operations. See the repository README for the
import and `ADD_SERVICE` workflow.

## Acceptance Status

`1.0.0.0` was imported, deployed and accepted on `ambari-cluster` node1;
`1.0.0.1` added the OAP health Quick Link. The 1.1.0 series adds the separately
managed Horizon UI component, and `1.1.0.0` provided the first live-template
deployment. `1.1.0.1` is the corrective package for the live OAP admin-template
response size. Static validation, 25 package tests, the repository regression,
the deterministic build and the cluster deployment acceptance for `1.1.0.1` are
recorded in the repository `docs/` directory.

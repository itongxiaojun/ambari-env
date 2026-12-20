# HAProxy service for Apache Ambari REDOOP/9.2.0

This management pack adds an `HAPROXY` service to Ambari clusters running the
`REDOOP/9.2.0` stack on Rocky Linux 8 x86_64. It installs HAProxy 3.4.9 from
the pinned official source archive, manages it with systemd, can generate
reverse-proxy routes for any Ambari service that publishes Quick Links, and can
serve a unified service portal that embeds those routes with
[Wujie](https://github.com/Tencent/wujie), a plain iframe, or a new browser tab.

- HAProxy: 3.4.9, GPL-2.0 with the OpenSSL exception (some header files are
  LGPL-2.1). The source archive is downloaded at install time and verified
  against a pinned SHA-256/SHA-512; no binary is bundled.
- Wujie: 2.1.1, MIT. The browser bundle is vendored under
  `package/scripts/portal/vendor/wujie.iife.js` together with its license. It is
  built once from the pinned npm package with esbuild 0.25.0; the runtime never
  downloads code.
- This package is Apache-2.0 licensed; see `LICENSE` and `NOTICE`.

## What gets installed

| Item | Path |
| --- | --- |
| Binary | `/opt/ambari-haproxy/sbin/haproxy` |
| Build receipt | `/opt/ambari-haproxy/receipt.json` |
| Source/build tree | `/opt/ambari-mpacks/haproxy/3.4.9` |
| Managed configuration | `/etc/ambari-haproxy/{haproxy.cfg,proxy-generated.cfg,ambari-managed.cfg}` |
| Internal manifest | `/etc/ambari-haproxy/proxy-manifest.json` |
| Public portal manifest | `/etc/ambari-haproxy/portal.json` |
| Portal assets | `/etc/ambari-haproxy/portal/` |
| Portal static helper | `/etc/ambari-haproxy/portal_server.py` |
| Data, logs, runtime | `/var/lib/ambari-haproxy`, `/var/log/ambari-haproxy`, `/run/ambari-haproxy` |
| Units | `ambari-haproxy.service`, `ambari-haproxy-portal.service` |

The system user and group `haproxy` are created by the Ambari install action.
HAProxy runs as `root` so it can bind privileged ports if you configure them,
and its workers drop to `user haproxy` / `group haproxy` from `haproxy.cfg`.

## Configuration

`haproxy-conf/content` is the complete native `haproxy.cfg`. Keep the
placeholders `{{maxconn}}`, `{{nbthread}}`, `{{runtime_socket}}` and
`{{log_level}}`, and keep a `global` section with:

```haproxy
stats socket {{runtime_socket}} mode 660 level admin
user haproxy
group haproxy
```

Ambari appends two files: `proxy-generated.cfg` (generated routes and the portal
backend) and `ambari-managed.cfg` (the health listener on `management_port`,
and the optional statistics page). A saved configuration is not active until
the service starts or reloads; the service check compares the running
configuration digest with the saved one and reports `CONFIG_NOT_APPLIED` when
they differ.

| Configuration file | Purpose |
| --- | --- |
| `haproxy-env` | management/stats ports, runtime socket, `maxconn`, `nbthread`, log level, source mirror |
| `haproxy-conf` | complete native `haproxy.cfg` with placeholders |
| `haproxy-proxy` | Quick Links proxy generation (off by default) |
| `haproxy-portal` | portal page and embedding (off by default) |
| `haproxy-links` | manual link catalog/overrides (`extra`, `overrides`, `exclude`) |

The Ambari theme puts every configuration property on a tab; widget type
definitions live at `configuration.widgets` (not
`configuration.placement.widgets`). If they are placed under `placement`,
Ambari's latest UI shows `Unsupported Theme widget type: (missing)` and moves
the property back to Advanced configurations.

## Statistics page

HAProxy's native statistics page is controlled by `haproxy-env`:

- `enable_stats=true` adds a dedicated listener on `stats_port` (default 8404)
  with `stats uri /__ambari/stats`, a 10-second refresh, and HTTP Basic
  authentication. `stats_username` and `stats_password` are required; the
  password is an Ambari PASSWORD property and is redacted in configuration
  digests.
- The HAProxy service Quick Links also expose `HAProxy Stats` at
  `http://${haproxy-proxy/public_host}:${haproxy-env/stats_port}/__ambari/stats`
  for IP-mode deployments. The link is not handed to the proxy generator, so
  it does not add a service group to the portal.
- The statistics listener is separate from the Ambari health listener on
  `management_port` (default 8405). Use the Ambari health listener for
  automation and the statistics page for operator traffic.
- To reach the page from a LAN client, publish `stats_port` on the host (the
  current deployment forwards 8404 via host nginx). The page is protected by
  HAProxy Basic auth; keep the password out of command lines and logs.

## Proxy generation (Quick Links)

Set `haproxy-proxy/enabled=true` and choose a mode:

- `vhost` (default): one public listener (`public_port`) routes by `Host`.
  Each component group becomes `<service>-<component>.<base_domain>`.
- `port`: one listener per component group, starting at `port_base`; requires
  `public_host` for URL generation.

The generator reads Ambari Quick Links and resolves scheme, host and port with
the same rules the Ambari UI uses:

- `HTTP_ONLY` / `HTTPS_ONLY`, link/service `checks`, or the global
  `hdfs-site/dfs.http.policy` fallback;
- the `${scheme}_property` value in its site, a `regex` capture, and the
  `${scheme}_default_port` fallback (including empty captures, e.g. Ranger's
  `(\d*)+`);
- **hosts always come from the component topology**, never from the address
  property. In HA clusters `dfs.namenode.http-address` and
  `yarn.resourcemanager.webapp.address` contain `localhost`; using them would
  produce unreachable backends.

Default filtering drops diagnostic links (`/jmx`, `/logs`, `/stacks`, `/dump`,
`/conf`, `/zk.jsp`) and keeps the primary UI path. Enable
`include_diagnostics` to add their routes; the portal's primary link still
ignores diagnostics when choosing the UI path (for example HBase uses
`/master-status` rather than `/jmx`). Use `haproxy-links.include`/`overrides` to
change inclusion.
Duplicate links (for example the two ZooKeeper AdminServer entries) are merged
into one group.

### Component endpoint overrides

Backend hosts normally come from the Ambari component topology and backend
ports from the Quick Link port specification. When a component update moves its
service to a new host/IP or port that those sources do not reflect, add a
`component_endpoints` entry to `haproxy-links` and run
`REFRESH_PROXY_CONFIG` (or save/apply the HAProxy configuration). The override
applies to every Quick Link of that service/component, so the generated route
no longer depends on the old Ambari Quick Link endpoint:

```json
{
  "component_endpoints": [
    {"service": "SKYWALKING", "component": "SKYWALKING_UI",
     "host": "192.168.100.104", "port": 18082}
  ]
}
```

Each entry requires `service` and `component` and at least one of:

- `host` (IPv4 or DNS name) or `hosts` (non-empty list for an HA component);
  `host` and `hosts` are mutually exclusive;
- `port` (1-65535); a component-level `port` also lets a Quick Link without a
  port specification be proxied;
- `scheme` (`http` or `https`).

Entries are exact service/component matches. Component-level values take
precedence over discovered topology/Quick Link values, while a per-link
`overrides` entry still wins for its specific link. `extra` links have their
own explicit endpoint and are not changed by `component_endpoints`. The
override is persisted in Ambari configuration; it does not automatically watch
for later endpoint changes, so update it and refresh whenever a component moves.
This is the supported way to keep the portal from returning 503 after a
component's IP or port changes outside the Ambari Quick Link data.

HDFS NameNode and YARN ResourceManager get built-in active/standby health
checks. Other groups use the primary link's path for the active health check
unless a `health_check` override is provided; this keeps API-style services
whose root path is 404 healthy (for example etcd `/health` and TiDB `/status`).
The HiveServer2 UI is an exception because its own root returns HTTP 500 and is
therefore marked down; fix the Hive service or override its health check if
needed.

- HDFS: `GET /jmx?qry=Hadoop:service=NameNode,name=NameNodeStatus`, expects
  `"State" : "active"`;
- YARN: `GET /ws/v1/cluster/info` with `Accept: application/json`, expects
  `"haState":"ACTIVE"`.

Status codes alone are not enough: standby NameNodes and ResourceManagers
return the same 200/302/307 responses as the active ones.

In vhost mode, absolute `Location` redirects that point at cluster hostnames
are rewritten to the public vhost. This is required because the UIs emit
redirects such as `http://node1.ambari-cluster.local:50070/index.html`.

### IP-only access (no DNS)

`vhost` mode routes by host name and therefore needs DNS or host-resolver
entries for `<service>-<component>.<base_domain>` and `portal.<base_domain>`.
When only an IP address should be used, select `mode=port`:

- set `public_host=192.168.100.103`, `public_port=18080`, `port_base=18100`
  (the eight groups then use 18100–18107);
- set `portal_host=192.168.100.103`, `portal_port=18080`,
  `portal_origin=http://192.168.100.103:18080`;
- publish the portal port and every service port from the host to the HAProxy
  host (inside this lab container, publish 18080 and 18100–18107);
- the portal manifest then advertises only `http://192.168.100.103:<port>/...`
  URLs, Quick Links resolves to `http://192.168.100.103:18080/`, and absolute
  redirects are rewritten to the same IP/port.

No `base_domain` or `portal_vhost` is used in this mode. Service UIs that use
absolute internal redirects still work because the Location header is rewritten
to the group's public IP and port.

Sources:

- `local` (default when no API credentials are configured): reads the Ambari
  agent stack cache, including the parent-stack inheritance chain
  (`REDOOP/9.2.0` extends `3.2.0`), plus `cluster_cache/topology.json`. It also
  reads bound **extension** quicklinks from the Ambari server's effective
  definition snapshot (`/var/lib/ambari-server/mpack-store/snapshots/<snapshot>`)
  when the service runs on the Ambari server host; the snapshot id comes from
  the task's `mpack_definition_snapshot`. The REDOOP 9.2.0 `MAPREDUCE2` alias
  (`YARN/quicklinks-mapred`) is handled as well.
- `api`: reads the stack quicklinks API and cluster components with Ambari
  credentials (`ambari_url`, `ambari_user`, `ambari_password`). Use this when
  the HAProxy host cannot read the Ambari server snapshot, or when custom
  services change quickly. This Ambari fork only grants cluster read access to
  administrator accounts, so choose the account accordingly.

`REFRESH_PROXY_CONFIG` regenerates routes and reloads HAProxy without a restart.
Configure/start also regenerate when the corresponding refresh flag is enabled.
A failed `haproxy -c` or reload keeps the previous files and the running process.

## Service portal and embedding

Set `haproxy-portal/enabled=true`. The portal is served on
`portal.<base_domain>` (vhost mode, same public port) or `portal_port` (port
mode). `portal_origin` is derived or set explicitly and is the only origin
allowed by the generated CORS rules.

The Ambari service page publishes a **HAProxy Service Portal** Quick Link. It is
defined in `quicklinks/quicklinks.json` and resolves the URL from
`${haproxy-portal/portal_origin}`. Set `haproxy-portal/portal_origin` explicitly
when the portal is enabled (for example
`http://portal.proxy.example.com:18080`) so the Quick Link is deterministic; the
runtime can still derive the origin when this property is empty, but the Quick
Link would then have no base URL to show.

Each group is advertised with an embed mode: `wujie`, `iframe` or `tab`. Set
`default_embed=tab` and override individual links in `haproxy-links`:

```json
{
  "extra": [],
  "overrides": [
    {"service": "HDFS", "link": "namenode_ui", "embed": "wujie", "embed_verified": true},
    {"service": "HBASE", "link": "hbase_master_ui", "embed": "iframe", "embed_verified": true}
  ],
  "exclude": []
}
```

`iframe` is only honored when `allow_iframe_fallback=true` and the group id is
in `iframing_allowlist` (use `*` to allow every group); otherwise the portal
falls back to `tab`. Setting `default_embed=iframe` with
`allow_iframe_fallback=true` and `iframing_allowlist=*` makes every proxied UI
use the iframe mode; X-Frame-Options is then removed and `frame-ancestors` is
appended for every service frontend. For allowed
iframes HAProxy removes `X-Frame-Options` and appends
`Content-Security-Policy: frame-ancestors <portal_origin>` on those hosts only.

Wujie needs CORS and a portal origin. When a group is marked `wujie`, HAProxy
adds CORS headers only for the exact portal origin, with credentials allowed
and an `OPTIONS` preflight. The values are captured during the request phase
because request headers are not reliably available in `http-after-response`.

### Known limits of embedding existing Ambari UIs

The UIs are ordinary server-rendered/legacy web apps, not micro-frontends.
Compatibility varies and must be verified in a browser:

| UI | Wujie | iframe | tab | Notes |
| --- | --- | --- | --- | --- |
| HDFS NameNode | verified | — | yes | Wujie renders the dashboard; relies on CORS + portal origin |
| HBase Master | not verified | verified | yes | iframe loads `/master-status` |
| Ranger Admin | not verified | verified (login page) | yes | session/XHR behavior inside Wujie is not verified |
| YARN ResourceManager | no | not verified | yes | Wujie hits `appsTableData is not defined` (global defined inside a wrapped script closure) |
| HiveServer2 UI | — | — | yes | the service's own UI currently returns HTTP 500 in this lab |
| ZooKeeper Admin | — | — | yes | — |

The portal always offers “Open in new tab”. Wujie failures show the error and a
new-tab link instead of a blank frame.

### Why a loopback static server

HAProxy's `http-request return ... file` is limited to its 16 KB buffer and the
Wujie bundle is about 100 KB. Portal assets are therefore served by a tiny
Python helper bound to `127.0.0.1:<portal_backend_port>` (default 18090) and
exposed only through HAProxy. It serves a fixed allowlist of files and the
manifest, with correct content types.

## Operations

- Install: downloads, verifies and builds from source (about one minute on the
  lab hosts). Reinstall with the same receipt and binary digest is a no-op.
- Start: regenerates when `refresh_on_start=true`, writes units, starts the
  portal helper when enabled, starts HAProxy, and waits until the health
  endpoint reports the expected configuration and proxy manifest digests.
- Reload: `systemctl reload` sends `SIGUSR2` to the HAProxy master; the master
  re-executes and forks new workers without dropping listeners. A running
  portal helper is restarted only when its unit or source changes.
- Stop: stops HAProxy and the portal helper; configuration and manifests are
  kept for the next start.
- `VERSION_CHECK` reports the binary version; `REFRESH_PROXY_CONFIG` regenerates
  routes and reloads.
- Service check: `GET /__ambari/health` on every assigned host, compares
  `config_sha256`, `proxy_manifest_sha256` and the advertised link count,
  verifies local listeners by TCP connect, and loads the portal page and public
  manifest through HAProxy when the portal is enabled.

## Security notes

- The portal is not authenticated. It lists the public URLs of proxied UIs;
  each UI keeps its own authentication. Restrict network access or add an
  authenticating reverse proxy if the portal must be shared more widely.
- Wujie runs sub-application sandbox scripts with the portal origin's browser
  privileges. Embed only trusted internal services; do not store tokens or
  credentials in the portal page.
- CORS is limited to the exact portal origin. Never configure
  `Access-Control-Allow-Origin: *` together with credentials.
- Removing `X-Frame-Options` weakens clickjacking protection for the allowlisted
  hosts; `frame-ancestors` limits framing to the portal origin.
- The portal backend helper listens on loopback only.
- The Ambari API source requires read-only credentials. The password is an
  Ambari PASSWORD property and is never written to manifests, generated
  configuration, logs or the portal page.

## External access

The service listens inside the Ambari host container. As with other services in
this environment, LAN clients cannot reach container IPs directly. To expose
`public_port` or `portal_port` outside the host, a host-side port publish/DNAT
(or an existing host reverse proxy) is required; that host change is outside
this management pack and needs separate approval. Without it, verification is
limited to the host and container network.

## Troubleshooting

- `haproxy -c` errors are returned with the offending line; passwords in
  `stats auth`/`userlist` lines are redacted.
- `CONFIG_NOT_APPLIED` means the saved configuration differs from the running
  digest; restart or `REFRESH_PROXY_CONFIG`.
- A proxied page returns HTTP 503 after a component update because HAProxy still
  targets the old endpoint: set the component's new IP/port in
  `haproxy-links/component_endpoints` and run `REFRESH_PROXY_CONFIG`.
- `PROXY_MANIFEST_MISMATCH` means the generated routes/portal changed but the
  process still serves the previous set.
- `PROXY_LINK_COUNT_MISMATCH` usually means the Ambari topology or Quick Links
  changed; refresh and re-check.
- `PORTAL_UNAVAILABLE` means the portal page or manifest could not be loaded
  through HAProxy; inspect `ambari-haproxy-portal.service` and
  `ss -ltn | grep <portal_backend_port>`.
- If the portal shows “Wujie runtime is not available”, the vendored bundle is
  missing or blocked; use “Open in new tab”.

## Files

- `mpack.json`, `source.json`, `shared-files.json`
- `extensions/HAPROXY/1.0/metainfo.xml`
- `extensions/HAPROXY/1.0/services/HAPROXY/{metainfo.xml,configuration,themes}`
- `extensions/HAPROXY/1.0/services/HAPROXY/package/scripts/` — lifecycle,
  observer, proxy generator, portal helper and vendored Wujie assets
- `tests/test_haproxy.py` in the repository root

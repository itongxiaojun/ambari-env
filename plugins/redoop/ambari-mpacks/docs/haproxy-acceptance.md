# HAProxy 3.4.9 BIGTOP service extension — acceptance record

Date: 2026-12-15 (Asia/Shanghai)
Environment: Apache Ambari 3.1.0 (fork), BIGTOP/3.3.0, Rocky Linux 8.10 x86_64,
cluster `ambari-cluster` (id 2), hosts `node1`–`node4`. Ambari server and the
HAProxy service host are both `node1` (container `ambari-cluster-node1`,
`192.168.48.3`); the Ambari API is published on the host at
`http://192.168.100.103:28080`.

> **2026-12-19 update (1.0.0.10):** `haproxy-links/component_endpoints` adds
> component-level endpoint overrides. The package was built from a staged copy
> based on `haproxy@89ccb2d` and deployed with UPDATE plan
> `bbaee5cb-dd4c-48fc-8532-7eb6e24dd99d` / operation
> `2f553ca0-9fac-47f9-91a7-7c41975cf14c` (generation 301, effective snapshot
> `afcebe19f71e9c282dfc80c83abd4de98a212af4a03ac8eb6667751a0514b7f5`).
> Section 6.15 records the endpoint-change test and final service check. The
> 1.0.0.9 summary below remains the previous accepted baseline.

Final deployed package for the 1.0.0.9 baseline: **1.0.0.9** (2026-12-15, IP-only port mode, all Ambari
Quick Link components, unified iframe portal, HAProxy statistics page and fixed
Ambari configuration widgets; sections 1–6.5 record the 1.0.0.1 acceptance run,
section 6.6 the Quick Links updates, section 6.7 the IP-only switch, section 6.8
the iframe switch, section 6.9 the manual DBX route, section 6.10 the
all-component auto-discovery, section 6.11 the stats page/theme fix, section
6.12 the 2026-12-16 StreamPark addition, section 6.13 the SeaTunnel addition,
and section 6.14 the 2026-12-17 Trino UI addition). Section 6.14 records the
Trino-only integration at 27 links and 18100–18126. The later live state
(2026-12-17 20:00) has **28 links** and ports **18100–18127**: a separate
Presto service at 18114 shifted Trino to 18123. The Trino lifecycle re-add
refresh request **957** / task **2199** and HAProxy SERVICE_CHECK request
**958** / task **2200** confirmed the 28-link state. The live HAProxy config
version was 23 and the package remained 1.0.0.9. See
[trino-acceptance.md](trino-acceptance.md) section 10. This record
distinguishes static
validation, unit tests, source build, `haproxy -c`, systemd runtime, browser
acceptance, Ambari cluster acceptance, and the final Quick Link
deployment. Items that were not verified are listed as such at the end.

## 1. Static validation and unit tests

- Final `ambari-mpack --json validate mpacks/haproxy` →
  `{"files":25,"name":"haproxy","schema_version":1,"validation":"STATIC","version":"1.0.0.9"}`.
  The final package archive contains 33 files (including the nine shared
  helper modules).
- Repository test `tests/test_haproxy.py`: 28 tests, all passing on the
  development host and on the target host (Python 3.10 runner; the service
  runtime itself is Python 3.6 compatible). The full repository suite ran 128
  tests with 1 skipped, all passing.
- Coverage: scheme/port resolution rules, HA `localhost` address handling,
  Ranger empty regex capture fallback, default diagnostic filtering, duplicate
  group merging, built-in HDFS/YARN active-state checks, public manifest
  sanitization, CORS origin/credential rules, iframe allowlist and XFO/CSP
  emission, primary path selection, port allocation, overrides, unknown
  template skipping, deterministic digest sensitivity, config password
  masking, unsafe environment values, user config placeholder validation,
  bind parsing, vendored Wujie bundle checks.
- No `capture_output`, `text=`, walrus, or other Python 3.7+ syntax is used in
  the runtime scripts; the build and observer ran under Python 3.6.8.
- 2026-12-19 (`1.0.0.10`): static validation reports **27 files** and
  `tests/test_haproxy.py` passes **33 tests** (five new component-endpoint
  tests) on the target host's Python 3.10.12. The new endpoint path was also
  exercised by the live Ambari refresh and service tasks.

## 2. Source build

- Source: HAProxy 3.4.9 official archive, pinned SHA-256
  `896c55b6029ec2a841617e92a327a335f36a8968e7d51a47eada159673c2f320` and SHA-512
  `40f626ebd1e24ca869612b01adee57b70c4f9d71352607034d2f7c3a634d19d416ed29b51ba3bbb8a93328c1fe8d9ee188d711925e163e1b99f209ac0ff18264`.
- Built in `node1` with
  `TARGET=linux-glibc USE_OPENSSL=1 USE_PCRE2=1 USE_ZLIB=1 USE_SYSTEMD=1`.
- `haproxy -vv` reported `HAProxy version 3.4.9-ab5581f`; installed binary SHA-256
  `530c885973310bcdf08d206eb9133a341457fcc8f571c9def5829d5032c185ba`.
- Re-running install with the same receipt and binary digest returned
  `{"cached": true}` (no rebuild).

## 3. Generated configuration

`haproxy -c -f haproxy.cfg -f proxy-generated.cfg -f ambari-managed.cfg`
succeeded on the real binary. The live BIGTOP stack resolved 17 services and 42
Quick Links into 8 component groups:

| Group | Service | Public port (vhost target) | Embed |
| --- | --- | --- | --- |
| `hdfs-namenode` | HDFS | 50070 | Wujie |
| `yarn-resourcemanager` | YARN | 8088 | tab |
| `hive-hive-server` | HIVE | 10002 | tab |
| `hbase-hbase-master` | HBASE | 16010 | iframe |
| `ranger-ranger-admin` | RANGER | 6080 | iframe |
| `zookeeper-zookeeper-server` | ZOOKEEPER | 8180 | tab |
| `victoriametrics-victoriametrics-server` | VICTORIAMETRICS | 8428 | tab |
| `victoriametrics-vmagent` | VICTORIAMETRICS | 8429 | tab |

- 30 links were intentionally skipped: diagnostic endpoints (`/jmx`, `/logs`,
  `/stacks`, `/imx`, `Thread Stacks`), links without a resolvable port
  (`NO_PORT`), non-HTTP templates (`${...}`), and services with no local
  Quick Links (custom mpacks such as ETCD, MILVUS, DORIS, ELASTICSEARCH, TIDB,
  CLOUDEON, ONLYOFFICE, RUSTFS, MINIO).
- HDFS/YARN HA: node1 is standby and node2 active. The generated health check
  excludes the standby, so each vhost only lists the active server. `GET /`
  through the vhost returned 302 with `Location` rewritten from
  `http://node2.ambari-cluster.local:50070/...` to the public vhost
  `http://hdfs-namenode.<base>:18080/...`.
- YARN `/` and Ranger `/` redirects were also rewritten to their public vhosts.

## 4. Runtime and portal hosting

- `ambari-haproxy.service`: `Type=notify`, `-Ws`, `ExecReload=/bin/kill -USR2
  $MAINPID`, `RuntimeDirectory=ambari-haproxy`. Start reported
  `active_state=active`, job result `done`.
- Health endpoint (management port 8405):
  `service=HAPROXY version=3.4.9 config_sha256=… proxy_manifest_sha256=… proxy_links=8`.
- Portal assets are served by `ambari-haproxy-portal.service`, a small
  loopback static helper (`127.0.0.1:18090`) because HAProxy's
  `http-request return file` buffer is limited to 16 KB and the Wujie bundle
  is ~100 KB. HAProxy proxies the portal vhost to that helper; the helper is
  not reachable from outside the host.
- Portal page (`http://portal.proxy.192.168.100.103.sslip.io:18080/` via a
  host-resolver mapping to 192.168.48.3) returned 200; `/__ambari/portal.json`
  and `/vendor/wujie.iife.js` returned 200.
- CORS verified with curl: `Origin: <portal_origin>` answers with
  `Access-Control-Allow-Origin: <portal_origin>` and
  `Access-Control-Allow-Credentials: true`; `OPTIONS` returns 204 and echoes
  `Access-Control-Request-Headers`; a foreign origin receives no ACAO.
- Negative: unknown vhost returns 404; Host without port returned 200 but Host
  with `:18080` was also covered after adding explicit `host:port` ACLs.

## 5. Browser acceptance (headless Chrome 3.4.9 via Playwright, host)

Chrome was launched with
`--host-resolver-rules=MAP *.proxy.192.168.100.103.sslip.io 192.168.48.3` so the
test could reach the container from the host. Portal origin:
`http://portal.proxy.192.168.100.103.sslip.io:18080`.

| UI | Mechanism | Result | Evidence |
| --- | --- | --- | --- |
| HDFS NameNode | Wujie | Pass: `wujie-app` created, shadow DOM rendered “Hadoop Administration” | [mode-hdfs.png](haproxy-acceptance/mode-hdfs.png) |
| HBase Master | iframe | Pass: frame loaded `/master-status` and rendered the HBase UI | [mode-hbase.png](haproxy-acceptance/mode-hbase.png) |
| Ranger Admin | iframe | Pass: frame loaded `/login.jsp`, rendered username/password/Sign In | [mode-ranger.png](haproxy-acceptance/mode-ranger.png) |
| YARN ResourceManager | tab | Pass: placeholder + “Open in a new tab” | [mode-yarn.png](haproxy-acceptance/mode-yarn.png) |



Screenshots captured during the final browser pass:

![HDFS NameNode in Wujie](haproxy-acceptance/mode-hdfs.png)

![HBase Master in an iframe](haproxy-acceptance/mode-hbase.png)

![Ranger login page in an iframe](haproxy-acceptance/mode-ranger.png)

![YARN configured for a new tab](haproxy-acceptance/mode-yarn.png)

Additional observations:

- HDFS/YARN `X-Frame-Options: SAMEORIGIN` remains for non-iframe groups;
  HBase/Ranger responses no longer carry XFO and instead have
  `Content-Security-Policy: frame-ancestors <portal_origin>`.
- Wujie was not used for YARN: it failed with `appsTableData is not defined`
  because the ResourceManager page defines a global inside a script closure.
- HBase/Ranger Wujie behavior was not accepted; Ranger login only proves the
  page renders inside an iframe, not that session/XHR/cookie flows survive
  Wujie.
- HiveServer2 UI returned HTTP 500 from the service itself; it is listed as a
  tab link but is not claimed as working.

### 5.1 Ambari service page Quick Links

The HAProxy service page now publishes a Quick Link. The definition is
`extensions/HAPROXY/1.0/services/HAPROXY/quicklinks/quicklinks.json`:

- label: `HAProxy Service Portal`;
- component: `HAPROXY_SERVER`;
- URL template: `${haproxy-portal/portal_origin}/` (resolved by the Ambari UI
  from the cluster configuration, not by HAProxy);
- the service `metainfo.xml` must also declare
  `<quickLinksConfigurations><quickLinksConfiguration><fileName>quicklinks.json</fileName><default>true</default></quickLinksConfiguration></quickLinksConfigurations>`.
  Without that declaration Ambari returns HTTP 200 with an empty `items` list
  even when the JSON file exists in the snapshot.

The final IP-only configuration (service config version 6, tag
`HAPROXY_IP_MODE_1`) sets `haproxy-portal/portal_origin` explicitly to
`http://192.168.100.103:18080`. `GET /api/v1/stacks/BIGTOP/versions/3.3.0/services/HAPROXY/quicklinks?QuickLinkInfo/default=true&fields=*`
returns HTTP 200 with the link, and the Ambari UI Summary page shows
“Quick Links → HAProxy Service Portal” with the resolved href
`http://192.168.100.103:18080/`
([screenshot](haproxy-acceptance/ambari-haproxy-quicklinks.png)). The link was
first shown with the sslip.io host name; after the user requested IP-only URLs
the portal/proxy were switched to port mode and the Quick Link resolved to the
IP address.

Host port 18080 is now published through the host nginx server block
`/etc/nginx/conf.d/ambari-haproxy-18080.conf` (see 6.7), so the link is
reachable from LAN clients; it is no longer only a visual link.

![Ambari HAPROXY Summary with the HAProxy Service Portal Quick Link](haproxy-acceptance/ambari-haproxy-quicklinks.png)

## 6. Ambari cluster acceptance

The service was enabled, added, installed, started, stopped and checked through
the Ambari API. Task/operation IDs below are from `ambari-cluster` (id 2).

### 6.1 Enable and add

- **Enable**: the service-catalog UI/CLI path (`POST mpack_service_plans`) was
  blocked for an extended period by this Ambari build's expensive
  `MpackSnapshots.materialize` / `forceFile` catalog build (it materializes and
  fsyncs every release composition). Because that path only produces an
  `ENABLE` mutation, the equivalent `ENABLE` mutation was submitted directly
  with the same value the service plan would produce:
  `release_ids=["haproxy/1.0.0.0"]`,
  `bindings=[HAPROXY 1.0 / BIGTOP 3.3.0]`, `activate=true`.
  Plan `80de409a-018f-4b11-8a7e-831acd8d24da`, operation
  `ed991634-a51f-4a04-8efa-5a583ab5acc7` → `SUCCEEDED`, generation 134.
  The catalog service id was computed from the source formula as
  `7b1396d55b883ec360cd6e2c674772505a607fb3737037a0bb5657dc24ad382c`.
- **Add service**: `POST /api/v1/clusters/ambari-cluster/services` with the
  AddService request (`provision_action=INSTALL_ONLY`,
  `HAPROXY_SERVER` on `node1.ambari-cluster.local`) → request **302**.
  Request 302 COMPLETED; task **511** `INSTALL` COMPLETED.
- Configuration saved by the AddService request: tag
  `ADD_SERVICE_1797330389758`; `haproxy-proxy/enabled=true`,
  `mode=vhost`, `base_domain=proxy.192.168.100.103.sslip.io`,
  `public_port=18080`, `ambari_source=local`; `haproxy-portal/enabled=true`,
  `default_embed=tab`, `allow_iframe_fallback=true`,
  `iframing_allowlist=hbase-hbase-master,ranger-ranger-admin`;
  `haproxy-links` overrides as described in section 5.
- The component was already `STARTED` after AddService (the install completed
  with the pre-existing manual runtime in this lab); a stop/start through
  Ambari was then performed to exercise the real lifecycle.

### 6.2 First service check failed, then version 1.0.0.1 fixed it

- Service check request **307**, task **514** FAILED with
  `configuration_error`: "The stack name and version are not available in this
  execution". `SERVICE_CHECK` task configuration omits `stack_name` /
  `stack_version`, which the local Quick Links discovery required.
- Fix: `_stack_values` falls back to
  `/var/lib/ambari-agent/cache/cluster_cache/metadata.json` (per-cluster
  `clusterLevelParams`) and prefers `BIGTOP/3.3.0`; cluster name falls back to
  the first key of `cluster_cache/configurations.json`.
- Package version bumped to **1.0.0.1**; archive
  `65466dc3156f5c1cbca0a7501da540d6db1affc9943874d41fb7fa39b1f86302`.
- Update path: HAPROXY was stopped first; archive uploaded (`mpack_uploads`
  HTTP 201); UPDATE plan required `maintenance=true` because the definitions
  were already in use (`MAINTENANCE_REQUIRED`, affected cluster
  `ambari-cluster`). Plan `c15d95de-d8a6-43a5-a6b4-9b74c57afc5a`, operation
  `e1ed604f-d969-44e8-90c6-a50e3af430d9` → `SUCCEEDED`, generation 136,
  effective snapshot `e00b04c492f9360334de5903ba2afdfc6eb221c24c38b0ed74305b001b586eb0`.

### 6.3 Final lifecycle evidence

| Step | Request / task | Result |
| --- | --- | --- |
| Add service (install) | 302 / task 511 | COMPLETED |
| Stop | 305 / task 512 | COMPLETED; units inactive; service INSTALLED |
| Start (pre-fix) | 306 / task 513 | COMPLETED |
| Service check (pre-fix) | 307 / task 514 | FAILED, `stack_name` issue above |
| Stop before update | 308 | COMPLETED |
| Update to 1.0.0.1 | operation `e1ed604f…` | SUCCEEDED |
| Start with 1.0.0.1 | 312 / task 520 | COMPLETED |
| Service check | 314 / task 525 | COMPLETED (APPLIED, snapshot `e00b04c4…`) |
| Stop (negative) | 315 | COMPLETED |
| Service check while stopped | 316 / task 527 | FAILED as expected: health unreachable on node1:8405 |
| Start | 317 / task 528 | COMPLETED |
| Service check | 318 / task 529 | COMPLETED |
| Save `haproxy-env/maxconn=4098` without restart | service config version 3 | saved |
| Service check | 319 / task 530 | FAILED as expected: `CONFIG_NOT_APPLIED` |
| Stop + start (apply 4098) | 321, 322 / tasks 531, 532 | COMPLETED |
| Service check | 323 / task 533 | COMPLETED |
| Save `maxconn=4096` without restart | service config version 4 | saved |
| Service check | 325 / task 539 | FAILED as expected: `CONFIG_NOT_APPLIED` |
| Stop + start (apply final) | 326, 327 | COMPLETED |
| Final service check | 328 / task 542 | COMPLETED, `APPLIED`, `config_sha256=1fd41cb6…`, `proxy_manifest_sha256=6406098a…`, `proxy_links=8`, `portal_checked=true`, listeners `[18080]` |

After the final restart the service and component were both `STARTED`; the
current service config version is 4 and `maxconn` is back to 4096. The final
service check ran the scripts from the newest snapshot (`e00b04c4…`), not the
original 1.0.0.0 snapshot. (The service was later updated to 1.0.0.2 and
1.0.0.3; see section 6.6.)

### 6.4 Browser acceptance after deployment

The same headless-Chrome checks from section 5 were repeated against the
Ambari-managed deployment: 8 links, HDFS Wujie shadow DOM (“Hadoop
Administration”), HBase iframe `/master-status`, Ranger iframe login page, YARN
tab. Screenshots were refreshed on the test host. The portal page and manifest
are served through HAProxy from the loopback helper; `portal_checked=true` is
part of the service check result.

### 6.5 Operational notes from deployment

- `PUT ServiceInfo/state=STOPPED` is not accepted by this Ambari build; stopping
  is expressed as state `INSTALLED` (service/component transitioned to
  `INSTALLED`). Starting uses `STARTED`.
- `SERVICE_CHECK` is requested with
  `{"RequestInfo":{"command":"HAPROXY_SERVICE_CHECK"},
    "Requests/resource_filters":[{"service_name":"HAPROXY"}]}`.
- The Ambari server's `MpackServiceCatalog.view()` was extremely slow after the
  import because it materializes an fsynced snapshot for every installed
  release. The enable/update operations used the same underlying lifecycle
  mutations directly, avoiding only that listing view; all mutations were
  validated by the same planner and recorded as operations. This performance
  issue is an Ambari-side limitation, not part of the HAProxy package.
- Ambari server debug log `/var/log/ambari-server/ambari-server.out` had grown to
  about 20 GB during this session; disk usage was 87%. It was not truncated.

### 6.6 Quick Links deployment (1.0.0.2 → 1.0.0.3)

| Step | Operation / request | Result |
| --- | --- | --- |
| Add Quick Link JSON (1.0.0.2) | operation `dddc97b6-b7ff-…`; plan `a6f6c665…` | SUCCEEDED, generation 138, snapshot `2b3f77ad…` |
| Quick Links API after 1.0.0.2 | `GET /stacks/.../services/HAPROXY/quicklinks` | HTTP 200 but empty (missing metainfo declaration) |
| Declare Quick Links in service metainfo (1.0.0.3) | operation `1d3f1082-e74d…`; plan `2fb2933a…` | SUCCEEDED, generation 140, snapshot `7c653495…` |
| Start (with explicit `portal_origin`) | request 341 | COMPLETED |
| Service check | request 342 / task 565 | COMPLETED |
| Quick Links API after 1.0.0.3 | `GET /stacks/.../services/HAPROXY/quicklinks` | HTTP 200, link `HAProxy Service Portal` |
| Ambari UI Summary | new React UI, Quick Links card | shows `HAProxy Service Portal`; href `http://portal.proxy.192.168.100.103.sslip.io:18080/` |

Final state after 1.0.0.3: service and component `STARTED`, active release
`haproxy/1.0.0.3`, service config version 5, `haproxy-portal/portal_origin`
explicit, final service check task 565 `APPLIED` with `portal_checked=true`.

### 6.7 IP-only port mode (1.0.0.4)

After the user asked to avoid the sslip.io domain, HAProxy was switched from
`vhost` to `port` mode. The generated configuration and host forwarding now use
only `192.168.100.103`:

- `haproxy-proxy`: `mode=port`, `base_domain=""`, `public_host=192.168.100.103`,
  `public_port=18080`, `port_base=18100`, `ambari_source=local`;
- `haproxy-portal`: `portal_host=192.168.100.103`, `portal_port=18080`,
  `portal_origin=http://192.168.100.103:18080`, `portal_vhost=""`, the existing
  embed overrides (`HDFS` Wujie, `HBase`/`Ranger` iframe) unchanged;
- service config version 6, tag `HAPROXY_IP_MODE_1`;
- mpack 1.0.0.4 adds the port-mode redirect rewrite:
  `Location` headers from internal node hostnames are rewritten to
  `http://192.168.100.103:<frontend_port>/...`;
- package archive `406144f95f1784ffb01e1e9136c3eba5d50d3d114f774a3fb25dde41a3a0b071`;
- UPDATE operation `90fe98dd-7f1c-49de-9b05-58ab1ae350d8` / plan
  `b3d1c439-d6dc-4069-ae13-6f1ec7655d56` → SUCCEEDED, generation 141,
  snapshot `bdf06a3d03242e8d19e425e3f9f4979b8bb8ecba74c23dff2fdb88a20f680144`;
- start request 357 / task 581 COMPLETED; final service check request 358 /
  task 582 COMPLETED with listeners `[18080, 18100, 18101, 18102, 18103, 18104,
  18105, 18106, 18107]`, `portal_checked=true`, `proxy_links=8`.

The portal manifest now contains only IP URLs:

| Service UI | URL |
| --- | --- |
| portal | `http://192.168.100.103:18080/` |
| HBase Master | `http://192.168.100.103:18100/master-status` |
| HDFS NameNode | `http://192.168.100.103:18101/` |
| HiveServer2 | `http://192.168.100.103:18102/` |
| Ranger Admin | `http://192.168.100.103:18103/` |
| VictoriaMetrics | `http://192.168.100.103:18104/vmui/` |
| VMAGENT | `http://192.168.100.103:18105/targets` |
| YARN ResourceManager | `http://192.168.100.103:18106/ui2` |
| ZooKeeper Admin | `http://192.168.100.103:18107/commands/` |

A second host nginx file, `/etc/nginx/conf.d/ambari-haproxy-18100-18107.conf`,
publishes ports 18100–18107 to the node1 container. Both nginx files set
`proxy_set_header Host $http_host` (not `$host`): these UIs honor the incoming
Host when generating absolute `Location` headers, and `$host` stripped the
port, producing redirects such as `http://192.168.100.103/index.html`. With
`$http_host`, the HDFS redirect is
`http://192.168.100.103:18101/index.html`, YARN is
`http://192.168.100.103:18106/cluster`, and Ranger is
`http://192.168.100.103:18103/login.jsp`.

End-to-end verification from the published IP URL (host Chrome and a LAN
client):

- portal `/`, `/__ambari/portal.json`, `/portal.js` and the 102702-byte Wujie
  bundle all return 200;
- portal manifest has no `sslip.io` or `proxy.` host name;
- HDFS Wujie renders “Hadoop Administration” in shadow DOM; HBase iframe loads
  `http://192.168.100.103:18100/master-status`; Ranger iframe loads
  `http://192.168.100.103:18103/login.jsp`; YARN falls back to tab;
- CORS preflight from origin `http://192.168.100.103:18080` to the HDFS port
  returns 204 with matching ACAO and credentials; HBase/Ranger responses carry
  `frame-ancestors http://192.168.100.103:18080`; the manifest contains no
  domain name.

Screenshots: [mode-ip-hdfs.png](haproxy-acceptance/mode-ip-hdfs.png),
[mode-ip-hbase.png](haproxy-acceptance/mode-ip-hbase.png),
[mode-ip-ranger.png](haproxy-acceptance/mode-ip-ranger.png),
[mode-ip-yarn.png](haproxy-acceptance/mode-ip-yarn.png).

Host rollback: remove `/etc/nginx/conf.d/ambari-haproxy-18080.conf` and
`/etc/nginx/conf.d/ambari-haproxy-18100-18107.conf`, then `sudo nginx -t &&
sudo systemctl reload nginx`. The service itself still listens only inside the
node1 container on 18080 and 18100–18107.

### 6.8 Unified iframe mode (1.0.0.5)

After the user requested iframe mode for every proxied UI, 1.0.0.5 added
support for `iframing_allowlist=*` and the saved configuration was switched to
iframe only:

- `haproxy-portal`: `default_embed=iframe`, `allow_iframe_fallback=true`,
  `iframing_allowlist=*`, `cors_for_wujie=false`; `portal_origin` remains
  `http://192.168.100.103:18080`; service config version 7, tag
  `HAPROXY_IFRAME_1`;
- `haproxy-links`: no embed overrides, one health-check override for
  `ZOOKEEPER` (`zookeeper-adminserver`, path `/commands/`, because the
  AdminServer root returns 404 while `/commands` returns 200); service config
  version 8, tag `HAPROXY_IFRAME_2`;
- mpack 1.0.0.5 archive
  `6b013ff5f39f537b66b2c6ca0d362ef12e30d42478b6089df273df9a94085f93`;
  UPDATE operation `c7005973-660b-4bc1-ad3c-95ca351dbace`, generation 142,
  snapshot `840419dd48151812a3cb80ebd8795a9b13ac4af8fd118cca5d7f5fdf536f840e`;
- start request 363 / task 587 COMPLETED; final service check request 364 /
  task 588 COMPLETED, listeners `[18080, 18100–18107]`, `proxy_links=8`,
  `portal_checked=true`.

All eight public manifest links now have `"embed": "iframe"`; there was no
`wujie-app` after clicking any item. Browser results:

| UI | iframe URL | Rendering |
| --- | --- | --- |
| HBase Master | `http://192.168.100.103:18100/master-status` | iframe rendered the HBase UI |
| HDFS NameNode | `http://192.168.100.103:18101/` → `/dfshealth.html#tab-overview` | iframe rendered Hadoop Overview |
| HiveServer2 | `http://192.168.100.103:18102/` | iframe present but shows `503 Service Unavailable`: the Hive UI itself returns HTTP 500 at `/`, so HAProxy marks its backend down |
| Ranger Admin | `http://192.168.100.103:18103/` → `/login.jsp` | iframe rendered Sign In |
| VictoriaMetrics | `http://192.168.100.103:18104/vmui/` | iframe rendered VMUI |
| VMAGENT | `http://192.168.100.103:18105/targets` | iframe rendered targets |
| YARN RM | `http://192.168.100.103:18106/ui2/` → `/ui2/#/cluster-overview` | iframe rendered Cluster Overview |
| ZooKeeper Admin | `http://192.168.100.103:18107/commands/` | iframe rendered commands |

Every service port now returns `Content-Security-Policy: frame-ancestors
http://192.168.100.103:18080` and no `X-Frame-Options`; the CORS rules for
Wujie were not generated because `cors_for_wujie=false` and no group is marked
Wujie. The Wujie bundle remains in the package and is still served by the
portal, but no link currently uses Wujie. Setting `default_embed=iframe` with
the wildcard allowlist also makes any future group use iframe by default.

Screenshots: [iframe-hdfs-namenode.png](haproxy-acceptance/iframe-hdfs-namenode.png),
[iframe-yarn-resourcemanager.png](haproxy-acceptance/iframe-yarn-resourcemanager.png),
[iframe-zookeeper-zookeeper-server.png](haproxy-acceptance/iframe-zookeeper-zookeeper-server.png).

### 6.9 DBX Web added to the portal (live config, 2026-12-15)

> **Superseded by 6.10:** DBX is now discovered automatically from its
> extension Quick Links and is published at
> `http://192.168.100.103:18101/` with `embed=iframe`; the manual 18099 route and
> host forwarder were retired. The 18099/`embed=tab` details below are the
> historical 1.0.0.5 state.

After the DBX Web mpack service was running on node1, the live HAProxy
deployment was extended to publish its URL. No mpack version was changed; this
is an Ambari service-configuration and host-forwarding change.

- Source `local`; the custom DBX mpack has no Quick Links in the local agent
  cache (`skipped` reason `no_quicklinks`), so DBX was added through
  `haproxy-links.extra` rather than enabling Ambari API credentials in HAProxy.
- Extra entry: service `DBX`, component `DBX_SERVER`, name `dbx_web`, label
  `DBX Web`, scheme `http`, backend port `4224`, path `/`, host
  `node1.ambari-cluster.local`, `embed=tab`. DBX sends
  `X-Frame-Options: SAMEORIGIN`, so an iframe from the portal origin is blocked;
  the portal opens DBX as a tab.
- `haproxy-proxy.port_base` was changed from `18100` to `18099`. DBX sorts first
  among the groups, so DBX gets public port **18099**, while all existing groups
  keep 18100–18107.
- Service config version **9**, note `Add DBX Web port-mode route; preserve
  existing public ports`, tags `HAPROXY_DBX_PROXY_20261215_114433` and
  `HAPROXY_DBX_LINKS_20261215_114433`. The HAProxy branch was not changed.
- `REFRESH_PROXY_CONFIG` request **365** / task **589**: `APPLIED`,
  `reloaded=true`, `proxy_links=9`. HAProxy service check request **366** /
  task **590**: `APPLIED`, listeners `[18080, 18099, 18100, 18101, 18102,
  18103, 18104, 18105, 18106, 18107]`, `portal_checked=true`, `proxy_links=9`.
- Host nginx forwarding was added as
  `/etc/nginx/conf.d/ambari-haproxy-18099.conf` (port 18099 to
  `192.168.48.3:18099`); `nginx -t` passed and nginx was reloaded. The public
  URL `http://192.168.100.103:18099/` returned HTTP 200 and title `DBX` from the
  host and a LAN client, and Chrome/Playwright logged in through it to the DBX
  workbench. Existing eight public URLs were unchanged.
- The portal manifest now has 9 links, with DBX advertised as
  `http://192.168.100.103:18099/` and `embed=tab`. Screenshots:
  `/home/fireflyer/work/haproxy-dbx-portal.png` and
  `/home/fireflyer/work/haproxy-dbx-proxy-loggedin.png`.

DBX-level evidence, including the service lifecycle and browser checks, is in
`/home/fireflyer/work/ambari-mpacks-worktrees/dbxio/docs/dbx-acceptance.md`.

### 6.10 All Ambari component URLs (1.0.0.8)

After the user requested “将 Ambari 中组件的URL 都添加到 Haproxy 中”, the
portal was expanded from 8/9 manually curated groups to every component that
Ambari exposes a Quick Link for. Ambari has 26 services; 20 have Quick Links
(including the HAProxy portal itself) and 6 have none (`JUICEFS`, `KRB5`,
`NEBULA`, `OPENLDAP`, `SEATA`, `TEZ`). The result is **23 component groups from
19 services**. The remaining entries are recorded in the manifest `skipped`
list: `HAPROXY/HAPROXY_SERVER/haproxy_portal` (`missing_port` because the
portal link has no component port), `HBASE/HBASE_THRIFT/hbase_thrift_ui`
(`no_hosts`, component not installed), `VICTORIAMETRICS/VMAUTH/...`
(`no_hosts`, component not installed), and one `no_quicklinks` record for each
of the six services with no URL.

Discovery and health changes:

- `haproxy_source=local` now augments the agent-cache built-in Quick Links with
  the bound **extension** Quick Links from the effective Ambari server snapshot
  (`/var/lib/ambari-server/mpack-store/snapshots/<snapshot>/resources/extensions/<name>/<version>/services/<service>/quicklinks/quicklinks.json`).
  The snapshot id comes from the task's `mpack_definition_snapshot`. The BIGTOP
  `MAPREDUCE2` alias (`YARN/quicklinks-mapred`) is also resolved. The API source
  remains available for hosts that cannot read the server snapshot.
- `include_diagnostics=true`; the portal primary link ignores diagnostic paths,
  so HBase uses `/master-status` and YARN uses `/ui2` rather than `/jmx`.
- By default the active health check now uses the primary link path; HDFS/YARN
  keep their active/standby checks. The ZooKeeper override uses `/commands/`, and
  the Elasticsearch link is overridden to backend scheme `https` because
  Ambari's protocol record (`type=https`, no checks) otherwise resolves to
  HTTP when HDFS is HTTP-only. This makes Elasticsearch return 401 (accepted)
  instead of HAProxy 503.
- The base service-check observer does not add `definition_snapshot` to
  `parameters`; 1.0.0.8 makes `runtime.main` fall back to the request's top-level
  snapshot. This fixed `PROXY_MANIFEST_MISMATCH` on `HAPROXY_SERVICE_CHECK`
  (without it the check saw only the built-in stack Quick Links).

Versions and operations:

- 1.0.0.6: snapshot extension discovery, MAPREDUCE2 alias, primary-path health
  defaults, `include_diagnostics=true`; UPDATE `7958eeba-8d56-44d4-8898-dd8a2b9948ec`,
  generation 147, snapshot `d3d0e534873c0919aebc0a5ac2ce8d30d0a8e352377f1ea450cbafb5535af932`.
- 1.0.0.7: primary excludes diagnostics, final 23-group mapping with port base
  18100 and the Elasticsearch HTTPS override; UPDATE
  `54925273-6aba-498c-8469-82d31f92b1f6`, generation 148, snapshot
  `999ca0e822d66bafff3e9947d313915b1c31df435f1f987fc3fbbcfa17e2aa42`.
- 1.0.0.8: service-check snapshot fallback; UPDATE
  `875a1eb0-99f6-44b6-8309-a730a4327f2b`, generation 149, snapshot
  `5d15fabc56546c0c29b116356bc04453463e5568ad349e3bbbbf3d80fe07f4e3`.
- Final active release `haproxy/1.0.0.8`; service config version **12** (tags
  `haproxy-proxy=HAPROXY_ALL_SERVICES_2`,
  `haproxy-links=HAPROXY_ALL_SERVICES_3`, `haproxy-portal=HAPROXY_IFRAME_1`);
  START request **391** / task **627** COMPLETED; SERVICE_CHECK request **392**
  / task **628** COMPLETED with `outcome=APPLIED`, `proxy_links=23`,
  `proxy_manifest_sha256=a142fcff3e66277a6f468204653942dc3582bbd6b81f4e859d88a8f7fc544d11`,
  listeners `18080` and `18100–18122`, `portal_checked=true`.

Final port map (all `embed=iframe`):

```
18100 cloudeon-cloudeon-server            CLOUDEON/CLOUDEON_SERVER :7700    /
18101 dbx-dbx-server                      DBX/DBX_SERVER :4224              /
18102 doris-doris-fe                      DORIS/DORIS_FE :8030              /
18103 elasticsearch-elasticsearch-node    ELASTICSEARCH/ELASTICSEARCH_NODE :9200 (https) /
18104 etcd-etcd                           ETCD/ETCD :2379                   /health
18105 hbase-hbase-master                  HBASE/HBASE_MASTER :16010         /master-status
18106 hdfs-namenode                       HDFS/NAMENODE :50070              /
18107 hive-hive-server                    HIVE/HIVE_SERVER :10002           /
18108 k8s-kube-master                     K8S/KUBE_MASTER :28090            /
18109 mapreduce2-historyserver            MAPREDUCE2/HISTORYSERVER :19888   /
18110 milvus-milvus-standalone            MILVUS/MILVUS_STANDALONE :9091   /webui/
18111 minio-minio-server                  MINIO/MINIO_SERVER :9000          /minio/
18112 onlyoffice-onlyoffice-documentserver ONLYOFFICE/ONLYOFFICE_DOCUMENTSERVER :80 /
18113 ranger-ranger-admin                  RANGER/RANGER_ADMIN :6080         /
18114 rustfs-rustfs-server                 RUSTFS/RUSTFS_SERVER :19000      /health
18115 rustfs-rustfs-server-2               RUSTFS/RUSTFS_SERVER :19001      /
18116 tidb-tidb                            TIDB/TIDB :10080                 /status
18117 tidb-tidb-pd                         TIDB/TIDB_PD :12379              /pd/api/v1/members
18118 tidb-tikv                            TIDB/TIKV :20180                 /status
18119 victoriametrics-victoriametrics-server VICTORIAMETRICS/VICTORIAMETRICS_SERVER :8428 /vmui/
18120 victoriametrics-vmagent              VICTORIAMETRICS/VMAGENT :8429    /targets
18121 yarn-resourcemanager                 YARN/RESOURCEMANAGER :8088       /ui2
18122 zookeeper-zookeeper-server           ZOOKEEPER/ZOOKEEPER_SERVER :8180 /commands/
```

Host nginx now forwards `18080` and `18100–18122` to node1 (the obsolete
`ambari-haproxy-18099.conf` was removed); DBX moved from the manual 18099 route
to the auto-discovered `18101` route. The portal Quick Link still points to
`http://192.168.100.103:18080/`.

Probe and browser results:

- 20 of 23 public URLs returned 200, 302, 401 or 403. Three returned 503:
  Hive (`HIVE_SERVER :10002` itself returns HTTP 500 at `/`, so HAProxy marks
  it down), K8S (Headlamp at `node2:28090` has no listener), and RustFS console
  (`:19001` has no listener). These are source-service failures, not missing
  HAProxy routes. Elasticsearch's API returns 401 (HTTP Basic) and may prompt
  in the iframe; MinIO's `/minio/` returns 403 (S3 auth).
- A browser pass through the portal clicked all 23 entries: each produced
  exactly one iframe and zero Wujie apps. 17 frames rendered substantive
  UI/JSON content (for example CloudEon/DBX/Doris login pages, HBase Master,
  HDFS Overview, JobHistory, Milvus, OnlyOffice, Ranger, TiDB status and
  VictoriaMetrics). DBX now renders its login inside the iframe
  (`http://192.168.100.103:18101/login`, title `DBX`) because the iframe
  frontend removes `X-Frame-Options`; this supersedes the earlier DBX tab
  workaround. Hive, K8S and RustFS console show the 503 page in their iframes;
  MinIO `/minio/` returns an S3 XML `AllAccessDisabled` error; TiKV `/status`
  is an empty HTTP 200; Elasticsearch returns 401 (not part of that content
  pass because of the Basic Auth challenge).

Tests: `tests/test_haproxy.py` 25 tests; full repository 125 tests (1 skipped),
all passing. Screenshots: [all-hbase-hbase-master.png](haproxy-acceptance/all-hbase-hbase-master.png),
[all-yarn-resourcemanager.png](haproxy-acceptance/all-yarn-resourcemanager.png),
[all-dbx.png](haproxy-acceptance/all-dbx.png).

### 6.11 Ambari theme fix and HAProxy statistics page (1.0.0.9)

Two follow-up issues were fixed:

1. **Theme widgets were placed at the wrong level.** Each configuration
   property on the HAProxy Configs page showed
   `Unsupported Theme widget type: (missing). This property is available from
   Advanced configurations.` The cause was in `themes/theme.json`: its 45
   `widget` definitions were under `configuration.placement.widgets`, while
   Ambari (as in the built-in YARN/HDFS themes) reads them from
   `configuration.widgets`. Moving the array fixed the page; the same values
   remain mapped (`haproxy-conf/content` and `haproxy-links/content` are
   `text-area`, `enable_stats` is `checkbox`, `stats_password` is `password`).
   Browser verification after the update: zero occurrences of
   `Unsupported Theme widget type` on the Configuration Files and Basic
   Settings tabs; `haproxy.cfg`, `proxy-links.json`, `management_port`,
   `enable_stats`, `stats_port` and the password fields render as editable
   widgets.
2. **HAProxy statistics page enabled.** `haproxy-env` now has
   `enable_stats=true`, `stats_port=8404`, `stats_username=ambari` and a
   generated `stats_password` (Ambari PASSWORD property; the operator-readable
   copy is the 0600 file `/home/fireflyer/.haproxy-stats-password`). The
   package adds the listener to `ambari-managed.cfg`:
   `listen ambari_haproxy_stats`, `bind *:8404`, `stats uri /__ambari/stats`,
   `stats refresh 10s`, `stats show-legends`, `stats auth ...`. Host nginx
   forwards 8404 to node1. `curl` without credentials returned 401; with the
   generated credentials it returned 200 and title `Statistics Report for
   HAProxy`. The HAProxy service Quick Links now include `HAProxy Stats`
   (`http://${haproxy-proxy/public_host}:${haproxy-env/stats_port}/__ambari/stats`),
   which the Ambari UI resolved to
   `http://192.168.100.103:8404/__ambari/stats`. The stats link has no
   component port, so the proxy generator skips it and the portal remains at
   23 service links.

Deployment details:

- UPDATE operation `11f4c46f-aa5d-401a-a8d9-5c6557cf158d`,
  generation **150**, effective snapshot
  `b8fff42cc5da39ce6938c24e19fe0457f4b589f59cc5e2133e34b851cd9f002e`.
- Final service config version **14** (`haproxy-env=HAPROXY_STATS_2`; the
  previous version 13 tag `HAPROXY_STATS_1` carried an initial generated stats
  password, which was rotated in version 14). Final START request **399** /
  task **639** and SERVICE_CHECK request **400** / task **640** both COMPLETED.
- The running service is `STARTED`; active release `haproxy/1.0.0.9`; the
  portal still serves 23 links; the 8404 stats listener is present.
- Tests: `tests/test_haproxy.py` 28 tests; full repository 128 tests
  (1 skipped), all passing. New tests cover the theme widget location, the
  stats listener rendering and the stats Quick Link.
- Host nginx now forwards `18080`, `8404` and `18100–18122` to node1.
- Screenshots: [ambari-haproxy-configs-fixed.png](haproxy-acceptance/ambari-haproxy-configs-fixed.png),
  [ambari-haproxy-quicklinks-stats.png](haproxy-acceptance/ambari-haproxy-quicklinks-stats.png),
  [haproxy-stats-page.png](haproxy-acceptance/haproxy-stats-page.png).

### 6.12 StreamPark URL added (2026-12-16)

STREAMPARK is now `STARTED` with `STREAMPARK_SERVER` on node1 and node2. Its
extension Quick Links are bound in effective snapshot
`3afc426a5e9e56e42cd93de382c3384f9c855f5a5f67db69b2b5d42dc4a7c660` and
resolve `streampark-env/server_port=10010` with component path `/`. No manual
`haproxy-links.extra` entry or HAProxy code/package change was needed; the
existing local snapshot discovery picked it up on the next HAProxy configure.

- STREAMPARK group: `streampark-streampark-server`, backend
  `STREAMPARK_SERVER :10010` on node1/node2, public
  `http://192.168.100.103:18116/`, embed `iframe`.
- The portal now has **24 links from 20 services**. StreamPark sorts before
  TiDB, so the groups after it shifted by one: TiDB `18117`, PD `18118`,
  TiKV `18119`, VictoriaMetrics `18120`, VMAGENT `18121`, YARN `18122`,
  ZooKeeper `18123`. Groups before StreamPark are unchanged (`18100–18115`).
- Host nginx adds `/etc/nginx/conf.d/ambari-haproxy-18123.conf`; the existing
  `18100–18122` file still covers the shifted groups in that range.
- HAProxy was regenerated by STOP request **607** and START request **608** /
  task **1130**; SERVICE_CHECK request **609** / task **1131** COMPLETED with
  `proxy_links=24`. The `REFRESH_PROXY_CONFIG` API returned `no healthy
  eligible hosts` while hosts were reported unhealthy, so the deployment used
  the normal stop/start path. Active release remains `haproxy/1.0.0.9`, config
  version 18. Component/service state is `STARTED`.
- `curl http://192.168.100.103:18116/` returned 200 with title
  `Apache StreamPark`; the portal iframe loaded `#/login?redirect=/flink/app`
  and title `Login - ApacheStreamPark`; the frontend removes
  `X-Frame-Options` and adds `frame-ancestors http://192.168.100.103:18080`.
  Screenshot: [portal-streampark.png](haproxy-acceptance/portal-streampark.png).

### 6.13 SeaTunnel URL added (2026-12-16)

SEATUNNEL is `STARTED` with `SEATUNNEL_SERVER` on node1/node2. Its extension
Quick Link (`seatunnel_webui`) is bound in effective snapshot
`2fa161ad089b5d18a789a942da772f8ff67cc0f91b665758c4f8362967b82a34`, resolves
`seatunnel-env/http_port=18081`, and uses component path `/`. No manual
`haproxy-links.extra` entry or HAProxy package change was needed; the existing
snapshot discovery picked it up on the next refresh.

- SEATUNNEL group: `seatunnel-seatunnel-server`, backend
  `SEATUNNEL_SERVER :18081` on node1/node2, public
  `http://192.168.100.103:18116/`, embed `iframe`.
- The portal now has **25 links from 21 services**. SeaTunnel sorts before
  StreamPark, so the groups after it shifted by one: StreamPark `18117`, TiDB
  `18118`, PD `18119`, TiKV `18120`, VictoriaMetrics single-node `18121`,
  VMAGENT `18122`, YARN `18123`, ZooKeeper `18124`. Groups before SeaTunnel
  are unchanged (`18100–18115`).
- HAProxy was regenerated by `REFRESH_PROXY_CONFIG` request **675** / task
  **1221**: `APPLIED`, `reloaded=true`, `proxy_links=25`, proxy manifest
  SHA-256 `a1e0d3c66f3894f61044fda6be24d18b2859a4766b63a67e367f8dce23603d13`,
  configuration SHA-256
  `1fd41cb6c423382d27aadf9eb7700af681450308f3aa179f8eb9e0e76efcec24`.
  SERVICE_CHECK request **676** / task **1222** was `APPLIED` with listeners
  `[18080, 18100, …, 18124]`, `portal_checked=true`, `proxy_links=25` and
  version `3.4.9`. Active release remains `haproxy/1.0.0.9`, service config
  version 19; the service/component stayed `STARTED` without a restart.
- Host nginx already covered 18116 through the `18100–18122` range file, and
  still covers the new StreamPark/YARN ports 18117/18123. A new file
  `/etc/nginx/conf.d/ambari-haproxy-18124.conf` forwards the new ZooKeeper
  port 18124; `nginx -t` and reload succeeded. External checks:
  `curl http://192.168.100.103:18116/` → 401 (Basic Auth required),
  `curl http://192.168.100.103:18124/commands/` → 200, and
  `http://192.168.100.103:18080/__ambari/portal.json` has 25 links including
  the SeaTunnel URL. From node1, authenticated `18116/` returned 200
  `text/html` and `18116/overview` returned 200 JSON.
- The generated SeaTunnel health check is `GET /` with accepted statuses
  `^(2\d\d|3\d\d|401|403)$`; Basic Auth therefore does not mark the backend
  unhealthy. The portal is unauthenticated, while SeaTunnel UI/API keep Basic
  Auth. A user may need to authenticate when opening the iframe or new tab.
  Browser click-through for SeaTunnel was not executed. See
  `plugins/ambari-mpacks/docs/seatunnel-acceptance.md`.

### 6.14 Trino UI added and proxy-header fix (2026-12-17)

TRINO is running with one coordinator (`node4`) and two workers (`node2`,
`node3`). Its Quick Link was discovered without a HAProxy package change:
`REFRESH_PROXY_CONFIG` request **891** / task **2096** completed with
`outcome=APPLIED`, `reloaded=true`, `proxy_links=27` (the live portal had 26
links before this refresh), configuration SHA-256
`1fd41cb6c423382d27aadf9eb7700af681450308f3aa179f8eb9e0e76efcec24`, and proxy
manifest SHA-256
`0ed94e80eab763ae236fe2685f75c1f942d4b74aa341397e149e55106e2082e8`. The
portal at that time had **27 links**, including `Trino UI` at
`http://192.168.100.103:18122/ui/` (component group
`trino-trino-coordinator`, path `/ui/`). Trino sorts after TiDB/TiKV, so
VictoriaMetrics moved to 18123, VMAGENT to 18124, YARN to 18125 and ZooKeeper
to 18126. The existing host nginx `18100–18122` file covers Trino 18122; a new
`/etc/nginx/conf.d/ambari-haproxy-18126.conf` forwards the shifted ZooKeeper
port; `nginx -t`, reload and external `18126/commands/` (200) passed.

The first proxied Trino UI request returned **406**. HAProxy's managed
`defaults` enables `option forwardfor`, and the host nginx sends
`X-Forwarded-For`/`X-Forwarded-Proto`; Trino 483 rejects `X-Forwarded-*`
unless `http-server.process-forwarded=true`. The live Trino service config
version 4 added that property; Trino was restarted (stop request **892**, start
request **893**, tasks **2100/2101/2102**). Trino SERVICE_CHECK request **894**
/ task **2103** and HAProxy SERVICE_CHECK request **899** / task **2108** were
both `APPLIED`; the latter checked listeners 18080 and 18100–18126 with
`proxy_links=27`. The property makes Trino trust forwarded headers; it adds no
TLS or authentication. The 1.0.2.0 Trino mpack default does not contain it, so
the live service config was changed after acceptance. Full evidence is in
[trino-acceptance.md](trino-acceptance.md) section 7.1. Browser click-through
was not executed.

### 6.15 Component endpoint overrides (1.0.0.10, 2026-12-19)

`haproxy-links` gained an optional top-level `component_endpoints` array. It
addresses a component whose service IP or port changed and is not (yet)
reflected in Ambari's topology/Quick Link data. Each entry requires exact
`service` and `component` names and supports:

- `host` (IPv4 or DNS name) or `hosts` (non-empty list for an HA component),
  mutually exclusive;
- `port` (1-65535); a component-level `port` also allows a Quick Link with no
  port specification to be proxied;
- `scheme` (`http` or `https`).

The override applies to all Quick Links of the component. A per-link
`overrides` entry still wins for its link, and `extra` links retain their own
explicit endpoints. The value is persisted as normal Ambari service
configuration (`haproxy-links`). After changing it, run
`REFRESH_PROXY_CONFIG`; no HAProxy restart is required. This is an explicit
update, not a watcher: if Ambari's own topology and Quick Link values are
already current, a normal refresh refreshes the route; otherwise the operator
sets the new IP/port and refreshes.

Source and build:

- Source changes are in the session's `plugins/ambari-mpacks` tree. The build
  used a staged copy `/home/fireflyer/work/haproxy-build-1.0.0.10` based on
  worktree `haproxy@89ccb2d`; the target worktree branch itself was not
  modified or committed for this add-on.
- `ambari-mpack --json validate mpacks/haproxy` reports **27 files**, version
  **1.0.0.10**. `tests/test_haproxy.py` has **33 tests**, all passing on the
  target host (Python 3.10.12); five are new tests for `component_endpoints`.
- Clean archive
  `/home/fireflyer/work/haproxy-dist-1.0.0.10/haproxy-1.0.0.10.tar.gz` —
  SHA-256 `5d9b83ef4c981b3182056559a70df77c2de1b3f04dfa44bc2217d5e7fe72a63d`;
  bundle `/home/fireflyer/work/haproxy-dist-1.0.0.10/haproxy.bundle.tar.gz` —
  SHA-256 `78deec6e34cea0899c5092959c0bc1f1bcbfc88659d86544d4d3c75551028080`.
  A second independent build into
  `/home/fireflyer/work/haproxy-dist-1.0.0.10-repro` produced identical
  digests. The archive has no `__pycache__`, `.pyc` or AppleDouble `._*` files.

Live deployment:

- HAProxy UPDATE plan `bbaee5cb-dd4c-48fc-8532-7eb6e24dd99d` (digest
  `af598f2ef767b49fb8791bda61446fd96722b82941cf66702a91238e62e84515`,
  catalog revision 899) replaced `haproxy/1.0.0.9` with the archive above;
  operation `2f553ca0-9fac-47f9-91a7-7c41975cf14c` completed as `SUCCEEDED`
  with generation **301** and effective snapshot
  `afcebe19f71e9c282dfc80c83abd4de98a212af4a03ac8eb6667751a0514b7f5`.
  Plan preview required maintenance and reported `restart_required=false`;
  `HAPROXY` remained `STARTED`.
- Baseline `REFRESH_PROXY_CONFIG` request **1294** / task **3452** was
  `COMPLETED`.
- The test set `component_endpoints` for `OPENBAO/OPENBAO_SERVER` to
  `{"host": "192.168.48.3", "port": 8200}` in config tag
  `HAPROXY_ENDPOINT_TEST_1797691881` (service config version **24**; the
  previous `extra`, `overrides` and `exclude` entries were preserved).
  `REFRESH_PROXY_CONFIG` request **1295** / task **3453** was `COMPLETED`;
  the generated manifest changed the OPENBAO group hosts from
  `node1.ambari-cluster.local` to `192.168.48.3`, and
  `proxy-generated.cfg` contained
  `server srv-192-1 192.168.48.3:8200`. The portal entry
  `http://192.168.100.103:18115/` returned HTTP 307 before and after the
  change, not 503.
- The test override was then removed. Config tag
  `HAPROXY_ENDPOINT_RESTORE_1797691917` (service config version **25**;
  `haproxy-links` version 13) contains `"component_endpoints": []`.
  `REFRESH_PROXY_CONFIG` request **1296** / task **3454** completed; the
  manifest returned to `node1.ambari-cluster.local` and the route remained
  HTTP 307.
- Final `HAPROXY_SERVICE_CHECK` request **1297** / task **3455** was
  `COMPLETED`. No endpoint override was left in the live configuration.
- Deployment evidence is in
  `/home/fireflyer/haproxy-endpoint-deploy-20261219/` (`plan.json`,
  `update-operation-final.json`, the `refresh-*`, `endpoint-test-*` and
  `service-check-*` files).


## 7. Not verified / limitations

- Component endpoint updates through `component_endpoints` are explicit:
  edit the Ambari `haproxy-links` content and run `REFRESH_PROXY_CONFIG`.
  No watcher/automatic trigger exists, and `extra` links or per-link
  `overrides` keep their own endpoints.
- External LAN reachability now depends on host nginx forwarding: 18080, 8404
  and 18100–18127 are forwarded to node1 (at the time of the earlier 25-group
  record it was 18100–18124; the current portal has 28 groups after the
  separate Presto addition, see the top note), verified from a LAN client. These host files are outside the mpack and must be
  maintained/reapplied on the host; see 6.7 for rollback. The earlier 18099
  forward for DBX was removed. The portal was not made reachable through any
  other host port.
- IP-only mode removes the need for DNS, but requires one public port per
  component group (currently 18100–18127 for 28 groups after the separate
  Presto addition; see the top note) and a matching host forwarder. A new proxied group adds a port that each host nginx file must be
  extended to cover.
- vhost mode (if selected instead) still needs DNS for
  `*.proxy.192.168.100.103.sslip.io` or equivalent host entries.
- HTTPS/TLS termination, HSTS, and client certificates are not implemented.
- Multi-node HAProxy (VIP/keepalived) and shared session/cookie behavior across
  nodes are not implemented; only one HAProxy host was deployed.
- All 23 original/current component links use iframe. HiveServer2, K8S Headlamp
  and the RustFS console return 503 in their frames because the underlying
  source endpoints are down (Hive root 500; no listener on 28090 and 19001).
  Elasticsearch returns 401 and may prompt for HTTP Basic authentication.
  Wujie behavior (including Ranger session/XHR) is not currently exercised. The
  portal is unauthenticated and relies on each UI's own login.
- The HAProxy stats page uses HTTP Basic authentication and plain HTTP; no TLS
  termination is configured. Its Quick Link URL template uses the IP-mode
  `haproxy-proxy/public_host` and `haproxy-env/stats_port`; in vhost mode without
  a public host the link would need a different public URL.
- Services with no Ambari Quick Links (JUICEFS, KRB5, NEBULA, OPENLDAP, SEATA,
  TEZ) have no URL to proxy. Components without installed hosts (HBASE_THRIFT,
  VMAUTH) and HAProxy's own portal link are skipped and listed in the manifest.
- `ambari_source=api` (Ambari Quick Links API for custom mpack services) was
  implemented and unit-tested in earlier versions but the deployment used
  `ambari_source=local`; extension Quick Links are read from the local Ambari
  server snapshot. The API source was not exercised against the live server.

## 8. Artifacts

- 2026-12-19 deployed add-on (**1.0.0.10**):
  `/home/fireflyer/work/haproxy-dist-1.0.0.10/haproxy-1.0.0.10.tar.gz` —
  SHA-256 `5d9b83ef4c981b3182056559a70df77c2de1b3f04dfa44bc2217d5e7fe72a63d`;
  `/home/fireflyer/work/haproxy-dist-1.0.0.10/haproxy.bundle.tar.gz` —
  SHA-256 `78deec6e34cea0899c5092959c0bc1f1bcbfc88659d86544d4d3c75551028080`.
  A second clean build in `/home/fireflyer/work/haproxy-dist-1.0.0.10-repro`
  produced the same two digests.
- 1.0.0.9 baseline `/home/fireflyer/work/haproxy-dist-1.0.0.9/haproxy-1.0.0.9.tar.gz` —
  archive digest `224ae4c7f5f4ae8590b5d32482b6e977ec3ff18811302fd558db7e2fc645ef91`.
- 1.0.0.9 baseline `/home/fireflyer/work/haproxy-dist-1.0.0.9/haproxy.bundle.tar.gz` —
  bundle digest `6a6e7740ac98e5e9d19807b85b1ada7ef4a3aa9c1ea3c54d5b4504b64e484da7`.
- Previous deployment: **1.0.0.9** (stats page + theme fix, on top of all component URLs
  and the unified iframe portal). Earlier archives:
  1.0.0.8 `238473c79cc403fa3db96cb389894aeac24321269683a8b9802eafdb5954199d`,
  1.0.0.7 `21f2df68b0a42352de6a4ddd73cf5c117b18bc54adc2ce9c738f0a4bd83d09f5`,
  1.0.0.6 `6ada478de3fbe5bfb84e4cfd7202bee1d57a51a73e989be6804eab108769456e`,
  1.0.0.5 `6b013ff5f39f537b66b2c6ca0d362ef12e30d42478b6089df273df9a94085f93`,
  1.0.0.4 `406144f95f1784ffb01e1e9136c3eba5d50d3d114f774a3fb25dde41a3a0b071`,
  1.0.0.3 `483529bbf473d0a19a1608fe466415c32ee6bdbe607069065a22228ae467767e`,
  1.0.0.2 `d07fb0c96f2dc83229063bf8a02f150ec1bfde262008749412d34c7ce3f15387`,
  1.0.0.1 `65466dc3156f5c1cbca0a7501da540d6db1affc9943874d41fb7fa39b1f86302`,
  1.0.0.0 `1cc15f74409379f64c06da692580d71ad673eed8f5cc2f659e74ce315c7efcd4`.
- Worktree commits: `c3b7dde` (initial package), `b57b2b0` (service check
  stack fallback + 1.0.0.1), `d334172` (acceptance record), `5edb8de`
  (AppleDouble cleanup), `008a1c6` (screenshots), `970b07c` (final record),
  `84f4a96` (Quick Link file + 1.0.0.2), `c699193` (metainfo declaration +
  1.0.0.3), `80bd64c` (port-mode redirect rewrites + 1.0.0.4), `9670858`
  (wildcard iframe allowlist + 1.0.0.5), `85f4639` (DBX record), `1a76ba2`
  (extension discovery + 1.0.0.6), `3294fdd` (non-diagnostic primary + 1.0.0.7),
  `294561d` (service-check snapshot fallback + 1.0.0.8), `3620714` (theme widget
  placement + stats Quick Link + 1.0.0.9) and the final acceptance-record
  commits on `agent/20261215-haproxy`. The branch is not
  merged into the main repository.
- Screenshots: `docs/haproxy-acceptance/mode-*.png`,
  `docs/haproxy-acceptance/mode-ip-*.png`,
  `docs/haproxy-acceptance/iframe-*.png`,
  `docs/haproxy-acceptance/all-*.png`,
  `docs/haproxy-acceptance/ambari-haproxy-quicklinks.png`,
  `docs/haproxy-acceptance/ambari-haproxy-configs-fixed.png`,
  `docs/haproxy-acceptance/ambari-haproxy-quicklinks-stats.png`,
  `docs/haproxy-acceptance/haproxy-stats-page.png`; host copies remain under
  `/tmp/mode-*.png`, `/tmp/mode-ip-*.png`, `/tmp/iframe-*.png`, `/tmp/all-*.png`,
  `/tmp/ambari-haproxy-*.png` and `/tmp/ambari-haproxy-quicklinks.png`.

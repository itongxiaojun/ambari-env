# DBX Web 0.6.81 Service Extension Acceptance Record

This record covers management pack `dbxio` version `1.0.0.0` and service
extension `DBX/1.0` (`DBX_SERVER`), including static validation, unit tests,
build digests, package-level runtime checks, an Ambari import/enable/add/start
acceptance, service checks, stop/start recovery, version check and browser UI
login. It records what was performed and what was not performed.

## Environment And Baseline

| Item | Value |
| --- | --- |
| Date | 2026-12-15 (Asia/Shanghai) |
| Target host | `fireflyer@192.168.100.103` |
| Worktree | `/home/fireflyer/work/ambari-mpacks-worktrees/dbxio` |
| Branch | `agent/20261215-dbxio` |
| Commit | `02d8398` (`feat(dbxio): add DBX Web 0.6.81 BIGTOP service extension`) |
| Main repository | `/home/fireflyer/work/ambari-mpacks` was not modified by this work |
| Ambari | `http://127.0.0.1:28080`, cluster `ambari-cluster`, ID `2` |
| Stack | `BIGTOP/3.3.0` |
| Target node | `node1.ambari-cluster.local` (`192.168.48.3`), Rocky Linux 8.10 x86_64 container, systemd PID 1 |
| Other nodes | node2/node3/node4 healthy at the time of inspection; no DBX component was placed there |
| Tool | `/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack` |
| Software | DBX 0.6.81 x86_64 browser-static, Apache-2.0 |
| Source | `https://dl.dbxio.com/releases/stable/v0.6.81/DBX_0.6.81_x64-browser-static.tar.gz?v=0.6.81` |
| Archive SHA-256 / size | `cea7eeddb65cd189eda66e348250ca9d088d5d672ddb9d0352d2832217ec88a2` / 51,807,374 bytes |
| `bin/dbx-web-bin` SHA-256 | `46f50c6d7103f6949af520bb47a4e068d1378a09c59bd4b900449eb192b45394` |
| Reported build version | `0.6.81-beta.20261214.1` |

The Ambari credentials came from the protected `~/.config/ambari-mpack.env`
file. The DBX login password used for the delivered cluster service is in the
protected `~/.config/dbx-acceptance.env` file (mode 0600); its value is not
recorded here or in repository files. The package-level pre-deployment harness
used a different temporary password that is not part of the delivered service.

## Artifacts

| Artifact | SHA-256 |
| --- | --- |
| `/home/fireflyer/work/dbxio-dist-1.0.0.0/dbxio-1.0.0.0.tar.gz` | `215bda0cda1fb067a807ca11bba18cc35bc1d2a73290417a0edf23bac4f407d8` |
| `/home/fireflyer/work/dbxio-dist-1.0.0.0/dbxio-1-0-0-0.bundle.tar.gz` | `a44e6d673e777786e032be2a2799300eecfe1f30cdfa7c145d504d96065720ea` |

A second build into `/tmp/dbxio-rebuild-check` produced the same archive and
bundle SHA-256 values. The archive was inspected for unexpected `._*`,
`__pycache__` or `*.pyc` entries; none were present. The bundle contains
`bundle.json` and `mpacks/dbxio-1.0.0.0.tar.gz`.

## Static Validation, Unit Tests And Build

```sh
ambari-mpack --json validate mpacks/dbxio
ambari-mpack --json build --packs dbxio --repository . \
  --output /home/fireflyer/work/dbxio-dist-1.0.0.0 --bundle dbxio-1-0-0-0
```

| Check | Result |
| --- | --- |
| Static validation | `STATIC`, name `dbxio`, version `1.0.0.0`, 18 declared files |
| `python3 -m unittest tests.test_dbxio -v` | 31 tests OK |
| `python3 -m unittest discover -s tests` in the worktree | 131 tests OK, 1 skipped |
| Python 3.6 syntax compile in node1 | `dbxio_config.py`, `dbx_archive.py`, `dbxio_service.py`, `runtime.py`, `server.py`, `service_check.py` compiled with Python 3.6.8 |
| Double build | identical archive and bundle SHA-256 |
| Archive content check | no `._*`, `__pycache__`, `.pyc`, database or secret files |

The worktree is based on the branch's HEAD (`81bbf24`) and therefore contains
the tests present at that base. The uncommitted newer packages in the main
working tree are outside this branch and were not modified. The shared modules
locked by `mpacks/dbxio/shared-files.json` were verified by the unit tests and
by the build; no shared module was changed.

The unit tests cover: settings and safety validation, password quoting and
redaction, digest changes, manifest/XML/quicklink/metadata consistency, the
real HTTP authentication protocol against a fake DBX server (success, HTTP 401,
CAPTCHA, setup-required, password protection disabled, version mismatch,
wrong-page title), local configuration-marker detection, start/no-restart and
restart decisions, status, archive verification/idempotency and tampered
archives. The tests do not rely on the production cluster or a live DBX
download.

## Package-Level Runtime Validation Before Ambari Import

Before importing the management pack, the built archive was extracted inside
node1 and the package service runtime was exercised with synthetic execution
requests. This validated the real installation, systemd unit, protected
environment, account, directories, HTTP client and configuration marker without
creating an Ambari cluster service. The temporary request files contained a
temporary password and were removed after validation. Result files were copied
to `/home/fireflyer/work/dbxio-acceptance/manual/`.

| Action | Result |
| --- | --- |
| `install` | `APPLIED`; downloaded and verified the 51,807,374-byte archive, extracted and verified `dbx`, `bin/dbx-web-bin` and `README.txt`, checked `dbx-web -> dbx`, copied the upstream LICENSE/NOTICE, wrote the receipt; installed under `/opt/ambari-dbx/0.6.81` |
| `configure` | `APPLIED`; wrote `/etc/ambari-dbx/dbx.env` (0600), runtime descriptor and `ambari-dbx.service`; enabled the unit |
| `start` | `APPLIED`; systemd active, `/api/auth/check` returned `required=true, setup_required=false`, login succeeded, `/api/version` returned `0.6.81-beta.20261214.1`, root page identified DBX |
| `status` | `APPLIED`; unit active, authentication required and setup false |
| `check` | `APPLIED`; configuration marker verified, login/version/page checks passed |
| `version` | `APPLIED`; `software.version=0.6.81`, `build_version=0.6.81-beta.20261214.1`, binary SHA-256 verified, live service version matched |
| `stop` | `APPLIED`; unit inactive, data directory and `dbx.db` retained |
| `start` after stop | `APPLIED`; unit active again, marker rewritten, data retained |
| Repeat `install` | `APPLIED`; existing installation verified without downloading/overwriting data |
| Saved-but-unrestarted test | `configure` with `dbx_log_level=debug` returned APPLIED; the next `check` returned `UNRESOLVED` at stage `configuration` ("saved configuration has not taken effect"); `start` returned `restarted=true`; the next `check` returned `APPLIED` |

The DBX process reported `DBX browser UI: ...`, `Password protection is
enabled`, `Login captcha mode: off`, and bound `0.0.0.0:4224`. The unit and
service ran as the unprivileged `dbx` account; `/var/lib/ambari-dbx/data` was
mode 0700 owned by `dbx` and `dbx.db` was mode 0600 in the lab.

Disposable DBX instances also verified the product behaviour used by the
package design:

- With no password configured, `/api/auth/check` returned
  `required=false, setup_required=true` and `/api/version` returned 401.
- With `DBX_WEB_CAPTCHA=auto`, one failed login made subsequent correct-password
  logins return HTTP 400 `captcha_invalid`; with `off`, a correct password after
  one failure still succeeded. `/healthz` returned the SPA HTML with HTTP 200
  and is not used by the service check.
- A password change through the DBX UI was overwritten by the `DBX_PASSWORD`
  environment value after restart; Ambari remains the source of truth.
- Invalid base paths gave 404 at `/` and 200 at the base path; the package fixes
  the public base path to `/`.

These tests were run on the package runtime with synthetic definition
identities. The same actions were subsequently exercised through Ambari.

## Ambari Lifecycle Acceptance

### Import

```text
ambari-mpack import /home/fireflyer/work/dbxio-dist-1.0.0.0/dbxio-1.0.0.0.tar.gz
```

| Field | Value |
| --- | --- |
| Operation ID | `eea8f9bc-03df-4269-a2a8-0e584926f966` |
| Plan ID | `773fc20e-6366-40df-8ff8-d0b0a72c76e6` |
| Plan digest | `9cf717da2c51b5eb35ab851d61ea5e8fb5d5e843bfbdffbb47c52d8db6342846` |
| Generation | 137 |
| Phase | `SUCCEEDED` |
| Effective snapshot | `e00b04c492f9360334de5903ba2afdfc6eb221c24c38b0ed74305b001b586eb0` |
| Error | none |

### Enable And Bind

The `ambari-mpack services` command and a direct 300-second
`GET /api/v1/mpack_services` both failed to return the service catalog. This is
an environment issue with the catalog view; no catalog entry could be read
through that endpoint. The Ambari server was observed being stopped and started
at 10:55:57 UTC during/after the long catalog query (this work issued no
Ambari stop/start command); the cause of that restart was not established.
The catalog view was not used for the final enable.

Instead of the CLI's service-plan path, an equivalent `ENABLE` mutation was
previewed and submitted through the management pack API. It selected release
`dbxio/1.0.0.0`, enabled the definitions and bound extension `DBX/1.0` to
`BIGTOP/3.3.0`. The plan was created in 14 seconds and the operation completed
in about 5.5 seconds. No `mpack_service_plans` deployment record was created;
the cluster service was then added through the standard `ADD_SERVICE` API.

```json
{
  "schema_version": 1,
  "action": "ENABLE",
  "archive_digests": [],
  "release_ids": ["dbxio/1.0.0.0"],
  "bindings": [{"stack_name": "BIGTOP", "stack_version": "3.3.0",
                "extension_name": "DBX", "extension_version": "1.0"}],
  "activate": true,
  "maintenance": false
}
```

| Field | Value |
| --- | --- |
| Plan ID | `f5349457-05bc-4d59-a98a-9eb6485814b5` |
| Plan digest | `ed6f54212276e1b1f869e1cca643343d883583c9fcb990ba2d025778744d8dff` |
| Operation ID | `d7da0c2c-ffb0-4ee9-9c39-f7ed8ab0532c` |
| Generation | 139 |
| Phase | `SUCCEEDED` |
| Effective snapshot | `f7b81f3ab024f26bc16c4a42e8d3bc322b92c6b14e5e2a49ed1859646ce0a147` |
| Error | none |

After this, `GET /api/v1/stacks/BIGTOP/versions/3.3.0/services/DBX` returned
the DBX stack service and the standard service-list API included it.

### Add, Install, Start, Check

The add request used `DBX_SERVER` on `node1.ambari-cluster.local`, port `4224`,
`dbx_web_captcha=off`, `dbx_public_base_path=/`, `dbx_web_cookie_secure=false`,
`dbx_log_level=info` and the protected password. `INSTALL_ONLY` was requested.
The privileged request file was removed after the add operation.

| Operation | Request | Task | Host | Result |
| --- | --- | --- | --- | --- |
| ADD_SERVICE | 343 | 567 (`INSTALL`) | node1.ambari-cluster.local | request COMPLETED; task COMPLETED; outcome `APPLIED`; service state `INSTALLED` |
| START | 349 | 573 (`START`) | node1.ambari-cluster.local | request COMPLETED; task COMPLETED; outcome `APPLIED`; service state `STARTED` |
| SERVICE_CHECK | 350 | 574 (`SERVICE_CHECK`) | node1.ambari-cluster.local | request COMPLETED; task COMPLETED; outcome `APPLIED` |
| STOP | 351 | 575 (`STOP`) | node1.ambari-cluster.local | request COMPLETED; task COMPLETED; outcome `APPLIED` |
| SERVICE_CHECK while stopped | 352 | 576 (`SERVICE_CHECK`) | node1.ambari-cluster.local | request **FAILED** as expected; outcome `UNRESOLVED`; stage `connectivity`; `DBX endpoint is unreachable: [Errno 111] Connection refused` |
| START after stop | 353 | 577 (`START`) | node1.ambari-cluster.local | request COMPLETED; task COMPLETED; outcome `APPLIED`; service state `STARTED` |
| SERVICE_CHECK after restart | 354 | 578 (`SERVICE_CHECK`) | node1.ambari-cluster.local | request COMPLETED; task COMPLETED; outcome `APPLIED` |
| VERSION_CHECK | 355 | 579 (`CUSTOM_COMMAND`) | node1.ambari-cluster.local | request COMPLETED; task COMPLETED; outcome `APPLIED` |

The ADD_SERVICE INSTALL task reused the package-level installation already
present on node1 and verified it; it did not re-download the archive. The
package-level `install` action had already performed the real download,
extraction and verification described above. No existing cluster service was
restarted or modified by this work.

The effective stack quicklink API returned the DBX quicklink with `default=true`,
name `dbx_web`, label `DBX Web`, URL `%@://%@:%@/`, component `DBX_SERVER`, and
port property `dbx_port` in site `dbx-env` (default 4224).

The final service state was `STARTED`, maintenance `OFF`. On node1,
`ambari-dbx.service` was `active` and `enabled`, `dbx-web-bin` listened on
`0.0.0.0:4224`, and `/api/auth/check` returned
`{"authenticated":false,"required":true,"setup_required":false}`.

Service check request 350 (and 354) reported, through `structured_out`:

```json
{
  "outcome": "APPLIED",
  "check": {
    "service": "DBX",
    "host": "node1.ambari-cluster.local",
    "port": 4224,
    "public_base_path": "/",
    "auth_check": {"required": true, "setup_required": false, "authenticated": false},
    "version": {"version": "0.6.81-beta.20261214.1",
                "expected_version": "0.6.81-beta.20261214.1"},
    "page": {"http_status": 200, "title": "DBX", "bytes": 27356},
    "configuration": {"checked": true, "verified": true}
  }
}
```

The read-only `mpack_services` catalog timeout did not prevent the service
from being added, started and checked. It does mean the catalog view was not
available as an acceptance read.

### Browser UI

A real Chrome (Playwright, headless, `/usr/bin/google-chrome`) on the target
host opened `http://192.168.48.3:4224/`, was redirected to `/login`, entered the
protected Ambari-managed password, and reached the workbench at `/`. The loaded
page showed the DBX workbench (new connection, data transfer, driver management,
plugin center, history, MCP/AI integration) and `DBX v0.6.81-beta.20261214.1`.
No browser console errors were observed.

Screenshots (not containing the password):

- `/home/fireflyer/work/dbxio-ui-login.png`
- `/home/fireflyer/work/dbxio-ui-loaded.png`

The direct browser reachability above was from the target host to node1's
container address. The host did not publish port 4224 directly, and no container
was recreated. After the HAProxy integration described below, the DBX workbench
was also reached at `http://192.168.100.103:18099/` from the host and from a LAN
client. The Ambari UI itself was not clicked to open the DBX Quick Link; the
effective stack quicklink API was verified instead.

### HAProxy Portal Integration

The existing HAPROXY 1.0.0.5 service (`node1.ambari-cluster.local`, port mode,
config version 8, public host `192.168.100.103`, portal origin
`http://192.168.100.103:18080`) was extended to publish DBX through its portal.
The proxy source is `local`; DBX is a custom mpack service and its Quick Links
are not present in the local agent cache (`skipped` reason `no_quicklinks`), so
DBX was added through `haproxy-links.extra` instead of enabling Ambari API
credentials in HAProxy.

- `haproxy-links.extra`: service `DBX`, component `DBX_SERVER`, name
  `dbx_web`, label `DBX Web`, scheme `http`, backend port `4224`, path `/`,
  host `node1.ambari-cluster.local`.
- The DBX Web UI sends `X-Frame-Options: SAMEORIGIN`; the portal is on a
  different origin, so the DBX entry is `embed=tab` rather than `iframe`.
- `haproxy-proxy.port_base` was changed from `18100` to `18099` in the same
  change. DBX sorts first among the groups, so this gives DBX port **18099**
  while keeping all existing public ports unchanged (HBase 18100 through
  ZooKeeper 18107).
- Service config version **9**, note `Add DBX Web port-mode route; preserve
  existing public ports`, tags `HAPROXY_DBX_PROXY_20261215_114433` and
  `HAPROXY_DBX_LINKS_20261215_114433`.
- Refresh: `REFRESH_PROXY_CONFIG` request **365**, task **589**, outcome
  `APPLIED`, `reloaded=true`, `proxy_links=9`.
- Service check: request **366**, task **590**, outcome `APPLIED`,
  listeners `[18080, 18099, 18100, 18101, 18102, 18103, 18104, 18105, 18106,
  18107]`, `portal_checked=true`, `proxy_links=9`.
- Host nginx forwarding was added as
  `/etc/nginx/conf.d/ambari-haproxy-18099.conf` (port 18099 to
  `192.168.48.3:18099`); `nginx -t` passed (with a pre-existing duplicate MIME
  type warning in the default site), nginx was reloaded, and the host listener
  and Mac client both reached the DBX page.

The portal manifest now has 9 links and advertises DBX as
`http://192.168.100.103:18099/` with `embed=tab`. A Chrome/Playwright login via
the proxied URL entered the protected password and reached the DBX workbench;
the page title was `DBX`, the workbench showed `DBX v0.6.81-beta.20261214.1`,
and no console errors were observed. Existing URLs (HBase 18100, HDFS 18101,
Hive 18102, Ranger 18103, VictoriaMetrics 18104/18105, YARN 18106, ZooKeeper
18107) retained their port assignments.

Screenshots:

- `/home/fireflyer/work/haproxy-dbx-portal.png`
- `/home/fireflyer/work/haproxy-dbx-proxy-loggedin.png`

The DBX service's own Quick Link still points at the service endpoint
(`node1.ambari-cluster.local:4224`); the HAProxy portal advertises the proxied
URL separately. No package version was changed for this integration; it is a
saved HAPROXY service configuration and host forwarding change.

## Limitations And Unperformed Checks

- The `mpack_services` catalog endpoint did not complete within 300 seconds.
  The standard CLI enable/service-plan path was therefore not used for the
  final enable; an equivalent direct `ENABLE` plan/operation was used. The
  catalog view needs environment-level investigation.
- The Ambari server was stopped/started during the long catalog query interval
  (10:55:57 UTC). That restart was not initiated by this work; the cause was
  not determined. The subsequent enable plan and all later operations were
  performed after the server returned.
- The package-level saved-configuration test used the runtime harness, not an
  Ambari configuration-version change. The Ambari service check uses the same
  marker check, but a full Ambari config-save/check-fail/restart/check-pass
  cycle was not separately executed.
- A live port-conflict test on the cluster service was not executed. The unit
  tests cover port validation, and the package runtime has conflict handling.
- The production password was not deliberately entered incorrectly, to avoid
  triggering a login lockout. Wrong-password and CAPTCHA behaviour was verified
  on disposable DBX instances.
- No database connection was created in the DBX UI. DBX's own connection,
  driver, plugin-center, MCP and AI features are outside this management pack's
  automatic provisioning. No `.dbxp` plugin, JDBC driver or MCP server was
  installed or enabled.
- No TLS reverse proxy, HA/multi-node topology, per-user authentication or
  audit integration was attempted. The later HAProxy route is HTTP-only lab
  exposure; HTTPS was not configured. This package supports one `DBX_SERVER`
  and HTTP only.
- `source.json` retains `validation_status: IMPLEMENTED_PENDING_ACCEPTANCE` as
  built. Changing that field after the import would change the already-imported
  archive; this external acceptance record is the acceptance result.

## Licensing

DBX is Apache-2.0 at tag `v0.6.81`. The downloaded archive contains no LICENSE
or NOTICE. The management pack carries the upstream Apache-2.0 LICENSE and the
upstream NOTICE under
`mpacks/dbxio/extensions/DBX/1.0/services/DBX/package/scripts/third_party/dbx/`;
the installer copies them to `/opt/ambari-dbx/0.6.81/`. The pack's own LICENSE
and NOTICE are at the management pack root.

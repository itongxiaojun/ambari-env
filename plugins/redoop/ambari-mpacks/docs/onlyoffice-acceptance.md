# ONLYOFFICE Docs 9.0.2 Service Store Acceptance Record

**Status: live acceptance completed on 2026-12-15.** The `ONLYOFFICE` service
and its `ONLYOFFICE_DOCUMENTSERVER` component are deployed on
`node2.ambari-cluster.local` under Ambari cluster `ambari-cluster` (ID 2,
`BIGTOP/3.3.0`) and are `STARTED`. This record covers the import, enable,
service creation, package fixes, live deployment, service check, version
check and the final display-name change. The deployment was performed over
REST/CLI; no Ambari browser UI acceptance was performed. No credentials are
recorded in this document.

The deployed management pack is `onlyoffice` **1.0.0.3** (final archive SHA-256
`0afb6d1d01514c697c24642d67279d8861b726ae675f5f690b3a6b8df36fd822`). The
package's `validation_status` metadata remains `IMPLEMENTED_PENDING_ACCEPTANCE`
as built, matching the repository's current release-candidate convention; the
live evidence is recorded here.

## Environment And Authorization Boundary

| Item | Value |
| --- | --- |
| Date | 2026-12-15 |
| Authoring host | `fireflyer@192.168.100.103` |
| Worktree | `/home/fireflyer/work/ambari-mpacks-worktrees/onlyofficefix` |
| Branch | `agent/20261215-onlyofficefix` |
| Base / final code commit | `9295ab6` / `86be818`; this document is committed after `86be818` |
| Target platform | Rocky Linux 8.10 x86_64 with systemd |
| Target stack / cluster | `BIGTOP/3.3.0` / `ambari-cluster` (ID 2) |
| Service host | `node2.ambari-cluster.local` (the ONLYOFFICE service was not placed on node1) |
| Service / component | `ONLYOFFICE` / `ONLYOFFICE_DOCUMENTSERVER` |
| Service / component display name | `OnlyOffice` / `OnlyOffice` (the internal identifiers were not renamed) |
| Software | ONLYOFFICE Docs Community (DocumentServer) 9.0.2, AGPL-3.0 |
| Endpoint | HTTP on port 80; PostgreSQL 5432, RabbitMQ 5672, Redis 6379 on node2 |
| TLS | Not configured; this is the pack's HTTP lab mode. The pack supports an operator-managed HTTPS vhost, but no certificate was provisioned for this acceptance. |
| Credentials | Ambari PASSWORD properties and `~/.config/onlyoffice-bigtop.env` (mode 0600); no value is printed or stored in this record |

Only the `ONLYOFFICE` service, the ONLYOFFICE host `node2`, and its dedicated
same-host prerequisites were changed. No existing Ambari service, no Ambari
Server restart, no security-mode change and no other node's dependency
configuration was touched. No `git push` or Nexus upload was performed.

## Package Versions, Fixes And Builds

The package was built from the fix worktree. The deployed final archive is
`/home/fireflyer/work/onlyoffice-deploy-dist/onlyoffice-1.0.0.3.tar.gz`.
Earlier build directories were retained as
`onlyoffice-deploy-dist-1.0.0.0`, `-1.0.0.1` and `-1.0.0.2`.

| Version | Code commit | Archive SHA-256 | Bundle SHA-256 | Result / change |
| --- | --- | --- | --- | --- |
| 1.0.0.0 | `9295ab6` | `d56f866335b519591f2f199db83decf89e9bd4d735d92e0c0f389809574a763e` | `d045f1c7a5bdc731396043dc7817018a8f189c1e675cbcb005e9ad175e78fd15` | Imported and enabled. `ADD_SERVICE` request 253 failed at task 459 with `ValueError: Missing component assignment: onlyoffice_server_hosts`. |
| 1.0.0.1 | `4a983ce` | `e0ab1e5204b0ce8fa425c22c41392e3c18c65e5edf9f6cd5bf239d3aa26fc345` | `79f602e818d55e3b0cc30e35ce158ba340279a51cf2bdde3a9c06adc0f4cf0df` | Fixed the clusterHostInfo key to `onlyoffice_documentserver_hosts` and added a regression test. RPM install request 256/task 460 completed. Start request 259/task 462 failed because the pack rewrote the config directory permissions and created a conflicting OS user. |
| 1.0.0.2 | `314552d` | `946faf71a85908031800fe3c5bc2869a9a5240bff6964ea51b42cad746eee3ec` | `71f04b002bf8ee646abaf7d7c999a9d3c19541a53f42f3b457fb5a742fb4ed59` | Preserved existing parent-directory permissions in `atomic_write`; the service installer no longer creates the conflicting `onlyoffice` OS user/home; added regression tests. Stop/start and service/version checks passed. |
| 1.0.0.3 | `86be818` | `0afb6d1d01514c697c24642d67279d8861b726ae675f5f690b3a6b8df36fd822` | `ce9540eb592ddd005ea9ba21de0a3c249f7f9a4376d47c9763553ec5ff07b015` | Changed the Ambari service and component display names to `OnlyOffice` and the quicklink labels to `OnlyOffice` / `OnlyOffice Editor`; bumped the version. This is the final deployed package. |

The 1.0.0.0 topology key was wrong because Ambari derives a clusterHostInfo key
as `component_name.toLowerCase() + "_hosts"`; the component is
`ONLYOFFICE_DOCUMENTSERVER`, so the key is `onlyoffice_documentserver_hosts`
(compare `milvus_standalone_hosts`, `minio_server_hosts` and
`seata_server_hosts` in the other packages). The `server_host` property name
and `assigned_hosts` logic were already correct; only the key needed fixing.

The 1.0.0.2 fixes were driven by live failures, not by static tests:

- `atomic_write` called `protected_dir(path.parent)` for `local.json`, forcing
  `/etc/onlyoffice/documentserver` to `root:root 0750`. The `ds` service user
  could no longer read `local.json`, `runtime.json` or the vendor configs.
  `atomic_write` now leaves an existing parent directory alone and only
  creates a missing parent with protected permissions. The config directory
  was restored to `root:root 0755`.
- The base `ManagedService.install` created a Linux user `onlyoffice` with home
  `/var/lib/onlyoffice`. The ONLYOFFICE RPM uses `/var/lib/onlyoffice` for the
  `ds` user's data; the Ambari-created user took it over as `onlyoffice:onlyoffice
  0700`, and `ds` could not create the storage cache directory. The `server.py`
  `install` override now performs repository/package setup and calls
  `observe("install")` without creating that OS user. On node2 the conflicting
  `onlyoffice` user/group was removed and `/var/lib/onlyoffice` was restored
  to `root:root 0755` (the vendor `ds` user owns the subdirectories).

## Dependency And Host Preparation On Node2

All dependency installation and configuration was confined to `node2`. The
Rocky 8 AppStream/BaseOS repositories provide the packages below. The
`BIGTOP-3.3.0-repo-1` repository returned 404 during live work, so manual
`yum` commands used `--disablerepo=BIGTOP-3.3.0-repo-1`. Ambari's package
installation step for the pack's `osSpecifics` packages skipped already
installed packages (`python3-dbus`, `python3-gobject-base`, `ca-certificates`,
`util-linux`); no Ambari core repository configuration was changed.

| Dependency | Source / observed version | Notes |
| --- | --- | --- |
| nginx | Rocky AppStream `1.14.1-9.module+el8.4.0+542+81547229.x86_64` | The RPM requires nginx >= 1.3.13. Upstream documentation recommends a newer nginx; 1.14.1 is what Rocky 8 provides and it passed `nginx -t` and all live checks. |
| PostgreSQL server/client | Rocky AppStream `postgresql-server-10.23-4.module+el8.9.0+1734+74bd286c.x86_64` | `postgresql-setup --initdb`; peer/ident host lines changed to `md5`; service enabled and active. |
| Redis | Rocky AppStream `redis-5.0.3-5.module+el8.5.0+657+2674830e.x86_64` | `requirepass` provisioned; service active; `redis-cli ping` returned `PONG`. |
| RabbitMQ | GitHub `rabbitmq-server` release `v4.3.9` RPM (`rabbitmq-server-4.3.9-1.el8.noarch`) | `download.rabbitmq.com` was unreachable; the GitHub RPM was used. Service active; `rabbitmqctl status` succeeded. Vhost `/` and user `onlyoffice` with permissions `.* .* .*` were provisioned. |
| Erlang | GitHub `rabbitmq/erlang-rpm` release `v27.3.4.21` RPM (`erlang-27.3.4.21-1.el8.x86_64`) | Satisfies the RabbitMQ RPM's `erlang >= 27.0` and `erlang < 30.0` requirements. |
| Xvfb | Rocky `xorg-x11-server-Xvfb-1.20.11-28.el8_10.8.x86_64` | Pulled by the ONLYOFFICE RPM requires; installed from Rocky. |
| Fonts | Rocky `liberation-mono-fonts`, `liberation-fonts`, `dejavu-sans-fonts`, `dejavu-serif-fonts`; `msttcore-fonts-installer-2.6-1.noarch` | msttcore-fonts-installer was installed from `rpmfind.net` (SourceForge `mscorefonts2`). Its postinstall downloaded `EUupdate.EXE` and `PowerPointViewer.exe` from SourceForge and populated `/usr/share/fonts/msttcore` (56 font files at acceptance). EPEL release 8 was enabled to install `cabextract-1.11-7.el8.x86_64`, required by the msttcore package. **No `--nodeps` fallback was needed for the ONLYOFFICE RPM's `msttcore-fonts-installer` requirement.** |
| Other RPM requires | `gtk3`, `libXScrnSaver`, `libXtst`, `alsa-lib`, `atk`, `vim-common`, `wget`, `socat`, `curl`, `fontconfig`, `libcurl-minimal`, `libxml2`, `logrotate`, `openssl`, etc. | Installed from Rocky as needed; the ONLYOFFICE RPM's own `rpm -Uvh --test` preflight passed. |
| PostgreSQL schema | `/var/www/onlyoffice/documentserver/server/schema/postgresql/createdb.sql` | Initialized as the configured `onlyoffice` DB role; 2 tables exist. The pack never drops/rewrites DB data; this was an operator step. |
| Nginx cache/editor asset | `/usr/bin/documentserver-flush-cache.sh` | Generated `/etc/nginx/includes/ds-cache.conf` (`$cache_tag`) and rendered `/var/www/onlyoffice/documentserver/web-apps/apps/api/documents/api.js`. Nginx failed `nginx -t` with `unknown "cache_tag" variable` before this operator step. |
| Nginx default vhost conflict | `/etc/nginx/nginx.conf` | The stock port-80 `default_server` block was removed because the vendor vhost's `listen [::]:80 default_server;` conflicted and `/healthcheck` otherwise reached the stock default server. The original is preserved at `/etc/nginx/nginx.conf.pre-onlyoffice`. Nginx was reloaded; `nginx -t` succeeds and the ONLYOFFICE vhost is the effective port-80 server. |
| Vendor optional plugin refresh | `/usr/bin/documentserver-pluginsmanager.sh` (RPM postinstall) | The postinstall's optional plugin manager hung for about 16 minutes looping over `https://docs.github.com/...` fetches for optional plugins. The operator terminated that optional process so the RPM postinstall could continue to `documentserver-generate-allfonts.sh` and `documentserver-flush-cache.sh`. **No default marketplace plugins (drawio, highlightcode, etc.) were installed**; only the base `marketplace` and `v1` plugin directories (plus the plugin manifest files and a leftover temp directory) exist. The core DocumentServer, healthcheck and editor API do not require those optional plugins. This is a documented compromise. |

PostgreSQL, Redis, RabbitMQ and Nginx are dedicated to the ONLYOFFICE service
on node2. The pack does not install, start, stop or reconfigure them, and its
`stop` action left all four units untouched. No existing cluster PostgreSQL
(Hive) or other shared service was used.

## Deployment Operations

All requests below are Ambari operations on cluster `ambari-cluster` unless
noted. "outcome" is the `software_observation.outcome` published by the pack.

| Operation | IDs / result |
| --- | --- |
| `IMPORT onlyoffice/1.0.0.0` | operation `2a65f407-aafc-4024-8b7a-a77a313e406f`, plan `875e2af1-72f5-46b1-99a5-133052b56c57`, generation 97, SUCCEEDED; effective snapshot `ee4a0fb36c1998f9a0c5b8c9f4274f7d96bb3db2461b286798b38cf8b8d809f2` |
| `ENABLE onlyoffice/1.0.0.0` | operation `b574ed74-8e9b-4706-a4e3-3d327a18a001`, plan `c5c19f94-f89a-4964-b595-6ab322470fab`, generation 98, SUCCEEDED; effective snapshot `a51f27accde5a4a250512b3698c12ec26fc28c5a3b646325edf6c7e2828c4d6f`; catalog service ID `180d5be21104fc4e75bb589956c2a0e14755b7411aa258af8939b84ec8053438` (verified via `mpack_services`, enabled true, BIGTOP/3.3.0) |
| `ADD_SERVICE` (classic API) | request 253, task 459 (`ONLYOFFICE_DOCUMENTSERVER`, node2), FAILED; service state `INSTALL_FAILED`. Root cause: the 1.0.0.0 topology key `onlyoffice_server_hosts` did not exist; Ambari reports the real key as `onlyoffice_documentserver_hosts`. |
| `IMPORT onlyoffice/1.0.0.1` | operation `ae93d173-4ffe-4bda-96f0-3e323dd15f25`, plan `216fbac9-ea4d-4bf7-b95d-6573755095b8`, generation 99, SUCCEEDED |
| `UPDATE onlyoffice/1.0.0.0 -> 1.0.0.1` | operation `26e3550d-d2b2-4ba5-89ed-324e50d273ff`, plan `01159d30-cdde-4d0d-8a87-bf289f29b396`, generation 100, SUCCEEDED, `--maintenance`; effective snapshot `67e0e46e77b921ea253b0275bbc998b7af685ca4c1a45e053670d96598a0ab79` |
| `INSTALL` retry (host component state `INSTALLED`) | request 256, task 460, COMPLETED, outcome APPLIED. `software_observation`: action install, definition snapshot `67e0e46e77b921ea253b0275bbc998b7af685ca4c1a45e053670d96598a0ab79`, `downloaded: false` (verified cached RPM), `dependency_test: passed`, `already_installed: false`, package `onlyoffice-documentserver 9.0.2-9.el7 x86_64`, data directory preserved |
| `STOP` (classic API) | request 258, task 461, COMPLETED, outcome APPLIED; definition snapshot `67e0e46e...`; ds units inactive; PostgreSQL/RabbitMQ/Redis/Nginx untouched; data preserved |
| `START` (classic API) | request 259, task 462, FAILED, outcome UNRESOLVED; `configuration_error: ONLYOFFICE did not become healthy after start on node2.ambari-cluster.local:80`; ds units activating. Root causes: `atomic_write` forced `/etc/onlyoffice/documentserver` to root:root 0750 (ds could not read its config), and the pack-created `onlyoffice` user took over `/var/lib/onlyoffice` as 0700. |
| `IMPORT onlyoffice/1.0.0.2` | operation `78439a75-8317-4543-a4a2-8f8066e8867a`, plan `8b00e4c1-c84c-4520-8989-cec1914c59b4`, generation 101, SUCCEEDED |
| `UPDATE onlyoffice/1.0.0.1 -> 1.0.0.2` | operation `415b2ee6-81a4-44d3-b7c4-69d574ebec26`, plan `8bcf9410-7b48-4b85-91a4-88d182c8948d`, generation 102, SUCCEEDED, `--maintenance`; effective snapshot `7d927445e6b6521f0626692f366e93646ba629a6345e2febbce6087f34d25f6a` |
| `STOP` (1.0.0.2) | request 260, task 463, COMPLETED, outcome APPLIED; ds units inactive, dependencies untouched, data preserved |
| `START` (1.0.0.2) | request 261, task 464, COMPLETED, outcome APPLIED; `configuration_applied: true`, `health: true`, `restarted: true`, ds units active, PostgreSQL/RabbitMQ/Redis reachable, definition snapshot `7d927445...` |
| `SERVICE_CHECK` (1.0.0.2) | request 262, task 465, COMPLETED, outcome APPLIED; `health: true`, `editor_asset: true`, `configuration_applied: true`, `jwt_enabled: true`, version `9.0.2`, package `9.0.2-9.el7 x86_64`, units active |
| `VERSION_CHECK` (1.0.0.2) | request 263, task 466, COMPLETED, outcome APPLIED; version `9.0.2`, package `9.0.2-9.el7 x86_64`, pinned RPM SHA-256 |
| `IMPORT onlyoffice/1.0.0.3` | operation `1dc8fb72-7b9c-454e-8bb1-eda849b10708`, plan `4bd61b4a-8528-46c9-8ae2-31f5e6dca531`, generation 103, SUCCEEDED |
| `UPDATE onlyoffice/1.0.0.2 -> 1.0.0.3` | operation `28a4b101-9cf8-498c-bede-40004259e4ab`, plan `fd8dd733-9734-44b6-a29b-9156ce30262e`, generation 104, SUCCEEDED, `--maintenance`; effective snapshot `da77f95cd9955cad4a66cdfc1e6dbf66fd583eadf325b49698c4abfea36541ec` |
| `SERVICE_CHECK` (final, 1.0.0.3) | request 264, task 467, COMPLETED, outcome APPLIED; definition snapshot `da77f95cd9955cad4a66cdfc1e6dbf66fd583eadf325b49698c4abfea36541ec`; `health: true`, `editor_asset: true`, `configuration_applied: true`, `jwt_enabled: true`, version `9.0.2`, package `9.0.2-9.el7 x86_64`, units active, PostgreSQL/RabbitMQ/Redis reachable |
| `VERSION_CHECK` (final, 1.0.0.3) | request 265, task 468, COMPLETED, outcome APPLIED; definition snapshot `da77f95cd9955cad4a66cdfc1e6dbf66fd583eadf325b49698c4abfea36541ec`; version `9.0.2`, package `9.0.2-9.el7 x86_64`, pinned RPM SHA-256 |

No `STOP`/`START` was needed after the 1.0.0.3 update. The service remained
`STARTED`, and `/healthcheck` remained true. The 1.0.0.3 update only changed
display metadata; the 1.0.0.3 service/version checks were executed against the
new active definition snapshot.

On the final 1.0.0.3 catalog, the deterministic service ID for
`release=onlyoffice/1.0.0.3`, `archive=0afb6d1d01514c697c24642d67279d8861b726ae675f5f690b3a6b8df36fd822`,
`service=ONLYOFFICE`, `stack=BIGTOP`, `version=3.3.0` is
`9819d5d13ebd2f08652fd7869b2cfd1a21ffd9f5913f35824ffed860c6d53af1`. The
1.0.0.0 service ID was verified directly from `mpack_services`; the later
IDs are computed by the same catalog digest function shown in
`MpackServiceCatalog`. The active effective snapshot is the authoritative
service-definition identity for the running cluster.

Operational note: one earlier `VERSION_CHECK` POST used a JSON list for the
`hosts` resource filter and was rejected with HTTP 500 (the Ambari audit log
reports `java.util.ArrayList cannot be cast to java.lang.String`). The
corrected request used a string `hosts` value and a `host_component`
operation-level object; the successful final checks are request 263/265 above.

## Final State And Evidence

| Check | Observed result |
| --- | --- |
| Ambari service `ONLYOFFICE` | `STARTED`; maintenance state `OFF`; stack definition display name `OnlyOffice` |
| Ambari component `ONLYOFFICE_DOCUMENTSERVER` | `STARTED`; desired state `STARTED`; stack definition display name `OnlyOffice` |
| Internal identifiers | `ONLYOFFICE` and `ONLYOFFICE_DOCUMENTSERVER` were not renamed |
| Service definition snapshot | `da77f95cd9955cad4a66cdfc1e6dbf66fd583eadf325b49698c4abfea36541ec` |
| Installed RPM | `onlyoffice-documentserver-9.0.2-9.el7.x86_64` |
| RPM source and digest | GitHub `v9.0.2` `onlyoffice-documentserver.x86_64.rpm`; size 640,629,358; SHA-256 `5d6614d7e05b28f87d3a65eda926b8963097c539e431e06bed923a44158612b5`; cached and verified before install |
| `GET /healthcheck` | HTTP 200, body exactly `true` |
| Editor API asset | `GET /web-apps/apps/api/documents/api.js` HTTP 200; file contains `DocsAPI` (8 occurrences) |
| ds systemd units | `ds-docservice.service`, `ds-converter.service`, `ds-metrics.service` all `active` |
| Dependency services | `nginx`, `postgresql`, `rabbitmq-server`, `redis` all `active`; `rabbitmqctl status` OK; Redis `PONG`; PostgreSQL `select 1` = 1 |
| PostgreSQL schema | 2 tables in schema `public` |
| JWT | `token.enable.browser`, `token.enable.request.inbox`, `token.enable.request.outbox` are true; secrets rendered from protected Ambari PASSWORD properties; service check reports `jwt_enabled: true` |
| Config file | `/etc/onlyoffice/documentserver/local.json` exists, `root:ds 0640`; `/etc/onlyoffice/documentserver` is `root:root 0755`; `/var/lib/onlyoffice` is `root:root 0755`; the start marker is present and the service check reports `configuration_applied: true` |
| Nginx | `nginx -t` successful; `/etc/nginx/nginx.conf.pre-onlyoffice` preserves the removed stock default server; `/etc/nginx/includes/ds-cache.conf` generated with a `$cache_tag`; ONLYOFFICE vhost is the effective port-80 server |
| Service check / version check | SERVICE_CHECK request 264/task 467 APPLIED; VERSION_CHECK request 265/task 468 APPLIED |
| Display names | Stack service `display_name: OnlyOffice`; component `display_name: OnlyOffice`; quicklink labels `OnlyOffice` and `OnlyOffice Editor` |
| UI | Not checked in a browser. The cluster service resource does not expose a `display_name` field in its `ServiceInfo` response; the active stack service/component definition does. No Ambari Server restart or `ADD_SERVICE` was needed for the stack definition to report the new name. |

## Executed Checks And Artifacts

Executed in the fix worktree on 2026-12-15:

| Command | Result |
| --- | --- |
| `ambari-mpack --json validate mpacks/onlyoffice` | exit 0; `{"files":14,"name":"onlyoffice","schema_version":1,"validation":"STATIC","version":"1.0.0.3"}` |
| `python3 -m unittest tests.test_onlyoffice` | 22 tests, all passed |
| `python3 -m unittest discover -s tests` | 122 tests, all passed, 1 skipped |
| `ambari-mpack --json build --packs onlyoffice --repository . --output /home/fireflyer/work/onlyoffice-deploy-dist --bundle onlyoffice` | exit 0; archive digest `0afb6d1d01514c697c24642d67279d8861b726ae675f5f690b3a6b8df36fd822`, bundle digest `ce9540eb592ddd005ea9ba21de0a3c249f7f9a4376d47c9763553ec5ff07b015` |

Evidence files retained on the authoring host under `/home/fireflyer/work/`:

- `onlyoffice-import.json`, `onlyoffice-enable.json`,
  `onlyoffice-import-1001.json`, `onlyoffice-update-1001.json`,
  `onlyoffice-import-1002.json`, `onlyoffice-update-1002.json`,
  `onlyoffice-import-1003.json`, `onlyoffice-update-1003.json`
- `onlyoffice-add-service-response.json`, `onlyoffice-add-service-tasks.json`,
  `onlyoffice-reinstall-response.json`, `onlyoffice-reinstall-tasks.json`
- `onlyoffice-installed-tasks.json`, `onlyoffice-started-tasks.json`,
  `onlyoffice-onlyoffice_service_check-tasks.json`,
  `onlyoffice-version_check-tasks.json`
- Build directories `onlyoffice-deploy-dist/` (final 1.0.0.3) and the
  retained `onlyoffice-deploy-dist-1.0.0.0/`, `-1.0.0.1/`, `-1.0.0.2/`

## Known Limits And Remaining Work

- **Optional default plugins were not installed.** The vendor RPM postinstall's
  plugin manager hung on optional plugin fetches from GitHub and was
  terminated so the install could complete. The base `marketplace` and `v1`
  plugin directories exist; the default drawio/highlightcode/etc. plugin
  packages do not. No plugin marketplace behavior was verified.
- **The vendor secure-link secret remains the vendor default.** The ONLYOFFICE
  Nginx config retains `set $secure_link_secret verysecretstring;` and the
  default `storage.fs.secretString`. The pack enables and sets a strong JWT
  secret, but it does not manage the vendor secure-link secret; running
  `documentserver-update-securelink.sh` would modify `local.json` and requires
  a matching pack configuration model. This is a known security hardening gap,
  not a functional failure.
- **The pack does not automate three vendor/operator setup steps.** The
  operator initialized the PostgreSQL schema, ran
  `documentserver-flush-cache.sh` and removed the stock Nginx default server.
  These steps are documented in the package README; the pack's `INSTALL`
  does not perform them and its `service_check` relies on their results.
- **The final 1.0.0.3 `INSTALL` action was not re-run.** The RPM was installed
  by request 256/task 460 under the 1.0.0.1 definition; the 1.0.0.2 and
  1.0.0.3 updates changed the service definition and were exercised by
  STOP/START/SERVICE_CHECK/VERSION_CHECK. The 1.0.0.2 install-specific fix
  (not creating the conflicting OS user) is covered by a unit test and the
  node2 environment cleanup, but not by a fresh final-version `INSTALL` task.
- **Package metadata remains pending.** `source.json` still carries
  `validation_status: IMPLEMENTED_PENDING_ACCEPTANCE` and the README built
  into 1.0.0.3 still uses the "live acceptance is pending" wording. Changing
  those metadata would require a new immutable mpack version; this record is
  the live evidence.
- **No conversion probe was executed.** The acceptance uses the real editor API
  asset (`DocsAPI`) and the live service check; a document conversion with an
  operation-owned test document was not performed. The pack's README also
  describes the conversion probe as not implemented.
- **No HTTPS/TLS acceptance.** The endpoint is HTTP port 80. The pack's HTTPS
  mode requires operator-managed certificates and was not exercised.
- **Not declared or tested:** BIGTOP/3.6.0, ARM64, multi-node, high
  availability, WOPI, enterprise features/trial capabilities and plugin
  marketplace integration.
- **No browser UI acceptance.** All checks were REST/CLI; the Ambari UI was
  not used.

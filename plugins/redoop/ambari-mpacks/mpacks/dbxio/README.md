<!--
Licensed to the Apache Software Foundation (ASF) under one or more
contributor license agreements. See the NOTICE file distributed with
this work for additional information regarding copyright ownership.
The ASF licenses this file to You under the Apache License, Version 2.0
(the "License"); you may not use this file except in compliance with
the License. You may obtain a copy of the License at
http://www.apache.org/licenses/LICENSE-2.0
Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
-->

# DBX Web Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a `DBX` service to a compatible REDOOP 9.2.0
cluster on Rocky Linux 8 x86_64. It installs the official DBX 0.6.81
browser-static archive and runs one DBX Web server. It does not configure
database connections, install DBX `.dbxp` plugins, enable MCP, or change any
existing service.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `dbxio` version `1.0.0.0` |
| Extension / service definition | `DBX/1.0`; service definition version 1.0 |
| Service / component | `DBX` / `DBX_SERVER` |
| Software | DBX `0.6.81` browser-static, x86_64 |
| Build reported by `/api/version` | `0.6.81-beta.20261214.1` |
| Software license | Apache-2.0 at tag `v0.6.81` |
| Source | `https://dl.dbxio.com/releases/stable/v0.6.81/DBX_0.6.81_x64-browser-static.tar.gz?v=0.6.81` |
| Archive SHA-256 / size | `cea7eeddb65cd189eda66e348250ca9d088d5d672ddb9d0352d2832217ec88a2` / 51,807,374 bytes |
| Binary SHA-256 | `bin/dbx-web-bin`: `46f50c6d7103f6949af520bb47a4e068d1378a09c59bd4b900449eb192b45394` |
| Runtime platform | Rocky Linux 8, x86_64, systemd |
| Initial target | `REDOOP/9.2.0`; `other stack versions` is not validated by this pack |
| Topology | one `DBX_SERVER`; no HA, no active/active, no multi-node support |
| Installed software path | `/opt/ambari-dbx/0.6.81` (with `/opt/ambari-dbx/current`) |
| Persistent data path | `/var/lib/ambari-dbx/data` |

The downloaded archive is verified against the pinned size and SHA-256. The
required files `dbx`, `bin/dbx-web-bin` and `README.txt` are verified again
after extraction, and the `dbx-web -> dbx` symbolic link is checked. The
archive contains neither `LICENSE` nor `NOTICE`; this pack carries the upstream
Apache-2.0 LICENSE and the upstream NOTICE under
`extensions/DBX/1.0/services/DBX/package/scripts/third_party/dbx/` and installs
copies into `/opt/ambari-dbx/0.6.81`.

## What Is Installed

`INSTALL` downloads the archive (or uses a verified cache/mirror), extracts it
to `/opt/ambari-dbx/0.6.81`, verifies the pinned members, creates the
unprivileged `dbx` system account and the protected data/configuration
directories, and writes `/etc/ambari-dbx/install-receipt.json`. The archive is
verified again against the receipt when required. The distribution is a
statically linked x86_64 binary with an embedded frontend; the archive does not
contain the `dist/` directory mentioned in its README.

`CONFIGURE` renders `/etc/ambari-dbx/dbx.env` (mode 0600, root-owned), the
root-only runtime descriptor and the systemd unit `ambari-dbx.service`. It
enables the unit but does not start or stop a running service. The environment
file is the only place the login password is written; systemd reads it through
`EnvironmentFile=` and the service unit itself contains no password. Slotting
the environment file is atomic and preserves the previous file on failure.

The managed installation does not use the operating system's package manager
for DBX itself; there is no DBX RPM in the supported repositories. The
`osSpecifics` entries install only the runtime packages needed by the Ambari
service scripts (`python3-dbus`, `python3-gobject-base`, `ca-certificates`).

## Configuration

All service-specific settings live in `dbx-env`:

| Property | Default | Purpose |
| --- | --- | --- |
| `server_host` | empty | Derived from the assigned `DBX_SERVER` host; leave empty. |
| `dbx_port` | `4224` | HTTP listener port; DBX binds on `0.0.0.0`. |
| `dbx_password` | none | Mandatory Ambari PASSWORD login password. Minimum eight characters; control characters are rejected. No generated fallback. |
| `dbx_public_base_path` | `/` | This version accepts only `/`. |
| `dbx_web_captcha` | `off` | `off`, `auto` or `always`. See the CAPTCHA note below. |
| `dbx_web_cookie_secure` | `false` | This version serves HTTP only and accepts only `false`. |
| `dbx_log_level` | `info` | `RUST_LOG` level: error, warn, info, debug or trace. |
| `dbx_disable_password_viewer` | `false` | When true, sets `DBX_DISABLE_PASSWORD_VIEWER=1` so saved connection credentials are not returned to the browser. |
| `source_url` | official URL above | Optional internal mirror of the same archive. It is still verified against the pinned SHA-256 and size. |

The generated environment file sets `DBX_PORT`, `DBX_DATA_DIR`,
`DBX_PUBLIC_BASE_PATH`, `DBX_PASSWORD`, `DBX_WEB_CAPTCHA` and `RUST_LOG`. It
sets `DBX_DISABLE_PASSWORD_VIEWER=1` only when that option is enabled. It never
sets `DBX_DISABLE_PASSWORD`, `DBX_ALLOW_UNSIGNED_PLUGINS` or any undocumented
listener override. Values are quoted for systemd; quotes, backslashes, spaces,
`#`, `$` and `%` in the password are preserved by the systemd EnvironmentFile
parser. Line breaks and NUL are rejected before the file is written.

`DBX_PASSWORD` is applied when DBX starts. The DBX UI's own password change
form affects the running process, but a restart re-applies the Ambari
`dbx_password` value (verified in the lab against DBX 0.6.81). Manage the login
password in Ambari and restart; the service check detects a mismatch when the
running process and the Ambari configuration disagree.

## Lifecycle And Service Check

The implementation uses the repository's `ManagedServiceV2` observer protocol
and writes a structured result for every action. The `DBX_SERVER` component
supports `install`, `configure`, `start`, `stop`, `status`, `service_check` and
the `VERSION_CHECK` custom command.

`start` requires a previously applied configuration, checks for port conflicts,
starts `ambari-dbx.service` when needed, waits for the unauthenticated
`/api/auth/check` endpoint to report `required=true, setup_required=false`, then
logs in with `dbx_password`, reads `/api/version`, and checks that the root page
is the embedded DBX UI. An already-active service is not restarted when its
configuration marker matches and this full probe succeeds. A marker mismatch
causes a restart so a saved configuration is applied.

`stop` stops the unit and never deletes `/var/lib/ambari-dbx/data` or the
configuration directory. `status` requires the unit to be active and
`/api/auth/check` to be reachable. `VERSION_CHECK` verifies the installed
archive/binary, authenticates to the running service, and compares the reported
version string with `0.6.81-beta.20261214.1`.

The service check does **not** use `/healthz`: in DBX 0.6.81 that path falls
back to the SPA HTML with HTTP 200 and is not a health endpoint. The check uses:

1. `GET /api/auth/check` (must be HTTP 200 JSON with `required=true` and
   `setup_required=false`);
2. `POST /api/auth/login` with the configured password and a normal session
   cookie;
3. `GET /api/version` (must report `0.6.81-beta.20261214.1`);
4. `GET /` (must identify the embedded DBX UI).

When the check runs on the assigned `DBX_SERVER` host it also verifies that the
saved configuration digest in the Ambari parameters matches the root-only
runtime descriptor and the last successful start marker. This is how a saved
but unapplied or un-restarted configuration is detected before any password is
submitted. When the check runs on a different host the server-side HTTP checks
still run, but the local marker check is recorded as not checked.

### CAPTCHA limitation

DBX defaults to `DBX_WEB_CAPTCHA=auto`. After one failed login, DBX requires a
CAPTCHA image for subsequent logins, including a login using the correct
password. A service check cannot solve that CAPTCHA. This package therefore
defaults `dbx_web_captcha=off` so the automated service check can authenticate;
DBX's failed-login lockout remains in effect. With `auto` or `always`, the
service check returns an explicit `captcha_invalid` failure rather than claiming
success. Do not describe the service as fully checked in that mode.

## Quick Links, Access And TLS

The Quick Link is `http://<assigned host>:<dbx_port>/` and is generated from
`dbx_port`. The package fixes the public base path to `/`. DBX Web serves plain
HTTP and does not terminate TLS; its HTTP responses include an HSTS header, but
that does not make the connection HTTPS. This package is intended for a trusted
internal network. Do not expose it to an untrusted network or publish the port
without a reviewed TLS reverse proxy and authentication edge.

The Ambari Quick Link and the HTTP check use the host/port reachable inside the
cluster. On a Docker lab, LAN clients generally reach only ports published on
the host, and container recreation/port publishing is outside this package's
authority. Use an SSH tunnel or the separately managed HAProxy/reverse-proxy
layer for browser access from another network; do not treat "service check
passed" as proof that a browser on the LAN can open the link.

The UI is a full DBX workbench. It can open the plugin center, configure MCP,
AI and database connections. This package does not pre-provision connections,
JDBC drivers or `.dbxp` packages and does not enable unsigned plugin
installation. Those capabilities require separate review and credentials.

## Data, Backup And Upgrade

DBX persists connections, settings and related state under
`/var/lib/ambari-dbx/data` (for example `dbx.db`, SQLite WAL files and backup
directories). The directory is mode 0700 and owned by `dbx`; the service unit
uses `UMask=0077`. The data is sensitive because it may contain saved database
credentials. The package treats it as data that must be preserved by `stop`,
uninstall and upgrade.

Back up while the service is stopped:

```sh
systemctl stop ambari-dbx.service
tar -C /var/lib/ambari-dbx -czf /root/ambari-dbx-data-$(date +%Y%m%d%H%M%S).tgz data
systemctl start ambari-dbx.service
```

The initial package pins DBX 0.6.81. A newer release (including the
0.6.82-beta line) is not pulled automatically. Change the software version only
in a new management pack version, with a new archive digest, a cold backup, a
documented DBX data migration check, and a rollback path. Do not overwrite an
already imported management pack version. The package keeps
`/opt/ambari-dbx/<version>` and switches `/opt/ambari-dbx/current`; it does not
delete older installed versions.

## Security And Limitations

- DBX Web uses one shared login password. It has no per-user accounts, roles or
  audit trail in the tested version. Do not represent it as multi-user SSO.
- The password is injected through the process environment because DBX supports
  only `DBX_PASSWORD`. Root and the `dbx` user can read process environment on
  the host; the environment file is root-owned mode 0600. The host is the trust
  boundary.
- The DBX UI can change its login password and other settings. A UI-only
  password change lasts until the next service restart, which re-applies the
  Ambari value; service checks detect the drift. Ambari is the source of truth.
- There is no HA topology, no TLS termination, no multi-instance placement and
  no automatic database connection provisioning.
- `dbx_web_cookie_secure=true` and non-root `dbx_public_base_path` values are
  rejected in this version. They require a separately tested reverse-proxy
  design.
- The `DBX_ALLOW_UNSIGNED_PLUGINS` and server-side MCP/AI flags are deliberately
  not exposed by this package.

## Validation

From the repository root:

```sh
ambari-mpack --json validate mpacks/dbxio
python3 -m unittest tests.test_dbxio -v
python3 -m unittest discover -s tests
ambari-mpack --json build --packs dbxio --repository . --output <new-output-dir> --bundle <bundle-name>
```

The lab acceptance record is in `docs/dbx-acceptance.md` (when present). It
records static validation, unit tests, build digests and the cluster evidence
that was actually collected; unperformed UI or external-access steps are listed
there as unperformed.

## License

DBX is Apache-2.0. The pack includes the upstream LICENSE and NOTICE and the
Apache-2.0 license text at the package root. See `NOTICE` for the attribution
and source details.

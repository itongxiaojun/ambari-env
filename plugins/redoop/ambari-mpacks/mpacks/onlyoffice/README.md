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

# ONLYOFFICE Docs 9.0.2 Service Extension for REDOOP 9.2.0

This schema-1 management pack adds an `ONLYOFFICE` service to a compatible
REDOOP 9.2.0 cluster on Rocky Linux 8 x86_64 with systemd. The Ambari display name for both the service and the
component is `OnlyOffice`; the internal identifiers remain
`ONLYOFFICE` and `ONLYOFFICE_DOCUMENTSERVER`. It manages one
`ONLYOFFICE_DOCUMENTSERVER` component: the official ONLYOFFICE Docs Community
9.0.2 DocumentServer RPM. Nginx, PostgreSQL, RabbitMQ, Redis and the remaining
RPM requirements are explicit external same-host prerequisites. The pack never
installs, starts, stops, reconfigures or deletes those shared dependencies.

This package is implemented and statically checked, but **live acceptance is
pending** (`validation_status` is `IMPLEMENTED_PENDING_ACCEPTANCE`). The stock
Rocky 8.10 repositories do not provide all of the RPM requirements; see
[Dependencies And OS Conclusion](#dependencies-and-os-conclusion).

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `onlyoffice` version `1.0.0.4` |
| Extension / service definition | `ONLYOFFICE/1.0`; service definition version 1.0 |
| Service / component | `ONLYOFFICE` / `ONLYOFFICE_DOCUMENTSERVER` |
| Service / component display name | `OnlyOffice` / `OnlyOffice` (internal identifiers remain `ONLYOFFICE` / `ONLYOFFICE_DOCUMENTSERVER`) |
| Software | ONLYOFFICE Docs Community (DocumentServer) `9.0.2` |
| Software license | AGPL-3.0 (Community Edition; no enterprise features) |
| Source | GitHub Release `v9.0.2`, published 2025-06-26, `onlyoffice-documentserver.x86_64.rpm` |
| Runtime platform | Rocky Linux 8, x86_64, systemd |
| Initial target | REDOOP/9.2.0; other stack versions, ARM64, multi-node and HA are not declared |
| Topology | one `ONLYOFFICE_DOCUMENTSERVER`; no high availability |
| Config types | `onlyoffice-env` (basic settings) and `onlyoffice-settings` (content editor for `local.json`) |

## Source And RPM Verification

The pinned RPM is:

- URL: `https://github.com/ONLYOFFICE/DocumentServer/releases/download/v9.0.2/onlyoffice-documentserver.x86_64.rpm`
- Size: 640,629,358 bytes
- SHA-256: `5d6614d7e05b28f87d3a65eda926b8963097c539e431e06bed923a44158612b5`

The digest was verified on 2026-12-14 against the digest published on the
GitHub release's expanded-assets page for `v9.0.2`; the HTTP response also
reported `content-length: 640629358`. A previous download attempt left an
incomplete copy at `/var/tmp/onlyoffice-verify/onlyoffice-documentserver.x86_64.rpm`
(200,323,295 bytes, SHA-256
`776f8cb101d3c433bd9075757d20a7ac552c8ed81296f747dff5aab3f405429f`). That
incomplete file is **not** the pinned asset and must not be used. The pack
downloads or accepts a pre-seeded complete file and always verifies the pinned
size and SHA-256 before invoking `rpm`.

The package header was checked on Rocky Linux 8.10 with `rpm -qpR`: package
`onlyoffice-documentserver 9.0.2-9.el7 x86_64`; `Requires` includes
`nginx >= 1.3.13`, `/usr/bin/psql`, `msttcore-fonts-installer`,
`xorg-x11-server-Xvfb`, `liberation-mono-fonts`, `gtk3`, `libXScrnSaver`,
`libXtst`, `alsa-lib`, `atk`, `vim-common` and `wget`. It does **not** require
the `postgresql-server`, `rabbitmq-server` or `redis` service packages.

## Dependencies And OS Conclusion

**Conclusion: RHEL 8 is theoretically supported, but Rocky Linux 8.10 default
or offline repositories cannot satisfy the complete dependency set.** Packages
observed in the Rocky 8.10 base repositories are nginx 1.14.1,
postgresql-server 10.23, redis 5.0.3, `xorg-x11-server-Xvfb` and
`liberation-mono-fonts`. `rabbitmq-server` and `msttcore-fonts-installer` were
not available there. Upstream installation documentation asks for NGINX 1.30 or
newer, while the 9.0.2 RPM header itself requires only nginx >= 1.3.13 and the
base repository provides 1.14.1. This version-matrix difference has not been
resolved against a live deployment.

The package therefore does not claim that `INSTALL` can succeed on a stock
Rocky 8.10 host. Before a live rollout, provision RabbitMQ and the core-font
installer from an approved source, supply the remaining RPM requirements, and
verify nginx compatibility. Prefer an approved container/OCI deployment or
externally managed dependency services when the host's base repositories cannot
be closed. This is why `source.json` keeps
`validation_status: IMPLEMENTED_PENDING_ACCEPTANCE`.

| Dependency | Ownership and boundary |
| --- | --- |
| nginx | Shared external prerequisite. The ONLYOFFICE RPM may add its own vhost; this pack does not edit, start, stop or restart Nginx configuration. `start` and `service_check` require `nginx.service` to be active. Operator-owned TLS termination and certificates remain outside this pack. |
| PostgreSQL (`postgresql-server`) | Shared external prerequisite. The ONLYOFFICE database and role must be provisioned by the operator. The pack never creates, drops, resets or migrates database data and never starts or stops PostgreSQL. The configured host/port must be reachable and (for local endpoints) `postgresql.service` must be active. |
| RabbitMQ (`rabbitmq-server`) | Shared external prerequisite, not in the Rocky 8.10 base repositories. The vhost and user must be provisioned by the operator. The pack does not change broker state and does not start or stop RabbitMQ. |
| Redis (`redis`) | Shared external prerequisite. A password is mandatory in this pack and must be provisioned on Redis; the pack does not modify Redis. The ONLYOFFICE API documentation describes the Redis section as ioredis `RedisOptions`, so `redis.password` is modeled, but that key has not been verified against a live 9.0.2 deployment. |
| fonts, Xvfb, gtk3, X libraries, `wget`, `/usr/bin/psql` | RPM requirements. `INSTALL` runs `rpm -Uvh --test` and refuses to install if any are missing; it reports the missing requirement names. The pack does not install them on the operator's behalf. |
| `ds-docservice.service`, `ds-converter.service`, `ds-metrics.service` | DocumentServer internals managed by this pack. `start` and `stop` act on these three units only. |
| PostgreSQL, RabbitMQ, Redis, Nginx data | Never written or deleted by this pack, including on stop. |

The ONLYOFFICE RPM's own post-install scripts may initialize a local database,
broker objects or an Nginx vhost. That vendor behavior is outside this pack's
control. Confirm it is safe on the target host and with any shared dependencies
before invoking `INSTALL`; do not assume the pack can prevent vendor scripts
from making those changes.

## Install

`INSTALL`:

1. Requires Rocky Linux 8 x86_64 and a systemd host.
2. Downloads the pinned RPM over HTTPS to
   `/var/cache/ambari-mpacks/onlyoffice/onlyoffice-documentserver.x86_64.rpm`,
   or reuses a pre-seeded cache, verifying size and SHA-256. `source_url` may
   point to an HTTPS mirror of the same file; the same digest is enforced.
3. Runs `rpm -Uvh --test` to verify all RPM requirements and fails with the
   missing requirement names at stage `dependencies` without modifying
   configuration.
4. Keeps an existing `/etc/onlyoffice/documentserver/local.json` in the
   protected backup `/etc/onlyoffice/ambari/local.json.original` (mode 0600).
5. Installs the RPM, then verifies that
   `onlyoffice-documentserver` is exactly `9.0.2-9.el7` `x86_64`.
   Another installed version is refused.
6. Does not start dependencies or DocumentServer. It is idempotent when the
   pinned build is already installed.

The pack never deletes `/var/www/onlyoffice/Data` or any user documents.

## Live Deployment Operator Prerequisites

`INSTALL` installs and verifies the pinned RPM but does not run the vendor's
first-run configuration helpers. On the assigned host, after `INSTALL` and
before `START`, the operator must:

1. Initialize the PostgreSQL schema with the configured DB role:
   `psql -h <db_host> -U <db_user> -d <db_name> -f /var/www/onlyoffice/documentserver/server/schema/postgresql/createdb.sql`.
   The pack never drops, rewrites or migrates database data.
2. Run `/usr/bin/documentserver-flush-cache.sh` once. It creates
   `/etc/nginx/includes/ds-cache.conf` and renders the editor API
   (`api.js`). Without it nginx rejects the unknown `$cache_tag` variable and
   the API asset is empty.
3. Make the ONLYOFFICE vhost the effective port-80 server. On a stock Rocky 8
   nginx installation remove or disable the stock `default_server` block in
   `/etc/nginx/nginx.conf`; otherwise it conflicts with the vendor vhost's
   IPv6 `default_server`, and `/healthcheck` reaches the stock default server.
4. The vendor RPM's post-install `documentserver-pluginsmanager.sh` may spend a
   long time refreshing optional default plugins from GitHub. This optional
   step is outside the health and version checks.

The vendor RPM creates the `ds` user and owns `/var/lib/onlyoffice`. Starting
with version 1.0.0.2 the pack does not create a separate `onlyoffice` OS user:
that user's home `/var/lib/onlyoffice` previously shadowed the vendor directory
with mode 0700 and broke the `ds` user's access.

## Configuration

`onlyoffice-env` holds the basic settings:

| Property | Purpose |
| --- | --- |
| `server_host` | Derived from the assigned `ONLYOFFICE_DOCUMENTSERVER` host; leave empty |
| `scheme` | `http` or `https`; for `https` the certificate must validate against the OS trust store (insecure TLS is never enabled) |
| `port` | Port of the operator-owned Nginx vhost used by the service check (default 80) |
| `jwt_secret` | Mandatory Ambari PASSWORD; at least 32 characters, no weak/example defaults |
| `db_host`, `db_port`, `db_name`, `db_user`, `db_password` | PostgreSQL connection; `db_password` is a mandatory PASSWORD of at least 12 characters |
| `rabbitmq_host`, `rabbitmq_port`, `rabbitmq_vhost`, `rabbitmq_user`, `rabbitmq_password` | RabbitMQ connection; password is mandatory and must be at least 12 characters |
| `redis_host`, `redis_port`, `redis_password` | Redis connection; password is mandatory and must be at least 12 characters |
| `source_url` | Optional HTTPS mirror of the pinned RPM |

`onlyoffice-settings` is a full content editor for the native
`/etc/onlyoffice/documentserver/local.json`. The default content contains
placeholders such as `${ONLYOFFICE_JWT_SECRET}`, `${ONLYOFFICE_DB_PASSWORD}`,
`${ONLYOFFICE_REDIS_PASSWORD}` and `${ONLYOFFICE_RABBITMQ_URL}`. At configure
time these are replaced from the basic settings. The content editor may be
edited, but the JSON must retain the managed connection placeholders. JWT
enable flags (`token.enable.browser`, `token.enable.request.inbox` and
`token.enable.request.outbox`) must remain `true`, and the four JWT secret
fields must reference `${ONLYOFFICE_JWT_SECRET}`. Hard-coded secrets, unknown or
malformed placeholders, empty required values, wrong backends and
duplicate JSON keys are rejected before the existing file is touched.

`local.json` is written atomically in the same directory and fsynced. The
previous file is preserved in the protected backup. The rendered file is owned
by root and readable by the `ds` group with mode 0640 (or mode 0600 when no
`ds` group exists). Secret values are never placed in logs, command arguments,
observations or JSON HTTP responses. A marker at
`/etc/onlyoffice/ambari/started.json` stores only the SHA-256 of the applied
`local.json`; a saved configuration that differs from the file, or a file whose
digest differs from the marker, is reported as not applied.

## Paths And Lifecycle

| Path | Purpose |
| --- | --- |
| `/etc/onlyoffice/documentserver/local.json` | Native managed override configuration |
| `/etc/onlyoffice/ambari/local.json.original` | Protected copy of a pre-existing local.json (first write only) |
| `/etc/onlyoffice/ambari/started.json` | Configuration digest marker for saved-but-not-restarted detection |
| `/var/cache/ambari-mpacks/onlyoffice/` | Verified cached RPM |
| `/var/www/onlyoffice/Data` | Persistent user documents; never deleted by this pack |
| `/var/log/onlyoffice` | Native DocumentServer logs (operator-visible; not managed) |

The runtime implements `install`, `configure`, `start`, `stop`, `status`,
`service_check` and the `VERSION_CHECK` custom action. `start` requires the
shared dependencies to be active/reachable, verifies the saved configuration,
and does not restart an already active, healthy service with the applied
configuration. When configuration is pending or the service is unhealthy it
stops and starts only the three DocumentServer units, waits for
`/healthcheck`, then writes the digest marker. `stop` stops only those three
units; it never stops Nginx, PostgreSQL, RabbitMQ or Redis. `status` requires
all three DocumentServer units to be active.

The pack does not edit Nginx. Changing the listener or enabling HTTPS requires
operator changes to the native Nginx vhost and certificates. `scheme` and
`port` only tell the pack which endpoint to check.

## Service Check

`service_check` resolves the assigned server host from Ambari topology and
verifies, in order:

1. The installed RPM is exactly `onlyoffice-documentserver 9.0.2-9.el7 x86_64`.
2. `local.json` matches the saved configuration and the start marker, so a
   saved-but-not-restarted configuration fails with stage `configuration`.
3. JWT is enabled and the rendered secrets match the protected settings.
4. The three DocumentServer systemd units are active; local dependency units
   (`nginx`, `postgresql`, `rabbitmq-server`, `redis`) are active and the
   PostgreSQL/RabbitMQ/Redis endpoints are reachable.
5. `GET <scheme>://<assigned-host>:<port>/healthcheck` returns `true`.
6. The editor API asset `/web-apps/apps/api/documents/api.js` is served and
   contains `DocsAPI`.

Failures identify the host, endpoint/path, unit or stage. Credentials never
appear in observations. A dedicated conversion probe that creates and removes
an operation-owned test document is **not implemented** in this revision; live
editor/conversion acceptance remains pending.

## Security And Known Limits

This is lab/Community scope. ONLYOFFICE Docs is AGPL-3.0; this management pack
does not bundle or relicense the software and does not enable enterprise
features, the administration panel, plugins or trial capabilities. It declares
no other stack versions support, no ARM64, no multi-node topology, no high availability
and no WOPI or connector integration. HTTP is the default endpoint; HTTPS
requires operator-managed Nginx certificates, and certificate verification is
never disabled. JWT is mandatory. The pack has not completed live installation
or acceptance on Rocky 8.10 because the default/offline repositories cannot
satisfy the complete RPM dependency set; see
`docs/onlyoffice-acceptance.md` for the current blocker and pending evidence.

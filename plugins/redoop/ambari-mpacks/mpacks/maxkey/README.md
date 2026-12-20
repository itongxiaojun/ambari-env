<!--
Licensed to the Apache Software Foundation (ASF) under one
or more contributor license agreements. See the NOTICE file
distributed with this work for additional information
regarding copyright ownership. The ASF licenses this file
to you under the Apache License, Version 2.0 (the
"License"); you may not use this file except in compliance
with the License. You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
-->

# MaxKey 4.2.0 Multi-Node Management Pack

MaxKey 4.2.0 (Apache-2.0) IAM/SSO service extension for Apache Ambari
REDOOP/9.2.0 on Rocky Linux 8 x86_64. The package is `maxkey/1.1.0.2`, the
extension is `MAXKEY/1.0`, the service definition version is `1.0`, the service
is `MAXKEY`, and its component `MAXKEY_SERVER` has cardinality `1+`.

Every assigned `MAXKEY_SERVER` host runs the complete application role: the
authentication backend and management backend on loopback ports plus an nginx
gateway on the external port. All nodes share an external OceanBase database
(MySQL protocol) provided by the required `OCEANBASE` service and share the JWT
secrets configured as Ambari PASSWORD properties. This package installs no
MySQL server and does not create OceanBase tenants, databases or accounts by
itself.

Release history: `1.1.0.0` introduced the multi-node `1+` topology;
`1.1.0.1` fixed the first-start marker order; `1.1.0.2` enforces the 512-bit
JWT key strength required by MaxKey 4.2.0's HS512 signer and adds a live
captcha-generation check to the service check.

The first lexicographically sorted assigned host is the schema bootstrap host.
It imports the MaxKey schema and initializes the administrator only when
needed, then writes a cluster-readiness marker into the plugin-owned
`ambari_maxkey_meta` table. Peer hosts wait for that marker before starting
their local units. Every gateway serves its assigned host URL when
`external_url` is empty; set `external_url` to a sticky-session load-balancer
URL when a single SSO endpoint is required. No load balancer, shared session
store or Redis is provisioned by this package.

## Sources and pinned integrity

| Item | Value |
| --- | --- |
| Software / license | MaxKey 4.2.0 / Apache-2.0 |
| Installed Linux program archive | `maxkey-4.2.0-linux-x64.tar.gz` |
| Program archive mirror | `http://192.168.100.103:8081/repository/raw/ambari-env/maxkey/4.2.0/maxkey-4.2.0-linux-x64.tar.gz` |
| Program archive size | `375588349` bytes |
| Program archive SHA-256 | `c8d4d7cb798e2936eb0066da8007fd9c44bb0d0dee5fc25ba27acbf333683a40` |
| Program archive SHA-512 | `37455fb25bfd30534685c37f139095f2f0ee499f6f3c2b752b2c078947a6de47613d80a61d5f021defd7bf608da27d2f52871225f9f5f840b86490de481ae733` |
| Schema SQL mirror | `http://192.168.100.103:8081/repository/raw/ambari-env/maxkey/4.2.0/maxkey-4.2.0.sql` |
| SQL size | `11540632` bytes |
| SQL SHA-256 | `a19b7af226e8f3b08704a31acee364bc4042446a88d96eaef922014c466b9dd3` |
| SQL SHA-512 | `73d298a267207c00f8eab3fa3b92208a2c519fa9cece0a897d4b0d139f0bfecb0f237fdee3f4cc019ccf3853039e23aa8767e2d8a2582a98b1af45a88216aa74` |

The upstream official Windows release archive provided by the user remains
recorded as provenance in `source.json`:
`http://192.168.100.103:8081/repository/raw/maxkey/MaxKey-v4.2.0.zip`, size
`544237457` bytes, SHA-256
`b9de1373424182ac15a5b3bed727ad3b13f29ffdd13e45db386cca480c086114`, SHA-512
`557ab96519a2b53c92d8cec906711bcae0cb000f72a827d276fbc3baf3745aa94fbbdfeb3224013242a10a0884ddb0ed85ca02f5b7718b32f8d7cc824c847657`.

The installed Linux program archive is a deterministic tar.gz built from only
the selected cross-platform members of that official ZIP: two Spring Boot jars,
two prebuilt Angular frontends, `LICENSE`, `NOTICE` and
`3rdpartylicenses.txt`. Members are sorted with normalized uid/gid/mode/mtime
and gzip metadata; no directory, link or Windows entry is present. The
upstream ZIP's Windows JDK, MySQL, nginx binaries, batch scripts and demo
applications are never extracted or executed. The schema SQL is downloaded
separately because the upstream archive does not contain it.

The installer verifies program-archive SHA-512/SHA-256/size, rejects traversal,
non-regular and duplicate members, checks required files, verifies each jar and
frontend index against pinned SHA-256, checks the complete frontend tree via its
receipt digest, and only then atomically renames the staged app into place.
`sql/maxkey.sql` is copied from the separately verified SQL artifact into the
app tree. A failed or interrupted download uses `.part-*` files and does not
replace an existing installation.

## Nodes, ports and paths

- `MAXKEY_SERVER` cardinality `1+`; `maxkey_server_hosts` is a required sorted
  host list. `maxkey_hosts` may be left empty for Ambari topology injection or
  must exactly match the assigned list.
- Every assigned host runs three systemd units:
  `ambari-maxkey.service` (authentication backend, loopback `19527`, context
  `/sign`), `ambari-maxkey-mgt.service` (management backend, loopback `19526`,
  context `/maxkey-mgt-api`) and `ambari-maxkey-gateway.service` (nginx,
  gateway port `9527`).
- The three ports must be distinct and are the same on every node.
- External database endpoint: `database_host` defaults to the first sorted
  host from Ambari topology `oceanbase_server_hosts`; `database_port` defaults
  to `2881`. It may be set explicitly to a reachable observer or OBProxy host.
- Per-host paths: data `/var/lib/ambari-maxkey`, logs
  `/var/log/ambari-maxkey`, config `/etc/ambari-maxkey`, app
  `/opt/ambari-mpacks/maxkey/4.2.0`, cache `/var/cache/ambari-maxkey`.
- The first sorted assigned host is `bootstrap_host`. Peers poll for the
  database marker; if the bootstrap host cannot complete schema import within
  `600` seconds, peer start fails with an explicit readiness error.
- `maxkey.server.persistence=0` is InMemory. Captcha/momentary state and HTTP
  sessions are therefore node-local. A load balancer fronting multiple
  gateways must use sticky sessions, or clients must stay on one node; the
  package does not provision Redis or shared session storage. JWT signing
  secrets are shared across nodes.

## Database prerequisites

The existing `OCEANBASE` service is required and supplies
`oceanbase_server_hosts`. The configured `database_name` and `database_user`
are not created or altered by this package; the bootstrap host can create the
database with DDL privileges when it is missing, but a dedicated pre-created
database and account are recommended. The account needs DDL and DML privileges
on `database_name`, including CREATE for the first schema import and the
plugin-owned `ambari_maxkey_meta` readiness table:

- Required DDL/DML: CREATE, ALTER, DROP, INDEX, INSERT, UPDATE, DELETE, SELECT
  on `database_name` as needed for the schema import and runtime.
- MaxKey tables are named `mxk_*`. The package adopts an existing schema when
  `mxk_userinfo` exists; any `mxk_*` tables without `mxk_userinfo` are refused.
- Unrelated tables in the same schema are preserved. A failed first import
  removes only `mxk_*` tables that existed after it started; it never removes
  the marker table because the marker is written only after successful
  initialization.
- Schema import uses the `mariadb`/`mysql` command-line client with a temporary
  `0600` defaults file; the password is not an argument or observation.
  PyMySQL is used for parameterized checks and administrator updates. The
  upstream SQL contains raw binary bytes that are not valid UTF-8, so a text-only
  PyMySQL import is intentionally not used.

## Configuration types

- `maxkey-env` (20 properties): `maxkey_hosts`, `gateway_port`, `sign_port`,
  `mgt_port`, `data_directory`, `log_directory`, `database_host`,
  `database_port`, `database_name`, `database_user`, `database_password`,
  `admin_password`, `jwt_secret`, `jwt_refresh_secret`, `external_url`,
  `java_home`, `jvm_min_mb`, `jvm_max_mb`, `maxkey_source_url`,
  `sql_source_url`.
  - `database_password`, `admin_password`, `jwt_secret`,
    `jwt_refresh_secret` are Ambari PASSWORD properties.
  - Database/admin passwords require 12-128 characters and at least three
    character classes. JWT secrets require 86-512 unpadded Base64URL characters
    from `A-Za-z0-9_-` whose decoded value is at least 64 bytes (512 bits), must
    differ from each other and from the database/admin passwords. Generate them
    with a CSPRNG, for example 128-character `secrets.token_urlsafe(96)`; all
    nodes receive the same shared JWT values. MaxKey 4.2.0's `Hmac512Service`
    Base64URL-decodes these values before building its HS512 signer; a shorter
    value (for example the earlier 48-character default) yields a signer that
    only supports HS256, makes the captcha endpoint return a failure code and
    causes the Chrome login page to reload continuously.
  - `external_url` is optional http(s)://host[:port]; empty derives each node's
    own `http://<local-host>:<gateway_port>`. A unified multi-node endpoint
    needs an operator-provided sticky load balancer and matching `external_url`.
- `maxkey-config` — native `application-maxkey.properties` content with managed
  placeholders. `server.address = 127.0.0.1` and the JWT/datasource/URL managed
  keys are fixed by the package; edits to managed values fail validation.
- `maxkey-mgt-config` — native `application-maxkey-mgt.properties` content with
  management-specific paths and the same managed security/datasource model.
- `maxkey-gateway-config` — native nginx configuration with managed ports,
  directories, frontend root and loopback proxy upstreams. Unknown or removed
  placeholders (such as `mysql_port`) are rejected.

JWT secrets are supplied from Ambari configuration (no host-local JWT files);
they are rendered only into the protected native properties files. The initial
admin password is applied as bcrypt to the upstream `admin` row when the schema
is first initialized. A per-host `admin-password.sha256` fingerprint locks the
configured initial value after that point; later admin password changes belong
in the MaxKey console. The database password is not rotated by the package:
change it in OceanBase first, then in Ambari and restart all nodes.

## Lifecycle and service check

- `install`: verified program/SQL download, selective tar extraction and
  pinned receipt, JDK 21 discovery, nginx check, `maxkey` OS account creation
  and directory setup. One shared app/receipt is installed on each host.
- `configure`: renders and validates all native content, writes protected
  config, `runtime.json`, and three systemd units on the current host; validates
  nginx with `nginx -t` as the `maxkey` user. Saved configuration is not
  reported as applied until restart writes the started marker.
- `start`: on the bootstrap host ensures the database/schema/admin and writes
  the readiness marker; on a peer waits for the marker, adopts admin state,
  then starts its own backend, management backend and gateway. Ports must be
  free; the action is idempotent when local units, endpoints, database marker
  and digest already match. A failed start stops the local units.
- `stop`: stops local units gateway → management → backend in reverse order;
  data, logs, database and receipts are preserved.
- `status`: requires the three local units active.
- `check`: on an assigned host verifies local admin fingerprint, app receipt,
  configuration digest/marker and units; on any host verifies the shared
  database schema/marker/admin bcrypt state, then HTTP-checks the login
  initialization payloads and both frontends on **every assigned node**.
  Login checks accept MaxKey 4.2.0's `{code:0,data:{captcha,inst,state}}`
  wrapper with a null or bounded string `state`; no captcha, state or token is
  returned in observations. A service check dispatched to an unassigned host
  skips local JDK/unit/config verification and still checks every assigned
  gateway.
- `version`: returns the current host's app receipt, JDK and nginx versions and
  configured database endpoint metadata; it does not modify the DB.

## Security and boundaries

- Every node runs the service account `maxkey` (non-root system account,
  `/sbin/nologin`); config files are group-protected and secrets are never
  logged, returned, passed in command arguments, or stored in the repository.
- JWT secrets, database password and admin password are Ambari PASSWORD
  properties. They are not in rendered `runtime.json`, receipts, markers or
  observations.
- This pack provides only HTTP. No bundled MySQL, database user/tenant
  management, HA/failover, load balancer, shared Redis/session store, TLS,
  OBProxy routing, backup automation, schema upgrade path, Kerberos/LDAP
  realm, or upstream upgrade is provided. Windows entries are never deployed.
- The `MAXKEY_SERVER` cardinality is `1+`, but all nodes are independent
  application gateways sharing the database and JWT signing keys. They are not
  a single active-active session cluster without sticky routing.

## Validation and publication

Focused tests cover metadata, multi-host topology, per-host URLs, shared JWT
policy, config rendering/digests, safe tar extraction, pinned install receipts
and tamper detection, bootstrap/peer marker flow, database checks, OS account
creation, login endpoint parsing and captcha endpoint generation. The package
is validated and built with the repository's `ambari-mpack` tool and published
as a versioned mpack and bundle to Nexus `ambari-env/maxkey/1.1.0.2/`; the program archive and SQL are
published under `ambari-env/maxkey/4.2.0/`. The latest live cluster evidence is
recorded in the repository's `docs/maxkey-acceptance.md`.

## License

The pack scripts and documentation are Apache-2.0. MaxKey is Apache-2.0; the
upstream release archive's `LICENSE`, `NOTICE`, and `3rdpartylicenses.txt` are
retained inside the installed app home. OceanBase, nginx, MariaDB client, JDK,
and other runtime dependencies remain under their respective licenses.

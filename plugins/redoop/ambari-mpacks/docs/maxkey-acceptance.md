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

# MaxKey 4.2.0 Multi-Node Management Pack Acceptance Record

Date: 2026-12-17 (Asia/Shanghai)

**Current live status: `DEPLOYED` / accepted for the two-node lab topology.**
Final package `maxkey/1.1.0.2`, extension `MAXKEY/1.0`, service `MAXKEY`,
component `MAXKEY_SERVER` cardinality `1+`, target stack `BIGTOP/3.3.0` on
Rocky Linux 8 x86_64. The service is `STARTED` on `node1` and `node3`; the
active definition snapshot is
`9a75365169350212e611a594829ab53537537fece6743a52f00cffdb0cd13324`
(generation 228). The final service check (request 792, task 1631) and both
version checks (requests 793/794, tasks 1632/1633) are `APPLIED`.

This live section supersedes the historical single-node `1.0.0.0` record
below. The packaged `source.json` still carries
`validation_status: IMPLEMENTED_PENDING_ACCEPTANCE` because changing it
would require another package version; the authoritative live status is this
document.

## Final topology and runtime

| Item | Value |
| --- | --- |
| Ambari | `http://127.0.0.1:28080`, cluster `ambari-cluster` (ID 2), `BIGTOP-3.3.0` |
| Final pack | `maxkey/1.1.0.2` (imported; `maxkey/1.1.0.0` and `1.1.0.1` are historical Nexus uploads) |
| Service / component | `MAXKEY` / `MAXKEY_SERVER`; `1+`; assigned hosts `node1.ambari-cluster.local`, `node3.ambari-cluster.local` |
| Bootstrap host | `node1.ambari-cluster.local` (first sorted assigned host); `node3` is a peer |
| Database | existing `OCEANBASE` service, OceanBase CE 4.4.2.3 at `node2.ambari-cluster.local:2881` (MySQL protocol); schema `maxkey`; account `maxkey` with `ALL PRIVILEGES` on `maxkey.*` only |
| Deployment secrets | `/home/fireflyer/.config/maxkey.env`, mode `0600`; database/admin passwords and the two shared JWT secrets are not reproduced here or in logs |
| Runtime | JDK 21.0.13.1 (`java-21-openjdk-headless`), nginx 1.14.1, three systemd units per host (`ambari-maxkey`, `ambari-maxkey-mgt`, `ambari-maxkey-gateway`) |
| Ports | gateway `9527`; backend loopback `19527`; management loopback `19526` |
| Paths | app `/opt/ambari-mpacks/maxkey/4.2.0`; config `/etc/ambari-maxkey`; data `/var/lib/ambari-maxkey`; logs `/var/log/ambari-maxkey` |
| Service config | version 3, tag `MAXKEY_HS512_JWT_FIX_1797445334551820`, 20 `maxkey-env` properties |
| Browser-facing URLs | `http://node1.ambari-cluster.local:9527/maxkey/` and `http://node3.ambari-cluster.local:9527/maxkey/` (same gateway port on both hosts) |

## Package changes and version history

- `1.1.0.0` introduced the multi-node `1+` topology, shared JWT secrets as
  Ambari PASSWORD properties, the first-sorted-host bootstrap and
  `ambari_maxkey_meta` readiness marker, peer waiting, and all-node gateway
  checks. Its first live start (request 735) failed on both hosts because
  `start_service` checked the applied-configuration marker before writing it
  (`MaxKey has not loaded the saved runtime configuration`). It was never
  left as the active live provider.
- `1.1.0.1` fixed the first-start marker ordering and added the regression
  test, but it still accepted 48-character Base64URL JWT secrets. It was
  built/imported as an interim artifact and superseded by `1.1.0.2`.
- `1.1.0.2` is the final package. It requires JWT secrets to be 86-512
  unpadded Base64URL characters whose decoded value is at least 64 bytes
  (512 bits), and extends the service check with a real login captcha
  generation check (`/sign/captcha?_allow_anonymous=true&captcha=TEXT`).
  This is the fix for the Chrome login-page flicker.

## Chrome flicker root cause and fix

The original deployment generated 48-character Base64URL JWT secrets
(`secrets.token_urlsafe(36)`), which decode to 36 bytes. MaxKey 4.2.0's
`Hmac512Service` Base64URL-decodes the configured secret and constructs a
Nimbus `MACSigner` for an `OctetSequenceKey` with algorithm `HS512`. With a
sub-512-bit key, Nimbus exposes only `HS256`; the captcha endpoint's
`AuthJwtService.genRandomJwt` then attempts `HS512` signing and throws:

`com.nimbusds.jose.JOSEException: The HS512 algorithm is not allowed or supported by the JWS signer: Supported algorithms: [HS256]`

`ImageCaptchaEndpoint` catches the failure and returns a failure `Message`
(code `2`). The Angular login component calls `window.location.reload()`
whenever `/sign/captcha` returns a non-zero code, so the login page reloads
continuously. The backend exception was confirmed in the live MaxKey log;
the captcha endpoint was confirmed returning code `2` before the fix.

The fix rotates both JWT secrets to 128-character CSPRNG Base64URL values
(96 decoded bytes), applies them through Ambari config version 3, and
enforces the decoded-length requirement in the management pack. The service
check now calls the captcha endpoint on every assigned host and requires
code `0` with a non-empty image. Live evidence after the fix:

- service check request 792: both node1 and node3 captcha responses have
  `http_status: 200`, `response_code: 0`, `image_present: true`;
- headless Chrome (`/usr/bin/google-chrome` through Playwright, 1280×900)
  loaded both `node1` and `node3` login pages for about 9.6 seconds each:
  **1 document `load` event**, SPA route transitions to
  `/maxkey/#/passport/login`, one `/sign/captcha` response with code `0`
  and an image, zero `pageerror` events, and no reload loop;
- screenshots: [node1 login page](maxkey-login-fixed-chrome-node1.png) and
  [node3 login page](maxkey-login-fixed-chrome-node3.png).

This was a browser page-load/captcha verification; an interactive
administrator login was not submitted in this pass.

## Ambari lifecycle evidence

| Step | Identity | Result |
| --- | --- | --- |
| Import `1.1.0.2` | operation `c327fca2-944a-4e04-933e-ac4202c87681`; plan `17550442-7ea7-445e-a7f9-bf454c7aa20f`; digest `3e6ccd258e55a61252be246a19238e3bfd4fc18f8a84bf03787cf63b7b027e68` | `SUCCEEDED`; generation 227; effective snapshot `350963fa120c382de6b62f45ce200c7b53ad022b627daa7c27aabdac2f16dbe2` (active definitions unchanged by import) |
| UPDATE `maxkey/1.1.0.0` in place with the 1.1.0.2 archive | operation `2f3ad5f1-0437-4325-ad32-2dda42a78fae`; plan `3c9da295-de82-4a6a-bb6a-236bfb376e20`; digest `9e53eed99ba88dd6d563070e917eb0175d54b7647693c201832eba59c48e790f` | `SUCCEEDED`; generation 228; maintenance required/submitted; previous snapshot `350963fa…`; effective snapshot `9a75365169350212e611a594829ab53537537fece6743a52f00cffdb0cd13324`; archive digest `b776d45d427c8f7b7e9be12e5d4d8fef4d8be3b08feb9cc0f60fdb46f26ccc68` |
| Add node1 host component after an earlier removal outside this change | `POST /api/v1/clusters/ambari-cluster/hosts?Hosts/host_name=node1.../host_components`; install request 789, task 1627 | `COMPLETED`; `INSTALLED`; active snapshot `9a753651…`; observed `assigned_hosts` node1+node3 |
| Stop / start to apply two-node topology and the new config | stop request 790/task 1628; start request 791/tasks 1629 (node1) and 1630 (node3) | both `COMPLETED`; node1 bootstrap, node3 peer; both `configuration_applied=true`; both `STARTED`; configuration digests `f4cb5f33b06fc22263923dc005d19b766cfcd599e5ce5df12360ecb8740eb800` (node1) and `83ff03db25f5deca2d014ce4f13b39a7536c2b94f588aaf39cb65b37f3b1ce4a` (node3) |
| Final `MAXKEY_SERVICE_CHECK` | request 792, task 1631, node1 | `APPLIED`; `assigned_hosts` node1+node3; `host_count=2`; all login, captcha and both frontends checks passed on both nodes; DB schema/readiness/admin initialized; units active |
| Final `VERSION_CHECK` | requests 793/794, tasks 1632/1633 | both `APPLIED`; MaxKey 4.2.0, JDK 21.0.13.1, nginx 1.14.1, pinned program archive and SQL digests, frontend tree digest `d8e11bc305c89bb9091d1109fc0b0f30eb7c4c44c561556b250a7713ed1bb9d2` |

The database schema already existed from the first attempt; the final start
reported `schema_imported=false`, `created=false`, and `schema_ready=true`.
Both hosts report `database_host=node2.ambari-cluster.local`,
`database_name=maxkey`, and `admin_password_initialized=true`.

### Lab incidents during acceptance

- The shared Ambari mpack catalog occasionally held its service-catalog lock
  while `MpackArchiveStore.forceFile/forceDirectory` fsynced snapshot data.
  Ambari server was restarted at 16:22 and 16:48 UTC to clear stuck plan/view
  requests; the final 1.1.0.2 UPDATE plan completed in 19.2 seconds. No
  unrelated service was stopped by this work.
- The target SSH host rebooted at 17:04 UTC. Ambari server initially failed
  because PostgreSQL was still starting; OceanBase observer units were
  stopped. PostgreSQL/OceanBase and Ambari were restored, then the MaxKey
  update and acceptance above were completed. MaxKey application data,
  packages, the database schema, and Nexus artifacts survived the reboot.

## Validation, builds and Nexus

| Check | Result |
| --- | --- |
| `ambari-mpack --json validate mpacks/maxkey` | `{"files":18,"name":"maxkey","schema_version":1,"validation":"STATIC","version":"1.1.0.2"}` |
| Focused tests, target host Python 3.10.12 | `Ran 54 tests ... OK` |
| Focused tests and syntax compile, node Python 3.6.8 | `Ran 54 tests ... OK`; compile OK |
| Full target-repository test suite | `Ran 154 tests ... OK (skipped=1)` |
| Deterministic build | two independent builds identical |
| Final archive | `maxkey-1.1.0.2.tar.gz`, 62,201 bytes, SHA-256 `b776d45d427c8f7b7e9be12e5d4d8fef4d8be3b08feb9cc0f60fdb46f26ccc68` |
| Final bundle | `maxkey.bundle.tar.gz`, 62,577 bytes, SHA-256 `f8b3bebd1c69edcce7a6b7c886dec4b89ffb805b86850e49a755e6216b731aca` |
| Program archive | `maxkey-4.2.0-linux-x64.tar.gz`, 375,588,349 bytes, SHA-256 `c8d4d7cb798e2936eb0066da8007fd9c44bb0d0dee5fc25ba27acbf333683a40`, SHA-512 `37455fb25bfd30534685c37f139095f2f0ee499f6f3c2b752b2c078947a6de47613d80a61d5f021defd7bf608da27d2f52871225f9f5f840b86490de481ae733` |
| Schema SQL | `maxkey-4.2.0.sql`, 11,540,632 bytes, SHA-256 `a19b7af226e8f3b08704a31acee364bc4042446a88d96eaef922014c466b9dd3` |
| Nexus program artifacts | `http://192.168.100.103:8081/repository/raw/ambari-env/maxkey/4.2.0/` — 7 files; archive and SQL anonymous GET returned 200 with matching SHA-256 |
| Nexus plugin artifacts | `http://192.168.100.103:8081/repository/raw/ambari-env/maxkey/1.1.0.2/` — `maxkey-1.1.0.2.tar.gz`, `maxkey.bundle.tar.gz`, `SHA256SUMS`, `README.md`; both archives anonymous GET 200 with matching SHA-256 |

The program archive was independently extracted with the package extractor
on the target host: 248 selected members, all required files present, both
jar/index SHA-256 pins matched, and the frontend tree digest was
`d8e11bc305c89bb9091d1109fc0b0f30eb7c4c44c561556b250a7713ed1bb9d2`.

## HAProxy component URLs configured in MaxKey

On 2026-12-17 the Ambari HAProxy portal manifest
(`http://192.168.100.103:18080/__ambari/portal.json`, 26 entries) was analyzed
against the MaxKey 4.2.0 schema. The generated one-time SQL script is
[maxkey-haproxy-apps.sql](maxkey-haproxy-apps.sql). It inserts each portal
entry into `MXK_APPS` as a `Basic` bookmark application
(`VISIBLE=1`, `STATUS=1`, `CREDENTIAL=none`, labels and URLs copied from the
portal manifest) and grants each application to `ROLE_ALL_USER` through
`MXK_ACCESS`. It does not set application secrets or shared credentials.

The script was executed against the live `maxkey` schema on OceanBase. Post-run
checks returned 26 new applications, 26 corresponding access rows, and 26
applications visible to the admin user through the same `ROLE_ALL_USER` join
used by MaxKey's `/appList` query. Totals changed from 34 to 60 applications
and from 24 to 50 access rows. The portal manifest includes the MaxKey entry
itself and health/API endpoints; those were included because the instruction
was to use the URLs configured in HAProxy. A page refresh or new login is
required to see the updated application list; no MaxKey restart was needed.

Each of those 26 applications was then assigned a distinct 128x128 PNG logo
through `MXK_APPS.ICON` using the generated one-time script
[maxkey-haproxy-apps-logos.sql](maxkey-haproxy-apps-logos.sql). The icons
cover the individual component brands (including separate HDFS, YARN and
MapReduce/Hadoop treatment, TiDB/PD/TiKV variants, and RustFS symbol versus
app-icon variants); source/provenance details are in
[maxkey-haproxy-logos/manifest.json](maxkey-haproxy-logos/manifest.json) and a
visual index is [maxkey-haproxy-logos/contact-sheet.png](maxkey-haproxy-logos/contact-sheet.png).
Post-run verification: 26 rows updated with an icon, 26 distinct icon hashes,
no NULL icon remains in any of the 60 applications, and every stored icon
matched the generated file's SHA-256.

## Remaining limitations and unexecuted checks

- No TLS, HA/failover, load balancer, Redis/shared session store, OBProxy
  routing, backup automation, schema upgrade path, or upstream upgrade is
  provided. Sessions and captcha state are node-local because
  `maxkey.server.persistence=0`; clients must use a node URL or an
  operator-provided sticky-session load balancer with a matching
  `external_url`.
- Both nodes now share valid 512-bit JWT keys and a database, but each node
  runs its own gateway; no unified endpoint was configured.
- The final 1.1.0.2 pass verified two-node start, stop/start, service check,
  version checks, captcha generation and a headless-Chrome login page load.
  It did not repeat a saved-configuration drift test, an explicit database
  data-retention probe, an interactive administrator login, or browser
  login through the management UI.
- The package README and `source.json` in the archived 1.1.0.2 artifact
  remain the published metadata; `source.json` keeps the historical
  `IMPLEMENTED_PENDING_ACCEPTANCE` marker.

---

# Historical Single-Node Record (1.0.0.0, superseded)

Date: 2026-12-16 (Asia/Shanghai)

Status: implementation complete; static validation, unit tests, repository
tests, deterministic builds and isolated OceanBase runtime checks passed.
**No Ambari import, enable, bind, ADD_SERVICE, systemd deployment, browser UI
acceptance, or Nexus publication was performed.** The package metadata
remains `validation_status: IMPLEMENTED_PENDING_ACCEPTANCE`.

## Scope and user decisions

- The service is `MAXKEY`, extension `MAXKEY/1.0`, pack `maxkey/1.0.0.0`
  for Apache Ambari with BIGTOP/3.3.0 on Rocky Linux 8 x86_64.
- The user selected reuse of the existing Ambari `OCEANBASE` service as the
  database and selected the existing repository-external test account
  (`~/.config/dbx-crud-test-oceanbase.env`, 0600) for implementation
  validation. Formal Ambari configuration is still supplied through
  `maxkey-env`.
- No bundled MySQL server is installed. The original MySQL-only prompt was
  superseded by this decision.
- No Nexus upload, Linux tar.gz repack publication, live Ambari service
  import/install, or browser UI acceptance was authorized or executed. The
  official MaxKey-v4.2.0 Windows release archive provided by the user is the
  pinned application source because Nexus upload was not authorized.

## Target environment

- Ambari: `http://127.0.0.1:28080`, cluster `ambari-cluster` (ID 2),
  `BIGTOP-3.3.0`, existing `OCEANBASE` service `STARTED` with three
  observers (`node2`, `node3`, `node4`); node Python `3.6.8`.
- Target SSH host: `fireflyer@192.168.100.103`; isolated validation
  worktree created from clean `81bbf24` in
  `/home/fireflyer/work/maxkey-validate`. The main repository's
  uncommitted changes were not touched.
- Validation host Python: `3.10.12`; authoring tool
  `~/work/ambari-mpack-venv/bin/ambari-mpack`.
- Test host availability checked before runtime work: OCEANBASE server
  version `5.7.25-OceanBase_CE-v4.4.2.3` (MySQL protocol), test account
  had `ALL PRIVILEGES` only on its test schema (not global database
  creation). No tenant, database account or password was created or
  changed by this work.

## Pinned sources

| Item | URL | Size | SHA-256 | SHA-512 |
| --- | --- | ---: | --- | --- |
| Official MaxKey release zip | `http://192.168.100.103:8081/repository/raw/maxkey/MaxKey-v4.2.0.zip` | `544237457` | `b9de1373424182ac15a5b3bed727ad3b13f29ffdd13e45db386cca480c086114` | `557ab96519a2b53c92d8cec906711bcae0cb000f72a827d276fbc3baf3745aa94fbbdfeb3224013242a10a0884ddb0ed85ca02f5b7718b32f8d7cc824c847657` |
| MaxKey 4.2.0 schema SQL | `https://raw.githubusercontent.com/dromara/MaxKey/4.2.0/sql/v4.2.0/maxkey.sql` | `11540632` | `a19b7af226e8f3b08704a31acee364bc4042446a88d96eaef922014c466b9dd3` | `73d298a267207c00f8eab3fa3b92208a2c519fa9cece0a897d4b0d139f0bfecb0f237fdee3f4cc019ccf3853039e23aa8767e2d8a2582a98b1af45a88216aa74` |

The release archive was re-hashed on the target host and matched the
compiled constants. Member mapping selected 248 Linux application members:
the two jars, two prebuilt frontends, `LICENSE`, `NOTICE`, and
`3rdpartylicenses.txt`. Selected jar SHA-256 values matched
`442a00bfc0ab449b858ad7949bb24733eb9ac3e6685a4378039cf9451c1924a0`
(backend) and
`61fbfbcf23cc501463b6735593a2defb6608e1c6cd2803f33d67f6be8eef4e50`
(management). The two frontend index hashes matched the pinned constants
and their `<base href="/maxkey/">` and `<base href="/maxkey-mgt/">`
markers. Windows JDK, MySQL, nginx, batch/demo files under the same zip
were not selected. A selective extraction on the target host produced the
expected 408 MiB app tree. No SQL is present in the release archive.

## Implementation summary

Files added/changed in `plugins/ambari-mpacks/mpacks/maxkey` and
`plugins/ambari-mpacks/tests/test_maxkey.py`:

- `mpack.json`, `source.json`, `shared-files.json`, license files;
- service/extension metadata, four configuration types, theme and
  quicklinks;
- `package/scripts/maxkey_config.py` — external database settings,
  topology fallback, strict password/identifier/URL/path checks, managed
  native property and nginx rendering;
- `package/scripts/maxkey_archive.py` — verified download, safe selective
  zip extraction, frontend tree and receipt verification, atomic install;
- `package/scripts/runtime.py` — OS account creation, AppArmor-neutral
  directory/unit management, nginx validation, PyMySQL checks, CLI schema
  import, bcrypt admin bootstrap, service check, start/stop/status/version;
- `package/scripts/server.py`, `service_check.py` — ManagedServiceV2
  entrypoints and topology fields including optional `oceanbase_hosts`;
- package `README.md`;
- tests covering metadata, shared-input declarations, config settings,
  rendering, archive traversal/symlink/duplicate/missing checks, install
  receipt/tamper/idempotence, OS account creation, database bootstrap,
  login endpoint shape, secrets, and lifecycle order.

Shared runtime modules are declared in `shared-files.json` and injected
by `ambari-mpack build`; they are not duplicated in the source package
scripts directory. An initial attempt to duplicate them caused the
builder's `INVALID_SHARED_INPUT` rejection and was corrected.

Key design details:

- Three systemd units: `ambari-maxkey.service` (backend),
  `ambari-maxkey-mgt.service` (management), and
  `ambari-maxkey-gateway.service` (nginx). No MySQL unit exists.
- Gateway `9527`; backend loopback `19527`; management loopback `19526`.
- `database_host` defaults to the first sorted host from
  `oceanbase_server_hosts`; `database_port` defaults to `2881`. No OBProxy
  is provisioned.
- The `maxkey` OS group/account is created as a non-root nologin system
  account; all units and managed files use its group.
- Config files are root-owned; JWT secrets and admin fingerprint are
  private files; no password appears in argv, observations or logs.
- `mariadb`/`mysql` CLI imports the binary-containing SQL via a temporary
  0600 defaults file; `python3-PyMySQL` performs parameterized checks.
- First schema import only runs when no `mxk_*` table exists; partial
  `mxk_*` schemas are refused. Admin default `{plain}maxkey` is replaced
  with `{bcrypt}$2a$...` and verified.

## Static and unit validation

| Check | Result |
| --- | --- |
| `ambari-mpack --json validate mpacks/maxkey` on target worktree | `{"files":18,"name":"maxkey","schema_version":1,"validation":"STATIC","version":"1.0.0.0"}` |
| Focused unit tests, target host Python 3.10.12 | `Ran 40 tests ... OK` |
| Focused unit tests, node2 Rocky Linux Python 3.6.8 | `Ran 40 tests ... OK` |
| Python 3.6 syntax compile of all package scripts on node2 | `COMPILE36_OK` |
| Full target-repository test suite | `Ran 140 tests ... OK (skipped=1)` |
| Deterministic build | two independent builds produced identical digests |

## Build artifacts

Build command (run from target validation worktree):

```sh
~/work/ambari-mpack-venv/bin/ambari-mpack --json build \
  --packs maxkey --repository . \
  --output /home/fireflyer/work/maxkey-dist-final-1 \
  --bundle maxkey
```

| Artifact | Path | Size | SHA-256 | SHA-512 |
| --- | --- | ---: | --- | --- |
| Mpack archive | `/home/fireflyer/work/maxkey-dist-final-1/maxkey-1.0.0.0.tar.gz` | 58764 | `15b936592fd82ba5cc600efcc6f50ba37578ffa4fec605c6069076895b8923f2` | `5fac4fb627c4ff6c806c00b54ef63ff0659c532a3fb1e79e9934a9ef09f9a9313d0809ad86939ea6f83a1dcc2fea59158d06777397110a37975bcc457d7922b5` |
| Bundle | `/home/fireflyer/work/maxkey-dist-final-1/maxkey.bundle.tar.gz` | 59063 | `6ad70168e91dd07d98ccfb545ec4bca736f4ea647475b7d7cb59324fc83fdb98` | `5aa6f6fa4784477af993ba8c52b195b54cefea7bcc56743e829bdbc364b7047bf6093e0555781a907da7fcdb7633aca711c9ec13967eeb16dbd67f36c788f61a` |

The build was repeated independently in
`/home/fireflyer/work/maxkey-dist-final-2` and produced the same archive
and bundle SHA-256 values. The archive has 25 members, includes the seven
injected shared modules and package README, and contains no `__pycache__`,
`.pyc`, AppleDouble or test artifacts.

## Database and runtime validation (isolated, not Ambari deployment)

### OceanBase schema import and admin bootstrap

Using the existing test account and test schema, the package
`runtime._ensure_schema` path was executed on `node2` against the real
OceanBase observer at `127.0.0.1:2881`:

- Schema SQL hash and size matched the pin.
- The schema was imported into an existing test schema that contained one
  unrelated table. The package saw no prior `mxk_*` table, used the
  temporary credentials file plus the client to import all 44 MaxKey
  tables, and completed in 51.0 seconds.
- Observed result: `schema_imported=True`, 45 total tables (44 `mxk_*` plus
  the pre-existing unrelated table), admin row updated to
  `{bcrypt}$2a$...`, bcrypt verification succeeded, and
  `_check_database` returned schema/admin initialized.
- No OceanBase user, tenant, password, or unrelated table was created or
  modified. The `mxk_*` test tables were removed after validation; only
  the pre-existing unrelated table remained.
- The "create missing database" branch was unit-tested only: the selected
  test account has no global `CREATE DATABASE` privilege. Production
  operators must pre-create the database/account or grant the required
  privilege.

### Backend and management jars against OceanBase

For an isolated runtime probe on `node2` (inside the existing node
container, not through Ambari):

- The official backend and management jars from the verified zip were
  copied to a temporary directory. JDK 21.0.13.1 was extracted from the
  Rocky RPM into `/tmp` for the probe; it was **not** installed
  system-wide and did not use the MaxKey Windows JDK.
- Backend and management properties were generated by the package's
  `render_configuration` with the test connection settings.
- The authentication backend started on `127.0.0.1:19527` in 17.88
  seconds; the management backend started on `127.0.0.1:19526` in 13.69
  seconds. Both logged Spring Boot startup, bound only loopback and
  connected to OceanBase.
- `GET /sign/login/get` and `GET /maxkey-mgt-api/login/get` returned HTTP
  200 JSON with `code:0` and a `data` object. In MaxKey 4.2.0,
  `data.state` is `null` on both endpoints; backend data includes
  `captcha`, `inst`, `isKerberos`, `isRemeberMe`, `otpInterval`,
  `otpType`, `passkeyAllowedOrigins`, `passkeyEnabled` and `socials`;
  management data includes `captcha`, `inst` and `state`.
- The initial runtime check incorrectly required a non-null state token
  and would have failed a real deployment. It was corrected to validate
  the wrapper `code==0`, `data`, `captcha` and `inst` fields and accept
  null or bounded string state. The corrected
  `_check_login_endpoint` returned success for both live endpoints; this
  is covered by new unit tests.
- Processes were stopped and ports `19526`/`19527` were confirmed closed.

### Nginx and frontend syntax checks

- The rendered nginx configuration was tested on the target host with
  nginx 1.18.0 against temporary directories and the extracted official
  frontend root. `nginx -t` reported `syntax is ok` and `test is
  successful`. The non-root test emitted a permission alert for the
  default `/var/log/nginx/error.log` before configuration parsing; it was
  not a configuration error. No live gateway or frontend traffic was
  served in this validation.
- The official frontend index markers `<base href="/maxkey/">` and
  `<base href="/maxkey-mgt/">` were verified from the extracted release.

### Cleanup

Temporary JDK/RPM/app directories, copied scripts, test configs and
temporary OS files created inside `node2` were removed. Temporary test
tables in the OceanBase test schema were dropped. No existing Ambari
service, component, configuration version, host systemd unit or Nexus
repository was modified. No browser UI was run.

## Not performed / remaining work

- Ambari mpack import, enable, bind, cluster ADD_SERVICE, install,
  configure/restart via Ambari, service/version checks through Ambari,
  live gateway traffic, and browser UI verification — not authorized.
- Nexus upload / anonymous GET verification and a Linux tar.gz repack —
  not authorized. The package uses the official Windows release archive
  plus separately pinned SQL.
- A live end-to-end systemd lifecycle and start/restart persistence test
  on the assigned MaxKey host.
- The isolated probe used an existing database and test account; formal
  deployment needs a dedicated OceanBase database and least-privilege
  account configured through Ambari. The test account does not have
  permission to create a new database.
- The target Ambari cluster already has `OCEANBASE`; for a fresh cluster,
  the `OCEANBASE` service definition/dependency must be registered so the
  `requiredServices: OCEANBASE` reference resolves.
- MaxKey schema upgrades, HA/DR, TLS termination, OBProxy routing,
  tenant/unit management, backup automation, Redis session-store
  provisioning, and Windows components are outside this first version.
- The repository target worktree `/home/fireflyer/work/maxkey-validate`
  was created for validation and is not the main worktree. The main
  repository's existing uncommitted changes were not altered.

## Local deliverable paths

The prompt, package source, tests and this acceptance record are kept in
the `ambari-env` workspace:

- `plugins/docs/2026-12-16-maxkey-mpack-prompt.md`
- `plugins/docs/README.md`
- `plugins/ambari-mpacks/mpacks/maxkey/`
- `plugins/ambari-mpacks/tests/test_maxkey.py`
- `plugins/ambari-mpacks/docs/maxkey-acceptance.md`
- `plugins/ambari-mpacks/release.json`
- `plugins/ambari-mpacks/README.md` and `README.zh-CN.md`

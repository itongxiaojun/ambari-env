# Oracle AI Database 26ai Display-Name Update 1.0.0.3

This addendum records the display-name-only release of the Oracle management
pack. It is not an edition change, an RPM upgrade, a database migration, or a
new production certification.

**Current status: `DEPLOYED / ACCEPTED_WITH_LIMITATIONS`.**

The previous deployment and behavior acceptance record for `1.0.0.2` is
[oracle-acceptance.md](oracle-acceptance.md). The final management pack is now
**`oracle` 1.0.0.3**; its Ambari service display name is
**`Oracle AI Database 26ai`**.

## Request And Scope

The user requested on 2026-12-16 (Asia/Shanghai) to change the display name from
`Oracle AI Database 26ai Free` to `Oracle AI Database 26ai`, and confirmed that
the scope was **display names and copy only**. The installed software, RPMs,
license, limits, service name, component name and database remain unchanged.

The actual software remains **Oracle AI Database 26ai Free 23.26.4**. The
Oracle Free Use Terms and Conditions, the 2 CPU / 2 GB RAM / 12 GB user-data
limits, and the absence of patches and Oracle Support still apply. Those facts
remain in the README, service description, configuration descriptions, source
metadata (`software_edition: Free`), source URLs/RPM names, the official
`V$VERSION` banner and the Oracle license/notice text. The banner still reports
`Oracle AI Database 26ai Free Release 23.26.4.0.0 - Develop, Learn, and Run for
Free`, because that is what Oracle actually returns.

## Changes

| Item | 1.0.0.2 | 1.0.0.3 |
| --- | --- | --- |
| Management pack | `oracle` 1.0.0.2 | `oracle` 1.0.0.3 |
| Ambari service display name | `Oracle AI Database 26ai Free` | `Oracle AI Database 26ai` |
| Service name / extension / component | `ORACLE` / `ORACLE/1.0` / `ORACLE_SERVER` | unchanged |
| Installed RPMs | Free 23.26.4, main release 1 and preinstall `1.0-1.el8` | unchanged |
| Source URLs and SHA-256 values | pinned official Free RPMs | unchanged |
| Runtime actions and check logic | as accepted in 1.0.0.2 | unchanged |
| Database and data | CDB `FREE`, PDB `FREEPDB1`, 11 datafiles | unchanged, service stayed running |

The 1.0.0.3 package updates the service metainfo `displayName` and comment, the
`oracle-env` descriptive strings, `mpack.json`, `source.json`, `NOTICE`, the
package README, the service prompt and the repository documentation. It adds
`software_edition: Free` to `source.json` so the renamed product label remains
traceable to the actual Free edition. The service description still states the
Free-edition limitation.

The service metadata now reports:

```text
StackServices/display_name = Oracle AI Database 26ai
StackServices/service_name = ORACLE
StackServices/service_version = 23.26.4
```

The existing source-templates and package content continue to use
`ORACLE`, `ORACLE/1.0`, `ORACLE_SERVER` and the `oracle` package directory.
No existing service, database or RPM was replaced.

## Build And Test Evidence

The target host's editable `ambari-mpack` install referenced a deleted
`/home/fireflyer/work/ambari-env-build/fork-ambari/dev-support/mpack/src` path.
The matching Ambari `dev-support/mpack` tool source (version `0.1.0`, matching
`tooling.lock`) was restored from the local Ambari checkout to that path to run
validation and build. No Ambari Server or Agent code was changed.

```sh
cd /home/fireflyer/work/oracle-work
/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack --json validate mpacks/oracle
python3 -m unittest tests.test_oracle -q
python3 -m unittest discover -s tests
/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack \
  --json build --packs oracle --repository . \
  --output dist-oracle --bundle oracle
```

Results:

- Static validation: `files: 15`, `validation: STATIC`, version `1.0.0.3`.
- Oracle tests: **21 tests OK**, including the new display-name assertions and
  the retained `Free edition`/licence metadata assertions.
- Full repository suite: **403 tests OK (skipped 1)**.
- Package Python scripts compile under the target Python 3.6.8.
- Two independent 1.0.0.3 builds produced identical hashes:

| Artifact | SHA-256 |
| --- | --- |
| `oracle-1.0.0.3.tar.gz` | `730495faa241b6cc3e71b2bbfad0a1ed8604d8df5bcb27d9d3aaaaee5b9928e8` |
| `oracle.bundle.tar.gz` | `30c4a5566240a899d2d5a754d863e9e64e4c7b75a7ac1583dfc5cef15ef19689` |

The archive contains no `._*`, `__pycache__` or `.pyc` entries. The RPMs are
unchanged and are not embedded in the bundle.

## Ambari Operations

- Import of the 1.0.0.3 bundle:
  operation `f642dc26-a44f-4384-855f-ddc2341e7cff`,
  plan `e2bd8540-d08f-4fed-9b2b-b84eee312894`, generation `204`.
- Activation of 1.0.0.3, replacing active `oracle/1.0.0.2`:
  plan `1d453041-04fa-47df-9114-6b2a9ce0f955`,
  operation `0370bfd3-d626-4879-b0ce-69f7b309ba4d`, generation `205`,
  effective snapshot
  `8b28cd37efc7d1b29a6278d253ccb38eda8490e3a4a5d03e9eef2d7d8516336b`.
- Before activation, the Ambari stack endpoint returned
  `display_name: Oracle AI Database 26ai Free`. After activation it returned
  `display_name: Oracle AI Database 26ai`; the service was never stopped or
  restarted.
- The service remained `STARTED`; the host component remained `STARTED` with
  desired state `STARTED`; `oracle-free-26ai.service` remained active and
  enabled.
- Post-update checks:
  - `SERVICE_CHECK` request **680 / task 1226**: `COMPLETED` / `APPLIED`.
  - `VERSION_CHECK` request **681 / task 1227**: `COMPLETED` / `APPLIED`.
  - Observed state: instance `FREE` `OPEN`, database `FREE` `READ WRITE`, PDB
    `FREEPDB1` `READ WRITE`, listener 1521, `configuration_applied: true`.
  - The check still reports the actual Free-edition `V$VERSION` banner and the
    installed package `oracle-ai-database-free-26ai-23.26.4-1.x86_64`.
- Browser verification: an authenticated headless Chrome session of the Ambari
  UI (`latest`) on `http://127.0.0.1:28080` showed `Oracle AI Database 26ai` in
  the services navigation menu and on the ORACLE service page. The string
  `Oracle AI Database 26ai Free` was absent from the rendered page body. The
  browser verification did not restart or reconfigure any service. Screenshots
  are retained on the target as
  `/home/fireflyer/work/oracle-services-ui-1003.png` and
  `/home/fireflyer/work/oracle-service-ui-1003.png`.

No `SERVICE_CHECK` semantics, datafile, database setting or RPM changed in this
release. The prior lifecycle, data-retention, configuration-drift, password
drift, weak/missing-password and negative-test evidence in
[oracle-acceptance.md](oracle-acceptance.md) remains applicable.

## Nexus Publication

Target: `raw` repository, `ambari-env/oracle/1.0.0.3/`.

The initial eight assets were uploaded through the Nexus raw component API and
then fetched anonymously with HTTP 200 and matching SHA-256:

| Asset | SHA-256 |
| --- | --- |
| `oracle-1.0.0.3.tar.gz` | `730495faa241b6cc3e71b2bbfad0a1ed8604d8df5bcb27d9d3aaaaee5b9928e8` |
| `oracle.bundle.tar.gz` | `30c4a5566240a899d2d5a754d863e9e64e4c7b75a7ac1583dfc5cef15ef19689` |
| `oracle-ai-database-free-26ai-23.26.4-1.el8.x86_64.rpm` | `2d8e6e9e1a8b65b1f7f77295db4856a81262f9e77efe235ee3edd3f714e1bae1` |
| `oracle-ai-database-preinstall-26ai-1.0-1.el8.x86_64.rpm` | `050f1c3f3214f5979519147d08661d5670317288bd9a09d0863f3419206158e4` |
| `README.md` | `11f5c417b34c959bdad7092b360305acafe9f680c8aa34cfea5afa00d0483806` |
| `LICENSE` | `6fcb884c684c264416e1b6557af31c9d4c9ec9ce52f4d5339b88bb2f3055fbbd` |
| `NOTICE` | `674200e3464e645f3bde3fbfe612c0113142a4cb342c4087166c5b9314238f44` |
| `oracle-acceptance.md` | `091d1f54f1345cc5881ace151a1d5a9bf64354e9fecd18dac888c24e23b2f573` |

This display-name acceptance record and the generated `SHA256SUMS` are the
final two assets in the same directory. No password, RPM cache or private
credential is included. The original 1.0.0.2 publication remains under
`ambari-env/oracle/1.0.0.2/`; it was not overwritten.

## Remaining Limits

- The Ambari display name and product-facing copy were changed; the software is
  still the Free edition. Its licence, resource limits and support status are
  unchanged.
- The old [oracle-acceptance.md](oracle-acceptance.md) retains the previous
  product wording because it is the historical 1.0.0.2 record.
- Single-instance Free edition only: no RAC, Data Guard, multi-instance, TLS,
  APEX, ORDS, EM Express, backup/RMAN or production support. The prior
  [oracle-acceptance.md](oracle-acceptance.md) contains the full limitations.
- The database version banner remains the vendor's Free-edition banner; this is
  intentional and is not a display mismatch.
- The management-pack service-catalog API problem noted in the prior record was
  not re-tested for this display-only update; activation used the same explicit
  lifecycle update path. No `mpack_service_plans` deployment record was created.

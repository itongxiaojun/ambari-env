# Trino 1.0.2.3 worker requirement and Ambari validation

Date: 2026-12-20

## Change

The Trino mpack declared `TRINO_WORKER` with cardinality `0+`, so the Ambari
Trino service could be installed with an empty Worker component. The service
definition and documentation now require at least one worker:

- `TRINO_WORKER` cardinality: `0+` -> `1+`
- Service comment and `worker_hosts` description updated
- `trino` mpack version: `1.0.2.2` -> `1.0.2.3`
- README, install documentation, and stack-declaration test updated
- A metadata test now asserts `TRINO_COORDINATOR=1` and `TRINO_WORKER=1+`

Static validation and build:

```text
ambari-mpack --json validate mpacks/trino
{"files":21,"name":"trino","schema_version":1,"validation":"STATIC","version":"1.0.2.3"}

trino-1.0.2.3.tar.gz SHA-256
962edc5a87d7294455af1b81098564e0549f158e283a55b2a0b897247a4ac031
trino.bundle.tar.gz SHA-256
b9944ced1957554b94666b2f3e4e2c195c61c2bab177de8e7b9f27d99f3963b4
```

Trino tests on Rocky Linux 8 (Python 3.10.12): 13 tests OK.

## Ambari validation

Ambari: `http://192.168.100.103:28200/`, cluster `redoop92`, stack
`REDOOP/9.2.0`.

The deployed component model change cannot be applied with a plain mpack
UPDATE; Ambari returned:

```text
UNSUPPORTED_OPERATION: Changing a deployed component model requires an explicit migration
```

The explicit migration used here was: stop and delete the old `TRINO` service,
update the mpack release to `trino/1.0.2.3`, then add the service again with
the required worker hosts.

- Update plan: `2a2f4e28-2678-48ce-b46b-302a0e19f351`
- Update operation: `135cc114-eca9-4ecf-987a-20e7e078a6c4`, `SUCCEEDED`
- Effective snapshot: `a6742834d2a7add66cbc8ad08eb1cfe2725a37ee2746fa744992e1c6671d92ef`
- JDK 25 installed on `node2.redoop92.local` and `node3.redoop92.local`
  (node4 already had it)

Add Service with coordinator `node4.redoop92.local` and workers
`node2.redoop92.local` and `node3.redoop92.local`:

- Add Service request `69`; tasks `193`/`194`/`195` (workers node2/node3,
  coordinator node4) all `COMPLETED`
- Start request `72` was aborted before agent execution; retry request `73`
  completed with tasks `199`/`200`/`201` `COMPLETED`
- Service check request `74` / task `202` `COMPLETED`

Final state:

| Item | Value |
| --- | --- |
| `TRINO` service | `STARTED` |
| `TRINO_COORDINATOR` | node4 `STARTED` |
| `TRINO_WORKER` | node2 `STARTED`, node3 `STARTED` |
| Stack `TRINO_WORKER` cardinality | `1+` |
| Active mpack | `trino/1.0.2.3` enabled |
| `/v1/info` | node4 `coordinator=true`; node2/node3 `coordinator=false`; all `ACTIVE`, version `483` |
| Cluster HostComponents | 74 total: 42 `STARTED`, 32 `INSTALLED` |

The Trino UI URL from the report now has a non-empty Worker component.

## Nexus publication

Published under
`http://192.168.100.103:8081/repository/raw/redoop/9.2.0/mpacks/trino/1.0.2.3/`:
archive, bundle, README, INSTALL, acceptance, this validation record, LICENSE,
NOTICE, and SHA256SUMS. All files were fetched anonymously after upload and
their SHA-256 values matched the staged files. Existing `trino/1.0.2.2` assets
were not overwritten.

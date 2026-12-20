# OpenBao 2.7.4 Service Extension for REDOOP 9.2.0

This schema-1 management pack adds a standalone `OPENBAO` service to a
compatible Apache Ambari `REDOOP/9.2.0` cluster on Rocky Linux 8 x86_64. It
installs the pinned official OpenBao 2.7.4 Linux amd64 release, manages an
integrated Raft single-server instance with systemd, initializes and unseals
Shamir shares, and provides service/version checks that verify the assigned
host.

## Baseline

| Input | Selected value |
| --- | --- |
| Management pack | `openbao` version `1.0.0.1` |
| Extension / service definition | `OPENBAO/1.0`; service definition version `1.0` |
| Service / component | `OPENBAO` / `OPENBAO_SERVER` |
| Software | OpenBao `2.7.4` (2026-12-17 release) |
| Software license | MPL-2.0 |
| Source archive | official GitHub release `openbao_2.7.4_linux_amd64.tar.gz` |
| Source archive SHA-256 | `07da74902ea02b35acf06dd5e446e02fd8dd982f82ca06a0ae6c4e27a38d0cd4` |
| Source archive size | 75,120,019 bytes |
| `bao` binary SHA-256 | `5c89a3f9548bcde54f33f2c55b7eb378814d100c63a7ce8f332ba9330f9ec04a` |
| Runtime platform | Rocky Linux 8, x86_64, systemd |
| Target stack | REDOOP/9.2.0 (other stack versions not validated by this pack) |
| Topology | exactly one `OPENBAO_SERVER` host in this package version |
| Config types | `openbao-env` (Basic Settings), `openbao-conf` (complete HCL) |

The component cardinality is declared `1+` so the Add Service wizard can be
used, but the service scripts deliberately reject any topology other than one
assigned host in this version. Multi-node Raft, HA, quorum and automatic node
join are not implemented and must not be inferred from the cardinality.

The official archive contains `bao`, `LICENSE` (MPL-2.0), `README.md` and
`CHANGELOG.md`. `bao`, `LICENSE` and `README.md` are required and verified
against the installation receipt; the `bao` SHA-256 is also pinned in
`source.json` and `openbao_config.py`.

## Install And Verification

`INSTALL` on the assigned `OPENBAO_SERVER` host:

1. Requires Rocky Linux 8 x86_64 and systemd.
2. Refuses to take over unmanaged OpenBao/Vault-style installations at common
   system paths (`/usr/bin/bao`, `/usr/local/bin/bao`, `/usr/bin/openbao`,
   system `openbao.service` units or `/etc/openbao/config.*`).
3. Creates or reuses the dedicated non-root `openbao` account/group and
   `/etc/ambari-openbao` (mode 0750, owner `openbao`) plus the protected
   `/etc/ambari-openbao/secrets` directory (mode 0700, owner root).
4. Creates or validates `data_dir` (default `/var/lib/ambari-openbao/raft`),
   mode 0700, with the `.ambari-openbao-owned` marker. A nonempty directory
   without this package's marker is rejected and never adopted.
5. Rejects occupied `api_port`/`cluster_port` while the unit is inactive.
6. Downloads from the official URL or optional `openbao-env/source_url` mirror,
   verifies the fixed SHA-256 before extraction, extracts only regular files
   with no absolute paths, traversal or links, and atomically installs to
   `/opt/ambari-mpacks/openbao/2.7.4`.
7. Writes `/etc/ambari-openbao/install-receipt.json` with source URL, archive
   digest and binary digest. A pre-seeded cache at
   `/var/cache/ambari-mpacks/openbao-2.7.4.tar.gz` is accepted only if its
   SHA-256 matches.

Installation is idempotent and lock-protected. `osSpecifics` declares the OS
packages used by the scripts and systemd observer.

## Configuration

### Basic Settings (`openbao-env`)

| Property | Default | Meaning |
| --- | --- | --- |
| `server_host` | empty | Derived from the assigned `OPENBAO_SERVER` host; leave empty. Exactly one host is supported. |
| `api_port` | `8200` | HTTP API and built-in UI listener port; must differ from `cluster_port`. |
| `cluster_port` | `8201` | Raft cluster listener port; must differ from `api_port`. |
| `openbao_user` | `openbao` | Non-root service account/group. |
| `data_dir` | `/var/lib/ambari-openbao/raft` | Persistent Raft data directory below `/var/lib/` or `/data/`; never deleted by stop or definition removal. |
| `source_url` | empty | Optional plain HTTP(S) `.tar.gz` mirror of the same pinned archive; no credentials/query/fragment. |

### Native HCL (`openbao-conf/content`)

The default document is a complete OpenBao 2.7.4 HCL server configuration
rendered per host. Supported placeholders are `{{host}}`, `{{ip}}`,
`{{api_port}}`, `{{cluster_port}}`, `{{data_dir}}`, `{{node_id}}`,
`{{openbao_user}}` and `{{version}}`.

Required placeholders in this version are `{{ip}}`, `{{api_port}}`,
`{{cluster_port}}`, `{{data_dir}}` and `{{node_id}}`. Unknown, malformed or
missing required placeholders, empty content, unbalanced braces, missing
`storage "raft"`, missing `listener "tcp"`, missing `api_addr`/`cluster_addr`,
or a non-true `tls_disable` fail before the current file is replaced. The
candidate is also validated with the installed binary's native command:

```sh
/opt/ambari-mpacks/openbao/2.7.4/bao operator validate-config \
  -config=/etc/ambari-openbao/config.hcl
```

The rendered file is written atomically with the immediately preceding file
retained as `config.hcl.ambari-before`. User-saved content is never replaced by
package defaults. The applied-configuration digest covers the rendered config,
host, user, ports and data directory; it does not include `source_url`. Save and restart to apply changes.

`disable_mlock` is **not** used: OpenBao 2.7 removed the option and
`validate-config` treats it as unknown. This package uses `tls_disable = true`
and plain HTTP only in this version. Do not expose the listener on an
untrusted network.

## Installation Layout And Lifecycle

| Path | Purpose |
| --- | --- |
| `/opt/ambari-mpacks/openbao/2.7.4/` | Verified `bao`, upstream LICENSE/README and receipt |
| `/etc/ambari-openbao/config.hcl` | Rendered native HCL configuration |
| `/etc/ambari-openbao/runtime.json` | Protected runtime identity, ports, paths and applied digest |
| `/etc/ambari-openbao/started.json` | Local marker written by the launcher at process start |
| `/etc/ambari-openbao/launcher.py` | Root-owned launcher that writes the startup marker and execs `bao server` |
| `/etc/ambari-openbao/install-receipt.json` | Software source, archive and binary receipt |
| `/etc/ambari-openbao/secrets/init.json` | Root-only (0600) Shamir keys and initial root token |
| `/etc/ambari-openbao/secrets/check-token.json` | Root-only (0600) scoped check token |
| `/etc/systemd/system/ambari-openbao.service` | systemd unit, enabled at boot |
| `/var/lib/ambari-openbao/raft` | Raft data directory (configurable `data_dir`) |
| `/var/cache/ambari-mpacks/openbao-2.7.4.tar.gz` | Optional verified archive cache |

Lifecycle actions: `install`, `configure`, `start`, `stop`, `status`,
`service_check` and the component-level `VERSION_CHECK` custom command.
`configure` renders and validates the candidate, writes unit/launcher files,
atomically replaces `config.hcl` and then updates `runtime.json`. `start`
requires the runtime digest to match the current Ambari configuration, starts
`ambari-openbao.service`, waits for `/v1/sys/seal-status`, initializes on first
start with 5 Shamir shares and threshold 3, unseals, provisions the KV mount,
policy and check token, waits for an active unsealed `/v1/sys/health` (HTTP
200), writes the applied marker, and reports the systemd result. A failed
start reports the failed stage and systemd state, stops the unit, and leaves
the data directory untouched.

On first initialization OpenBao generates secrets internally. The runtime
captures the initialization response in memory and writes it only to
`/etc/ambari-openbao/secrets/init.json` (root 0600); no key, root token or
check token is written to logs, observations, Ambari outputs or the package.
The initial root token is deliberately retained in that protected file for
laboratory administration/recovery; it is not revoked in this version. This
is **not** a production-grade secret-custody model. For production use an
external auto-unseal mechanism or split operator custody, and define a root
token rotation policy.

## Storage Provisioning And Applied Marker

After unseal and leader election, the runtime enables a dedicated KV v2 mount
`ambari-openbao` (if absent), writes policy `ambari-openbao-check` and creates
a periodic check token with that policy. The policy grants only
`create/read/update/delete` on `ambari-openbao/data/ambari-mpack/*` and
`read/delete` on `ambari-openbao/metadata/ambari-mpack/*`.

The launcher writes `/etc/ambari-openbao/started.json` with the runtime digest
at process start. After the API is active, `start` writes a marker at
`ambari-openbao/data/ambari-mpack/applied/<host>` using the scoped check token.
The marker contains only host, service, software version and configuration
digest. The service check reads the marker and compares it with the digest
computed from the saved Ambari configuration, so "saved but not restarted"
configuration is detected and fails.

## Service Check

`SERVICE_CHECK` resolves the assigned `OPENBAO_SERVER` host from Ambari
configuration, not from the host running the command.

- When the check runs on the assigned host, it verifies the local binary
  receipt/version, runtime digest matches the saved configuration, the local
  startup marker, systemd `active`, real `/v1/sys/health` HTTP 200 with
  `initialized=true`, `sealed=false`, `standby=false`, `/v1/sys/seal-status`,
  the scoped check token, the applied marker, and a KV v2 write/read/delete
  probe under `ambari-mpack/checks/`. Probe failures and cleanup failures have
  distinct stages.
- When the check runs on another host, it performs an unauthenticated health
  and seal-status verification against the assigned host's API and reports the
  local marker verification as skipped. Tokens are never sent to the remote
  check path.
- A stopped unit, sealed server, missing/wrong marker, expired token, missing
  secrets, port conflict or unreachable API fails with the host and stage in
  the observation. No plaintext token or unseal share is ever included.

`VERSION_CHECK` verifies the installed binary receipt and SHA-256 and runs
`bao version`, requiring `OpenBao v2.7.4`.

## Security And Limitations

- Single-server integrated Raft only; no multi-node Raft, HA, quorum,
  auto-join, failover or data replication is implemented or claimed.
- HTTP only (`tls_disable = true`); no TLS, mTLS, client certificates, ACL
  hardening beyond the scoped check token, or Kerberos/SSO integration.
- Shamir keys and root token are stored together on the single host in
  root-only files for laboratory automation. This is a lab implementation, not
  a production security configuration.
- Built-in OpenBao UI is enabled by default (`ui = true`) and served on the
  API port at `/ui/`; browser-click UI acceptance is not automated by the
  package. The UI requires an operator-held token; no default account is
  created.
- No backup/restore, snapshot scheduling, auto-unseal, seal migration, audit
  device policy, external auth methods, plugin management, or HAProxy/Quick
  Link refresh is implemented by this package.
- Stopping the service or removing the definition does not delete
  `/var/lib/ambari-openbao`, `/etc/ambari-openbao` or the service account.

## Differences From Reference Expectations

The requested `redoop/redoop-services` `dataops` reference was not anonymously
readable while preparing this implementation; no reference implementation was
copied. This package follows the repository's verified-archive, structured
runtime/observer and service-check conventions, the Ambari add-service
tutorial, and the official OpenBao 2.7.x documentation. In particular it does
not adopt old-style placeholder downloads, unchecked binaries, plaintext
passwords passed on command lines, Python 2 scripts, or process-existence-only
checks.

## Tests

```sh
python3 -m unittest tests.test_openbao -v
```

The focused suite covers manifest/source/shared-file identity, metadata,
placeholder rendering and rejection, digest inputs, port/unmanaged-path
handling, archive download/extract/install verification and tamper detection,
launcher/runtime identity markers, initialization/unseal without key leaks,
start idempotency/restart/failure stages, stop/status behavior, local and
remote service-check success/failure stages, KV read/write cleanup, version
check and execution role guards. Live cluster acceptance is recorded in
`docs/openbao-acceptance.md`.

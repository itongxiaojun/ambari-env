# OpenBao 2.7.4 Ambari Service Extension — Install And Verification Guide

This guide describes the delivered `openbao` management pack **1.0.0.1** for
Apache Ambari 3.1.0 on a `BIGTOP/3.3.0` cluster running Rocky Linux 8 x86_64.
The target lab cluster is `ambari-cluster` (ID 2) with hosts
`node1..node4.ambari-cluster.local`; the validated live deployment is on
`node1.ambari-cluster.local`.

## 1. Delivered Artifacts

| Artifact | Location |
| --- | --- |
| Management pack archive | `http://192.168.100.103:8081/repository/raw/ambari-env/openbao/1.0.0.1/openbao-1.0.0.1.tar.gz` |
| Store bundle | `http://192.168.100.103:8081/repository/raw/ambari-env/openbao/1.0.0.1/openbao.bundle.tar.gz` |
| Program archive mirror | `http://192.168.100.103:8081/repository/raw/ambari-env/openbao/2.7.4/openbao_2.7.4_linux_amd64.tar.gz` |
| Upstream source | `https://github.com/openbao/openbao/releases/tag/v2.7.4` |

Pinned digests:

- Program archive SHA-256: `07da74902ea02b35acf06dd5e446e02fd8dd982f82ca06a0ae6c4e27a38d0cd4`
- `bao` binary SHA-256: `5c89a3f9548bcde54f33f2c55b7eb378814d100c63a7ce8f332ba9330f9ec04a`
- Management pack `openbao-1.0.0.1.tar.gz`: `f495c664889ff581441ed8654d70970347a1affc6ae02cbb28d772e46ec8b92d`
- Bundle `openbao.bundle.tar.gz`: `1efd2b1221dd73c9c86405ff051a7489ab672ab83082cdbeebfbf3463ef08f2e`

## 2. Prerequisites

- Ambari 3.1.0 with `ambari-mpack` matching the server contract (this run used
  `/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack`).
- Cluster `ambari-cluster`, stack `BIGTOP/3.3.0`, `security_type=NONE`, hosts
  `HEALTHY`.
- Target host: Rocky Linux 8.10 x86_64 container with systemd, free TCP ports
  `8200` and `8201` (or configure other free ports).
- Ambari credentials supplied only through `~/.config/ambari-mpack.env`
  (0600) and environment variables; never place credentials in commands,
  documents, logs or bundles.
- The target host needs a reachable source URL for the program archive. The
  live deployment uses the Nexus raw mirror above; the package default is the
  official GitHub release URL. Both are verified against the same fixed SHA-256.

## 3. Import, Activate And Bind

Import only registers the archive; it does not install OpenBao on any host.

```sh
set -a; . ~/.config/ambari-mpack.env; set +a
BIN=/home/fireflyer/work/ambari-mpack-venv/bin/ambari-mpack

# Register the immutable 1.0.0.1 release
$BIN --json --server "$AMBARI_SERVER_URL" --username "$AMBARI_USERNAME" \
  import /path/to/openbao-1.0.0.1.tar.gz

# Activate and bind the extension to BIGTOP/3.3.0 (if not already active)
$BIN --json --server "$AMBARI_SERVER_URL" --username "$AMBARI_USERNAME" \
  enable openbao/1.0.0.1 --cluster-id 2

# If the catalog CLI is unavailable, use equivalent POST /api/v1/mpack_plans
# and /api/v1/mpack_operations mutations with:
#   action=ENABLE, release_ids=["openbao/1.0.0.1"],
#   bindings=[{"stack_name":"BIGTOP","stack_version":"3.3.0",
#              "extension_name":"OPENBAO","extension_version":"1.0"}],
#   activate=true, maintenance=false
```

For an already-enabled release, the validated upgrade path is:

```sh
# 1) register the new immutable archive
$BIN --json --server "$AMBARI_SERVER_URL" --username "$AMBARI_USERNAME" \
  import /path/to/openbao-1.0.0.1.tar.gz

# 2) submit an UPDATE mutation for the enabled release with maintenance=true
#    (the CLI and direct POST /api/v1/mpack_plans + /mpack_operations are equivalent;
#    allow a long client timeout for snapshot materialization)
#    release_ids=["openbao/1.0.0.0"], archive_digests=[new digest],
#    bindings=[OPENBAO/1.0 -> BIGTOP/3.3.0], activate=true, maintenance=true
```

The live record for this deployment is in
[openbao-acceptance.md](openbao-acceptance.md): IMPORT operation
`2cca63a4-7e72-4c85-b209-97a9a47755ec` for 1.0.0.0, ENABLE operation
`9fb86c04-591d-46c7-9875-582fc4007a7f`, IMPORT `d5fa3570-ce97-4876-acef-14cfbeb3a9f6`
for 1.0.0.1, and UPDATE operation `7f46d959-eb41-4425-abb8-3501c6ebd4b0`
(generation 299, effective snapshot `8ef481bac17a07041f6aecdb85a45fb50a32276a27cf39212619f754799a5c32`).

## 4. Add The Service And Start

Use the Ambari **Add Service** wizard or the equivalent REST request body
(operation_type at the top level; do not wrap it in `RequestInfo`):

```json
{
  "operation_type": "ADD_SERVICE",
  "stack_name": "BIGTOP",
  "stack_version": "3.3.0",
  "services": [{"name": "OPENBAO", "provision_action": "INSTALL_ONLY"}],
  "components": [{"name": "OPENBAO_SERVER",
                  "hosts": [{"fqdn": "node1.ambari-cluster.local"}]}],
  "provision_action": "INSTALL_ONLY",
  "configurations": [{"openbao-env": {"properties": {
    "server_host": "",
    "api_port": "8200",
    "cluster_port": "8201",
    "openbao_user": "openbao",
    "data_dir": "/var/lib/ambari-openbao/raft",
    "source_url": "http://192.168.100.103:8081/repository/raw/ambari-env/openbao/2.7.4/openbao_2.7.4_linux_amd64.tar.gz"
  }}}]
}
```

Then start the service (UI or `PUT /api/v1/clusters/ambari-cluster/services/OPENBAO`
with `{"ServiceInfo":{"state":"STARTED"}}`). First start performs:

- archive download and SHA-256 verification;
- systemd unit/launcher/config write and `bao operator validate-config`;
- `bao operator init` with 5 Shamir shares / threshold 3;
- unseal using the protected shares;
- enabling KV v2 mount `ambari-openbao` and policy `ambari-openbao-check`;
- creating a periodic scoped check token;
- writing the applied-configuration marker at
  `ambari-openbao/data/ambari-mpack/applied/<host>`.

The first `1.0.0.0` live start hit a client-side 15-second API timeout while
the single-node Raft leader was still being elected and initialization was
completing. The fix in **1.0.0.1** raises the initialization API timeout to
120 seconds (and provisioning calls to 60 seconds); the successful start in the
acceptance record is request `1246` / task `3345`.

## 5. Verify

On `node1`:

```sh
systemctl status ambari-openbao --no-pager
curl -sS http://127.0.0.1:8200/v1/sys/health
curl -sS http://127.0.0.1:8200/v1/sys/seal-status
/opt/ambari-mpacks/openbao/2.7.4/bao version
```

Expected health: HTTP 200, `"initialized":true,"sealed":false,"standby":false,"version":"2.7.4"`.
The built-in UI is served at `http://node1:8200/ui/` (HTTP 200 in this run).
Browser-click UI acceptance was not executed.

Ambari checks (UI or API):

- `OPENBAO_SERVICE_CHECK` verifies systemd `active`, health/seal state,
  saved-vs-applied digest, applied marker, scoped check token and a KV
  write/read/delete probe, then reports `configuration_applied` and marker
  details.
- `VERSION_CHECK` on `OPENBAO_SERVER` verifies the install receipt, binary
  SHA-256 and `OpenBao v2.7.4`.

## 6. Configuration And Drift

Basic Settings (`openbao-env`): `server_host` (derived single host), `api_port`
(default 8200), `cluster_port` (default 8201), `openbao_user` (default
`openbao`), `data_dir` (default `/var/lib/ambari-openbao/raft`), `source_url`
(optional mirror).

Native HCL (`openbao-conf/content`) is edited in the Ambari content editor.
Keep the required placeholders `{{ip}}`, `{{api_port}}`, `{{cluster_port}}`,
`{{data_dir}}` and `{{node_id}}`; optional placeholders are `{{host}}`,
`{{openbao_user}}` and `{{version}}`. The rendered file is validated with
`bao operator validate-config` before atomic replacement. `tls_disable = true`
is required in this package version.

To apply a saved configuration change, restart the `OPENBAO` service. The
acceptance record demonstrates that saving a drift comment without restarting
made `SERVICE_CHECK` fail (request 1253 / task 3352), and stop/start applied the
new digest (start request 1255 / task 3354, check 1256 / task 3355). The
original content was then restored (config version 3, tag
`OPENBAO_RESTORE_1797652050`), restarted and rechecked successfully.

## 7. Security Boundary And Limitations

- Single `OPENBAO_SERVER` host only in this version; multi-node Raft/HA,
  quorum, failover and auto-join are not implemented.
- HTTP only (`tls_disable = true`); no TLS/mTLS, Kerberos/SSO, external auth
  methods, audit-device management, auto-unseal/KMS or backup/restore jobs.
- Shamir unseal shares and the initial root token are stored together in
  `/etc/ambari-openbao/secrets/init.json` (root-only 0600) for laboratory
  automation. This is **not** production-grade secret custody. Production
  deployments should use external auto-unseal or split operator custody and a
  documented root-token rotation/revocation policy.
- `secrets/check-token.json` (root-only 0600) holds the scoped periodic check
  token; it is never printed by package scripts or observations.
- Stopping the service or removing the definition does not delete
  `/var/lib/ambari-openbao/raft`, `/etc/ambari-openbao` or the service account.
- Browser UI click-through was not performed; only the UI HTTP 200 observation
  was recorded. HAProxy/Quick Link refresh was not performed.

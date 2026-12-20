# OpenLDAP Service Extension for REDOOP 9.2.0

This schema-1 mpack adds `OPENLDAP_SERVER` to a compatible REDOOP 9.2.0 stack (target:
REDOOP/9.2.0). Import through Ambari's management pack API or the complete
mpackstore bundle; import only registers definitions. It does not install
software or activate the binding.

## Baseline

| Input | Selected value |
| --- | --- |
| Upstream | OpenLDAP 2.6.16 |
| Official archive | https://www.openldap.org/software/download/OpenLDAP/openldap-release/openldap-2.6.16.tgz |
| Definition release | openldap/1.0.0.1 |
| Extension and service definition | OPENLDAP/1.0 |
| Initial target | Rocky Linux 8, x86_64, REDOOP/9.2.0 |
| Topology | one `OPENLDAP_SERVER` master component |
| Verification | see the core and store acceptance records; update this section with the actual run before distribution |

`source.json` pins the official release. The service definition carries the same
SHA-256, SHA-512 and SHA3-512 values and verifies the downloaded archive against
the SHA-256 before building it. The mpack contains definitions and scripts, not
OpenLDAP binaries. The OpenLDAP source is compiled on the assigned host with the
`gcc`, `make` and `openssl-devel` packages declared by the service's
`osSpecifics`.

OpenLDAP 2.6.16 was chosen because Rocky Linux 8 does not ship an
`openldap-servers` package. The build uses MDB only, disables dynamically loaded
modules, disables the SQL backend and builds TLS support against OpenSSL. The
build prefix and configuration directory are isolated from the OS OpenLDAP
client package:

| Path | Purpose |
| --- | --- |
| `/opt/ambari-openldap` | build prefix (`libexec/slapd`, client tools, sbin symlinks) |
| `/opt/ambari-openldap/.ambari-source-receipt.json` | source and binary identity written after a verified build |
| `/etc/ambari-openldap/slapd.conf` | Ambari-managed native configuration |
| `/etc/ambari-openldap/openldap/schema` | schema files installed by OpenLDAP |
| `/etc/ambari-openldap/rootpw.secret` | root-only generated or last applied rootdn password |
| `/var/lib/ambari-openldap` | persistent MDB data; never removed by stop |
| `/etc/systemd/system/ambari-openldap.service` | systemd unit managed by the service |

## Configuration

`openldap-env` contains the basic settings:

- `base_dn`: naming context made only of `dc=` labels, for example
  `dc=example,dc=com`.
- `root_dn`: administrator DN (`cn=...` below `base_dn`).
- `ldap_port`: LDAP TCP port, default 389.
- `root_password`: optional password of at least eight characters. It is a
  PASSWORD-typed property and has no package default. When empty, the service
  generates a random password once and keeps it in the root-only secret file
  described above; this file is never printed by the scripts.
- `source_url`: optional HTTP(S) mirror of the pinned source archive. The
  SHA-256 pin is always enforced. Leave it empty to use openldap.org; the lab
  documentation records the mirror used for local acceptance.

`openldap-conf/content` is the complete native `slapd.conf`. Users edit it in
the **Configuration Files** tab. The managed placeholders `{{base_dn}}`,
`{{root_dn}}` and `{{root_password_hash}}` are replaced from the basic settings;
unknown placeholders are rejected. The password is supplied to slapd as a
salted SSHA digest, not as plain text. The salt is kept with the secret and is
stable across re-applies, so repeated configuration does not rotate the hash.

The configuration is staged and validated with `slaptest -f <candidate> -u`
before replacing the effective file. A failed validation keeps the previous
file. Saving a configuration version does not restart slapd; restart the service
(or apply it from the restart workflow) to load it.

## Lifecycle And Observations

The service scripts follow Ambari's management-pack execution protocol and record
a structured `software_observation` for each action.

| Action | What it does and verifies |
| --- | --- |
| INSTALL | installs OS packages, creates the `openldap` system account, downloads and checksum-verifies the pinned archive, builds and installs it, writes the identity receipt, then verifies `slapd -VV` reports 2.6.16 |
| CONFIGURE | validates and atomically writes `slapd.conf`, writes the systemd unit with the configured port and reloads systemd, optionally with the rootdn secret prepared |
| START | re-applies configuration, restarts the unit when needed, waits for a real rootdn bind to rootDSE, creates the base entry and the `cn=ambari-openldap-health` marker (or updates its description), then checks health |
| STOP | stops the systemd unit and confirms no matching slapd process remains; data stays in `/var/lib/ambari-openldap` |
| STATUS | read-only health check; no file or LDAP writes |
| SERVICE_CHECK | runs from the check host, resolves `openldap_server_hosts`, queries the assigned host as an anonymous client and verifies the base entry and the marker's configuration digest |
| VERSION_CHECK | verifies the installed receipt, the slapd binary digest and the reported version |

The health marker entry is `cn=ambari-openldap-health,<base_dn>`. Its
`description` is the SHA-256 of the canonical saved configuration (base DN, root
DN, port and complete `slapd.conf` content). The service check recomputes that
digest from Ambari's configuration and compares it with the running server, so a
saved-but-not-restarted change is detected. The root password is deliberately
not part of this digest; the check never sends credentials.

## Repeated Installs, Failures And Data

- A verified receipt makes INSTALL idempotent: the build is skipped and the
  installed binary is verified again. A receipt that identifies another source or
  binary fails instead of being silently replaced.
- A partial `/opt/ambari-openldap` is rebuilt only when it carries the
  `.ambari-openldap-owned` marker written before the first build. A directory
  without that marker is refused, so the service never takes over an unrelated
  installation.
- An interrupted build leaves no receipt and can be retried; the next INSTALL
  rebuilds from the pinned archive.
- STOP and definition retirement do not delete `/var/lib/ambari-openldap`.
  Redefining the unit, changing the package version or upgrading OpenLDAP is
  not automated by this definition. Publish a new definition version and a new
  source digest, then verify the upgrade path.
- `slapd.conf` writes use a lock file in `/etc/ambari-openldap`, keep the
  previous file as `slapd.conf.ambari-before`, validate a staged copy and restore
  the previous file if activation fails.

## Security And Support Boundary

This is a lab service definition, not a production-hardened directory service.
The default configuration has no TLS listener; TLS is compiled in and can be
enabled by provisioning certificates and editing `slapd.conf`. Anonymous access
is limited to the naming context entry and the health marker; other entries are
only available to the configured rootdn. LDAPI, SASL, synchronization/replication,
proxied authorization, multi-master topologies and operating system package
upgrades are outside this definition. Only Rocky Linux 8 is declared by the
service and exercised in this repository.

## Local Validation And Delivery

From the store repository, after installing the matching Ambari mpack tool in a
Python 3.10+ environment:

```sh
ambari-mpack --json validate mpacks/openldap
ambari-mpack --json build --packs openldap --repository . \
  --output dist-openldap --bundle openldap
python3 -m unittest tests.test_openldap -v
```

The definition has no `generic-base` dependency because it is a REDOOP 9.2.0 extension,
like the Kyuubi package; installing the `openldap` bundle alone is sufficient.
For the live store flow, upload the bundle through **Management Packs** or:

```sh
ambari-mpack --server "$AMBARI_SERVER_URL" import dist-openldap/openldap.bundle.tar.gz
ambari-mpack --server "$AMBARI_SERVER_URL" services
ambari-mpack --server "$AMBARI_SERVER_URL" enable <OPENLDAP_SERVICE_ID> --cluster-id <ID>
```

Then add `OPENLDAP` to the compatible REDOOP 9.2.0 cluster through the Add Service
workflow, assign `OPENLDAP_SERVER` to one host, install and start it. See the
store README for `--store-only`, maintenance and operation recovery details.

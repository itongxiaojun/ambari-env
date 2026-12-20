# Kerberos KDC Service Extension for REDOOP 9.2.0

This schema-1 mpack adds a single-master MIT Kerberos Key Distribution Center
(KDC) to a compatible REDOOP 9.2.0 stack. The definition release is
`kerberos/1.0.1.0`; the extension and service definition are `KRB5/1.0`, and the
service `KRB5` contains one `KRB5_MASTER` component.

The pack implements only the KDC and administration server. The REDOOP 9.2.0
`KERBEROS`/`KERBEROS_CLIENT` service and its `krb5.conf` management remain
provided by the stack. Importing this pack does not install software, change
cluster security, or enable the Ambari Kerberos workflow.

## Baseline

| Input | Selected value |
| --- | --- |
| Software | MIT Kerberos supplied by Rocky Linux 8 |
| Verified packages | `krb5-server`, `krb5-workstation`, `krb5-libs`, `krb5-server-ldap` 1.18.2-34.el8_10.1; `openldap-clients` 2.4.46-21.el8_10 |
| Definition release | `kerberos/1.0.1.0` |
| Extension, service, component | `KRB5/1.0`, `KRB5`, `KRB5_MASTER` |
| Initial target | Rocky Linux 8, x86_64, REDOOP/9.2.0 |
| Topology | One `KRB5_MASTER`; no KDC replicas or HA |
| Backend | Service-owned local KDB (default) under `/var/lib/ambari-kdc`, or OpenLDAP through the MIT Kerberos `kldap` module (opt-in) |
| Default ports | KDC 88 TCP/UDP, kadmin 749 TCP, kpasswd 464 TCP/UDP |

The pack deliberately differs from the referenced legacy Redoop KDC definition:

- The default backend remains a local KDB and does not require, create, or
  modify OpenLDAP. An opt-in OpenLDAP backend is available through
  `kdc.backend=openldap`; it connects to an existing OpenLDAP directory that
  already has the Kerberos schema and the required service entries.
- It uses the standard Kerberos ports and does not install the nginx 81-port
  proxy or any front-end load balancer.
- It uses strong AES enctypes only and does not copy the legacy plaintext
  `passwd.txt` handling or weak-crypto defaults.
- It does not manage `/etc/krb5.conf`; that file belongs to the built-in
  `KERBEROS` client service. The KDC host's local tooling uses
  `/etc/ambari-kdc/krb5.conf`.
- It does not redefine `KERBEROS`, because the REDOOP 9.2.0 stack already provides that
  service and an extension with the same name would conflict with the built-in
  definition.
- KDC INSTALL/START are ordered after `OPENLDAP_SERVER` when that service is
  present, and KDC STOP runs before `OPENLDAP_SERVER-STOP`. The role file is
  harmless when no OpenLDAP service exists in the cluster.

## Paths

| Path | Purpose |
| --- | --- |
| `/etc/ambari-kdc/krb5.conf` | Local client configuration for KDC host tools |
| `/etc/ambari-kdc/kdc.conf` | Native KDC configuration rendered from `kdc-conf/content` (local) or `kdc-ldap-conf/content` (OpenLDAP) |
| `/etc/ambari-kdc/kadm5.acl` | kadmind authorization |
| `/etc/ambari-kdc/kadm5.keytab` | kadmind server keytab, rebuilt from existing keys on each start |
| `/etc/ambari-kdc/check.keytab` | Service-check principal keytab, rebuilt from existing keys on each start |
| `/etc/ambari-kdc/admin.secret` | Root-only effective administrator password used by the service check |
| `/etc/ambari-kdc/master.password` | Root-only KDB master password used for database creation and recovery |
| `/etc/ambari-kdc/stash` | KDB master-key stash file |
| `/etc/ambari-kdc/service.keyfile` | Root-only `stashsrvpw` file for `ldap_kdc_dn` and `ldap_kadmind_dn` in the OpenLDAP backend |
| `/var/lib/ambari-kdc/principal*` | Local KDB database files (local backend only) |
| `/var/lib/ambari-kdc/state.json` | Realm, host, backend and initialization state |
| `/var/lib/ambari-kdc/configuration.sha256` | Applied-configuration marker |
| `/var/log/ambari-kdc/` | KDC and kadmind log files |
| `/etc/systemd/system/ambari-kdc.service` | KDC unit |
| `/etc/systemd/system/ambari-kadmin.service` | Administration-server unit |

## Configuration

`krb5-config` holds the basic settings:

- `kdc.realm`: uppercase realm, default `EXAMPLE.COM`. It is recorded when the
  database is first created; changing it later requires a new service and a
  deliberate database migration.
- `kdc.domain`: lowercase DNS domain used by the `domain_realm` mapping.
- `kdc.backend`: `local` (default) or `openldap`. The default preserves existing
  deployments. Changing the backend of an initialized service is rejected; the
  two backends require an explicit migration rather than hidden reinitialization.
- `kdc.admin`: administrator principal name without the realm, default
  `root/admin`.
- `kdc.adminpassword`: optional password for `kdc.admin`, at least eight
  characters. When empty, a random password is generated once and stored in
  `/etc/ambari-kdc/admin.secret`. Read that root-only file from a root shell when
  configuring the Ambari Kerberos wizard; it is never printed by the service.
- `kdc.port`, `kdc.kadmin_port`, `kdc.kpasswd_port`: KDC, kadmin, and kpasswd
  ports.

The OpenLDAP-only settings are required when `kdc.backend` is `openldap`:

- `ldap_kerberos_container_dn`: LDAP container for the realm and principals, for
  example `cn=krbContainer,ou=Kerberos,dc=example,dc=com`.
- `ldap_kdc_dn`, `ldap_kadmind_dn`: existing LDAP service entries used by
  `krb5kdc` (read access to the container) and `kadmind` (write access).
- `kdc.ldap_kdc_password`, `kdc.ldap_kadmind_password`: protected passwords of
  those existing entries. They are used to build the root-only
  `/etc/ambari-kdc/service.keyfile` on the KDC host.
- `kdc.ldap_admin_dn`, `kdc.ldap_admin_password`: optional LDAP administration
  identity used to create the realm. When empty they fall back to
  `openldap-env/root_dn` and `openldap-env/root_password`. A remote KDC cannot
  read a password generated only on the OpenLDAP host, so an explicit protected
  password is required in that case.
- `kdc.ldap_servers`: optional whitespace- or comma-separated `ldap://` or
  `ldaps://` URLs. When empty, the URLs are derived from the assigned
  `OPENLDAP_SERVER` hosts and `openldap-env/ldap_port`.

OpenLDAP prerequisites are deliberately explicit: the directory must already
load the Kerberos schema (`krbPrincipalName` and related attributes), contain the
configured container parent and the two service entries with matching
passwords, and allow those entries to read/write the Kerberos subtree. The
current `mpacks/openldap` definition does not yet provide the Kerberos schema,
service entries, or related ACLs; extending it is a separate, versioned change.
The KDC plugin never edits the OpenLDAP service configuration or its existing
data beyond creating/using the KDC realm entries through MIT Kerberos tools.

Four editable native content configurations are installed and validated before
replacement:

- `krb5-env/content`: complete `/etc/ambari-kdc/krb5.conf`;
- `kdc-conf/content`: complete `/etc/ambari-kdc/kdc.conf` for the local backend;
- `kdc-ldap-conf/content`: complete `/etc/ambari-kdc/kdc.conf` for the OpenLDAP
  backend, including the `kldap` `[dbmodules]` block;
- `kadm5-acl/content`: complete `/etc/ambari-kdc/kadm5.acl`.

The templates use double-brace placeholders supplied by `krb5-config`:
`kdc_realm`, `kdc_domain`, `kdc_host`, `kdc_port`, `kadmin_port`,
`kpasswd_port`, `kdc_admin`, and `check_principal`; the OpenLDAP template also
uses `ldap_servers`, `ldap_kerberos_container_dn`, `ldap_kdc_dn`,
`ldap_kadmind_dn`, and `ldap_service_password_file`. Unknown placeholders are
rejected. The service-check principal is `ambari-kdc-check@REALM` and needs list
privileges; the configured administrator needs all privileges.

The following managed paths and ports must remain consistent: stash
`/etc/ambari-kdc/stash`, ACL `/etc/ambari-kdc/kadm5.acl`, admin keytab
`/etc/ambari-kdc/kadm5.keytab`, the configured `kadmind_port` and
`kpasswd_port`, and (for the local backend) database
`/var/lib/ambari-kdc/principal`. The OpenLDAP template additionally requires the
configured `database_module` and `[dbmodules]` block with `db_library = kldap`,
the configured `ldap_servers`, container DN, kdc/kadmind DNs, and
`/etc/ambari-kdc/service.keyfile`. The realm and KDC host are fixed after
database creation because the database contains host- and realm-specific
principals; moving or reusing it under another identity requires a deliberate
migration.

Saving the configuration does not restart the KDC. The applied-configuration
marker and file comparison let the service check detect a saved-but-not-restarted
change or a manually edited configuration file. Start the service to apply it.
Administrator and LDAP service passwords are not part of the digest and are
never written to the marker or structured observations.

## Lifecycle And Observations

The scripts follow the Ambari management-pack execution protocol and write a
`software_observation` for each lifecycle action.

| Action | What it does and verifies |
| --- | --- |
| INSTALL | Installs the declared OS packages, claims and marks the service directories, writes the two systemd units, and verifies RPM identities |
| CONFIGURE | Validates basic settings, placeholders, native files, ACL permissions, realm/host/backend identity, and managed paths; atomically writes `krb5.conf`, the selected `kdc.conf`, and `kadm5.acl`; writes units; preserves the previous files as `.ambari-before` |
| START | Configures, stops only this service's units, validates and initializes or recovers the database, creates or updates the administrator, rebuilds keytabs from existing keys, checks for foreign port users, starts both units, waits for a real kinit ticket and a network kadmin list, then records the applied-configuration marker |
| STOP | Stops kadmind and krb5kdc, verifies both units are inactive and no service-owned KDC process remains; does not delete the database, LDAP data, stash, keytabs, or secrets |
| STATUS / SERVICE_CHECK | Verifies the applied marker, exact configuration files, realm/host/backend state, administrator secret, both systemd units, the admin and check principals, a real service-check ticket, a network `kadmin listprincs`, and (for OpenLDAP) administrator/service binds and the LDAP realm principal; no configuration or service state is changed |
| VERSION_CHECK | Reports the installed RPM versions and required binaries |

The OpenLDAP START path additionally checks the LDAP administrator bind, the
Kerberos schema, and the two service-account binds before touching the realm. It
runs `kdb5_ldap_util create` for a missing realm, recognizes an existing realm
when the local state file is absent but the master-key stash exists, and builds
the service password file with `stashsrvpw` using protected stdin input. A
missing schema, unavailable directory, bad DN/password, or inconsistent backend
state fails with a readable error rather than a silent success. Merely setting
`kdc.backend=openldap` does not create or modify OpenLDAP itself.

The KDC and kadmind units run the MIT daemons in systemd foreground mode. The
pack does not disable or stop a distribution-provided `krb5kdc`/`kadmin` service.
If another process already owns port 88, 749, or 464, start fails explicitly
instead of treating the foreign listener as this service.

A repeated start is idempotent. Keytab export reuses existing keys rather than
rotating them. Changing `kdc.adminpassword` updates the principal on the next
start; the service check detects the saved-but-unapplied password before then.
If a local database is interrupted while in the `initializing` state, the next
start validates the partial database, keeps it when it already has the realm key,
or removes only the service-owned partial files and retries. A `ready` local
database whose files disappear is reported as data loss. For OpenLDAP, ready
state without the realm principal or local stash is reported instead of being
recreated; a missing local state file can be recovered from an existing LDAP
realm and stash.

## Security And Support Boundary

This is a lab service definition, not a production-hardened or HA KDC. The KDC
and kadmind run as root under systemd; configuration, keytab, secret, service
password, and state files are root-only. The default administrator is created
with the configured or generated password and full kadmind privileges. The
service-check principal has list privileges only. The database uses AES enctypes
and the realm's host principals; the master password, LDAP service passwords,
and generated administrator password are kept in protected Ambari configuration
or root-only files. OpenLDAP administrator and service passwords pass to
`kdb5_ldap_util` only through stdin, never through command arguments or logs.

Single-master operation is the entire current scope. There is no KDC
replication, automatic backup/restore workflow, nginx front-end, multi-master
topology, local/OpenLDAP data migration, or Ambari security-mode automation.
The pack neither installs nor rewrites the built-in REDOOP 9.2.0 `KERBEROS_CLIENT`.
OpenLDAP schema and ACL preparation is an explicit prerequisite, not performed
by this pack in this release. The distribution and version of MIT Kerberos are
supplied by the operating system repositories; the verified package build is
recorded in `source.json` and should be rechecked when the OS repository changes.

## Integration With Ambari Kerberos

After the `KRB5` service is installed and started, use the normal Ambari
**Enable Kerberos** workflow with this KDC (or another external KDC), using the
KDC host, realm, and the `kdc.admin` principal/password from this service. The
built-in `KERBEROS` service remains responsible for `/etc/krb5.conf`, kinit, and
keytab management on cluster hosts. Enabling Kerberos changes the cluster
security mode and is intentionally not performed by this pack or by its
lifecycle actions.

## Local Validation And Delivery

From the store repository, using the matching Ambari mpack tool in a Python 3.10+
environment:

```sh
ambari-mpack --json validate mpacks/kerberos
ambari-mpack --json build --packs kerberos --repository . \
  --output dist-kerberos --bundle kerberos
python3 -m unittest tests.test_kerberos -v
```

The pack has no `generic-base` dependency because it is a REDOOP 9.2.0 extension. The
build archive is `dist-kerberos/kerberos.bundle.tar.gz`. Import and selection use
the normal store flow:

```sh
ambari-mpack --server "$AMBARI_SERVER_URL" import dist-kerberos/kerberos.bundle.tar.gz
ambari-mpack --server "$AMBARI_SERVER_URL" services
```

Then select **Kerberos KDC** in **Available Services**, assign
`KRB5_MASTER` to one Rocky Linux 8 host, and complete the normal install and
start workflow. The bundle contains definitions and scripts, not MIT Kerberos
binaries; the target host obtains the declared packages from its configured OS
repositories. Use 1.0.1.0 or later when selecting the LDAP option; the previously
imported 1.0.0.0 definition remains local-KDB only.

## Verification Record

The implementation has been exercised in a disposable Rocky Linux 8.10 x86_64
container with MIT Kerberos 1.18.2-34.el8_10.1:

- `install`, `configure`, `start`, `health`, `stop`, restart, and `version`
  observations completed with structured results for the local backend;
- after a successful start, stopping the units made the health check fail, and
  restarting restored a valid kinit ticket and network kadmin result;
- saving a changed domain produced a saved-but-not-applied failure until the
  service was restarted;
- an ACL without administrator privileges was rejected and the previously
  applied configuration remained healthy;
- changing the administrator password was detected before start and applied on
  the next start;
- repeated install and restart were idempotent.

A second disposable Rocky Linux 8.10 container test used an OpenLDAP 2.6.16
directory with the Kerberos schema and pre-created `kdc-srv`/`kdc-adm` entries.
It completed the LDAP install, configure, realm creation, start, health, real
`kinit`, network kadmin, principal/keytab creation, stop/restart data retention,
saved-but-not-applied detection, state recovery, and negative checks for LDAP
outage, bad credentials, missing schema, and backend switching. The KDC was not
enabled as the cluster security source and no cluster import/update was performed
for this release. See [docs/kdc-ldap-acceptance.md](../../docs/kdc-ldap-acceptance.md)
for the detailed evidence.

The mpack static validation/build and the Ambari management-pack import and
cluster acceptance must be recorded separately when they are executed. They are
not implied by the container checks above.

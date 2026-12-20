# Kerberos KDC OpenLDAP Backend Acceptance Record

This record covers the optional OpenLDAP (`kldap`) backend added in
`mpacks/kerberos` version `1.0.1.0`. It is disposable-container lab evidence, not
an Ambari cluster acceptance and not an upstream release certification. The
existing local-KDB acceptance for `1.0.0.0` remains in
[kerberos-acceptance.md](kerberos-acceptance.md).

## Environment

| Item | Value |
| --- | --- |
| Date | 2026-12-15 |
| KDC host | Disposable Rocky Linux 8.10 x86_64 container `kerberos-kdc-test`; hostname inside the container `node1.ambari-cluster.local` |
| Control host | `fireflyer@192.168.100.103` |
| MIT Kerberos | 1.18.2-34.el8_10.1; `krb5-server`, `krb5-workstation`, `krb5-libs`, `krb5-server-ldap` |
| LDAP client | `openldap-clients` 2.4.46-21.el8_10 |
| OpenLDAP test server | OpenLDAP 2.6.16 binary/schema copied from the existing node1 build, configured as an independent server on `ldap://127.0.0.1:1389/` |
| LDAP schema | core, cosine, nis, inetorgperson and `kerberos.schema`; index on `krbPrincipalName` |
| Realm / domain | `EXAMPLE.COM` / `example.com` |
| Service entries | Pre-created `cn=kdc-srv,ou=Control,dc=example,dc=com` and `cn=kdc-adm,ou=Control,dc=example,dc=com` with test-only passwords |
| Ambari cluster | Not used for this record; cluster security type was not changed |

The test directory's schema/ACL preparation was deliberately external to the KDC
service definition. The current `mpacks/openldap` package still does not provide
the Kerberos schema, KDC service entries, or their ACLs; extending that package
was not part of this version and remains a documented prerequisite.

## Static, Unit And Build Evidence

Run from the store repository after removing Python caches:

```sh
ambari-mpack --json validate mpacks/kerberos
python3 -m unittest tests.test_kerberos -v
ambari-mpack --json build --packs kerberos --repository . \
  --output dist-kerberos-1.0.1.0 --bundle kerberos
```

Observed results:

- static validation: `{"files":20,"name":"kerberos","schema_version":1,"validation":"STATIC","version":"1.0.1.0"}`;
- unit tests: 10 tests passed, covering the existing local-KDB behavior plus
  LDAP settings/derivation, LDAP config rendering/validation, secret-free
  digests, backend identity and LDAP applied state;
- target repository full suite: `python3 -m unittest discover -s tests`
  reported 382 tests OK (skipped=1); a rebuild on the target host produced the
  same archive digests shown below;
- archives (repeated builds produced the same digests):

| Artifact | SHA-256 |
| --- | --- |
| `dist-kerberos-1.0.1.0/kerberos-1.0.1.0.tar.gz` | `555c53a7d6f3cf67ac3c4f1968bbaadb07262501689ecfe374c8a48c7d103735` |
| `dist-kerberos-1.0.1.0/kerberos.bundle.tar.gz` | `0ef5573dc638dba8a2b85bf7e79b58abc0801396918359dffb840d36d2c650f0` |

The archives contain the four shared helper modules and the new
`ldap_support.py`; no `__pycache__` or AppleDouble members were included.

## Observed LDAP Lifecycle

The low-level observer was invoked in the disposable container with a generated
1.0.1.0 request whose `parameters` were produced by
`kdc_config.parameters_from_configurations` from the service configuration
files plus an `openldap-env` context and `clusterHostInfo` in which
`openldap_server_hosts` contained the test LDAP host. Actions use the same
request shape as Ambari's management-pack execution protocol.

| Step | Observed result |
| --- | --- |
| INSTALL | APPLIED; reported `krb5-server-ldap` 1.18.2-34.el8_10.1 and `openldap-clients` 2.4.46-21.el8_10 among the installed packages |
| CONFIGURE | APPLIED; wrote `krb5.conf`, the `kdc-ldap-conf` content as `kdc.conf`, and `kadm5.acl`; marker `configuration_sha256` computed |
| START | APPLIED; `kdb5_ldap_util create` created the realm entries, `stashsrvpw` created the service password file, the admin and check principals were created, both units were active, and the health result reported `backend=openldap`, `ldap.realm_principal=true`, `ldap.service_credentials=true`, a valid `kinit` ticket and a network `kadmin listprincs` |
| LDAP contents | `cn=EXAMPLE.COM,cn=krbContainer,ou=Kerberos,dc=example,dc=com`, `krbPrincipalName=krbtgt/EXAMPLE.COM@EXAMPLE.COM,...`, the configured administrator and the service-check principal were present in LDAP |
| Principal/keytab | `kadmin.local addprinc -randkey test-svc@EXAMPLE.COM`, `ktadd`, and `kinit -kt` succeeded; `klist` showed the expected `krbtgt/EXAMPLE.COM@EXAMPLE.COM` ticket; the test principal was deleted afterwards |
| HEALTH | APPLIED with the valid ticket, network kadmin and LDAP observations |
| STOP | APPLIED; both units inactive and no matching KDC process remained |
| HEALTH after STOP | Failed as expected: `ambari-kdc.service is not active (inactive)` |
| START after STOP | APPLIED with `created=false`, `recovered=false`; the realm was reused and health passed again |
| VERSION_CHECK | APPLIED; reported the Kerberos and LDAP package identities and required binaries |

## Negative, Credential And Recovery Evidence

| Scenario | Observed result |
| --- | --- |
| Saved configuration not applied | Changing `kdc.domain` to `example.net` made HEALTH fail with "The KDC service has not applied the saved configuration; restart it"; START applied it and HEALTH passed; the original domain was then restored with the same sequence |
| OpenLDAP unavailable | Stopping the test LDAP server made HEALTH fail with `OpenLDAP query failed against all configured servers`; starting it again restored APPLIED health |
| Wrong LDAP administrator password | HEALTH failed with an LDAP bind error; no password appeared in the result |
| Wrong `ldap_kdc_dn` password | HEALTH failed with an LDAP bind error; no password appeared in the result |
| Missing Kerberos schema | A second test LDAP instance on another port without `kerberos.schema` was rejected by the preflight check with "OpenLDAP does not load the Kerberos schema" |
| Backend switch | Configuring `kdc.backend=local` while the state belonged to OpenLDAP was rejected with "The KDC database uses the openldap backend; changing backends requires an explicit migration" |
| Missing local state with existing realm | Removing `/var/lib/ambari-kdc/state.json` and running START recovered with `recovered=true`; HEALTH passed |
| Secret exposure check | Result files were scanned for the test-only LDAP/service passwords and contained none; the result marker/digest excludes administrator and LDAP service passwords |

## Local-KDB Regression

After the LDAP run, the container's original local-KDB `1.0.0.0` state was
restored from a pre-test backup and the updated 1.0.1.0 scripts were exercised
with a local-backend request. CONFIGURE, START and HEALTH all returned APPLIED;
the existing local KDB, stash, keytabs and administrator principal were reused.
The new `kdc.backend` field defaults to `local` for state/configs that do not
contain it.

## Boundary Of This Acceptance

This run covered Rocky Linux 8 x86_64, one KDC master, an OpenLDAP 2.6.16 server
with externally prepared Kerberos schema and service entries, the service-owned
local KDB default, and the lower-level observer/probe lifecycle. It did **not**
execute:

- Ambari IMPORT/ENABLE/UPDATE or an Add Service/UI workflow for 1.0.1.0;
- `service.py`/`service_check.py` through an Ambari Agent (the observer and probe
  were exercised directly);
- multi-KDC/HA, nginx or any 81-port front-end, KDC replication, backup/restore
  workflows, or migration between local and OpenLDAP backends;
- a managed OpenLDAP schema/ACL/service-entry setup (the current `openldap`
  package does not yet supply those prerequisites);
- LDAP TLS (`ldaps://`) or certificate validation, another OS/architecture, or
  a production-hardened configuration;
- any change to the existing `ambari-cluster` services or its `security_type`.

Those items remain pending cluster or follow-up acceptance. The package
`source.json` uses `CONTAINER_ACCEPTED_PENDING_CLUSTER` to reflect the
evidence above without claiming a cluster acceptance.

## Cluster Deployment Evidence (1.0.1.0, Local-KDB Backend)

On 2026-12-15 the built 1.0.1.0 archive was deployed to the existing
`BIGTOP-3.3.0` `ambari-cluster` without changing its security mode or its
existing `KRB5` local database. The following evidence is from Ambari REST and
mpack operation records on the target server.

| Item | Evidence |
| --- | --- |
| Bundle imported | mpack operation `69b10258-7880-423e-90d0-a764ff1bc3c0`, action `IMPORT`, `SUCCEEDED`, release `kerberos/1.0.1.0`, archive SHA-256 `555c53a7d6f3cf67ac3c4f1968bbaadb07262501689ecfe374c8a48c7d103735`, effective snapshot `f7bf79a5a24c8b9b341831b1e6600c20a5317d8d12e8f111ce781147f1f44b88` |
| Existing service updated | mpack operation `b074a768-719e-45d3-a3ce-c3b57e3867a1`, action `UPDATE`, target `kerberos/1.0.0.0`, `maintenance=true`, stack `BIGTOP/3.3.0`, `SUCCEEDED`, new effective snapshot `b3365e228de4a2f804dc2c0bec413521f9c5e85c20f32c405d1ef09d409a182e` |
| Operation conflict handling | An earlier update submission returned `OPERATION_CONFLICT` while an unrelated RustFS catalog mutation was finishing; no mpack mutation was accepted. The update was resubmitted after the catalog was free and succeeded. |
| Service state restored | After the definition update, Ambari showed `KRB5` as `INSTALLED` despite the KDC process still running; a service `STARTED` transition was submitted (request `281`, one task, `COMPLETED`, task `484`). The start task used definition snapshot `b3365e22…`, reported `database.created=false`, `database.recovered=false`, state `backend=local`, realm `EXAMPLE.COM`, and a previous `created_at` of 2026-12-14, so the existing local KDB data was retained. |
| Service check | `KRB5_SERVICE_CHECK` request `282` `COMPLETED`, task `485`; structured output shows `backend=local`, state `backend=local`, realm `EXAMPLE.COM`, admin principal present, a valid service-check ticket, network `kadmin listprincs=true`, and both `ambari-kdc.service`/`ambari-kadmin.service` active on `node1.ambari-cluster.local`. |
| Version check | `VERSION_CHECK` request `287` `COMPLETED`, task `490`, exit code 0, definition snapshot `b3365e22…`; it reported the core packages `krb5-server`, `krb5-workstation`, `krb5-libs`, `python3-dbus`, and `python3-gobject-base`, without requiring LDAP packages in local mode. |
| Final state | `KRB5` service state `STARTED`; host component `KRB5_MASTER` on `node1.ambari-cluster.local` `STARTED`; maintenance `OFF`; cluster `security_type` unchanged. |

The update/start/service-check/version-check tasks used the new definition
snapshot, not the old 1.0.0.0 scripts. The existing local KDB, administrator
principal, keytabs, stash and configuration marker were preserved. No cluster
test of the OpenLDAP backend was attempted because the current `OPENLDAP`
service definition still lacks the Kerberos schema, KDC service entries and
related ACLs documented above.

Two intermediate REST calls for `VERSION_CHECK` were rejected before any task
ran: the first omitted explicit hosts (Ambari reported no eligible hosts), and
the second supplied the hosts value as a JSON array instead of the
comma-separated string the API requires (HTTP 500, server-side cast exception).
The third request with the correct string form succeeded. These validation-only
failures did not alter KDC configuration or data.

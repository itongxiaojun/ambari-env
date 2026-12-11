#!/usr/bin/env bash
set -euo pipefail
umask 077

state=/opt/ambari-community/run-ranger24/security-ldap-lab
secrets="$state/identities"
mkdir -p "$secrets"
for account in security-reader security-smoke; do
  if [[ ! -s $secrets/$account ]]; then
    (set -o noclobber; openssl rand -hex 24 > "$secrets/$account")
  fi
done

# Pass passwords over stdin to the hashing tool, never as command arguments.
reader_hash=$(tr -d '\n' < "$secrets/security-reader" |
  docker exec -i security-openldap slappasswd -T /dev/stdin)
user_hash=$(tr -d '\n' < "$secrets/security-smoke" |
  docker exec -i security-openldap slappasswd -T /dev/stdin)

set +e
docker exec -i -e LDAPTLS_CACERT=/container/service/slapd/assets/certs/ca.crt security-openldap sh -ec '
  password_file=$(mktemp)
  trap '\''rm -f "$password_file"'\'' EXIT
  printf %s "$LDAP_ADMIN_PASSWORD" > "$password_file"
  ldapadd -c -x -H ldaps://ldap.security.lab.test:636 \
    -D cn=admin,dc=security,dc=lab,dc=test -y "$password_file"
' <<LDIF
dn: ou=users,dc=security,dc=lab,dc=test
objectClass: organizationalUnit
ou: users

dn: ou=groups,dc=security,dc=lab,dc=test
objectClass: organizationalUnit
ou: groups

dn: uid=security-reader,ou=users,dc=security,dc=lab,dc=test
objectClass: inetOrgPerson
cn: Security Directory Reader
sn: Reader
uid: security-reader
userPassword: $reader_hash

dn: uid=security-smoke,ou=users,dc=security,dc=lab,dc=test
objectClass: inetOrgPerson
cn: Security Smoke Test
sn: Test
uid: security-smoke
userPassword: $user_hash

dn: cn=security-hdfs-read,ou=groups,dc=security,dc=lab,dc=test
objectClass: groupOfNames
cn: security-hdfs-read
member: uid=security-smoke,ou=users,dc=security,dc=lab,dc=test
LDIF

# ldapadd -c returns 68 when the expected test entries already exist.
status=$?
set -e
if [[ $status != 0 && $status != 68 ]]; then
  exit "$status"
fi
if ! docker exec security-openldap ldapsearch -Q -LLL -Y EXTERNAL -H ldapi:/// \
  -o ldif-wrap=no -b cn=config '(olcSuffix=dc=security,dc=lab,dc=test)' olcAccess |
  grep -F 'by dn.exact="uid=security-reader,ou=users,dc=security,dc=lab,dc=test" read' >/dev/null; then
  docker exec -i security-openldap ldapmodify -Q -Y EXTERNAL -H ldapi:/// <<'ACL'
dn: olcDatabase={1}mdb,cn=config
changetype: modify
add: olcAccess
olcAccess: {2}to dn.subtree="dc=security,dc=lab,dc=test" by dn.exact="uid=security-reader,ou=users,dc=security,dc=lab,dc=test" read by * break
ACL
fi

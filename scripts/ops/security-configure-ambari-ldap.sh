#!/usr/bin/env bash
set -euo pipefail
umask 077
IFS= read -r ambari_password
c=ambari-community330-ranger24-c8ff793a-controller-1
state=/opt/ambari-community/run-ranger24/security-ldap-lab
test -s "$state/identities/truststore" || openssl rand -hex 20 > "$state/identities/truststore"
docker cp "$state/tls/ca.crt" "$c:/etc/ambari-server/conf/security-lab-ca.crt"

{
  cat "$state/identities/security-reader" "$state/identities/truststore"
  printf '%s\n' "$ambari_password"
} | docker exec -i "$c" bash -ec '
read -r bind_password
read -r trust_password
read -r ambari_password
export TRUST_PASSWORD="$trust_password"
store=/etc/ambari-server/conf/security-lab-trust.jks
if [[ ! -f $store ]]; then
  keytool -importcert -noprompt -alias security-lab-ca -storetype JKS \
    -keystore "$store" -storepass:env TRUST_PASSWORD -file /etc/ambari-server/conf/security-lab-ca.crt
fi
ambari-server setup-ldap --silent --ldap-primary-host ldap.security.lab.test --ldap-primary-port 636 --ldap-ssl true \
  --ldap-secondary-host ldap.security.lab.test --ldap-secondary-port 636 \
  --ldap-user-group-member-attr memberOf --ldap-referral ignore \
  --ldap-sync-disable-endpoint-identification false --ldap-sync-username-collisions-behavior skip \
  --ldap-force-lowercase-usernames true --ldap-pagination-enabled false \
  --ldap-manage-services false --ldap-type Generic --ldap-user-class inetOrgPerson --ldap-user-attr uid \
  --ldap-group-class groupOfNames --ldap-group-attr cn --ldap-member-attr member \
  --ldap-dn dn --ldap-base-dn dc=security,dc=lab,dc=test --ldap-bind-anonym false \
  --ldap-manager-dn uid=security-reader,ou=users,dc=security,dc=lab,dc=test \
  --ldap-manager-password "$bind_password" --ldap-save-settings --ldap-force-setup \
  --truststore-type jks --truststore-path "$store" --truststore-password "$trust_password" \
  --ldap-enabled-ambari true --ambari-admin-username admin --ambari-admin-password "$ambari_password"
'

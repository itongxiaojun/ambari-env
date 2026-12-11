#!/usr/bin/env bash
set -euo pipefail

for role in controller worker2 worker3; do
  node="ambari-community330-ranger24-c8ff793a-$role-1"
  docker exec security-freeipa cat /data/security-smoke-password |
    docker exec -i "$node" bash -ec '
      umask 077
      work=$(mktemp -d)
      trap '\''rm -f "$work/krb5.conf" "$work/ccache"; rmdir "$work"'\'' EXIT
      export KRB5_CONFIG="$work/krb5.conf" KRB5CCNAME="FILE:$work/ccache"
      cat > "$KRB5_CONFIG" <<CONF
[libdefaults]
 default_realm = SECURITY.LAB.TEST
 dns_lookup_kdc = false
[realms]
 SECURITY.LAB.TEST = {
   kdc = ipa.security.lab.test
 }
CONF
      hostname -f
      timeout 20 kinit security-smoke@SECURITY.LAB.TEST
      timeout 20 kvno host/ipa.security.lab.test@SECURITY.LAB.TEST
      klist
    '
done

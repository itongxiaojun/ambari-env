#!/usr/bin/env bash
set -euo pipefail
umask 077
IFS= read -r ambari_password
controller=ambari-community330-ranger24-c8ff793a-controller-1
worker=ambari-community330-ranger24-c8ff793a-worker2-1
state=/opt/ambari-community/run-ranger24/security-ldap-lab
staging=$(mktemp -d)
trap 'rm -f "$staging/trust.jks"; rmdir "$staging"' EXIT

docker cp "$controller:/etc/ambari-server/conf/security-lab-trust.jks" "$staging/trust.jks"
docker cp "$staging/trust.jks" "$worker:/etc/security-lab-trust.jks"
docker exec "$worker" chmod 644 /etc/security-lab-trust.jks

AMBARIPASS="$ambari_password" python3 - "$state" <<'PY'
import base64
import datetime
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

root = "http://127.0.0.1:28083/api/v1/clusters/community330_ranger24"
credentials = base64.b64encode(("admin:" + os.environ["AMBARIPASS"]).encode()).decode()
secrets = Path(sys.argv[1]) / "identities"
kind = "ranger-ugsync-site"
base = "dc=security,dc=lab,dc=test"

def api(suffix="", method="GET", data=None):
    request = urllib.request.Request(
        root + suffix, None if data is None else json.dumps(data).encode(),
        {"Authorization": "Basic " + credentials, "X-Requested-By": "security-lab",
         "Content-Type": "application/json"}, method=method,
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        body = response.read()
    return json.loads(body) if body else {}

old_tag = api("?fields=Clusters/desired_configs")["Clusters"]["desired_configs"][kind]["tag"]
current = api("/configurations?" + urllib.parse.urlencode({"type": kind, "tag": old_tag}))["items"][0]
properties = current["properties"]
desired = {
    "source.impl.class": "org.apache.ranger.ldapusersync.process.LdapUserGroupBuilder",
    "ldap.url": "ldaps://ldap.security.lab.test:636",
    "ldap.binddn": f"uid=security-reader,ou=users,{base}",
    "ldap.ldapbindpassword": (secrets / "security-reader").read_text().strip(),
    "ldap.searchBase": base,
    "ldap.starttls": "false",
    "ldap.user.searchbase": f"ou=users,{base}",
    "ldap.user.objectclass": "inetOrgPerson",
    "ldap.user.nameattribute": "uid",
    "ldap.user.searchfilter": "(uid=security-smoke)",
    "group.searchenabled": "true",
    "group.searchbase": f"ou=groups,{base}",
    "group.objectclass": "groupOfNames",
    "group.nameattribute": "cn",
    "group.memberattributename": "member",
    "group.searchfilter": "(cn=security-hdfs-read)",
    "group.usermapsyncenabled": "true",
    "truststore.file": "/etc/security-lab-trust.jks",
    "truststore.password": (secrets / "truststore").read_text().strip(),
}
changes = {"ranger.usersync." + key: val for key, val in desired.items()}
if any(properties.get(k) != v for k, v in changes.items()):
    tag = "security-ldap-" + datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d%H%M%S")
    properties.update(changes)
    api(method="PUT", data={"Clusters": {"desired_config": {
        "type": kind, "tag": tag, "properties": properties,
        "properties_attributes": current.get("properties_attributes", {}),
        "service_config_version_note": "OpenLDAP test user and group",
    }}})
    print(f"Ranger Usersync configuration {old_tag} -> {tag}")
result = api("/requests", method="POST", data={
    "RequestInfo": {"command": "RESTART", "context": "Apply OpenLDAP to Ranger Usersync"},
    "Requests/resource_filters": [{
        "service_name": "RANGER", "component_name": "RANGER_USERSYNC",
        "hosts": "worker2.bigtop.apache.org",
    }],
})
print("Ranger Usersync restart request", result.get("Requests", {}).get("id", "see Ambari"))
PY

"""OpenLDAP service check: query the assigned host and verify the saved configuration."""

import os
import re
import subprocess

from resource_management.core.exceptions import Fail
from resource_management.libraries.script.script import Script

import openldap_config as cfg

HOST = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]*$")


def search(binary, host, port, base, attributes):
    return subprocess.run(
        [binary, "-LLL", "-o", "ldif-wrap=no", "-x",
         "-H", "ldap://%s:%d" % (host, port), "-b", base, "-s", "base"] + attributes,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        universal_newlines=True, timeout=20, check=False)


def checked_entry(result, expected_dn, attribute):
    if result.returncode != 0:
        raise Fail("LDAP query for %s failed with exit status %d" % (expected_dn, result.returncode))
    entries = cfg.parse_ldif(result.stdout or "")
    if not entries:
        raise Fail("LDAP returned no entry for %s" % expected_dn)
    actual_dn = (entries[0].get("dn") or [""])[0]
    if actual_dn.lower() != expected_dn.lower():
        raise Fail("LDAP returned a different entry than %s" % expected_dn)
    return (entries[0].get(attribute) or [None])[0]


class Check(Script):
    def service_check(self, env):
        config = self.get_config()
        hosts = config.get("clusterHostInfo", {}).get("openldap_server_hosts", [])
        if not isinstance(hosts, list) or len(hosts) != 1 or not isinstance(hosts[0], str):
            raise Fail("Exactly one OPENLDAP_SERVER host is required")
        host = hosts[0]
        if not HOST.fullmatch(host):
            raise Fail("The assigned OpenLDAP host name is invalid")
        try:
            parameters = cfg.parameters_from_configurations(config.get("configurations", {}))
            values = cfg.settings(parameters)
        except ValueError as error:
            raise Fail(str(error))
        binary = cfg.LDAPSEARCH if os.path.isfile(cfg.LDAPSEARCH) else "/usr/bin/ldapsearch"
        if not os.path.isfile(binary):
            raise Fail("ldapsearch is not available on the service check host")
        digest = cfg.digest_for(values)
        try:
            checked_entry(search(binary, host, values["ldap_port"], values["base_dn"], ["dn"]),
                          values["base_dn"], "dn")
            marker_dn = cfg.marker_dn(values["base_dn"])
            described = checked_entry(
                search(binary, host, values["ldap_port"], marker_dn, ["description"]),
                marker_dn, "description")
        except (OSError, subprocess.SubprocessError) as error:
            raise Fail("OpenLDAP service check failed: " + type(error).__name__)
        if described != digest:
            raise Fail("OpenLDAP has not loaded the saved configuration")
        self.put_structured_out({
            "host": host, "base_dn": values["base_dn"], "marker_dn": marker_dn,
            "configuration_sha256": digest,
        })


if __name__ == "__main__":
    Check().execute()

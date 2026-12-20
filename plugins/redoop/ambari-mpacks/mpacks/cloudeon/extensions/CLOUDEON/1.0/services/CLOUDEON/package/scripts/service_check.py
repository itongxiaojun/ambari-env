"""Cloudeon service check: verify the assigned host, saved configuration, and UI."""

import hashlib
import json
import socket
import subprocess
import urllib.request

from resource_management.core.exceptions import Fail
from resource_management.libraries.script.script import Script

import cloudeon_config as cfg
import runtime as service_runtime


def http_get(url, timeout=15):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=timeout) as response:
        body = response.read(1024 * 1024 + 1)
        if len(body) > 1024 * 1024:
            raise ValueError("bounded response exceeded")
        return response.getcode(), response.headers.get_content_type(), body


def check_health(host, port):
    url = "http://%s:%d/actuator/health" % (host, port)
    try:
        status, unused_content_type, body = http_get(url)
    except Exception as error:
        raise Fail("Cloudeon health endpoint is unreachable on %s:%d (%s)"
                   % (host, port, type(error).__name__))
    if status != 200:
        raise Fail("Cloudeon health endpoint returned HTTP %s on %s:%d" % (status, host, port))
    try:
        value = json.loads(body.decode("utf-8"))
    except (UnicodeError, ValueError):
        raise Fail("Cloudeon health endpoint did not return JSON on %s:%d" % (host, port))
    if not isinstance(value, dict) or value.get("status") != "UP":
        raise Fail("Cloudeon health endpoint is not UP on %s:%d" % (host, port))
    components = value.get("components", {})
    if isinstance(components, dict):
        database = components.get("db", {})
        if isinstance(database, dict) and database.get("status") not in (None, "UP"):
            raise Fail("Cloudeon database component is not UP on %s:%d" % (host, port))
    return True


def check_ui(host, port):
    url = "http://%s:%d/" % (host, port)
    try:
        status, content_type, unused_body = http_get(url)
    except Exception as error:
        raise Fail("Cloudeon UI is unreachable on %s:%d (%s)"
                   % (host, port, type(error).__name__))
    if status != 200 or content_type != "text/html":
        raise Fail("Cloudeon UI did not return an HTML page on %s:%d" % (host, port))
    return True


def check_local(host, local_host, values):
    if local_host != host:
        return False
    try:
        software = service_runtime.installed_identity()
        runtime_bytes = cfg.RUNTIME.read_bytes()
        runtime = json.loads(runtime_bytes.decode("utf-8"))
        marker = json.loads(cfg.MARKER.read_text(encoding="utf-8"))
    except (OSError, ValueError, RuntimeError) as error:
        raise Fail("Cloudeon local installation is incomplete on %s: %s"
                   % (host, str(error)[:300]))
    if runtime.get("configuration_sha256") != cfg.configuration_digest(values):
        raise Fail("Cloudeon has saved configuration that has not been applied on %s; restart the service"
                   % host)
    digest = hashlib.sha256(runtime_bytes).hexdigest()
    if not isinstance(marker, dict) or marker.get("runtime_sha256") != digest:
        raise Fail("Cloudeon has not loaded the saved runtime configuration on %s; restart the service"
                   % host)
    try:
        state = subprocess.run(
            ["/usr/bin/systemctl", "is-active", cfg.UNIT],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            universal_newlines=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        raise Fail("Cloudeon systemd unit cannot be observed on %s (%s)"
                   % (host, type(error).__name__))
    if state.returncode != 0 or (state.stdout or "").strip() != "active":
        raise Fail("Cloudeon systemd unit is not active on %s" % host)
    return software.get("version")


class Check(Script):
    def service_check(self, env):
        config = self.get_config()
        hosts = config.get("clusterHostInfo", {}).get("cloudeon_server_hosts", [])
        if not isinstance(hosts, list) or len(hosts) != 1 or not isinstance(hosts[0], str):
            raise Fail("Exactly one CLOUDEON_SERVER host is required")
        host = hosts[0]
        if not host or not all(character.isalnum() or character in ".-" for character in host):
            raise Fail("The assigned Cloudeon host name is invalid")
        local_host = config.get("agentLevelParams", {}).get("hostname") or socket.gethostname()
        parameters = cfg.parameters_from_configurations(
            config.get("configurations", {}), host, local_host
        )
        try:
            values = cfg.settings(parameters)
        except ValueError as error:
            raise Fail(str(error))
        port = values["server_port"]
        check_health(host, port)
        check_ui(host, port)
        version = check_local(host, local_host, values)
        self.put_structured_out({
            "host": host,
            "port": port,
            "health": "UP",
            "ui": True,
            "local_verification": bool(version),
            "software_version": version,
        })


if __name__ == "__main__":
    Check().execute()

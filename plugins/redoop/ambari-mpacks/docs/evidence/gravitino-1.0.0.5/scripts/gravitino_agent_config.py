#!/usr/bin/env python3
"""Save the Gravitino Pinpoint/SkyWalking settings through the Ambari config API.

This is the same desired-config and service-config-version path used by the
Ambari configuration form. It reads the current gravitino-env properties,
adds the 1.0.0.5 monitoring fields, creates a tagged configuration version, and
verifies the saved values without printing credentials.
"""

import base64
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


AGENT_PROPERTIES = {
    "pinpoint_enabled": "true",
    "pinpoint_agent_jar": "/opt/pinpoint-agent/4.0.1/pinpoint-bootstrap-4.0.1.jar",
    "pinpoint_service_name": "GRAVITINO",
    "pinpoint_application_name": "GRAVITINO",
    "pinpoint_agent_id": "node1-gravitino",
    "pinpoint_collector_host": "node1.ambari-cluster.local",
    "pinpoint_agent_port": "9991",
    "pinpoint_metadata_port": "9991",
    "pinpoint_stat_port": "9992",
    "pinpoint_span_port": "9993",
    "pinpoint_profile": "release",
    "skywalking_enabled": "true",
    "skywalking_agent_jar": "/opt/skywalking-agent/9.8.0/skywalking-agent.jar",
    "skywalking_service_name": "GRAVITINO",
    "skywalking_collector_backend_services": "node1.ambari-cluster.local:11800",
    "skywalking_instance_name": "node1-gravitino",
    "skywalking_namespace": "",
}


def load_env():
    path = Path(os.path.expanduser("~/.config/ambari-mpack.env"))
    values = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[7:].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value
    for name in ("AMBARI_SERVER_URL", "AMBARI_USERNAME", "AMBARI_PASSWORD"):
        if not values.get(name):
            raise RuntimeError("Missing " + name + " in ~/.config/ambari-mpack.env")
    return values


def main():
    env = load_env()
    base = env["AMBARI_SERVER_URL"].rstrip("/")
    if not base.endswith("/api/v1"):
        base += "/api/v1"
    auth = "Basic " + base64.b64encode(
        (env["AMBARI_USERNAME"] + ":" + env["AMBARI_PASSWORD"]).encode("utf-8")).decode("ascii")

    def call(method, path, value=None):
        data = None if value is None else json.dumps(value).encode("utf-8")
        request = urllib.request.Request(
            base + "/" + path, data=data, method=method,
            headers={"Authorization": auth, "X-Requested-By": "ambari",
                     "Content-Type": "application/json", "Accept": "*/*"})
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                content = response.read()
                return response.status, json.loads(content) if content else {}
        except urllib.error.HTTPError as error:
            raw = error.read().decode("utf-8", "replace")
            raise RuntimeError("HTTP %s on %s: %s" % (error.code, path, raw[:1000]))

    status, desired = call("GET", "clusters/ambari-cluster?fields=Clusters/desired_configs")
    configs = desired["Clusters"]["desired_configs"]
    if "gravitino-env" not in configs:
        raise RuntimeError("No gravitino-env desired configuration is present")
    old_tag = configs["gravitino-env"]["tag"]
    query = urllib.parse.urlencode({"type": "gravitino-env", "tag": old_tag, "fields": "*"})
    _, current = call("GET", "clusters/ambari-cluster/configurations?" + query)
    items = [item for item in current.get("items", []) if item.get("tag") == old_tag]
    if len(items) != 1:
        raise RuntimeError("Could not identify the current gravitino-env configuration")
    old_properties = dict(items[0]["properties"])
    saved = dict(old_properties)
    saved.update(AGENT_PROPERTIES)
    tag = "GRAVITINO_MONITORING_%d" % int(time.time())
    note = "Enable Ambari-managed Pinpoint and SkyWalking Java Agent monitoring for GRAVITINO"
    payload = {
        "RequestInfo": {"context": note},
        "Clusters": {"desired_config": [{
            "type": "gravitino-env",
            "tag": tag,
            "properties": saved,
            "service_config_version_note": note,
        }]},
    }
    _, response = call("PUT", "clusters/ambari-cluster", payload)
    _, desired = call("GET", "clusters/ambari-cluster?fields=Clusters/desired_configs")
    final = desired["Clusters"]["desired_configs"]["gravitino-env"]
    if final.get("tag") != tag:
        raise RuntimeError("Ambari did not save the requested gravitino-env tag")
    query = urllib.parse.urlencode({"type": "gravitino-env", "tag": tag, "fields": "*"})
    _, stored = call("GET", "clusters/ambari-cluster/configurations?" + query)
    stored_items = [item for item in stored.get("items", []) if item.get("tag") == tag]
    if len(stored_items) != 1:
        raise RuntimeError("Could not read back the saved gravitino-env configuration")
    saved_values = stored_items[0]["properties"]
    for key, value in old_properties.items():
        if key in AGENT_PROPERTIES:
            continue
        if saved_values.get(key) != value:
            raise RuntimeError("An existing gravitino-env property was not preserved: " + key)
    for key, value in AGENT_PROPERTIES.items():
        if saved_values.get(key) != value:
            raise RuntimeError("A monitoring property was not saved: " + key)
    result = {
        "saved": True,
        "old_tag": old_tag,
        "new_tag": tag,
        "property_count": len(saved_values),
        "monitoring_property_count": len(AGENT_PROPERTIES),
        "response_keys": sorted(response.keys()),
        "service_config_version_note": note,
    }
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

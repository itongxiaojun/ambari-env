#!/usr/bin/env python3
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

WORK = Path("/home/fireflyer/work/duckdb-deploy")


def load_env(path):
    values = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key] = value
    return values


env = load_env(os.path.expanduser("~/.config/ambari-mpack.env"))
base = env["AMBARI_SERVER_URL"].rstrip("/") + "/api/v1"
auth = "Basic " + base64.b64encode((env["AMBARI_USERNAME"] + ":" + env["AMBARI_PASSWORD"]).encode()).decode()
token = (WORK / "quack.token").read_text(encoding="utf-8").strip()


def call(method, path, value=None):
    data = None if value is None else json.dumps(value).encode("utf-8")
    request = urllib.request.Request(base + "/" + path, data=data, method=method, headers={
        "Authorization": auth, "X-Requested-By": "ambari", "Content-Type": "application/json",
        "Accept": "*/*"})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            content = response.read()
            return json.loads(content) if content else {}
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", "replace").replace(token, "[REDACTED]")
        raise RuntimeError("HTTP %s %s" % (error.code, raw[:1000]))


action = sys.argv[1]
if action not in ("drift", "restore"):
    raise SystemExit("unknown action")
wanted = "8" if action == "drift" else "4"
current = call("GET", "clusters/ambari-cluster/configurations?type=duckdb-env&fields=properties")
items = current.get("items", [])
if not items:
    raise RuntimeError("no duckdb-env configuration found")
current = sorted(items, key=lambda item: int(item.get("version", 0)))[-1]
properties = dict(current["properties"])
required = {"binary_url", "data_directory", "database_file", "httpfs_extension_url", "listen_host",
            "memory_limit", "quack_extension_url", "quack_port", "quack_token", "server_hosts", "threads"}
if set(properties) != required:
    raise RuntimeError("unexpected duckdb-env property set")
properties["quack_token"] = token
properties["threads"] = wanted
tag = "DUCKDB_ACCEPTANCE_%s_%d" % (action.upper(), int(time.time()))
note = "DuckDB acceptance: set threads=%s %s" % (wanted, action)
payload = {
    "RequestInfo": {"context": note},
    "Clusters": {"desired_config": [{"type": "duckdb-env", "tag": tag, "properties": properties,
                                     "service_config_version_note": note}]},
}
response = call("PUT", "clusters/ambari-cluster", payload)
record = {"action": action, "threads": wanted, "tag": tag, "property_count": len(properties),
          "token_preserved": True, "response_keys": sorted(response.keys())}
(WORK / ("config-%s.json" % action)).write_text(json.dumps(record, indent=2, sort_keys=True))
print(json.dumps(record, sort_keys=True))

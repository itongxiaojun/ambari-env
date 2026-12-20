#!/usr/bin/env python3
"""DuckDB Ambari deployment operations. Never prints credentials or the token."""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

WORK = Path("/home/fireflyer/work/duckdb-deploy")
WORK.mkdir(parents=True, mode=0o700, exist_ok=True)
os.chmod(WORK, 0o700)
CLUSTER = "ambari-cluster"
SERVICE = "DUCKDB"
RELEASE = "duckdb/1.0.0.1"
STACK = ("BIGTOP", "3.3.0")
HOSTS = ["node1.ambari-cluster.local", "node2.ambari-cluster.local",
         "node3.ambari-cluster.local", "node4.ambari-cluster.local"]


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
SERVER = env["AMBARI_SERVER_URL"].rstrip("/")
BASE = SERVER + "/api/v1"
AUTH = "Basic " + base64.b64encode((env["AMBARI_USERNAME"] + ":" + env["AMBARI_PASSWORD"]).encode()).decode()


def scrub(value, secret):
    text = json.dumps(value, sort_keys=True) if not isinstance(value, str) else value
    if secret:
        text = text.replace(secret, "[REDACTED]")
    return text


def api(method, path, body=None, accept="*/*", headers=None, timeout=300, secret=None):
    h = {"Authorization": AUTH, "X-Requested-By": "ambari", "Accept": accept}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        h["Content-Type"] = "application/json"
    if headers:
        h.update(headers)
    req = urllib.request.Request(BASE + "/" + path.lstrip("/"), data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read()
            if not raw:
                return response.status, {}
            try:
                return response.status, json.loads(raw)
            except ValueError:
                return response.status, {"text": raw.decode("utf-8", "replace")[:2000]}
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", "replace")
        print(json.dumps({"event": "http_error", "method": method, "path": path,
                          "status": error.code, "body": scrub(raw, secret)[:3000]},
                         sort_keys=True), flush=True)
        raise


def save(name, value):
    path = WORK / name
    path.write_text(json.dumps(value, indent=2, sort_keys=True), encoding="utf-8")
    return str(path)


def task_detail(rid, item):
    task = item.get("Tasks") or item.get("Task") or {}
    tid = task.get("id")
    if tid is None:
        return task
    try:
        unused, detail = api("GET", "clusters/%s/requests/%s/tasks/%s" % (CLUSTER, rid, tid))
        return detail.get("Tasks") or detail.get("Task") or detail
    except Exception:
        return task


def wait_request(rid, label, timeout=7200):
    deadline = time.time() + timeout
    last = None
    info = {}
    while True:
        unused, value = api("GET", "clusters/%s/requests/%s" % (CLUSTER, rid))
        info = value.get("Requests", {})
        status = info.get("request_status")
        if status != last:
            print(json.dumps({"event": "poll", "label": label, "request_id": rid,
                              "status": status, "context": info.get("request_context")}, sort_keys=True), flush=True)
            last = status
        if status in {"COMPLETED", "FAILED", "ABORTED", "TIMEDOUT", "HOLDING_FAILED", "HOLDING_TIMEDOUT"}:
            break
        if time.time() >= deadline:
            raise RuntimeError("request timeout: %s" % rid)
        time.sleep(5)
    tasks = []
    try:
        unused, listing = api("GET", "clusters/%s/requests/%s/tasks" % (CLUSTER, rid))
        for item in listing.get("items", []):
            task = task_detail(rid, item)
            tasks.append({k: task.get(k) for k in ("id", "status", "role", "command", "host_name",
                                                   "exit_code", "structured_out")})
    except Exception as error:
        print(json.dumps({"event": "tasks_error", "request_id": rid, "error": str(error)}, sort_keys=True))
    for task in tasks:
        print(json.dumps({"event": "task", "request_id": rid, "id": task.get("id"),
                          "status": task.get("status"), "role": task.get("role"),
                          "command": task.get("command"), "host": task.get("host_name"),
                          "structured_out": task.get("structured_out")}, sort_keys=True)[:5000], flush=True)
    save("request-%s.json" % rid, {"status": info.get("request_status"), "request": info, "tasks": tasks})
    return info.get("request_status"), tasks


def request_id(value):
    if isinstance(value.get("Requests"), dict):
        return value["Requests"].get("id")
    if isinstance(value.get("request"), dict):
        return value["request"].get("id")
    return value.get("id")


def submit_command(command, filters, context, label=None):
    body = {"RequestInfo": {"context": context, "command": command},
            "Requests/resource_filters": filters}
    print(json.dumps({"event": "submitting", "command": command, "context": context,
                      "filters": filters}, sort_keys=True), flush=True)
    code, response = api("POST", "clusters/%s/requests" % CLUSTER, body)
    rid = request_id(response)
    print(json.dumps({"event": "submitted", "http": code, "request_id": rid}, sort_keys=True), flush=True)
    if rid is None:
        raise RuntimeError("no request id from Ambari")
    return wait_request(rid, label or command)


def put_state(state, label):
    code, response = api("PUT", "clusters/%s/services/%s" % (CLUSTER, SERVICE),
                         {"ServiceInfo": {"state": state}})
    rid = request_id(response)
    print(json.dumps({"event": "state_submitted", "state": state, "http": code,
                      "request_id": rid}, sort_keys=True), flush=True)
    if rid is None:
        raise RuntimeError("no request id from Ambari state update")
    return wait_request(rid, label)


def service_status():
    unused, svc = api("GET", "clusters/%s/services/%s" % (CLUSTER, SERVICE))
    info = svc.get("ServiceInfo", {})
    print(json.dumps({"event": "service", "name": info.get("service_name"), "state": info.get("state"),
                      "maintenance_state": info.get("maintenance_state")}, sort_keys=True), flush=True)
    try:
        unused, comps = api("GET", "clusters/%s/services/%s/components" % (CLUSTER, SERVICE))
        for item in comps.get("items", []):
            c = item.get("ServiceComponentInfo", {})
            print(json.dumps({"event": "component", "name": c.get("component_name"),
                              "state": c.get("state"), "total_count": c.get("total_count"),
                              "installed_count": c.get("installed_count"),
                              "started_count": c.get("started_count")}, sort_keys=True), flush=True)
    except Exception as error:
        print(json.dumps({"event": "component_error", "error": str(error)}), flush=True)
    try:
        unused, hcs = api("GET", "clusters/%s/host_components" % CLUSTER)
        for item in hcs.get("items", []):
            hc = item.get("HostRoles", {})
            if hc.get("component_name", "").startswith("DUCKDB"):
                print(json.dumps({"event": "host_component", **hc}, sort_keys=True), flush=True)
    except Exception as error:
        print(json.dumps({"event": "host_component_error", "error": str(error)}), flush=True)


def enable():
    mutation = {"schema_version": 1, "action": "ENABLE", "archive_digests": [],
                "release_ids": [RELEASE],
                "bindings": [{"stack_name": STACK[0], "stack_version": STACK[1],
                              "extension_name": "DUCKDB", "extension_version": "1.0"}],
                "activate": True, "maintenance": False}
    plan = None
    for attempt in range(1, 11):
        try:
            unused, plan = api("POST", "mpack_plans", mutation, accept="application/json")
            break
        except Exception as error:
            print(json.dumps({"event": "plan_retry", "attempt": attempt, "error": str(error)}, sort_keys=True), flush=True)
            time.sleep(5)
    if plan is None:
        raise RuntimeError("could not create ENABLE plan")
    print(json.dumps({"event": "plan", "id": plan.get("id"), "digest": plan.get("digest")}, sort_keys=True), flush=True)
    save("enable-plan.json", plan)
    key = str(uuid.uuid4())
    unused, op = api("POST", "mpack_operations", {"schema_version": 1, "plan_id": plan["id"]},
                     accept="application/json", headers={"Idempotency-Key": key})
    print(json.dumps({"event": "operation", "id": op.get("id"), "phase": op.get("phase"),
                      "generation": op.get("generation")}, sort_keys=True), flush=True)
    deadline = time.time() + 1800
    while op.get("phase") not in {"SUCCEEDED", "FAILED", "CANCELLED", "RECOVERY_REQUIRED"}:
        if time.time() >= deadline:
            raise RuntimeError("ENABLE operation timeout")
        time.sleep(3)
        unused, op = api("GET", "mpack_operations/" + op["id"], accept="application/json")
        print(json.dumps({"event": "operation_poll", "phase": op.get("phase"),
                          "generation": op.get("generation")}, sort_keys=True), flush=True)
    save("enable-operation.json", op)
    print(json.dumps({"event": "enable_result", "phase": op.get("phase"),
                      "generation": op.get("generation"),
                      "effective_snapshot": op.get("effective_snapshot"),
                      "error_code": op.get("error_code")}, sort_keys=True), flush=True)
    if op.get("phase") != "SUCCEEDED":
        raise RuntimeError("ENABLE failed")


def add_service():
    token = (WORK / "quack.token").read_text(encoding="utf-8").strip()
    payload = {
        "operation_type": "ADD_SERVICE",
        "stack_name": STACK[0],
        "stack_version": STACK[1],
        "services": [{"name": SERVICE, "provision_action": "INSTALL_ONLY"}],
        "components": [{"name": "DUCKDB_SERVER", "hosts": [{"fqdn": host} for host in HOSTS]}],
        "provision_action": "INSTALL_ONLY",
        "configurations": [{"duckdb-env": {"properties": {
            "server_hosts": "",
            "listen_host": "0.0.0.0",
            "quack_port": "9494",
            "database_file": "duckdb.duckdb",
            "data_directory": "/var/lib/ambari-duckdb",
            "threads": "4",
            "memory_limit": "2GB",
            "quack_token": token,
            "binary_url": "",
            "quack_extension_url": "",
            "httpfs_extension_url": "",
        }}}],
    }
    print(json.dumps({"event": "add_service_submitting", "hosts": HOSTS}, sort_keys=True), flush=True)
    code, response = api("POST", "clusters/%s/services" % CLUSTER, payload, timeout=600, secret=token)
    rid = request_id(response)
    print(json.dumps({"event": "add_service_submitted", "http": code, "request_id": rid},
                     sort_keys=True), flush=True)
    save("add-service-response.json", {"http": code, "response": response})
    if rid is None:
        raise RuntimeError("no request id from ADD_SERVICE")
    return wait_request(rid, "ADD_SERVICE", timeout=7200)


def main():
    command = sys.argv[1]
    if command == "enable":
        enable()
    elif command == "add":
        status, tasks = add_service()
        print(json.dumps({"event": "add_result", "status": status,
                          "tasks": len(tasks)}, sort_keys=True))
        if status != "COMPLETED":
            raise SystemExit(1)
    elif command == "status":
        service_status()
    elif command == "start":
        status, unused = put_state("STARTED", "START")
        print(json.dumps({"event": "start_result", "status": status}, sort_keys=True))
        if status != "COMPLETED":
            raise SystemExit(1)
    elif command == "stop":
        status, unused = put_state("INSTALLED", "STOP")
        print(json.dumps({"event": "stop_result", "status": status}, sort_keys=True))
        if status != "COMPLETED":
            raise SystemExit(1)
    elif command == "check":
        status, tasks = submit_command("DUCKDB_SERVICE_CHECK", [{"service_name": SERVICE}],
                                       "DUCKDB Service Check", label="SERVICE_CHECK")
        print(json.dumps({"event": "check_result", "status": status,
                          "task_statuses": [t.get("status") for t in tasks]}, sort_keys=True))
    elif command == "version":
        results = []
        for host in HOSTS:
            status, tasks = submit_command(
                "VERSION_CHECK",
                [{"service_name": SERVICE, "component_name": "DUCKDB_SERVER", "hosts": host}],
                "DUCKDB VERSION_CHECK %s" % host, label="VERSION_CHECK")
            results.append({"host": host, "status": status,
                            "task_statuses": [t.get("status") for t in tasks]})
        print(json.dumps({"event": "version_results", "results": results}, sort_keys=True))
    else:
        raise SystemExit("unknown command: " + command)


if __name__ == "__main__":
    main()

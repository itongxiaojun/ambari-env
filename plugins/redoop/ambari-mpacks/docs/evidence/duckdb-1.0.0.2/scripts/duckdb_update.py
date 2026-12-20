#!/usr/bin/env python3
"""Create and optionally submit the DuckDB 1.0.0.1 -> 1.0.0.2 UPDATE operation."""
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
ARCHIVE_DIGEST = "a1bda53f7f47c0a60ba5d6fddc2d541e5a2475a8ae610b4343cc4e4c2791a8e7"
MUTATION = {
    "schema_version": 1,
    "action": "UPDATE",
    "archive_digests": [ARCHIVE_DIGEST],
    "release_ids": ["duckdb/1.0.0.1"],
    "bindings": [{"extension_name": "DUCKDB", "extension_version": "1.0",
                  "stack_name": "BIGTOP", "stack_version": "3.3.0"}],
    "activate": True,
    "maintenance": True,
}


def env():
    values = {}
    for line in Path(os.path.expanduser("~/.config/ambari-mpack.env")).read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            values[key] = value
    return values


config = env()
base = config["AMBARI_SERVER_URL"].rstrip("/") + "/api/v1"
auth = "Basic " + base64.b64encode(
    (config["AMBARI_USERNAME"] + ":" + config["AMBARI_PASSWORD"]).encode()).decode()


def call(method, path, value=None, timeout=900, headers=None):
    data = None if value is None else json.dumps(value).encode()
    request_headers = {
        "Authorization": auth, "X-Requested-By": "ambari", "Content-Type": "application/json",
        "Accept": "application/json"}
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(base + "/" + path, data=data, method=method,
                                     headers=request_headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            content = response.read()
            return response.status, (json.loads(content) if content else {})
    except urllib.error.HTTPError as error:
        content = error.read().decode("utf-8", "replace")
        try:
            error_body = json.loads(content)
        except ValueError:
            error_body = content[:2000]
        return error.code, {"error": error_body}


action = sys.argv[1] if len(sys.argv) > 1 else "plan"
plan_record = WORK / "update-1002-plan.json"
if action == "plan":
    code, result = call("POST", "mpack_plans", MUTATION)
    if code not in (200, 201, 202):
        print(json.dumps({"event": "plan_error", "http": code, "body": result}, indent=2, sort_keys=True)[:4000])
        raise SystemExit(1)
    plan_record.write_text(json.dumps(result, indent=2, sort_keys=True))
    print(json.dumps({"event": "plan_created", "http": code, "id": result.get("id"),
                      "digest": result.get("digest"), "maintenance_required": result.get("maintenance_required"),
                      "restart_required": result.get("restart_required"),
                      "candidate_snapshot": result.get("candidate_snapshot"),
                      "previous_snapshot": result.get("previous_snapshot")}, sort_keys=True))
elif action == "submit":
    plan = json.loads(plan_record.read_text())
    submission = {"schema_version": 1, "plan_id": plan["id"], "plan_digest": plan["digest"],
                  "idempotency_key": str(uuid.uuid4())}
    code, operation = call("POST", "mpack_operations", {"schema_version": 1, "plan_id": plan["id"]},
                           timeout=300, headers={"Idempotency-Key": submission["idempotency_key"]})
    if code not in (200, 201, 202):
        print(json.dumps({"event": "submit_error", "http": code, "body": operation}, indent=2, sort_keys=True)[:4000])
        raise SystemExit(1)
    operation_id = operation.get("id")
    if not operation_id:
        print(json.dumps({"event": "submit_missing_id", "http": code, "body": operation}, indent=2, sort_keys=True)[:4000])
        raise SystemExit(1)
    deadline = time.time() + 1800
    last = None
    while operation.get("phase") not in {"SUCCEEDED", "FAILED", "CANCELLED", "RECOVERY_REQUIRED"}:
        if time.time() >= deadline:
            raise RuntimeError("UPDATE operation timeout")
        if operation.get("phase") != last:
            print(json.dumps({"event": "poll", "id": operation_id, "phase": operation.get("phase"),
                              "generation": operation.get("generation")}, sort_keys=True), flush=True)
            last = operation.get("phase")
        if operation.get("phase") == "ACCEPTED" or operation.get("phase") == "RUNNING":
            time.sleep(3)
        else:
            time.sleep(1)
        code, operation = call("GET", "mpack_operations/" + operation_id, timeout=300)
        if code != 200:
            raise RuntimeError("operation poll failed: %s" % code)
    (WORK / "update-1002-operation.json").write_text(json.dumps(operation, indent=2, sort_keys=True))
    print(json.dumps({"event": "operation_done", "id": operation_id, "phase": operation.get("phase"),
                      "generation": operation.get("generation"),
                      "effective_snapshot": operation.get("effective_snapshot"),
                      "error_code": operation.get("error_code")}, sort_keys=True))
    if operation.get("phase") != "SUCCEEDED":
        raise SystemExit(1)
else:
    raise SystemExit("unknown action")

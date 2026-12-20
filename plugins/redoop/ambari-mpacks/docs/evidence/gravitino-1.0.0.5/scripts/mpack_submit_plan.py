#!/usr/bin/env python3
"""Submit a previously previewed Ambari mpack plan with idempotent recovery."""

import argparse
import json
import uuid
from pathlib import Path

from ambari_mpack.client import Client


def load_env():
    import os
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
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", required=True)
    parser.add_argument("--submission", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    if not isinstance(plan.get("id"), str) or not isinstance(plan.get("digest"), str):
        raise RuntimeError("Plan response has no exact identity")
    submission_path = Path(args.submission)
    if submission_path.exists():
        cached = json.loads(submission_path.read_text(encoding="utf-8"))
        if cached.get("plan_id") != plan["id"] or cached.get("plan_digest") != plan["digest"]:
            cached = {}
    else:
        cached = {}
    if not cached.get("key"):
        cached = {"plan_id": plan["id"], "plan_digest": plan["digest"],
                  "key": str(uuid.uuid4())}
        submission_path.write_text(json.dumps(cached, indent=2, sort_keys=True) + "\n",
                                   encoding="utf-8")
    env = load_env()
    client = Client(env["AMBARI_SERVER_URL"], env["AMBARI_USERNAME"],
                    env["AMBARI_PASSWORD"], timeout=900)
    operation = client.submit(plan, cached["key"])
    Path(args.output).write_text(json.dumps(operation, indent=2, sort_keys=True) + "\n",
                                 encoding="utf-8")
    cached["operation_id"] = operation.get("id")
    submission_path.write_text(json.dumps(cached, indent=2, sort_keys=True) + "\n",
                               encoding="utf-8")
    summary = {key: operation.get(key) for key in (
        "id", "phase", "generation", "plan_id", "plan_digest") if key in operation}
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

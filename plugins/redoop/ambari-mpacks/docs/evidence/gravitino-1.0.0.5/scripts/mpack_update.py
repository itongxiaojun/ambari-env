#!/usr/bin/env python3
"""Preview or submit an in-place Ambari mpack UPDATE with a long server timeout.

The script mirrors the ambari-mpack CLI update path (archive upload, release
selection, binding construction, plan preview and submission), but uses a
Client timeout suitable for a busy Ambari server. It never prints credentials.
"""

import argparse
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

from ambari_mpack import cli
from ambari_mpack.client import Client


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
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("plan", "update"))
    parser.add_argument("--old-release", required=True)
    parser.add_argument("--archive", required=True)
    parser.add_argument("--stack", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    if not hasattr(cli, "_run_mutation"):
        raise RuntimeError("ambari-mpack CLI does not expose _run_mutation")
    env = load_env()
    client = Client(env["AMBARI_SERVER_URL"], env["AMBARI_USERNAME"],
                    env["AMBARI_PASSWORD"], timeout=900)
    operation_args = SimpleNamespace(
        command="update",
        target=args.old_release,
        file=args.archive,
        stack=args.stack,
        store_only=False,
        maintenance=True,
        dry_run=args.mode == "plan",
        no_wait=True,
    )
    result = cli._run_mutation(client, operation_args)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n",
                      encoding="utf-8")
    if args.mode == "plan":
        mutation = result.get("mutation") or {}
        summary = {
            "kind": "plan",
            "keys": sorted(result),
            "id": result.get("id"),
            "digest": result.get("digest"),
            "catalog_revision": result.get("catalog_revision"),
            "expires_at": result.get("expires_at"),
            "active_release_ids": result.get("active_release_ids"),
            "maintenance": result.get("maintenance"),
            "restart_required": result.get("restart_required"),
            "affected_clusters": result.get("affected_clusters"),
            "previous_snapshot": result.get("previous_snapshot"),
            "candidate_snapshot": result.get("candidate_snapshot"),
            "mutation": {key: mutation.get(key) for key in (
                "action", "archive_digests", "release_ids", "activate", "maintenance")},
        }
        print(json.dumps(summary, indent=2, sort_keys=True))
    else:
        summary = {key: result.get(key) for key in (
            "id", "phase", "generation", "plan_id", "plan_digest", "submission_id") if key in result}
        print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())

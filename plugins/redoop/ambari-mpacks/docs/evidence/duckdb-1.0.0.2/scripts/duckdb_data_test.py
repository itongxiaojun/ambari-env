#!/usr/bin/env python3
"""DuckDB multi-node data acceptance helper. Never prints the Quack token."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

BIN = "/opt/ambari-mpacks/duckdb/2.0.1/duckdb"
HOME = Path("/opt/ambari-mpacks/duckdb/2.0.1")
HOSTS = ["node1.ambari-cluster.local", "node2.ambari-cluster.local",
         "node3.ambari-cluster.local", "node4.ambari-cluster.local"]
VALUES = {host: 101 + index for index, host in enumerate(HOSTS)}
RUN_ID = "20261218-multinode"
PORT = 9494


def load_token():
    return Path("/etc/ambari-duckdb/quack.token").read_text(encoding="utf-8").strip()


def client_sql(token, host):
    return "\n".join([
        ".startup_text none",
        ".bail on",
        ".output /dev/null",
        "LOAD '" + str(HOME / "httpfs.duckdb_extension") + "';",
        "LOAD '" + str(HOME / "quack.duckdb_extension") + "';",
        "CREATE SECRET n_%s (TYPE quack, TOKEN '%s', SCOPE 'quack:%s:%d');"
        % (host.replace(".", "_").replace("-", "_"), token, host, PORT),
        ".output",
    ]) + "\n"


def execute(host, init_sql, inner, expect_json=False):
    outer = "SELECT * FROM quack_query('quack:%s:%d', '%s', disable_ssl = true)" % (
        host, PORT, inner.replace("'", "''"))
    completed = subprocess.run(
        [BIN, "-batch", "-json", "-init", str(init_sql), "-c", outer],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60, check=False)
    if completed.returncode != 0:
        detail = (completed.stderr or b"").decode("utf-8", "replace")
        raise RuntimeError("client failed on %s (exit %s): %s" % (host, completed.returncode, detail[-500:]))
    if not expect_json:
        return None
    try:
        return json.loads((completed.stdout or b"").decode("utf-8"))
    except ValueError:
        raise RuntimeError("client returned invalid JSON on " + host)


def run(mode):
    token = load_token()
    results = []
    with tempfile.TemporaryDirectory(prefix="duckdb-data-") as temporary:
        os.chmod(temporary, 0o700)
        for host in HOSTS:
            init_sql = Path(temporary) / ("client-" + host.split(".")[0] + ".sql")
            init_sql.write_text(client_sql(token, host))
            os.chmod(str(init_sql), 0o600)
            if mode == "init":
                execute(host, init_sql, "CREATE SCHEMA IF NOT EXISTS ambari_duckdb_acceptance")
                execute(host, init_sql, "CREATE OR REPLACE TABLE ambari_duckdb_acceptance.node_rows AS "
                                  "SELECT '%s'::VARCHAR AS node, %d AS value, '%s'::VARCHAR AS run_id"
                        % (host, VALUES[host], RUN_ID))
            elif mode == "cleanup":
                execute(host, init_sql, "DROP TABLE IF EXISTS ambari_duckdb_acceptance.node_rows")
                execute(host, init_sql, "DROP SCHEMA IF EXISTS ambari_duckdb_acceptance")
                results.append({"host": host, "cleanup": True})
                continue
            elif mode not in {"verify", "negative"}:
                raise RuntimeError("unknown mode: " + mode)
            if mode == "negative":
                # Use a deliberately invalid token and require authentication to fail.
                bad = "WrongToken012345678901234567890123456789"
                bad_init = init_sql.with_name(init_sql.name + ".bad")
                bad_init.write_text(client_sql(bad, host))
                os.chmod(str(bad_init), 0o600)
                try:
                    execute(host, bad_init, "SELECT 1 AS value", expect_json=True)
                    raise RuntimeError("invalid token unexpectedly succeeded on " + host)
                except RuntimeError as error:
                    if "unexpectedly succeeded" in str(error):
                        raise
                    results.append({"host": host, "wrong_token_rejected": True})
                    continue
            rows = execute(host, init_sql,
                           "SELECT count(*) AS row_count, sum(value) AS value_sum, "
                           "min(node) AS min_node, max(node) AS max_node, min(run_id) AS run_id "
                           "FROM ambari_duckdb_acceptance.node_rows WHERE run_id = '%s'" % RUN_ID,
                           expect_json=True)
            if not isinstance(rows, list) or len(rows) != 1:
                raise RuntimeError("unexpected result shape for " + host + ": " + repr(rows))
            row = rows[0]
            if (row.get("row_count") != 1 or str(row.get("value_sum")) != str(VALUES[host])
                    or row.get("min_node") != host or row.get("max_node") != host
                    or row.get("run_id") != RUN_ID):
                raise RuntimeError("data mismatch on " + host + ": " + repr(row))
            results.append({"host": host, "row_count": row["row_count"],
                            "value_sum": row["value_sum"], "node": row["min_node"],
                            "run_id": row["run_id"]})
    print(json.dumps({"mode": mode, "run_id": RUN_ID, "hosts": results}, sort_keys=True))


if __name__ == "__main__":
    run(sys.argv[1])

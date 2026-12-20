#!/usr/bin/env python3
import subprocess, sys
from pathlib import Path
env={}
for line in (Path.home()/".config"/"rustfs-bigtop.env").read_text().splitlines():
    line=line.strip()
    if line and not line.startswith("#") and "=" in line:
        k,v=line.split("=",1); env[k]=v
acc=env["RUSTFS_ACCESS_KEY"]; sec=env["RUSTFS_SECRET_KEY"]
def redact(t): return t.replace(acc,"[REDACTED]").replace(sec,"[REDACTED]")
sql="\n".join([
 "LOAD '/opt/ambari-mpacks/duckdb/2.0.1/httpfs.duckdb_extension';",
 "CREATE SECRET rustfs_s3 (TYPE s3, KEY_ID '%s', SECRET '%s', REGION 'us-east-1', ENDPOINT '192.168.100.103:18116', URL_STYLE 'path', USE_SSL false);"%(acc,sec),
 "SELECT count(*) AS rows, min(id) AS min_id, max(id) AS max_id, count(DISTINCT name) AS distinct_names, sum(id) AS sum_id"
 " FROM read_csv('s3://rustfs-lakehouse/cloudberry-s3-poc-20261218/csv/*.csv', header=false, columns={'id':'BIGINT','name':'VARCHAR'});",
 "SELECT id, name FROM read_csv('s3://rustfs-lakehouse/cloudberry-s3-poc-20261218/csv/*.csv', header=false, columns={'id':'BIGINT','name':'VARCHAR'}) ORDER BY id LIMIT 3;",
])+"\n"
r=subprocess.run(["docker","exec","-i","-e","HOME=/tmp/duckdb-poc-home","ambari-cluster-node1","/opt/ambari-mpacks/duckdb/2.0.1/duckdb","-batch"],input=sql,text=True,capture_output=True,timeout=300)
print(redact(r.stdout))
if r.stderr: print(redact(r.stderr[-4000:]),file=sys.stderr)
sys.exit(r.returncode)

#!/usr/bin/env python3
import subprocess, tempfile, os, sys
from pathlib import Path
env={}
for line in (Path.home()/".config"/"rustfs-bigtop.env").read_text().splitlines():
    line=line.strip()
    if not line or line.startswith("#") or "=" not in line: continue
    k,v=line.split("=",1); env[k]=v
access=env["RUSTFS_ACCESS_KEY"]; secret=env["RUSTFS_SECRET_KEY"]
def redact(text):
    return text.replace(access,"[REDACTED]").replace(secret,"[REDACTED]")
sql_lines=[
"LOAD '/opt/ambari-mpacks/duckdb/2.0.1/httpfs.duckdb_extension';",
"LOAD 'iceberg';",
"CREATE SECRET rustfs_s3 (TYPE s3, KEY_ID '%s', SECRET '%s', REGION 'us-east-1', ENDPOINT '192.168.100.103:18116', URL_STYLE 'path', USE_SSL false);" % (access, secret),
"ATTACH 'rustfs-iceberg' AS rustfs_iceberg (TYPE iceberg, URI 'http://192.168.100.103:18116/iceberg', AUTHORIZATION_TYPE 'sigv4', SECRET rustfs_s3, SIGV4_SERVICE 's3', SIGV4_REGION 'us-east-1');",
"CREATE TABLE rustfs_iceberg.lakehouse.duckdb_10k (id INTEGER, name VARCHAR);",
"INSERT INTO rustfs_iceberg.lakehouse.duckdb_10k SELECT i, 'name_' || i::VARCHAR FROM range(1, 10001) t(i);",
"SELECT count(*) AS rows, min(id) AS min_id, max(id) AS max_id, count(DISTINCT name) AS distinct_names FROM rustfs_iceberg.lakehouse.duckdb_10k;",
]
fd,path=tempfile.mkstemp(suffix='.sql',prefix='duckdb_iceberg_write_',dir='/tmp')
os.chmod(path,0o600)
with os.fdopen(fd,'w') as f: f.write("\n".join(sql_lines)+"\n")
container='/tmp/duckdb_iceberg_write.sql'
try:
    subprocess.run(["docker","cp",path,"ambari-cluster-node1:"+container],check=True)
    r=subprocess.run(["docker","exec","-e","HOME=/tmp/duckdb-poc-home","ambari-cluster-node1","/opt/ambari-mpacks/duckdb/2.0.1/duckdb","-batch","-init",container],capture_output=True,text=True,timeout=900)
    print(redact(r.stdout))
    if r.stderr: print(redact(r.stderr[-5000:]),file=sys.stderr)
finally:
    subprocess.run(["docker","exec","ambari-cluster-node1","rm","-f",container],check=False)
    os.unlink(path)

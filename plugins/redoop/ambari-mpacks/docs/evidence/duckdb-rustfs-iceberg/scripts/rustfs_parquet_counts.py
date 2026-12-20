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
"CREATE SECRET rustfs_probe (TYPE s3, KEY_ID '%s', SECRET '%s', REGION 'us-east-1', ENDPOINT '192.168.100.103:18116', URL_STYLE 'path', USE_SSL false);" % (access, secret),
"SELECT 'rustfs-iceberg' AS source, count(*) AS rows FROM read_parquet('s3://rustfs-iceberg/tables/45a104e5-c368-4aee-97bb-871373b0db23/data/*.parquet');",
"SELECT 'lakehouse/doris_10k' AS source, count(*) AS rows FROM read_parquet('s3://rustfs-lakehouse/warehouse/lakehouse.db/doris_10k/data/*.parquet');",
"SELECT 'lakehouse/hms_10k' AS source, count(*) AS rows FROM read_parquet('s3://rustfs-lakehouse/warehouse/lakehouse.db/hms_10k-795c7078cae545c9ab720463c797bd71/data/*.parquet');",
"SELECT 'lakehouse/presto_10k' AS source, count(*) AS rows FROM read_parquet('s3://rustfs-lakehouse/warehouse/lakehouse.db/presto_10k/data/*.parquet');",
"SELECT 'lakehouse/hive_iceberg_10k' AS source, count(*) AS rows FROM read_parquet('s3://rustfs-lakehouse/warehouse/lakehouse.db/hive_iceberg_10k/data/*.parquet');",
]
fd,path=tempfile.mkstemp(suffix='.sql',prefix='rustfs_probe_',dir='/tmp')
os.chmod(path,0o600)
with os.fdopen(fd,'w') as f: f.write("\n".join(sql_lines)+"\n")
container='/tmp/rustfs_probe.sql'
try:
    subprocess.run(["docker","cp",path,"ambari-cluster-node1:"+container],check=True)
    r=subprocess.run(["docker","exec","ambari-cluster-node1","/opt/ambari-mpacks/duckdb/2.0.1/duckdb","-batch","-init",container],capture_output=True,text=True,timeout=300)
    print(redact(r.stdout))
    if r.stderr: print(redact(r.stderr[-3000:]),file=sys.stderr)
finally:
    subprocess.run(["docker","exec","ambari-cluster-node1","rm","-f",container],check=False)
    os.unlink(path)

#!/usr/bin/env python3
import subprocess, tempfile, os, sys
sql="SELECT version() AS duckdb_version;\nSELECT extension_name, installed, loaded, extension_version FROM duckdb_extensions() WHERE extension_name IN ('iceberg','httpfs') ORDER BY 1;\n"
fd,path=tempfile.mkstemp(suffix='.sql',prefix='duckdb_version_',dir='/tmp')
os.chmod(path,0o600)
with os.fdopen(fd,'w') as f: f.write(sql)
container='/tmp/duckdb_version_probe.sql'
try:
    subprocess.run(["docker","cp",path,"ambari-cluster-node1:"+container],check=True)
    r=subprocess.run(["docker","exec","-e","HOME=/tmp/duckdb-poc-home","ambari-cluster-node1","/opt/ambari-mpacks/duckdb/2.0.1/duckdb","-batch","-init",container],capture_output=True,text=True,timeout=120)
    print(r.stdout)
    if r.stderr: print(r.stderr[-2000:],file=sys.stderr)
finally:
    subprocess.run(["docker","exec","ambari-cluster-node1","rm","-f",container],check=False)
    os.unlink(path)

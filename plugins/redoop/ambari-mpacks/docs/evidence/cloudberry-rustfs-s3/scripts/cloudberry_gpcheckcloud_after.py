#!/usr/bin/env python3
import subprocess
from pathlib import Path
env={}
for line in (Path.home()/".config"/"rustfs-bigtop.env").read_text().splitlines():
    line=line.strip()
    if line and not line.startswith("#") and "=" in line:
        k,v=line.split("=",1); env[k]=v
def redact(t): return t.replace(env["RUSTFS_ACCESS_KEY"],"[REDACTED]").replace(env["RUSTFS_SECRET_KEY"],"[REDACTED]")
url="s3://192.168.100.103:18116/rustfs-lakehouse/cloudberry-s3-poc-20261218/csv/"
for n in range(1,5):
    node=f"ambari-cluster-node{n}"
    cmd=f"/usr/local/cloudberry-db-2.2.0/bin/gpcheckcloud -c '{url} config=/home/gpadmin/rustfs-s3-poc.conf region=us-east-1'"
    r=subprocess.run(["docker","exec","-u","gpadmin","-e","HOME=/home/gpadmin",node,"bash","-lc",cmd],text=True,capture_output=True,timeout=180)
    out=redact((r.stdout or "")+(r.stderr or ""))
    print("=====",node,"rc",r.returncode)
    print(out.strip())

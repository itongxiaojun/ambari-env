#!/usr/bin/env python3
import subprocess, sys
from pathlib import Path
env={}
for line in (Path.home()/".config"/"rustfs-bigtop.env").read_text().splitlines():
    line=line.strip()
    if line and not line.startswith("#") and "=" in line:
        k,v=line.split("=",1); env[k]=v
access=env["RUSTFS_ACCESS_KEY"]; secret=env["RUSTFS_SECRET_KEY"]
def redact(t):
    return t.replace(access,"[REDACTED]").replace(secret,"[REDACTED]")
config = f'''[default]
accessid = "{access}"
secret = "{secret}"
threadnum = 4
chunksize = 67108864
low_speed_limit = 10240
low_speed_time = 60
encryption = false
version = 2
proxy = ""
autocompress = false
verifycert = false
server_side_encryption = ""
gpcheckcloud_newline = "\\n"
'''
cfg='/home/gpadmin/rustfs-s3-poc.conf'
s3_base='s3://192.168.100.103:18116/rustfs-lakehouse/cloudberry-s3-poc-20261218/csv/'
nodes=['ambari-cluster-node1','ambari-cluster-node2','ambari-cluster-node3','ambari-cluster-node4']
for n in nodes:
    r=subprocess.run(["docker","exec","-i","-u","gpadmin","-e","HOME=/home/gpadmin",n,"bash","-lc",f"umask 077; cat > {cfg}"],input=config,text=True,capture_output=True,timeout=60)
    if r.returncode!=0:
        print("FAIL write",n,r.returncode,redact(r.stdout+r.stderr)); sys.exit(1)
    st=subprocess.run(["docker","exec","-u","gpadmin",n,"stat","-c","%a %U:%G %n",cfg],text=True,capture_output=True)
    print("CONFIG",n,st.stdout.strip())
for n in nodes:
    cmd=f"/usr/local/cloudberry-db-2.2.0/bin/gpcheckcloud -c '{s3_base} config={cfg} region=us-east-1'"
    r=subprocess.run(["docker","exec","-u","gpadmin","-e","HOME=/home/gpadmin",n,"bash","-lc",cmd],text=True,capture_output=True,timeout=180)
    out=redact((r.stdout or "")+(r.stderr or ""))
    print("=====",n,"rc",r.returncode)
    print(out.strip())
    if r.returncode!=0:
        print("GPCHECK_FAILED",n); sys.exit(2)

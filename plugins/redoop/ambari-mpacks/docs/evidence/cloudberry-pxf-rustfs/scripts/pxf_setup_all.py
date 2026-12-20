#!/usr/bin/env python3
import subprocess, sys
from pathlib import Path
env={}
for line in (Path.home()/".config"/"rustfs-bigtop.env").read_text().splitlines():
    line=line.strip()
    if line and not line.startswith("#") and "=" in line:
        k,v=line.split("=",1); env[k]=v
access=env["RUSTFS_ACCESS_KEY"]; secret=env["RUSTFS_SECRET_KEY"]
JAVA_HOME="/usr/lib/jvm/java-17-openjdk-17.0.21.1.2-2.1.el8_10.x86_64"
PXFBASE="/home/gpadmin/pxf-base"
xml=f'''<?xml version="1.0" encoding="UTF-8"?>
<configuration>
    <property><name>fs.s3a.endpoint</name><value>192.168.100.103:18116</value></property>
    <property><name>fs.s3a.path.style.access</name><value>true</value></property>
    <property><name>fs.s3a.connection.ssl.enabled</name><value>false</value></property>
    <property><name>fs.s3a.endpoint.region</name><value>us-east-1</value></property>
    <property><name>fs.s3a.access.key</name><value>{access}</value></property>
    <property><name>fs.s3a.secret.key</name><value>{secret}</value></property>
    <property><name>fs.s3a.aws.credentials.provider</name><value>org.apache.hadoop.fs.s3a.SimpleAWSCredentialsProvider</value></property>
</configuration>
'''
def run(node, script, stdin=None, user="gpadmin"):
    cmd=["docker","exec","-i","-u",user,"-e","HOME=/home/gpadmin","-e",f"JAVA_HOME={JAVA_HOME}",node,"bash","-s"]
    r=subprocess.run(cmd,input=script,text=True,capture_output=True,timeout=600)
    out=(r.stdout or "")+(r.stderr or "")
    out=out.replace(access,"[REDACTED]").replace(secret,"[REDACTED]")
    print(f"===== {node} rc={r.returncode}")
    print(out.strip()[-1500:])
    if r.returncode!=0:
        sys.exit(1)
for n in range(1,5):
    node=f"ambari-cluster-node{n}"
    run(node, f'''set -e
export TERM=dumb
export PXF_BASE={PXFBASE}
export PATH=/usr/local/cloudberry-pxf/bin:$PATH
mkdir -p "$PXF_BASE"
if [ ! -d "$PXF_BASE/conf" ]; then pxf prepare >/dev/null; fi
grep -q "export JAVA_HOME=" "$PXF_BASE/conf/pxf-env.sh" || echo "export JAVA_HOME={JAVA_HOME}" >> "$PXF_BASE/conf/pxf-env.sh"
mkdir -p "$PXF_BASE/servers/rustfs"
umask 077
cat > "$PXF_BASE/servers/rustfs/s3-site.xml"
ls -l "$PXF_BASE/servers/rustfs/s3-site.xml"
''', stdin=xml)

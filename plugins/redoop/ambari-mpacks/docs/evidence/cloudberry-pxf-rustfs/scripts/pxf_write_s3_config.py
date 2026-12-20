#!/usr/bin/env python3
import os, subprocess, sys
from pathlib import Path
env={}
for line in (Path.home()/".config"/"rustfs-bigtop.env").read_text().splitlines():
    line=line.strip()
    if line and not line.startswith("#") and "=" in line:
        k,v=line.split("=",1); env[k]=v
access=env["RUSTFS_ACCESS_KEY"]; secret=env["RUSTFS_SECRET_KEY"]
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
tmp=Path("/tmp/pxf-s3-site.xml")
fd=os.open(tmp, os.O_WRONLY|os.O_CREAT|os.O_TRUNC, 0o600)
with os.fdopen(fd,"w") as f: f.write(xml)
try:
    for n in range(1,5):
        node=f"ambari-cluster-node{n}"
        dst=f"{node}:/home/gpadmin/pxf-base/servers/rustfs/s3-site.xml"
        subprocess.run(["docker","cp",str(tmp),dst],check=True,timeout=120)
        subprocess.run(["docker","exec","-u","root",node,"bash","-c","chown gpadmin:gpadmin /home/gpadmin/pxf-base/servers/rustfs/s3-site.xml && chmod 600 /home/gpadmin/pxf-base/servers/rustfs/s3-site.xml && ls -l /home/gpadmin/pxf-base/servers/rustfs/s3-site.xml"],check=True,timeout=120)
finally:
    tmp.unlink()

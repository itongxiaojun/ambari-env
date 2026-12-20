#!/usr/bin/env python3
import boto3, collections
from pathlib import Path
env={}
for line in (Path.home()/".config"/"rustfs-bigtop.env").read_text().splitlines():
    line=line.strip()
    if not line or line.startswith("#") or "=" not in line: continue
    k,v=line.split("=",1); env[k]=v
s3=boto3.client("s3",endpoint_url="http://192.168.100.103:18116",aws_access_key_id=env["RUSTFS_ACCESS_KEY"],aws_secret_access_key=env["RUSTFS_SECRET_KEY"],region_name="us-east-1",config=boto3.session.Config(signature_version="s3v4",s3={"addressing_style":"path"}))
counts=collections.Counter(); objs=[]
for page in s3.get_paginator("list_objects_v2").paginate(Bucket="rustfs-iceberg"):
    for o in page.get("Contents",[]):
        parts=o["Key"].split("/")
        prefix="/".join(parts[:2]) if len(parts)>1 else "(root)"
        counts[prefix]+=1; objs.append((o["LastModified"],o["Size"],o["Key"]))
print("total",len(objs))
for k,v in counts.items(): print("prefix",k,"objects",v)
for lm,sz,k in sorted(objs,reverse=True)[:20]: print(lm.isoformat(),sz,k)

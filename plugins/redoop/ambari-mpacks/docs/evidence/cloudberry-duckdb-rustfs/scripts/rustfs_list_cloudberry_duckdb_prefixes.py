#!/usr/bin/env python3
import boto3
from pathlib import Path
env={}
for line in (Path.home()/".config"/"rustfs-bigtop.env").read_text().splitlines():
    line=line.strip()
    if line and not line.startswith("#") and "=" in line:
        k,v=line.split("=",1); env[k]=v
s3=boto3.client("s3",endpoint_url="http://192.168.100.103:18116",aws_access_key_id=env["RUSTFS_ACCESS_KEY"],aws_secret_access_key=env["RUSTFS_SECRET_KEY"],region_name="us-east-1",config=boto3.session.Config(signature_version="s3v4",s3={"addressing_style":"path"}))
for pref in ["cloudberry-s3-poc-20261218/duckdb-csv/","cloudberry-s3-poc-20261218/duckdb-parquet/"]:
    objs=[]
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket="rustfs-lakehouse",Prefix=pref):
        for o in page.get("Contents",[]): objs.append((o["LastModified"],o["Size"],o["Key"]))
    print("PREFIX",pref,"objects",len(objs),"bytes",sum(o[1] for o in objs))
    for lm,sz,k in sorted(objs): print(lm.isoformat(),sz,k)

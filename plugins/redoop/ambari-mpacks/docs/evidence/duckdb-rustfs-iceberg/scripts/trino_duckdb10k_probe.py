#!/usr/bin/env python3
import json,urllib.request,urllib.error
from http.cookiejar import CookieJar
from pathlib import Path
p=""
for line in (Path.home()/".config"/"dbx-acceptance.env").read_text().splitlines():
    if line.startswith("DBX_PASSWORD="): p=line.split("=",1)[1].strip()
op=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPCookieProcessor(CookieJar()))
def call(method,path,payload=None):
    data=None if payload is None else json.dumps(payload).encode()
    req=urllib.request.Request("http://192.168.48.3:4224"+path,data=data,method=method,headers={"Content-Type":"application/json","Accept":"*/*"})
    try:
        with op.open(req,timeout=180) as r: return r.status,json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e: return e.code,e.read().decode("utf-8","replace")[:1500]
print("login",call("POST","/api/auth/login",{"password":p})[0])
for db,sql in [("iceberg","SELECT count(*) AS rows FROM lakehouse.duckdb_10k")]:
    s,b=call("POST","/api/query/execute",{"connectionId":"ambari-dbx-trino","database":db,"sql":sql,"maxRows":10})
    print("query",s,json.dumps(b,sort_keys=True)[:2000] if not isinstance(b,str) else b[:2000])

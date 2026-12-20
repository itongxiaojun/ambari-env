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
    except urllib.error.HTTPError as e: return e.code,e.read().decode("utf-8","replace")[:2000]
print("login",call("POST","/api/auth/login",{"password":p})[0])
s,b=call("POST","/api/query/execute",{"connectionId":"ambari-dbx-cloudberry","database":"cloudberry_s3_poc","sql":"SELECT count(*) AS rows, min(id) AS min_id, max(id) AS max_id, sum(id) AS sum_id FROM s3poc.read_duckdb_parquet_pxf","maxRows":10})
print("query",s,json.dumps(b,ensure_ascii=False)[:2000] if not isinstance(b,str) else b[:2000])

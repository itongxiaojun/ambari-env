#!/usr/bin/env python3
import json, urllib.request, urllib.parse, urllib.error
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
        with op.open(req,timeout=180) as r:
            b=r.read()
            try: return r.status,json.loads(b or b"{}")
            except Exception: return r.status,b.decode("utf-8","replace")[:2000]
    except urllib.error.HTTPError as e:
        return e.code,e.read().decode("utf-8","replace")[:2000]

print("login",call("POST","/api/auth/login",{"password":p})[0])
s,items=call("GET","/api/connection/list")
print("connections",s,len(items) if isinstance(items,list) else type(items).__name__)
if isinstance(items,list):
    for x in items:
        if x.get("id") in ("ambari-dbx-trino","ambari-dbx-presto","ambari-dbx-duckdb-node1","ambari-dbx-duckdb-node2","ambari-dbx-duckdb-node3","ambari-dbx-duckdb-node4"):
            print("CONN",json.dumps({k:x.get(k) for k in ["id","name","db_type","visible_databases","read_only","is_production","visible_schemas"]},ensure_ascii=False))
for cid in ["ambari-dbx-trino","ambari-dbx-duckdb-node1","ambari-dbx-duckdb-node2","ambari-dbx-duckdb-node3","ambari-dbx-duckdb-node4"]:
    s,b=call("GET","/api/schema/databases?connection_id="+urllib.parse.quote(cid))
    names=[x.get("name") if isinstance(x,dict) else x for x in b] if isinstance(b,list) else b
    print("DATABASES",cid,s,names)
    if isinstance(b,list) and any((x.get("name") if isinstance(x,dict) else x)=="iceberg" for x in b):
        s2,b2=call("GET","/api/schema/schemas?connection_id="+urllib.parse.quote(cid)+"&database=iceberg")
        print("SCHEMAS",cid,"iceberg",s2,b2)
        s3,b3=call("GET","/api/schema/tables?connection_id="+urllib.parse.quote(cid)+"&database=iceberg&schema=lakehouse")
        if isinstance(b3,list):
            print("TABLES",cid,"iceberg.lakehouse",s3,[ (r.get("name"),r.get("type")) if isinstance(r,dict) else r for r in b3][:20])
        else:
            print("TABLES",cid,"iceberg.lakehouse",s3,str(b3)[:500])
        s4,b4=call("POST","/api/query/execute",{"connectionId":cid,"database":"iceberg","sql":"SELECT count(*) AS rows FROM lakehouse.duckdb_10k","maxRows":10})
        print("QUERY",cid,s4,json.dumps(b4,ensure_ascii=False)[:1000] if not isinstance(b4,str) else b4[:1000])

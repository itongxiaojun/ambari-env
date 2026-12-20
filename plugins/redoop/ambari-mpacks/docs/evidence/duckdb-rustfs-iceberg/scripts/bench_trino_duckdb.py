#!/usr/bin/env python3
import json, os, re, statistics, subprocess, tempfile, time, urllib.request
from pathlib import Path

# ---- target-side inputs ----
env={}
for line in (Path.home()/".config"/"rustfs-bigtop.env").read_text().splitlines():
    line=line.strip()
    if line and not line.startswith("#") and "=" in line:
        k,v=line.split("=",1); env[k]=v
access=env["RUSTFS_ACCESS_KEY"]; secret=env["RUSTFS_SECRET_KEY"]
def redact(t):
    return t.replace(access,"[REDACTED]").replace(secret,"[REDACTED]")

TRINO_URL="http://192.168.48.6:8086"
TRINO_TABLE="iceberg.lakehouse.duckdb_10k"
DUCK_TABLE="rustfs_iceberg.lakehouse.duckdb_10k"
queries={
 "count": ("SELECT count(*) AS n FROM {table}", "SELECT count(*) AS n FROM {table}"),
 "aggregate": ("SELECT count(*) AS n, min(id) AS min_id, max(id) AS max_id, sum(id) AS sum_id, count(DISTINCT name) AS distinct_names FROM {table}",
               "SELECT count(*) AS n, min(id) AS min_id, max(id) AS max_id, sum(id) AS sum_id, count(DISTINCT name) AS distinct_names FROM {table}"),
 "group_by": ("SELECT length(name) AS name_len, count(*) AS n FROM {table} GROUP BY 1 ORDER BY 1",
              "SELECT length(name) AS name_len, count(*) AS n FROM {table} GROUP BY 1 ORDER BY 1"),
}
WARM=2; RUNS=7; REPS=WARM+RUNS

# ---- Trino direct benchmark ----
def trino_req(method,path,body=None):
    data=None if body is None else body.encode()
    req=urllib.request.Request(TRINO_URL+path,data=data,method=method,headers={"X-Trino-User":"dbx-bench","X-Trino-Catalog":"system"})
    with urllib.request.urlopen(req,timeout=180) as r: return json.load(r)
def trino_run(sql):
    t0=time.perf_counter(); r=trino_req("POST","/v1/statement",sql)
    while True:
        st=r.get("stats",{}).get("state")
        if st in ("FAILED","CANCELED"):
            raise RuntimeError("trino query failed: "+json.dumps(r.get("error"),ensure_ascii=False))
        if "nextUri" not in r: break
        r=trino_req("GET",r["nextUri"][len(TRINO_URL):])
    wall=(time.perf_counter()-t0)*1000.0
    st=r.get("stats",{})
    return wall, st.get("elapsedTimeMillis"), st.get("wallTimeMillis"), st.get("planningTimeMillis")

trino_results={}
for name,(tsql,_d) in queries.items():
    sql=tsql.format(table=TRINO_TABLE)
    for _ in range(WARM): trino_run(sql)
    vals=[]
    for _ in range(RUNS):
        w,e,x,p=trino_run(sql)
        vals.append({"wall_ms":w,"elapsed_ms":e,"exec_wall_ms":x,"planning_ms":p})
    trino_results[name]=vals
    print("TRINO",name,"warm",WARM,"runs",RUNS,"median_wall_ms",round(statistics.median(v["wall_ms"] for v in vals),1),
          "median_elapsed_ms",statistics.median(v["elapsed_ms"] for v in vals),
          "median_exec_wall_ms",statistics.median(v["exec_wall_ms"] for v in vals))

# ---- DuckDB CLI benchmark; one CLI session per query type ----
def duck_run_query_set(label, sql):
    lines=[
        "LOAD '/opt/ambari-mpacks/duckdb/2.0.1/httpfs.duckdb_extension';",
        "LOAD 'iceberg';",
        "CREATE SECRET rustfs_s3 (TYPE s3, KEY_ID '%s', SECRET '%s', REGION 'us-east-1', ENDPOINT '192.168.100.103:18116', URL_STYLE 'path', USE_SSL false);" % (access, secret),
        "ATTACH 'rustfs-iceberg' AS rustfs_iceberg (TYPE iceberg, URI 'http://192.168.100.103:18116/iceberg', AUTHORIZATION_TYPE 'sigv4', SECRET rustfs_s3, SIGV4_SERVICE 's3', SIGV4_REGION 'us-east-1');",
        ".timer on",
    ]
    content="\n".join(lines)+"\n"+"\n".join([sql+";"]*REPS)+"\n"
    r=subprocess.run(["docker","exec","-i","-e","HOME=/tmp/duckdb-poc-home","ambari-cluster-node1","/opt/ambari-mpacks/duckdb/2.0.1/duckdb","-batch"],input=content,capture_output=True,text=True,timeout=300)
    out=redact(r.stdout+"\n"+r.stderr)
    times=[float(x) for x in re.findall(r"Run Time \(s\): real ([0-9.]+)",out)]
    if r.returncode != 0 or len(times) < REPS:
        raise RuntimeError("duckdb benchmark failed for %s rc=%s timings=%d\n%s"%(label,r.returncode,len(times),out[-3000:]))
    return times[:REPS], out

duck_results={}
for name,(_,dsql) in queries.items():
    sql=dsql.format(table=DUCK_TABLE)
    vals,out=duck_run_query_set(name,sql)
    duck_results[name]=vals
    print("DUCKDB",name,"warm",WARM,"runs",RUNS,"median_s",round(statistics.median(vals),4),
          "median_ms",round(statistics.median(vals)*1000.0,1))

print("SUMMARY")
for name in queries:
    dw=statistics.median(v["wall_ms"] for v in trino_results[name])
    de=statistics.median(v["elapsed_ms"] for v in trino_results[name])
    dk=statistics.median(duck_results[name])*1000.0
    print("RESULT",name,"duckdb_ms",round(dk,1),"trino_client_wall_ms",round(dw,1),"trino_elapsed_ms",round(de,1))

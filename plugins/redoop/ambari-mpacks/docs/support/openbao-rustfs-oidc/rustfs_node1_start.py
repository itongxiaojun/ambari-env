#!/usr/bin/env python3
import base64,json,os,sys,time,urllib.request,urllib.error
from pathlib import Path
env={}
for l in Path(os.path.expanduser("~/.config/ambari-mpack.env")).read_text().splitlines():
    l=l.strip()
    if l and not l.startswith("#") and "=" in l: k,v=l.split("=",1); env[k]=v
BASE=env["AMBARI_SERVER_URL"].rstrip("/")+"/api/v1"
AUTH="Basic "+base64.b64encode((env["AMBARI_USERNAME"]+":"+env["AMBARI_PASSWORD"]).encode()).decode()
def call(method,path,body=None,timeout=60):
    data=None if body is None else json.dumps(body).encode()
    h={"Authorization":AUTH,"X-Requested-By":"ambari","Accept":"*/*"}
    if data is not None: h["Content-Type"]="application/json"
    r=urllib.request.Request(BASE+"/"+path,data=data,headers=h,method=method)
    try:
        with urllib.request.urlopen(r,timeout=timeout) as f:
            raw=f.read(); return f.status,(json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        print("HTTP",e.code,e.read().decode()[:1500],file=sys.stderr); raise SystemExit(1)
cmd=sys.argv[1] if len(sys.argv)>1 else "START"
body={"RequestInfo":{"context":"Apply OpenBao OIDC environment on node1","command":cmd},
      "Requests/resource_filters":[{"service_name":"RUSTFS","component_name":"RUSTFS_SERVER","hosts":"node1.ambari-cluster.local"}]}
st,resp=call("POST","clusters/ambari-cluster/requests",body)
rid=resp.get("Requests",{}).get("id"); print("submitted",st,rid,flush=True)
if not rid: print(json.dumps(resp)[:1000]); raise SystemExit(1)
deadline=time.time()+600; state=None
while time.time()<deadline:
    _,d=call("GET","clusters/ambari-cluster/requests/%s"%rid)
    info=d.get("Requests",{}); state=info.get("request_status"); print("status",state,info.get("progress_percent"),flush=True)
    if state in ("COMPLETED","FAILED","ABORTED","TIMEOUT","TIMEDOUT"): break
    time.sleep(3)
_,tasks=call("GET","clusters/ambari-cluster/requests/%s/tasks?fields=Tasks/*"%rid)
for item in tasks.get("items",[]):
    t=item.get("Tasks",{})
    print("TASK",t.get("id"),t.get("host_name"),t.get("status"),t.get("command"),t.get("exit_code"),json.dumps(t.get("structured_out"))[:1200],flush=True)

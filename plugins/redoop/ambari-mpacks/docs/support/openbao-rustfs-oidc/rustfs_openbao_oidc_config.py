#!/usr/bin/env python3
"""Save OpenBao OIDC provider environment for RustFS via Ambari (no secrets printed)."""
import base64, json, os, subprocess, sys, time, urllib.error, urllib.request
from pathlib import Path

APPLY = "--apply" in sys.argv
RESTART = "--restart" in sys.argv
CLUSTER = "ambari-cluster"
HOST_ORIGIN = "http://192.168.100.103:18134"
OPENBAO_PUBLIC = "http://192.168.100.103:18115"
CONFIG_URL = OPENBAO_PUBLIC + "/v1/identity/oidc/provider/default"
CALLBACK = HOST_ORIGIN + "/rustfs/admin/v3/oidc/callback/default"

def load_env(path):
    vals = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1); vals[k] = v
    return vals

ambari = load_env(os.path.expanduser("~/.config/ambari-mpack.env"))
BASE = ambari["AMBARI_SERVER_URL"].rstrip("/") + "/api/v1"
AUTH = "Basic " + base64.b64encode((ambari["AMBARI_USERNAME"] + ":" + ambari["AMBARI_PASSWORD"]).encode()).decode()
HEADERS = {"Authorization": AUTH, "X-Requested-By": "ambari", "Accept": "*/*"}
TERMINAL = {"COMPLETED", "FAILED", "ABORTED", "TIMED_OUT", "TIMEDOUT"}

def call(method, path, body=None, timeout=120):
    data = None if body is None else json.dumps(body, sort_keys=True).encode()
    headers = dict(HEADERS)
    if data is not None: headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + "/" + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(); return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as err:
        print("HTTP", err.code, err.read().decode("utf-8", "replace")[:1200], file=sys.stderr)
        raise SystemExit(1)

def wait_request(request_id, label, timeout=1800):
    deadline = time.time() + timeout
    state = None; info = {}
    while time.time() < deadline:
        _, res = call("GET", "clusters/%s/requests/%s" % (CLUSTER, request_id))
        info = res.get("Requests", {}); state = info.get("request_status")
        print(label, "request", request_id, state, info.get("progress_percent"), flush=True)
        if state in TERMINAL: break
        time.sleep(5)
    _, tasks = call("GET", "clusters/%s/requests/%s/tasks?fields=Tasks/*" % (CLUSTER, request_id))
    for item in tasks.get("items", []):
        task = item.get("Tasks", {})
        if task.get("status") in ("FAILED", "ABORTED", "TIMED_OUT", "TIMEDOUT") or state != "COMPLETED":
            print("TASK", task.get("id"), task.get("status"), task.get("host_name"), task.get("command"),
                  json.dumps(task.get("structured_out"), ensure_ascii=False)[:1200], flush=True)
    return state

# Current service config version.
_, versions = call("GET", "clusters/%s/configurations/service_config_versions?service_name=RUSTFS&is_current=true&fields=*" % CLUSTER)
items = versions.get("items", [])
if not items:
    print("No current RUSTFS service config version", file=sys.stderr); raise SystemExit(1)
version = items[-1]
types = {c.get("type"): c for c in version.get("configurations", [])}
env_cfg = types.get("rustfs-environment")
if not env_cfg:
    print("rustfs-environment missing", file=sys.stderr); raise SystemExit(1)
content = (env_cfg.get("configs") or env_cfg.get("properties") or {}).get("content", "")

# Read OIDC client credentials from the node1 root-only secret file without printing them.
raw = subprocess.check_output(["sudo", "docker", "exec", "ambari-cluster-node1", "cat",
                               "/etc/ambari-openbao/secrets/rustfs-oidc-client.json"])
client = json.loads(raw.decode())
client_id = client["client_id"]; client_secret = client["client_secret"]

oidc = {
    "RUSTFS_BROWSER_REDIRECT_URL": HOST_ORIGIN,
    "RUSTFS_OUTBOUND_ALLOW_ORIGINS": OPENBAO_PUBLIC,
    "RUSTFS_IDENTITY_OPENID_ENABLE": "on",
    "RUSTFS_IDENTITY_OPENID_CONFIG_URL": CONFIG_URL,
    "RUSTFS_IDENTITY_OPENID_CLIENT_ID": client_id,
    "RUSTFS_IDENTITY_OPENID_CLIENT_SECRET": client_secret,
    "RUSTFS_IDENTITY_OPENID_SCOPES": "openid,profile,email,groups",
    "RUSTFS_IDENTITY_OPENID_REDIRECT_URI": CALLBACK,
    "RUSTFS_IDENTITY_OPENID_REDIRECT_URI_DYNAMIC": "off",
    "RUSTFS_IDENTITY_OPENID_DISPLAY_NAME": "OpenBao",
    "RUSTFS_IDENTITY_OPENID_GROUPS_CLAIM": "groups",
    "RUSTFS_IDENTITY_OPENID_ROLES_CLAIM": "roles",
    "RUSTFS_IDENTITY_OPENID_EMAIL_CLAIM": "email",
    "RUSTFS_IDENTITY_OPENID_USERNAME_CLAIM": "preferred_username",
}
lines = content.splitlines()
new_lines = []
seen = set()
for line in lines:
    stripped = line.strip()
    if stripped and not stripped.startswith("#") and "=" in stripped:
        key = stripped.split("=", 1)[0].strip()
        if key in oidc:
            new_lines.append("%s='%s'" % (key, oidc[key])); seen.add(key); continue
    new_lines.append(line)
if not new_lines or new_lines[-1].strip() != "":
    new_lines.append("")
new_lines.append("# OpenBao OIDC identity provider for RustFS Console SSO and STS policy mapping")
for key in oidc:
    if key not in seen:
        new_lines.append("%s='%s'" % (key, oidc[key]))
updated = "\n".join(new_lines) + "\n"
summary = {
    "current_service_config_version": version.get("service_config_version"),
    "current_tag": version.get("tag"),
    "existing_env_keys": sorted(k.split("=", 1)[0].strip() for k in content.splitlines() if k.strip() and not k.strip().startswith("#") and "=" in k),
    "oidc_keys": sorted(oidc.keys()),
    "client_id": client_id,
    "callback_url": CALLBACK,
    "config_url": CONFIG_URL,
    "public_origin": HOST_ORIGIN,
    "client_secret_in_config": "value not printed; read from node1 root-only secret file",
}
print(json.dumps(summary, indent=2, sort_keys=True), flush=True)

if not APPLY:
    print("preview only; pass --apply to save the configuration", flush=True); sys.exit(0)

note = "Add OpenBao OIDC provider identity mapping for RustFS Console SSO and STS permissions"
tag = "RUSTFS_OPENBAO_OIDC_" + time.strftime("%Y%m%d_%H%M%S", time.gmtime())
backup = Path("/home/fireflyer/work/rustfs-openbao-oidc-config-before.json")
backup.write_text(json.dumps({"service_config_version": version.get("service_config_version"), "tag": version.get("tag"), "content": content}, indent=2) + "\n")
os.chmod(str(backup), 0o600)
payload = {"RequestInfo": {"context": note}, "Clusters": {"desired_config": [{
    "type": "rustfs-environment", "tag": tag, "properties": {"content": updated},
    "service_config_version_note": note,
}]}}
status, response = call("PUT", "clusters/%s" % CLUSTER, payload)
print("config saved", status, "tag", tag, "backup", str(backup), flush=True)
if not RESTART:
    print("configuration saved without restart; pass --restart to roll RUSTFS", flush=True); sys.exit(0)
time.sleep(5)
# Stop then start the service to apply the new environment on all four nodes.
status, response = call("PUT", "clusters/%s/services/RUSTFS" % CLUSTER, {
    "RequestInfo": {"context": "Stop RUSTFS to apply OpenBao OIDC environment"},
    "ServiceInfo": {"state": "INSTALLED"},
})
stop_id = response.get("Requests", {}).get("id")
print("stop requested", status, stop_id, flush=True)
if not stop_id or wait_request(stop_id, "STOP") != "COMPLETED":
    print("STOP did not complete", file=sys.stderr); sys.exit(1)
time.sleep(5)
status, response = call("PUT", "clusters/%s/services/RUSTFS" % CLUSTER, {
    "RequestInfo": {"context": "Start RUSTFS with OpenBao OIDC environment"},
    "ServiceInfo": {"state": "STARTED"},
})
start_id = response.get("Requests", {}).get("id")
print("start requested", status, start_id, flush=True)
if not start_id or wait_request(start_id, "START") != "COMPLETED":
    print("START did not complete", file=sys.stderr); sys.exit(1)
print("RUSTFS restarted with OpenBao OIDC environment", flush=True)

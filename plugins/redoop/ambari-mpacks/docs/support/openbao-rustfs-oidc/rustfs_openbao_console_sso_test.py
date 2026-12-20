#!/usr/bin/env python3
"""Exercise RustFS -> OpenBao -> RustFS Console OIDC authorization-code flow (no browser, no secrets printed)."""
import base64, json, os, re, subprocess, sys, urllib.error, urllib.parse, urllib.request
from pathlib import Path

RUSTFS = "http://192.168.100.103:18134"
OPENBAO = "http://192.168.100.103:18115"

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def read_secret(path):
    return json.loads(subprocess.check_output(["sudo", "docker", "exec", "ambari-cluster-node1", "cat", path]).decode())
users = read_secret("/etc/ambari-openbao/secrets/rustfs-oidc-users.json")
client = read_secret("/etc/ambari-openbao/secrets/rustfs-oidc-client.json")
user = users["rustfs-readonly"]

def request(url, headers=None, opener=None, allow_error=True):
    req = urllib.request.Request(url, headers=headers or {})
    op = opener or urllib.request.build_opener(NoRedirect())
    try:
        with op.open(req, timeout=40) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as e:
        if allow_error: return e.code, e.headers, e.read()
        raise

def cookie_header(headers):
    cookies = headers.get_all("Set-Cookie") or []
    parts = []
    for c in cookies:
        parts.append(c.split(";", 1)[0])
    return "; ".join(parts)

# 1. Begin RustFS OIDC login.
st, hdrs, body = request(RUSTFS + "/rustfs/admin/v3/oidc/authorize/default", headers={"Accept": "text/html"})
result = {"step1_authorize_start": st, "set_cookie_count": len(hdrs.get_all("Set-Cookie") or [])}
if st != 302:
    print(json.dumps(result)); print(body[:500]); sys.exit(1)
location = hdrs.get("Location")
u = urllib.parse.urlsplit(location)
q = urllib.parse.parse_qs(u.query)
result["authorize_redirect_host"] = u.netloc
result["authorize_redirect_path"] = u.path
result["requested_scopes"] = q.get("scope", [""])[0]
rustfs_state = q.get("state", [""])[0]
rustfs_redirect_uri = q.get("redirect_uri", [""])[0]
state_cookie = cookie_header(hdrs)

# 2. Simulate the OpenBao user authentication/session step and call the OIDC authorize API.
login_body = json.dumps({"password": user["password"]}).encode()
req = urllib.request.Request(OPENBAO + "/v1/auth/userpass/login/rustfs-readonly", data=login_body,
                             headers={"Content-Type": "application/json", "Accept": "*/*"}, method="POST")
with urllib.request.urlopen(req, timeout=40) as resp:
    ob_token = json.loads(resp.read())["auth"]["client_token"]
backend = OPENBAO + "/v1/identity/oidc/provider/default/authorize?" + u.query
st, _, raw = request(backend, headers={"X-Vault-Token": ob_token, "Accept": "*/*"})
if st != 200:
    print("OpenBao authorize failed", st, raw[:500]); sys.exit(1)
auth = json.loads(raw)
result["openbao_authorize_status"] = st
result["openbao_state_match"] = auth.get("state") == rustfs_state
if not result["openbao_state_match"]:
    print(json.dumps(result)); sys.exit(1)

# 3. Deliver the authorization code to the RustFS callback just like a browser.
cb = rustfs_redirect_uri + "?" + urllib.parse.urlencode({"code": auth["code"], "state": auth["state"]})
cb_headers = {"Accept": "text/html"}
if state_cookie: cb_headers["Cookie"] = state_cookie
st, hdrs, body = request(cb, headers=cb_headers)
result["step3_callback_status"] = st
result["callback_set_cookie_count"] = len(hdrs.get_all("Set-Cookie") or [])
loc = hdrs.get("Location") or ""
result["callback_redirect_to_console"] = loc.startswith("/rustfs/console/") or loc.startswith(RUSTFS + "/rustfs/console/")
result["callback_redirect_has_sts_fragment"] = ("accessKey=" in loc and "secretKey=" in loc and "sessionToken=" in loc)
result["callback_redirect_has_error"] = ("error=" in loc)
if st != 302:
    result["callback_error_body"] = body[:400].decode("utf-8", "replace")
# Make sure we never write the Location (it can contain temporary credentials).
Path("/home/fireflyer/work/openbao-rustfs-console-sso-evidence.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
os.chmod("/home/fireflyer/work/openbao-rustfs-console-sso-evidence.json", 0o600)
print(json.dumps(result, indent=2, sort_keys=True))
sys.exit(0 if (st == 302 and result["callback_redirect_to_console"] and not result["callback_redirect_has_error"]) else 1)

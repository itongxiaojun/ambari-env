#!/usr/bin/env python3
"""Live OpenBao OIDC -> RustFS STS/S3 permission acceptance (no secrets emitted)."""
import base64, datetime, hashlib, hmac, json, os, re, secrets, subprocess, sys, time, urllib.error, urllib.parse, urllib.request, uuid
from pathlib import Path
import xml.etree.ElementTree as ET

OPENBAO = "http://192.168.100.103:18115"
RUSTFS = "http://192.168.100.103:18134"
HOST = "192.168.100.103:18134"
REGION = "us-east-1"
CLUSTER = "ambari-cluster"

# ---------- helpers ----------
def read_secret_file(path):
    raw = subprocess.check_output(["sudo", "docker", "exec", "ambari-cluster-node1", "cat", path])
    return json.loads(raw.decode())

client = read_secret_file("/etc/ambari-openbao/secrets/rustfs-oidc-client.json")
users = read_secret_file("/etc/ambari-openbao/secrets/rustfs-oidc-users.json")

ambari = {}
for line in Path(os.path.expanduser("~/.config/ambari-mpack.env")).read_text().splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1); ambari[k] = v
ABASE = ambari["AMBARI_SERVER_URL"].rstrip("/") + "/api/v1"
AAUTH = "Basic " + base64.b64encode((ambari["AMBARI_USERNAME"] + ":" + ambari["AMBARI_PASSWORD"]).encode()).decode()

def ambari_get(path):
    req = urllib.request.Request(ABASE + "/" + path, headers={
        "Authorization": AAUTH, "X-Requested-By": "ambari", "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read())

def current_rustfs_creds():
    # Use the credentials the running node actually loaded; the Ambari API's
    # masked/older rustfs-env value did not match runtime.json.
    runtime = read_secret_file("/etc/rustfs/ambari/runtime.json")
    return runtime["access_key"], runtime["secret_key"]

def http_request(url, method="GET", headers=None, body=None, timeout=45, allow_error=False):
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as err:
        raw = err.read()
        if allow_error:
            return err.code, dict(err.headers), raw
        raise RuntimeError("HTTP %s %s: %s" % (err.code, url, raw[:600].decode("utf-8", "replace")))

def sign_s3(method, path, query="", body=None, access_key=None, secret_key=None, token=None):
    if body is None: body = b""
    if isinstance(body, str): body = body.encode()
    now = datetime.datetime.utcnow()
    amzdate = now.strftime("%Y%m%dT%H%M%SZ"); datestamp = now.strftime("%Y%m%d")
    headers = {"host": HOST, "x-amz-content-sha256": hashlib.sha256(body).hexdigest(), "x-amz-date": amzdate}
    if token:
        headers["x-amz-security-token"] = token
    signed_headers = ";".join(sorted(headers))
    canonical_headers = "".join("%s:%s\n" % (k, headers[k]) for k in sorted(headers))
    # query must already be canonical (sorted, encoded)
    canonical_request = "\n".join([method, path, query, canonical_headers, signed_headers,
                                   hashlib.sha256(body).hexdigest()])
    scope = "%s/%s/s3/aws4_request" % (datestamp, REGION)
    string_to_sign = "\n".join(["AWS4-HMAC-SHA256", amzdate, scope,
                                hashlib.sha256(canonical_request.encode()).hexdigest()])
    k_date = hmac.new(("AWS4" + secret_key).encode(), datestamp.encode(), hashlib.sha256).digest()
    k_region = hmac.new(k_date, REGION.encode(), hashlib.sha256).digest()
    k_service = hmac.new(k_region, b"s3", hashlib.sha256).digest()
    k_signing = hmac.new(k_service, b"aws4_request", hashlib.sha256).digest()
    signature = hmac.new(k_signing, string_to_sign.encode(), hashlib.sha256).hexdigest()
    headers["authorization"] = ("AWS4-HMAC-SHA256 Credential=%s/%s, SignedHeaders=%s, Signature=%s" %
                               (access_key, scope, signed_headers, signature))
    url = RUSTFS + path + (("?" + query) if query else "")
    # urllib lowercases? preserve exact signed headers
    return http_request(url, method=method, headers=headers, body=body if method in ("PUT", "POST") else None,
                        allow_error=True)

def parse_utf8(body):
    return body.decode("utf-8", "replace")

# ---------- OIDC authorization-code flow ----------
def oidc_id_token(username, password):
    form = json.dumps({"password": password}).encode()
    st, _, raw = http_request(OPENBAO + "/v1/auth/userpass/login/" + urllib.parse.quote(username),
                              method="POST", headers={"Content-Type": "application/json", "Accept": "*/*"}, body=form)
    login = json.loads(raw)
    user_token = login["auth"]["client_token"]
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = secrets.token_urlsafe(12); nonce = secrets.token_urlsafe(12)
    q = urllib.parse.urlencode({
        "client_id": client["client_id"],
        "redirect_uri": client["redirect_uris"][0],
        "response_type": "code",
        "scope": "openid profile email groups",
        "state": state, "nonce": nonce,
        "code_challenge": challenge, "code_challenge_method": "S256",
    })
    st, _, raw = http_request(OPENBAO + "/v1/identity/oidc/provider/default/authorize?" + q,
                              headers={"X-Vault-Token": user_token, "Accept": "*/*"})
    auth = json.loads(raw)
    if auth.get("state") != state: raise RuntimeError("OIDC state mismatch")
    form = urllib.parse.urlencode({
        "grant_type": "authorization_code", "code": auth["code"],
        "client_id": client["client_id"], "client_secret": client["client_secret"],
        "redirect_uri": client["redirect_uris"][0], "code_verifier": verifier,
    }).encode()
    st, _, raw = http_request(OPENBAO + "/v1/identity/oidc/provider/default/token", method="POST",
                              headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "*/*"}, body=form)
    token = json.loads(raw)
    id_token = token["id_token"]
    payload = id_token.split(".")[1]; payload += "=" * ((4 - len(payload) % 4) % 4)
    claims = json.loads(base64.urlsafe_b64decode(payload))
    if claims.get("nonce") != nonce: raise RuntimeError("OIDC nonce mismatch")
    return id_token, claims

def sts_assume_web_identity(id_token):
    form = urllib.parse.urlencode({
        "Action": "AssumeRoleWithWebIdentity", "Version": "2011-06-15",
        "WebIdentityToken": id_token, "DurationSeconds": "900",
    }).encode()
    st, _, raw = http_request(RUSTFS + "/", method="POST",
                              headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "*/*"}, body=form,
                              allow_error=True)
    text = parse_utf8(raw)
    if st != 200:
        raise RuntimeError("STS HTTP %s: %s" % (st, text[:800]))
    root = ET.fromstring(text)
    values = {}
    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        if tag in ("AccessKeyId", "SecretAccessKey", "SessionToken", "Expiration", "AssumedRoleId", "Arn"):
            if elem.text: values[tag] = elem.text
    if not all(k in values for k in ("AccessKeyId", "SecretAccessKey", "SessionToken")):
        raise RuntimeError("STS response missing credentials: " + text[:800])
    return values, text

def run_s3_checks(creds, bucket, object_name, marker, expect):
    path_obj = "/" + bucket + "/" + object_name
    results = {}
    def code(raw):
        text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
        m = re.search(r"<Code>([^<]+)</Code>", text); return m.group(1) if m else None
    st, _, raw = sign_s3("GET", path_obj, access_key=creds["AccessKeyId"], secret_key=creds["SecretAccessKey"], token=creds["SessionToken"])
    results["get_seeded_object"] = st
    if st != 200: results["get_error"] = code(raw)
    body = marker.encode()
    st, _, raw = sign_s3("PUT", "/" + bucket + "/" + "oidc-" + marker + ".txt", body=body,
                         access_key=creds["AccessKeyId"], secret_key=creds["SecretAccessKey"], token=creds["SessionToken"])
    results["put_object"] = st
    if st not in (200, 204): results["put_error"] = code(raw)
    st, _, raw = sign_s3("GET", "/" + bucket, query="list-type=2", access_key=creds["AccessKeyId"], secret_key=creds["SecretAccessKey"], token=creds["SessionToken"])
    results["list_bucket"] = st
    if st != 200: results["list_error"] = code(raw)
    # canonical query must be sorted; use plain list-type=2
    return results

def cleanup_root(root_creds, bucket, keys):
    out = []
    for key in keys:
        st, _, _ = sign_s3("DELETE", "/" + bucket + "/" + key, access_key=root_creds[0], secret_key=root_creds[1])
        out.append(("DELETE", key, st))
    st, _, _ = sign_s3("DELETE", "/" + bucket, access_key=root_creds[0], secret_key=root_creds[1])
    out.append(("DELETE_BUCKET", bucket, st))
    return out

def main():
    root = current_rustfs_creds()
    suffix = uuid.uuid4().hex[:10]
    bucket = "openbao-oidc-" + suffix
    seeded = "probe.txt"
    results = {"schema_version": 1, "started_at": datetime.datetime.utcnow().isoformat() + "Z",
               "openbao_issuer": OPENBAO + "/v1/identity/oidc/provider/default",
               "rustfs_pinned_origin": RUSTFS, "bucket": bucket, "users": {}}
    created_keys = []
    try:
        # Verify provider visibility.
        st, _, raw = http_request(RUSTFS + "/rustfs/admin/v3/oidc/providers", headers={"Accept": "*/*"})
        results["rustfs_oidc_providers"] = json.loads(raw)

        # Root: create bucket and seed object.
        st, _, body = sign_s3("PUT", "/" + bucket, access_key=root[0], secret_key=root[1])
        if st not in (200, 204):
            raise RuntimeError("root bucket create HTTP %s: %s" % (st, parse_utf8(body)[:500]))
        results["root_create_bucket"] = st
        st, _, body = sign_s3("PUT", "/" + bucket + "/" + seeded, body=b"openbao-rustfs-oidc-seed\n",
                              access_key=root[0], secret_key=root[1])
        if st not in (200, 204):
            raise RuntimeError("root seed put HTTP %s: %s" % (st, parse_utf8(body)[:500]))
        results["root_seed_put"] = st
        created_keys.append(seeded)

        expectations = {
            "rustfs-readonly": {"groups": ["readonly"], "get": 200, "put": 403, "list": 403},
            "rustfs-readwrite": {"groups": ["readwrite"], "get": 200, "put": 200, "list": 200},
        }
        for username in ("rustfs-readonly", "rustfs-readwrite"):
            exp = expectations[username]
            user = users[username]
            id_token, claims = oidc_id_token(username, user["password"])
            groups = claims.get("groups")
            if groups != exp["groups"]:
                raise RuntimeError("%s ID token groups %r != %r" % (username, groups, exp["groups"]))
            if claims.get("iss") != OPENBAO + "/v1/identity/oidc/provider/default":
                raise RuntimeError("unexpected issuer %r" % claims.get("iss"))
            if claims.get("aud") != client["client_id"]:
                raise RuntimeError("unexpected audience %r" % claims.get("aud"))
            creds, sts_text = sts_assume_web_identity(id_token)
            checks = run_s3_checks(creds, bucket, seeded, username, exp)
            matched = (checks["get_seeded_object"] == exp["get"])
            if username == "rustfs-readonly":
                matched = matched and checks["put_object"] == 403 and checks["list_bucket"] == 403
            else:
                matched = matched and checks["put_object"] == 200 and checks["list_bucket"] == 200
            if checks["put_object"] == 200:
                created_keys.append("oidc-" + username + ".txt")
            results["users"][username] = {
                "openbao_groups": groups,
                "id_token_issuer": claims.get("iss"),
                "id_token_audience": claims.get("aud"),
                "id_token_ttl_seconds": int(claims.get("exp", 0)) - int(claims.get("iat", 0)),
                "sts_http_status": 200,
                "sts_expiration": creds.get("Expiration"),
                "s3_checks": checks,
                "authorization_matched_expectation": matched,
            }
            print(json.dumps({"user": username, "groups": groups, "s3_checks": checks,
                              "matched": matched}, sort_keys=True), flush=True)
            if not matched:
                raise RuntimeError("%s S3 authorization did not match expectation: %r" % (username, checks))
        # Dynamic OpenBao group membership -> RustFS permission change.
        root_token = read_secret_file("/etc/ambari-openbao/secrets/init.json")["root_token"]
        def ob(method, path, body=None):
            data = None if body is None else json.dumps(body).encode()
            h = {"X-Vault-Token": root_token, "Accept": "*/*"}
            if data is not None: h["Content-Type"] = "application/json"
            st, _, raw = http_request(OPENBAO + "/v1" + path, method=method, headers=h, body=data, allow_error=True)
            if st not in (200, 204):
                raise RuntimeError("OpenBao %s %s HTTP %s: %s" % (method, path, st, raw[:400]))
            return json.loads(raw) if raw else {}
        group_path = "/identity/group/name/readwrite"
        gdata = ob("GET", group_path).get("data", {})
        group_id = gdata["id"]; gname = gdata["name"]
        original_members = list(gdata.get("member_entity_ids") or [])
        gmeta = gdata.get("metadata") or {}
        ro_entity = users["rustfs-readonly"]["entity_id"]
        added = ro_entity not in original_members
        dyn = {"group": gname, "entity": "rustfs-readonly", "initial_groups": ["readonly"],
               "original_readwrite_members_present": added}
        if added:
            ob("PUT", "/identity/group/id/" + group_id, {
                "name": gname, "type": "internal", "policies": gdata.get("policies", ["default"]),
                "metadata": gmeta, "member_entity_ids": original_members + [ro_entity]})
        try:
            tok_added, claims_added = oidc_id_token("rustfs-readonly", users["rustfs-readonly"]["password"])
            dyn["groups_after_add"] = claims_added.get("groups")
            creds_added, _ = sts_assume_web_identity(tok_added)
            checks_added = run_s3_checks(creds_added, bucket, seeded, "dynamic-added", expectations["rustfs-readwrite"])
            dyn["s3_checks_after_add"] = checks_added
            dyn["write_allowed_after_add"] = checks_added.get("put_object") == 200
            if checks_added.get("put_object") == 200:
                created_keys.append("oidc-dynamic-added.txt")
        finally:
            # Always restore the original membership.
            current = ob("GET", group_path).get("data", {})
            members = list(current.get("member_entity_ids") or [])
            if ro_entity in members:
                members.remove(ro_entity)
            ob("PUT", "/identity/group/id/" + group_id, {
                "name": gname, "type": "internal", "policies": current.get("policies", ["default"]),
                "metadata": current.get("metadata") or {}, "member_entity_ids": members})
            dyn["group_restored"] = True
        tok_removed, claims_removed = oidc_id_token("rustfs-readonly", users["rustfs-readonly"]["password"])
        dyn["groups_after_remove"] = claims_removed.get("groups")
        creds_removed, _ = sts_assume_web_identity(tok_removed)
        checks_removed = run_s3_checks(creds_removed, bucket, seeded, "dynamic-removed", expectations["rustfs-readonly"])
        dyn["s3_checks_after_remove"] = checks_removed
        dyn["write_denied_after_remove"] = checks_removed.get("put_object") == 403
        dyn["outcome"] = "APPLIED" if (dyn["write_allowed_after_add"] and dyn["write_denied_after_remove"]) else "FAILED"
        results["dynamic_permission_change"] = dyn
        print(json.dumps({"dynamic_permission_change": {k: dyn.get(k) for k in ("group", "groups_after_add", "s3_checks_after_add", "groups_after_remove", "s3_checks_after_remove", "outcome")}}, sort_keys=True), flush=True)
        if dyn["outcome"] != "APPLIED":
            raise RuntimeError("dynamic permission test failed")
        results["outcome"] = "APPLIED"
    finally:
        try:
            cleanup = cleanup_root(root, bucket, created_keys)
            results["cleanup"] = cleanup
        except Exception as exc:
            results["cleanup_error"] = str(exc)
        results["finished_at"] = datetime.datetime.utcnow().isoformat() + "Z"
        out = Path("/home/fireflyer/work/openbao-rustfs-oidc-evidence.json")
        out.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")
        os.chmod(str(out), 0o600)
        print("EVIDENCE_WRITTEN", str(out), flush=True)
    return 0 if results.get("outcome") == "APPLIED" else 1

if __name__ == "__main__":
    sys.exit(main())

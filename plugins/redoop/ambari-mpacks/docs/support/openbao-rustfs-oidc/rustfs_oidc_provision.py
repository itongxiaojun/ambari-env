#!/usr/bin/env python3
import hashlib, json, os, secrets, string, sys, time, urllib.error, urllib.request, urllib.parse
from pathlib import Path

BASE = "http://127.0.0.1:8200/v1"
SECRETS = Path("/etc/ambari-openbao/secrets")
INIT = json.loads((SECRETS / "init.json").read_text())
TOKEN = INIT["root_token"]
PUBLIC_ISSUER_BASE = "http://192.168.100.103:18115"
CLIENT_RESOURCE = "rustfs-console"
CLIENT_REDIRECT_URI = "http://192.168.100.103:18134/rustfs/admin/v3/oidc/callback/default"
ROLE_NAME = "rustfs"

def call(method, path, body=None, token=TOKEN, timeout=60):
    data = None
    headers = {"Accept": "*/*"}
    if token:
        headers["X-Vault-Token"] = token
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as err:
        raw = err.read().decode(errors="replace")
        try:
            return err.code, json.loads(raw)
        except ValueError:
            return err.code, raw

def ok(status, body, allowed=(200, 204)):
    if status not in allowed:
        raise RuntimeError("HTTP %s: %s" % (status, str(body)[:1000]))

def write(path, body, method="PUT"):
    st, data = call(method, path, body)
    ok(st, data, (200, 204))
    return data

def read(path):
    st, data = call("GET", path)
    ok(st, data, (200,))
    return data.get("data", {})

# Save previous provider configuration for rollback evidence.
prov_path = SECRETS / "rustfs-oidc-previous-provider.json"
if not prov_path.exists():
    st, data = call("GET", "/identity/oidc/provider/default")
    if st == 200:
        prov_path.write_text(json.dumps({"status": st, "data": data.get("data", {})}, indent=2) + "\n")
        os.chmod(str(prov_path), 0o600)

# 1. Enable userpass auth.
st, auth = call("GET", "/sys/auth")
ok(st, auth)
if "userpass/" not in auth.get("data", {}):
    st, data = call("POST", "/sys/auth/userpass", {"type": "userpass", "description": "OpenBao lab identities for RustFS OIDC"})
    ok(st, data, (200, 204))
st, auth = call("GET", "/sys/auth")
ok(st, auth)
userpass_accessor = auth["data"]["userpass/"]["accessor"]

# 2. OIDC scopes mapping OpenBao identity to RustFS-expected claims.
scopes = {
    "profile": {
        "description": "RustFS OpenBao profile claims",
        "template": '{"preferred_username":{{identity.entity.name}},"name":{{identity.entity.name}}}',
    },
    "email": {
        "description": "RustFS OpenBao email claim",
        "template": '{"email":{{identity.entity.metadata.email}}}',
    },
    "groups": {
        "description": "OpenBao identity group names used as RustFS IAM policy names",
        "template": '{"groups":{{identity.entity.groups.names}}}',
    },
}
for name, body in scopes.items():
    write("/identity/oidc/scope/" + name, body)

# 3. Confidential OIDC client for RustFS Console / STS.
st, client = call("GET", "/identity/oidc/client/" + CLIENT_RESOURCE)
if st == 404:
    write("/identity/oidc/client/" + CLIENT_RESOURCE, {
        "redirect_uris": [CLIENT_REDIRECT_URI],
        "assignments": ["allow_all"],
        "client_type": "confidential",
        "key": "default",
        "id_token_ttl": "15m",
        "access_token_ttl": "15m",
    })
elif st != 200:
    raise RuntimeError("client lookup HTTP %s" % st)
client_data = read("/identity/oidc/client/" + CLIENT_RESOURCE)
client_id = client_data["client_id"]
client_secret = client_data["client_secret"]
client_file = SECRETS / "rustfs-oidc-client.json"
client_file.write_text(json.dumps({
    "resource": CLIENT_RESOURCE,
    "client_id": client_id,
    "client_secret": client_secret,
    "redirect_uris": client_data.get("redirect_uris"),
    "assignments": client_data.get("assignments"),
    "client_type": client_data.get("client_type"),
    "key": client_data.get("key"),
    "id_token_ttl": client_data.get("id_token_ttl"),
    "access_token_ttl": client_data.get("access_token_ttl"),
}, indent=2) + "\n")
os.chmod(str(client_file), 0o600)

# 4. Provider with public issuer and scopes supported.
write("/identity/oidc/provider/default", {
    "issuer": PUBLIC_ISSUER_BASE,
    "allowed_client_ids": [client_id],
    "scopes_supported": ["profile", "email", "groups"],
})

# 5. Test identities and groups whose names equal RustFS built-in policy names.
users = {}
users_file = SECRETS / "rustfs-oidc-users.json"
if users_file.exists():
    users = json.loads(users_file.read_text())

def ensure_identity(username, group_name, email, display):
    password = users.get(username, {}).get("password")
    if not password:
        password = "Ob" + secrets.token_urlsafe(18) + "9!"
    write("/auth/userpass/users/" + username, {
        "password": password,
        "policies": ["default"],
        "ttl": "24h",
    })
    st, ent = call("GET", "/identity/entity/name/" + username)
    if st == 404:
        st, created = call("POST", "/identity/entity", {
            "name": username,
            "policies": ["default"],
            "metadata": {"email": email, "display_name": display},
        })
        ok(st, created)
        entity_id = created["data"]["id"]
    elif st == 200:
        entity_id = ent["data"]["id"]
        write("/identity/entity/id/" + entity_id, {
            "name": username,
            "policies": ["default"],
            "metadata": {"email": email, "display_name": display},
        })
    else:
        raise RuntimeError("entity lookup HTTP %s" % st)
    st, alias = call("POST", "/identity/entity-alias", {
        "name": username,
        "canonical_id": entity_id,
        "mount_accessor": userpass_accessor,
    })
    if st not in (200, 204):
        # Validate it exists and points to entity by listing aliases.
        stl, lst = call("LIST", "/identity/entity-alias/id")
        ok(stl, lst, (200, 404))
        found = False
        for aid in lst.get("data", {}).get("keys", []):
            sta, ad = call("GET", "/identity/entity-alias/id/" + aid)
            if sta == 200 and ad.get("data", {}).get("name") == username and ad["data"].get("mount_accessor") == userpass_accessor:
                if ad["data"].get("canonical_id") == entity_id:
                    found = True
                break
        if not found:
            raise RuntimeError("could not create/verify alias for %s: HTTP %s %s" % (username, st, alias))
    st, gdata = call("GET", "/identity/group/name/" + group_name)
    group_id = gdata.get("data", {}).get("id") if st == 200 else None
    if group_id is None:
        st, created_group = call("POST", "/identity/group", {
            "name": group_name,
            "type": "internal",
            "policies": ["default"],
            "member_entity_ids": [entity_id],
            "metadata": {"purpose": "RustFS IAM policy name supplied via OpenBao OIDC groups claim"},
        })
        ok(st, created_group)
        group_id = created_group["data"]["id"]
    else:
        stg, gd = call("GET", "/identity/group/id/" + group_id)
        members = list(gd.get("data", {}).get("member_entity_ids") or [])
        if entity_id not in members:
            members.append(entity_id)
            write("/identity/group/id/" + group_id, {
                "name": group_name,
                "type": "internal",
                "policies": ["default"],
                "member_entity_ids": members,
            })
    st, ent = call("GET", "/identity/entity/id/" + entity_id)
    ok(st, ent)
    ent_groups = ent["data"].get("group_ids", [])
    if group_id not in ent_groups:
        # Ensure membership from entity side as well.
        write("/identity/entity/id/" + entity_id, {
            "name": username,
            "policies": ["default"],
            "metadata": {"email": email, "display_name": display},
            "group_ids": list(set(ent_groups + [group_id])),
        })
    users[username] = {
        "username": username, "password": password, "entity_id": entity_id,
        "group": group_name, "group_id": group_id, "email": email,
    }
    return users[username]

users["rustfs-readonly"] = ensure_identity("rustfs-readonly", "readonly", "rustfs-readonly@ambari-cluster.local", "RustFS ReadOnly")
users["rustfs-readwrite"] = ensure_identity("rustfs-readwrite", "readwrite", "rustfs-readwrite@ambari-cluster.local", "RustFS ReadWrite")
users_file.write_text(json.dumps(users, indent=2) + "\n")
os.chmod(str(users_file), 0o600)

# 6. Identity token role for STS AssumeRoleWithWebIdentity.
write("/identity/oidc/role/" + ROLE_NAME, {
    "key": "default",
    "client_id": client_id,
    "ttl": "15m",
    "template": '{"groups":{{identity.entity.groups.names}}}',
})

# 7. Verify provider discovery and identity token claims.
st, disc = call("GET", "/identity/oidc/provider/default/.well-known/openid-configuration")
ok(st, disc)
provider = read("/identity/oidc/provider/default")
key = read("/identity/oidc/key/default")
print(json.dumps({
    "userpass_accessor": userpass_accessor,
    "client": {"resource": CLIENT_RESOURCE, "client_id": client_id, "client_secret_saved": True,
               "redirect_uris": client_data.get("redirect_uris"), "assignments": client_data.get("assignments"),
               "client_type": client_data.get("client_type")},
    "provider": {"issuer": provider.get("issuer"), "allowed_client_ids": provider.get("allowed_client_ids"),
                 "scopes_supported": provider.get("scopes_supported")},
    "discovery": {k: disc.get(k) for k in ("issuer", "authorization_endpoint", "token_endpoint", "jwks_uri",
                                            "scopes_supported", "token_endpoint_auth_methods_supported")},
    "key_default": {"allowed_client_ids": key.get("allowed_client_ids"), "algorithm": key.get("algorithm")},
    "users": {u: {"entity_id": v["entity_id"], "group": v["group"], "group_id": v["group_id"]} for u, v in users.items()},
    "role": {"name": ROLE_NAME, "client_id": client_id, "ttl": "15m"},
}, indent=2, sort_keys=True))

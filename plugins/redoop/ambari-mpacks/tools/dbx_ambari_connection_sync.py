#!/usr/bin/env python3
"""Upsert the declarative Ambari -> DBX connection catalogue.

This tool talks to the DBX Web API introduced with DBX 0.6.81. It only writes
connections listed in the catalogue, upserts by id, and never deletes unrelated
connections. It never logs passwords. Run without --apply for a dry run.

Credentials are read from a KEY=VALUE env file (mode 0600). The DBX access
password is read from DBX_WEB_PASSWORD or a password file containing
DBX_PASSWORD=...; it is never accepted as a command-line argument.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

DEFAULT_CONFIG = Path(__file__).with_name("dbx_ambari_connections.json")
DEFAULT_SECRETS = Path.home() / ".config" / "dbx-service-accounts.env"
DEFAULT_DBX_PASSWORD_FILE = Path.home() / ".config" / "dbx-acceptance.env"


def load_env_file(path):
    values = {}
    path = Path(path).expanduser()
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


class DbxClient:
    def __init__(self, base_url, password, timeout=120):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(CookieJar()),
        )
        self._login(password)

    def _request(self, method, path, payload=None):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json", "Accept": "*/*"},
        )
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                body = response.read().decode("utf-8", "replace")
                return response.status, body
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", "replace")
            return error.code, body
        except Exception as error:  # noqa: BLE001 - report a concise failure
            return 0, type(error).__name__ + ": " + str(error)

    def _login(self, password):
        status, body = self._request("POST", "/api/auth/login", {"password": password})
        if status != 200:
            raise SystemExit("DBX login failed (HTTP %s): %s" % (status, body[:300]))

    def test(self, config):
        return self._request("POST", "/api/connection/test", {"config": config})

    def save(self, config):
        return self._request("POST", "/api/connection/save", {"configs": [config]})


def build_config(entry, secrets):
    config = {
        key: value
        for key, value in entry.items()
        if key not in ("enabled", "ambari_service", "password_env")
    }
    password_env = entry.get("password_env")
    if password_env:
        if password_env not in secrets or secrets[password_env] == "":
            raise ValueError("missing secret %s" % password_env)
        config["password"] = secrets[password_env]
    else:
        config.setdefault("password", "")
    for key in ("id", "name", "db_type", "host", "port"):
        if config.get(key) in (None, ""):
            raise ValueError("missing %s" % key)
    if config.get("read_only") is not True:
        raise ValueError("refusing non-read-only connection")
    if config.get("is_production") is not True:
        raise ValueError("refusing connection without production protection")
    return config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--secrets-file", default=str(DEFAULT_SECRETS))
    parser.add_argument("--dbx-url", default=os.environ.get("DBX_WEB_URL", "http://127.0.0.1:4224"))
    parser.add_argument("--dbx-password-file", default=str(DEFAULT_DBX_PASSWORD_FILE))
    parser.add_argument("--only", default="", help="comma-separated connection ids")
    parser.add_argument("--apply", action="store_true", help="save connections; omitted means test only")
    args = parser.parse_args()

    password = os.environ.get("DBX_WEB_PASSWORD", "")
    if not password:
        password = load_env_file(args.dbx_password_file).get("DBX_PASSWORD", "")
    if not password:
        raise SystemExit("DBX password not set (DBX_WEB_PASSWORD or DBX_PASSWORD in the password file)")

    secrets = load_env_file(args.secrets_file)
    catalogue = json.loads(Path(args.config).read_text(encoding="utf-8"))
    selected = {item.strip() for item in args.only.split(",") if item.strip()}
    client = DbxClient(args.dbx_url, password)
    failures = 0
    saved = 0

    for entry in catalogue.get("connections", []):
        connection_id = entry.get("id", "<missing-id>")
        if selected and connection_id not in selected:
            continue
        if not entry.get("enabled", True):
            print("%s: skipped (%s)" % (connection_id, entry.get("note", "disabled")))
            continue
        try:
            config = build_config(entry, secrets)
        except ValueError as error:
            print("%s: FAILED (%s)" % (connection_id, error))
            failures += 1
            continue
        status, body = client.test(config)
        if status != 200:
            print("%s: test FAILED (HTTP %s): %s" % (connection_id, status, body[:300]))
            failures += 1
            continue
        print("%s: tested" % connection_id)
        if args.apply:
            status, body = client.save(config)
            if status != 200:
                print("%s: save FAILED (HTTP %s): %s" % (connection_id, status, body[:300]))
                failures += 1
                continue
            saved += 1
            print("%s: saved" % connection_id)

    print("summary: saved=%d failures=%d apply=%s" % (saved, failures, args.apply))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

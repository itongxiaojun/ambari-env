# DBX HBase Scan-Capable Read-Only Gateway

Date: 2026-12-16 (Asia/Shanghai). Scope: document the gateway that fixes DBX
table browsing for the Ambari `HBASE` service. The DBX connection
`ambari-dbx-hbase` was not changed: it still targets
`node2.ambari-cluster.local:8080` with `read_only=true` and
`is_production=true`.

## Problem

The earlier DBX HBase sidecar ran:

```sh
hbase rest start -p 8080 -ro
```

The DBX connection test used `GET /version` and passed, but the table browser
could not list rows. DBX 0.6.81 creates an HBase REST scanner with
`PUT /<table>/scanner` (the live access log showed
`PUT /dbx_test_10000/scanner`), reads its results with a GET on the scanner
ID, and closes it with DELETE. The HBase REST `-ro` filter rejected that PUT
with 403, and DBX surfaced:

```text
HBase create scanner failed (403 Forbidden): Forbidden
```

The table and its 10,000 test rows existed; only scanner creation on the
read-only sidecar was blocked. The connection test alone did not exercise
this path.

## Live architecture

| Component | Address | Role |
| --- | --- | --- |
| `ambari-dbx-hbase` in DBX | `node2.ambari-cluster.local:8080` | unchanged DBX connection; `read_only=true`, `is_production=true` |
| `dbx-hbase-scan-proxy.service` | node2 `0.0.0.0:8080` | Nginx method/path filter; the only cluster-facing HBase REST listener |
| `dbx-hbase-rest-backend.service` | node2 `127.0.0.1:18080` | writable HBase REST 2.6.3 backend, loopback-only |

The old `dbx-hbase-rest.service` was stopped, disabled and removed. Its
`-ro` flag cannot provide a scanner-capable read-only HBase REST service.

### Backend

- Runs `/usr/bin/hbase rest start -p 18080` as user `hbase`, group `hadoop`.
- Uses `/etc/hbase/conf-dbx-rw`, which contains symlinks to the live
  `/etc/hbase/conf` files except `hbase-site.xml`. The generated
  `hbase-site.xml` is a copy of the live file with these two properties
  appended before `</configuration>`:

  ```xml
  <property>
    <name>hbase.rest.host</name>
    <value>127.0.0.1</value>
  </property>
  <property>
    <name>hbase.rest.info.port</name>
    <value>-1</value>
  </property>
  ```

  `hbase.rest.host` is the HBase REST 2.6.3 bind-address property; the current
  command-line options do not expose a bind address. A negative info port
  disables the extra HBase REST web-info server (the old sidecar's 8085
  listener).

- `/usr/bin/hbase` sources `/usr/bigtop/3.3.0/etc/default/hbase`, and that
  file unconditionally exports `HBASE_CONF_DIR=/etc/hbase/conf`. Setting only
  the systemd `HBASE_CONF_DIR` environment variable therefore has no effect.
  The backend unit sets
  `BIGTOP_DEFAULTS_DIR=/etc/dbx-hbase/bigtop-defaults`; the `hbase` file in
  that directory is a copy of the Bigtop defaults with only
  `HBASE_CONF_DIR` changed to `/etc/hbase/conf-dbx-rw`. The unit also sets
  `HBASE_CONF_DIR` explicitly for clarity.

- The backend is intentionally writable, but it is bound to loopback only and
  the proxy is the only external entry point. It is not a service-side
  read-only HBase REST instance.

### Nginx filter

`dbx-hbase-scan-proxy.service` runs a standalone Nginx 1.14.1 instance as user
`nginx`. It is separate from the system-wide Nginx service on port 80. Its
config is checked in at `tools/systemd/dbx-hbase-nginx.conf` and deployed at
`/etc/dbx-hbase/nginx.conf`; it listens on node2:8080 and proxies to
`127.0.0.1:18080`.

| Method | Path | Purpose |
| --- | --- | --- |
| GET, HEAD, OPTIONS | any backend path | reads such as `/version`, namespaces, table schema and get-row |
| PUT, POST | `/(namespaces/<ns>/)?(tables/)?<table>/scanner` | scanner creation; DBX uses `PUT /<table>/scanner` |
| GET, HEAD, OPTIONS, DELETE | the same prefix plus `/scanner/<id>` | read and close scanners |

All other method/path combinations are rejected by Nginx with 403 before the
request reaches the backend. That includes row PUT/POST, table creation POST,
table deletion DELETE and path-normalization traversal attempts. The regexes
support DBX's `/<table>/scanner` form as well as the standard
`/tables/<table>/scanner` and namespace forms.

## Deployment notes

These commands were used on node2 on 2026-12-16 and run as root inside the
node2 container. They assume the repository files are available under
`tools/systemd/`.

### 1. Build the loopback HBase configuration

```sh
install -d -m 755 /etc/hbase/conf-dbx-rw
for f in /etc/hbase/conf/*; do
  [ "$(basename "$f")" = hbase-site.xml ] && continue
  ln -sfn "$f" "/etc/hbase/conf-dbx-rw/$(basename "$f")"
done
python3 - <<'PY'
from pathlib import Path

text = Path('/etc/hbase/conf/hbase-site.xml').read_text(encoding='utf-8')
inject = '''
  <property>
    <name>hbase.rest.host</name>
    <value>127.0.0.1</value>
  </property>
  <property>
    <name>hbase.rest.info.port</name>
    <value>-1</value>
  </property>
'''
Path('/etc/hbase/conf-dbx-rw/hbase-site.xml').write_text(
    text.rsplit('</configuration>', 1)[0] + inject + '</configuration>\n',
    encoding='utf-8')
PY
```

The copy in `/etc/hbase/conf-dbx-rw/hbase-site.xml` is a snapshot of the live
HBase configuration. If Ambari changes the HBase configuration, regenerate
this file and restart `dbx-hbase-rest-backend.service`.

### 2. Override Bigtop's HBASE_CONF_DIR

```sh
install -d -m 755 /etc/dbx-hbase /etc/dbx-hbase/bigtop-defaults
sed 's#^export HBASE_CONF_DIR="/etc/hbase/conf"#export HBASE_CONF_DIR="/etc/hbase/conf-dbx-rw"#' \
  /usr/bigtop/3.3.0/etc/default/hbase \
  > /etc/dbx-hbase/bigtop-defaults/hbase
```

Refresh this copy if the Bigtop defaults file changes. The original default
file is not modified.

### 3. Install the proxy, units and runtime directories

```sh
install -d -m 755 /var/lib/dbx-hbase
install -d -o nginx -g nginx -m 755 /var/lib/dbx-hbase/nginx /var/log/dbx-hbase
install -m 644 tools/systemd/dbx-hbase-nginx.conf /etc/dbx-hbase/nginx.conf
install -m 644 tools/systemd/dbx-hbase-rest-backend.service /etc/systemd/system/
install -m 644 tools/systemd/dbx-hbase-scan-proxy.service /etc/systemd/system/
runuser -u nginx -- /usr/sbin/nginx -t -c /etc/dbx-hbase/nginx.conf
```

Run the Nginx syntax check as the `nginx` user. Running `nginx -t` as root
after creating the log directory can create root-owned log files that the
unprivileged Nginx service cannot write.

### 4. Remove the old sidecar and start the gateway

```sh
systemctl disable --now dbx-hbase-rest || true
rm -f /etc/systemd/system/dbx-hbase-rest.service
systemctl daemon-reload
systemctl reset-failed dbx-hbase-rest || true
systemctl enable --now dbx-hbase-rest-backend dbx-hbase-scan-proxy
```

### 5. Verify

```sh
systemctl is-active dbx-hbase-rest-backend dbx-hbase-scan-proxy
ss -ltn | grep -E ':(8080|18080)\b'
curl -sS http://127.0.0.1:8080/version
```

- Port 8080 is the Nginx proxy. Port 18080 must be bound only to
  `127.0.0.1`/loopback. From another cluster node,
  `http://node2.ambari-cluster.local:18080/version` must fail, and 8085 must
  not be listening.
- In DBX, refresh a HBase table. The proxy access log at
  `/var/log/dbx-hbase/access.log` should show a 201 scanner PUT, a 200 scanner
  GET and a 200 scanner DELETE for that table.
- A write attempt through the proxy must return 403, for example:

  ```sh
  curl -sS -o /dev/null -w '%{http_code}\n' -X PUT \
    -H 'Content-Type: application/json' -d '{}' \
    http://127.0.0.1:8080/tables/does_not_exist/row
  ```

## Live verification (2026-12-16)

- With the pre-fix sidecar, DBX's `/api/hbase/scan-rows` returned
  `HBase create scanner failed (403 Forbidden)` and the access log showed the
  blocked `PUT /dbx_test_10000/scanner`.
- After the gateway fix, the unchanged read-only DBX connection
  `ambari-dbx-hbase` returned 100 rows for a UI-style scan (HTTP 200). The
  proxy log showed scanner create 201, read 200 and close 200.
- Row PUT, table-creating POST, table DELETE and encoded path-traversal
  attempts were rejected with 403. The loopback backend and the old 8085 info
  port were unreachable from node1 and from the host.
- The `dbx_test_10000` table still held 10,000 rows, three cells per row.

## Security and operational notes

- The Nginx filter is the service-side write guard for HBase REST. The backend
  itself is writable / loopback-only. HBase authentication and authorization
  remain disabled, and the proxy has no authentication or TLS of its own; keep
  it on the cluster network.
- Treat changes to `dbx-hbase-nginx.conf` as security changes. Re-run
  `nginx -t` as the `nginx` user before reloading.
- This gateway, like the old sidecar, is outside Ambari because the BIGTOP
  HBase stack has `HBASE_THRIFT` but no `HBASE_REST` component. It must be
  formalized in the Ambari service/configuration management or replaced by a
  proper component.
- Revalidate the HBase REST bind-address behavior and scanner method/path
  contract when the HBase software is upgraded.
- The retired `dbx-hbase-rest.service` must not be reinstated; its `-ro` flag
  reintroduces the DBX scanner 403.

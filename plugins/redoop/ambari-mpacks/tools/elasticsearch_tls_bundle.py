"""
Licensed to the Apache Software Foundation (ASF) under one or more
contributor license agreements. See the NOTICE file distributed with
this work for additional information regarding copyright ownership.
The ASF licenses this file to You under the Apache License, Version 2.0
(the "License"); you may not use this file except in compliance with
the License. You may obtain a copy of the License at
http://www.apache.org/licenses/LICENSE-2.0
Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
"""

"""Generate a protected Elasticsearch multi-node TLS bundle.

The resulting file is a base64 JSON document suitable for the Ambari
PASSWORD property `elasticsearch-env/tls_bundle`.  It contains the shared CA
certificate and one CA-signed certificate/private-key pair per host.  The CA
private key is kept only in the local work directory for the duration of this
command and is never written to the bundle.  Existing HTTP-only identities can
be retained per host with --preserve-http; this keeps clients that already pin
a node's HTTP certificate working during a migration.
"""

import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


def _run(command):
    process = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                             check=False, universal_newlines=True)
    if process.returncode:
        raise SystemExit("openssl command failed; no credential material is shown")
    return process


def _hosts(value):
    hosts = sorted({host.strip() for host in value.split(",") if host.strip()})
    if not hosts:
        raise SystemExit("At least one host is required")
    if len(hosts) == 2:
        raise SystemExit("Elasticsearch multi-node requires at least three hosts")
    for host in hosts:
        if any(character.isspace() or character in "/:;" for character in host):
            raise SystemExit("Invalid host name in --hosts")
    return hosts


def _preserve(values):
    result = {}
    for host, certificate, key in values or []:
        if host in result:
            raise SystemExit("Duplicate --preserve-http host")
        cert_path, key_path = Path(certificate), Path(key)
        if not cert_path.is_file() or not key_path.is_file():
            raise SystemExit("Preserved HTTP certificate or key is missing")
        result[host] = (cert_path.read_text(), key_path.read_text())
    return result


def generate(hosts, preserve, work):
    openssl = shutil.which("openssl") or "/usr/bin/openssl"
    ca_key, ca_cert = work / "ca.key", work / "ca.crt"
    ca_config = work / "ca.cnf"
    ca_config.write_text(
        "[req]\nprompt=no\ndistinguished_name=dn\nx509_extensions=v3_ca\n"
        "[dn]\nCN=Ambari Elasticsearch CA\n"
        "[v3_ca]\nbasicConstraints=critical,CA:TRUE,pathlen:0\n"
        "keyUsage=critical,keyCertSign,cRLSign\n"
        "authorityKeyIdentifier=keyid:always,issuer\n"
        "subjectKeyIdentifier=hash\n")
    _run([openssl, "req", "-x509", "-nodes", "-sha256", "-days", "3650",
          "-newkey", "rsa:3072", "-config", str(ca_config),
          "-keyout", str(ca_key), "-out", str(ca_cert)])
    entries = {}
    for host in hosts:
        key, csr, cert = work / (host + ".key"), work / (host + ".csr"), work / (host + ".crt")
        config = work / (host + ".cnf")
        config.write_text("[req]\nprompt=no\ndistinguished_name=dn\n[dn]\nCN=" + host + "\n")
        _run([openssl, "req", "-new", "-nodes", "-sha256", "-newkey", "rsa:3072",
              "-config", str(config), "-keyout", str(key), "-out", str(csr)])
        extensions = work / (host + ".ext")
        aliases = ["DNS:" + host]
        try:
            import ipaddress
            ipaddress.ip_address(host)
            aliases = ["IP:" + host]
        except ValueError:
            pass
        extensions.write_text(
            "basicConstraints=critical,CA:FALSE\n"
            "keyUsage=critical,digitalSignature,keyEncipherment\n"
            "extendedKeyUsage=serverAuth,clientAuth\n"
            "subjectAltName=" + ",".join(aliases) + "\n")
        _run([openssl, "x509", "-req", "-in", str(csr), "-CA", str(ca_cert),
              "-CAkey", str(ca_key), "-CAcreateserial", "-out", str(cert),
              "-days", "3650", "-sha256", "-extfile", str(extensions)])
        entry = {"certificate": cert.read_text(), "key": key.read_text()}
        if host in preserve:
            entry["http_certificate"], entry["http_key"] = preserve[host]
        entries[host] = entry
    return {"schema_version": 1, "ca_certificate": ca_cert.read_text(), "nodes": entries}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hosts", required=True, help="comma-separated assigned ELASTICSEARCH_NODE hosts")
    parser.add_argument("--preserve-http", action="append", default=[], nargs=3,
                        metavar=("HOST", "CERT", "KEY"),
                        help="retain an existing HTTP certificate/key for one host")
    parser.add_argument("--output", required=True, help="0600 file that receives the base64 bundle")
    parser.add_argument("--work", help="existing 0700 scratch directory (default: a temporary directory)")
    options = parser.parse_args()
    hosts = _hosts(options.hosts)
    preserve = _preserve(options.preserve_http)
    if set(preserve) - set(hosts):
        raise SystemExit("A --preserve-http host is not in --hosts")
    if options.work:
        work = Path(options.work).resolve()
        work.mkdir(mode=0o700, parents=True, exist_ok=True)
        bundle = generate(hosts, preserve, work)
    else:
        with tempfile.TemporaryDirectory(prefix="es-tls-bundle-") as temporary:
            bundle = generate(hosts, preserve, Path(temporary))
    encoded = base64.b64encode(json.dumps(bundle, sort_keys=True).encode("utf-8")).decode("ascii")
    target = Path(options.output)
    if not target.parent.is_dir():
        raise SystemExit("Output directory does not exist")
    descriptor = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as stream:
        stream.write(encoded + "\n")
    print(json.dumps({"hosts": hosts, "output": str(target),
                      "bundle_sha256": hashlib.sha256(encoded.encode("ascii")).hexdigest(),
                      "bytes": len(encoded)}, sort_keys=True))


if __name__ == "__main__":
    main()

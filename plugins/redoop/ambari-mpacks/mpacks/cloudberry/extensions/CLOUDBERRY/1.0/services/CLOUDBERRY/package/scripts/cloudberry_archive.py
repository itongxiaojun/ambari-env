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

import hashlib
import json
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from cloudberry_config import HOME, INSTALL_DIR, INSTALL_RECEIPT, VERSION
from managed_runtime import directory, download, no_links
from observations import atomic_json, platform_identity

URL = "https://github.com/apache/cloudberry/releases/download/2.2.0-incubating/apache-cloudberry-db-incubating-2.2.0-1.el8.x86_64.tar.gz"
SHA512 = "6ee0f38519a6eea5b4ff9d9b8f4e208b85f9dbf29d4665ecd6691c05f3c0274bfddd342abc0b885d6bea66ba2266c5bea1b852985e5eaa4a00afb0b4ebf31e3b"
COMPRESSED_BYTES = 23207917
RPM_NAME = "apache-cloudberry-db-incubating-2"
RPM_VERSION = "2.2.0"
RPM_RELEASE = "1.el8"
RPM_FILENAME = "apache-cloudberry-db-incubating-2.2.0-1.el8.x86_64.rpm"
RPM_SHA512 = "8b4027ce9e226fecb597d9a88f4aee6d3f9b8236413142fe8d287efc6d8ee7d3ad423ff40a39e7fab66b938ca215a78bed5feb57e6473d66bbbc041ba0a5f765"
SOURCE_TAG = "2.2.0-incubating"
SOURCE_COMMIT = "13d3c58eaa0c07afab350dcafbbae7ef610aa862"
REQUIRED_FILES = [
    "bin/postgres", "bin/psql", "bin/initdb", "bin/pg_ctl", "bin/gpinitsystem",
    "bin/gpstart", "bin/gpstop", "bin/gpstate", "bin/gpconfig", "bin/gpinitstandby",
    "bin/gpssh", "bin/gpssh-exkeys", "bin/gpactivatestandby", "bin/createdb",
    "cloudberry-env.sh", "docs/cli_help/gpconfigs/gpinitsystem_config",
]
PXF_RPM_NAME = "apache-cloudberry-pxf-incubating"
PXF_RPM_VERSION = "2.2.0"
PXF_RPM_RELEASE = "1.el8"
PXF_RPM_FILENAME = "apache-cloudberry-pxf-incubating-2.2.0-1.el8.x86_64.rpm"
PXF_RPM_SHA512 = "d500df69cee05fbcde6e826bffe9e330ddfab14f9b495dc59b1a677462f248d7b1516c43de375d472b8b3c0abacf92fb10a700f49832820a8b7d27ddc73d5503"
PXF_RPM_BYTES = 129738288
PXF_MAX_ARCHIVE = 160 * 1024 * 1024
CACHE = Path("/var/cache/ambari-mpacks")
MAX_ARCHIVE = 64 * 1024 * 1024
MAX_EXPANDED = 128 * 1024 * 1024


class _NoRedirect(object):
    pass


def require_platform():
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ValueError("This CloudBerry package requires Linux x86_64")
    if platform_identity() != ("rocky", "8"):
        raise ValueError("This CloudBerry package supports only Rocky Linux 8")


def digest_file(path, algorithm):
    digest = hashlib.new(algorithm)
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _run(command, timeout=300, env=None):
    completed = subprocess.run(
        command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        universal_newlines=True, timeout=timeout, check=False, env=env,
    )
    return completed.returncode, completed.stdout or ""


def _rpm_installed():
    code, output = _run(
        ["rpm", "-q", "--qf", "%{VERSION} %{RELEASE} %{ARCH}", RPM_NAME], timeout=60)
    if code != 0:
        return None
    return output.strip()


def _expected_rpm_version():
    return " ".join([RPM_VERSION, RPM_RELEASE, "x86_64"])

def _rpm_query(name):
    code, output = _run(
        ["rpm", "-q", "--qf", "%{VERSION} %{RELEASE} %{ARCH}", name], timeout=60)
    if code != 0:
        return None
    return output.strip()


def _pxf_rpm_installed():
    return _rpm_query(PXF_RPM_NAME)


def _expected_pxf_rpm_version():
    return " ".join([PXF_RPM_VERSION, PXF_RPM_RELEASE, "x86_64"])


def _pxf_cache_path():
    return CACHE / ("pxf-" + PXF_RPM_VERSION + "-el8-x86_64.rpm")


def _ensure_pxf_cache(source_url):
    directory(CACHE, "root", 0o755)
    cache = _pxf_cache_path()
    no_links(cache)
    if cache.exists():
        if digest_file(cache, "sha512") != PXF_RPM_SHA512:
            raise ValueError("Cached PXF RPM differs from its pinned SHA-512")
        return cache
    if (not isinstance(source_url, str)
            or not (source_url.startswith("https://") or source_url.startswith("http://"))):
        raise ValueError("PXF RPM downloads require an HTTP(S) URL")
    download(source_url, cache, PXF_RPM_SHA512, maximum=PXF_MAX_ARCHIVE)
    if cache.stat().st_size != PXF_RPM_BYTES:
        raise ValueError("Downloaded PXF RPM has an unexpected size")
    return cache


def install_pxf(source_url):
    require_platform()
    rpm = _ensure_pxf_cache(source_url)
    installed = _pxf_rpm_installed()
    if installed is not None:
        if installed != _expected_pxf_rpm_version():
            raise ValueError("A different PXF RPM is already installed: " + installed)
    else:
        dnf = shutil.which("dnf") or "/usr/bin/dnf"
        code, output = _run(
            [dnf, "install", "-y", "--nogpgcheck", str(rpm)], timeout=1800)
        if code != 0:
            raise ValueError("PXF RPM installation failed: " + output.strip()[-600:])
        installed = _pxf_rpm_installed()
        if installed != _expected_pxf_rpm_version():
            raise ValueError("PXF RPM installation did not produce the pinned package")
    return {
        "name": PXF_RPM_NAME,
        "version": PXF_RPM_VERSION,
        "release": PXF_RPM_RELEASE,
        "architecture": "x86_64",
        "rpm_filename": PXF_RPM_FILENAME,
        "rpm_sha512": PXF_RPM_SHA512,
        "rpm_bytes": PXF_RPM_BYTES,
        "source_url": source_url,
        "home": "/usr/local/cloudberry-pxf",
    }


def _version_commands():
    code, gpinitsystem = _run(
        ["/bin/bash", "-c",
         "source " + str(HOME / "cloudberry-env.sh") +
         " && gpinitsystem -v 2>&1 | head -5"], timeout=60)
    if code != 0 or not gpinitsystem.strip():
        raise ValueError("Could not read the installed gpinitsystem version")
    code, postgres = _run([str(HOME / "bin/postgres"), "--version"], timeout=60)
    if code != 0 or not postgres.strip():
        raise ValueError("Could not read the installed postgres version")
    code, psql = _run([str(HOME / "bin/psql"), "--version"], timeout=60)
    if code != 0 or not psql.strip():
        raise ValueError("Could not read the installed psql version")
    return {
        "gpinitsystem": gpinitsystem.strip().splitlines()[0],
        "postgres": postgres.strip().splitlines()[0],
        "psql": psql.strip().splitlines()[0],
    }


def _verify_files_and_versions():
    if HOME.is_symlink():
        resolved = HOME.resolve()
        if resolved != INSTALL_DIR.resolve():
            raise ValueError("CloudBerry installation symlink points at an unexpected directory")
    elif not HOME.is_dir():
        raise ValueError("CloudBerry installation directory is missing")
    for relative in REQUIRED_FILES:
        path = INSTALL_DIR / relative
        no_links(path)
        if not path.is_file():
            raise ValueError("CloudBerry installation is missing a required file: " + relative)
    versions = _version_commands()
    if VERSION not in versions["gpinitsystem"]:
        raise ValueError("The installed gpinitsystem does not report CloudBerry " + VERSION)
    if SOURCE_COMMIT[:11] not in versions["gpinitsystem"]:
        raise ValueError("The installed gpinitsystem build differs from the pinned source commit")
    if "Apache Cloudberry" not in versions["postgres"]:
        raise ValueError("The installed postgres binary is not Apache Cloudberry")
    return versions


def verify_installed():
    require_platform()
    try:
        receipt = json.loads(INSTALL_RECEIPT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("CloudBerry installation receipt is missing or invalid")
    identity = {
        "schema_version": 1,
        "name": "cloudberry",
        "version": VERSION,
        "package": RPM_NAME,
        "archive_sha512": SHA512,
        "rpm_sha512": RPM_SHA512,
        "source_tag": SOURCE_TAG,
        "source_commit": SOURCE_COMMIT,
    }
    for key, value in identity.items():
        if type(receipt.get(key)) is not type(value) or receipt.get(key) != value:
            raise ValueError("CloudBerry installation receipt identity differs: " + key)
    installed = _rpm_installed()
    if installed != _expected_rpm_version():
        raise ValueError("The installed CloudBerry RPM version differs from the pinned version")
    versions = _verify_files_and_versions()
    return {
        "version": VERSION,
        "package": RPM_NAME,
        "package_version": installed,
        "license": "Apache-2.0",
        "source_tag": SOURCE_TAG,
        "source_commit": SOURCE_COMMIT,
        "source_url": receipt.get("source_url"),
        "archive_sha512": SHA512,
        "rpm_sha512": RPM_SHA512,
        "home": str(HOME),
        "install_dir": str(INSTALL_DIR),
        "install_receipt": str(INSTALL_RECEIPT),
        "installed_at": receipt.get("installed_at"),
        "component_versions": versions,
    }


def _cache_path():
    return CACHE / ("cloudberry-" + VERSION + "-el8-x86_64.tar.gz")


def _ensure_cache(source_url):
    directory(CACHE, "root", 0o755)
    cache = _cache_path()
    no_links(cache)
    if cache.exists():
        if digest_file(cache, "sha512") != SHA512:
            raise ValueError("Cached CloudBerry archive differs from its pinned SHA-512")
        return cache
    if not isinstance(source_url, str) or not source_url.startswith("https://"):
        raise ValueError("CloudBerry downloads require an HTTPS URL")
    download(source_url, cache, SHA512, maximum=MAX_ARCHIVE)
    return cache


def _extract(archive, target):
    allowed = {RPM_FILENAME, RPM_FILENAME + ".sha512", RPM_FILENAME + ".asc"}
    seen = set()
    expanded = 0
    target.mkdir(mode=0o700)
    with tarfile.open(str(archive), "r:gz") as source:
        for member in source:
            name = member.name
            while name.startswith("./"):
                name = name[2:]
            if name not in allowed:
                raise ValueError("CloudBerry archive contains an unexpected member: " + name)
            if not member.isfile() or member.issym() or member.islnk() or member.size < 0:
                raise ValueError("CloudBerry archive contains a non-file member: " + name)
            if name in seen:
                raise ValueError("CloudBerry archive contains duplicate members")
            seen.add(name)
            expanded += member.size
            if expanded > MAX_EXPANDED:
                raise ValueError("Expanded CloudBerry archive exceeds its size limit")
            destination = target / name
            with source.extractfile(member) as incoming, destination.open("xb") as outgoing:
                shutil.copyfileobj(incoming, outgoing)
            destination.chmod(0o644)
    if RPM_FILENAME not in seen or RPM_FILENAME + ".sha512" not in seen:
        raise ValueError("CloudBerry archive is missing the RPM checksum metadata")
    recorded = (target / (RPM_FILENAME + ".sha512")).read_text(encoding="utf-8").strip()
    match = re.match(r"^([0-9a-fA-F]{128})\s+(\S+)\s*$", recorded)
    if match is None or match.group(2) != RPM_FILENAME:
        raise ValueError("CloudBerry RPM checksum metadata is invalid")
    actual = digest_file(target / RPM_FILENAME, "sha512")
    if actual.lower() != match.group(1).lower() or actual != RPM_SHA512:
        raise ValueError("CloudBerry RPM differs from its pinned SHA-512")
    return target / RPM_FILENAME


def _install_rpm(rpm):
    installed = _rpm_installed()
    if installed is not None:
        if installed != _expected_rpm_version():
            raise ValueError(
                "A different Apache CloudBerry RPM is already installed: " + installed)
        return
    dnf = shutil.which("dnf") or "/usr/bin/dnf"
    code, output = _run(
        [dnf, "install", "-y", "--nogpgcheck", str(rpm)], timeout=1800)
    if code != 0:
        tail = output.strip()[-600:]
        raise ValueError("CloudBerry RPM installation failed: " + tail)
    installed = _rpm_installed()
    if installed != _expected_rpm_version():
        raise ValueError("CloudBerry RPM installation did not produce the pinned package")


def install(source_url=""):
    require_platform()
    selected = source_url or URL
    cache = _ensure_cache(selected)
    with tempfile.TemporaryDirectory(prefix=".cloudberry-rpm-", dir=str(CACHE)) as work:
        rpm = _extract(cache, Path(work) / "contents")
        _install_rpm(rpm)
    versions = _verify_files_and_versions()
    receipt = {
        "schema_version": 1,
        "name": "cloudberry",
        "version": VERSION,
        "package": RPM_NAME,
        "package_version": _expected_rpm_version(),
        "source_tag": SOURCE_TAG,
        "source_commit": SOURCE_COMMIT,
        "source_url": selected,
        "archive_sha512": SHA512,
        "archive_bytes": COMPRESSED_BYTES,
        "rpm_filename": RPM_FILENAME,
        "rpm_sha512": RPM_SHA512,
        "home": str(HOME),
        "install_dir": str(INSTALL_DIR),
        "required_files": list(REQUIRED_FILES),
        "component_versions": versions,
        "installed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    atomic_json(INSTALL_RECEIPT, receipt)
    try:
        INSTALL_RECEIPT.chmod(0o644)
    except OSError:
        pass
    return verify_installed()

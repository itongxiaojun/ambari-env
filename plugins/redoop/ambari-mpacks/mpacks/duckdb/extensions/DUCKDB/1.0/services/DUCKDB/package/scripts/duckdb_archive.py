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

import fcntl
import gzip
import hashlib
import json
import os
import platform
import subprocess
import tarfile
import tempfile
from pathlib import Path

import duckdb_config as cfg
from managed_runtime import directory, download, no_links
from observations import atomic_json

ROOT = Path("/opt/ambari-mpacks")
CACHE = Path("/var/cache/ambari-mpacks")
NAME = "duckdb"
VERSION = cfg.VERSION
HOME = cfg.INSTALL_HOME
BINARY = cfg.BINARY
RECEIPT = ".ambari-receipt.json"
MAX_ARCHIVE = 64 * 1024 * 1024
MAX_EXTENSION = 128 * 1024 * 1024
EXTENSION_NAMES = ("httpfs", "quack")


def require_platform():
    machine = platform.machine()
    if platform.system() != "Linux" or machine not in {"x86_64", "amd64"}:
        raise ValueError("This DuckDB package requires Linux x86_64")


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def sha512_file(path):
    digest = hashlib.sha512()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _cache_download(url, cache, expected_sha512, maximum):
    cache = Path(cache)
    no_links(cache)
    if cache.exists():
        if sha512_file(cache) != expected_sha512:
            raise ValueError("Cached DuckDB distribution differs from its pinned digest")
        return cache
    directory(cache.parent, "root", 0o755)
    with tempfile.TemporaryDirectory(prefix=".duckdb-download-", dir=str(cache.parent)) as temporary:
        target = Path(temporary) / "download"
        download(url, target, expected_sha512, "sha512", maximum=maximum)
        os.replace(target, cache)
    return cache


def _extract_binary(archive, target):
    with tarfile.open(str(archive), "r:gz") as source:
        members = list(source)
        if len(members) != 1 or not members[0].isfile() or members[0].name != "duckdb":
            raise ValueError("The pinned DuckDB archive must contain exactly one regular duckdb binary")
        member = members[0]
        if member.size != cfg.BINARY_SIZE:
            raise ValueError("The pinned DuckDB binary has an unexpected size")
        stream = source.extractfile(member)
        if stream is None:
            raise ValueError("The pinned DuckDB binary cannot be read")
        digest = hashlib.sha256()
        with stream, target.open("xb") as output:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
                output.write(block)
        if digest.hexdigest() != cfg.BINARY_SHA256:
            raise ValueError("Extracted DuckDB binary differs from its pinned digest")
    os.chmod(str(target), 0o755)


def _extract_extension(archive, target, expected_sha256, expected_size):
    digest = hashlib.sha256()
    size = 0
    with gzip.open(str(archive), "rb") as source, target.open("xb") as output:
        while True:
            block = source.read(1024 * 1024)
            if not block:
                break
            size += len(block)
            if size > MAX_EXTENSION:
                raise ValueError("Extracted DuckDB extension exceeds its limit")
            digest.update(block)
            output.write(block)
    if digest.hexdigest() != expected_sha256 or size != expected_size:
        raise ValueError("Extracted DuckDB extension differs from its pinned digest")
    os.chmod(str(target), 0o644)


def _extension_file(home, name):
    return Path(home) / (name + ".duckdb_extension")


def _install_locked(home, binary_url, extension_urls):
    with tempfile.TemporaryDirectory(prefix=".install-", dir=str(home.parent)) as work:
        work = Path(work)
        binary_archive = _cache_download(
            binary_url, CACHE / ("duckdb-cli-" + VERSION + ".tar.gz"),
            cfg.BINARY_SHA512, MAX_ARCHIVE)
        target = work / "distribution"
        target.mkdir(mode=0o755)
        _extract_binary(binary_archive, target / "duckdb")
        extension_receipt = {}
        for name in EXTENSION_NAMES:
            extension = cfg.EXTENSIONS[name]
            archive = _cache_download(
                extension_urls.get(name) or extension["url"],
                CACHE / ("duckdb-" + name + "-" + VERSION + ".ext.gz"),
                extension["gzip_sha512"], MAX_ARCHIVE)
            _extract_extension(archive, _extension_file(target, name),
                               extension["sha256"], extension["size"])
            extension_receipt[name] = {
                "gzip_sha512": extension["gzip_sha512"],
                "gzip_sha256": extension["gzip_sha256"],
                "sha256": extension["sha256"],
            }
        atomic_json(target / RECEIPT, {
            "schema_version": 1,
            "name": NAME,
            "version": VERSION,
            "archive_sha512": cfg.BINARY_SHA512,
            "extensions": extension_receipt,
        })
        os.rename(str(target), str(home))


def verify_install(home=None):
    require_platform()
    home = Path(HOME if home is None else home)
    no_links(home)
    receipt_path = home / RECEIPT
    no_links(receipt_path)
    if not receipt_path.is_file():
        raise ValueError("DuckDB install receipt is missing")
    try:
        receipt = json.loads(receipt_path.read_text())
    except ValueError:
        raise ValueError("DuckDB install receipt is invalid JSON")
    if not isinstance(receipt, dict):
        raise ValueError("DuckDB install receipt is not an object")
    if (receipt.get("schema_version") != 1 or receipt.get("name") != NAME
            or receipt.get("version") != VERSION
            or receipt.get("archive_sha512") != cfg.BINARY_SHA512):
        raise ValueError("DuckDB install receipt identity differs")
    recorded = receipt.get("extensions")
    if not isinstance(recorded, dict) or set(recorded) != set(EXTENSION_NAMES):
        raise ValueError("DuckDB install receipt extension list differs")
    for name in EXTENSION_NAMES:
        extension = cfg.EXTENSIONS[name]
        item = recorded.get(name)
        if (not isinstance(item, dict)
                or item.get("gzip_sha512") != extension["gzip_sha512"]
                or item.get("gzip_sha256") != extension["gzip_sha256"]
                or item.get("sha256") != extension["sha256"]):
            raise ValueError("DuckDB install receipt extension identity differs: " + name)
        path = _extension_file(home, name)
        no_links(path)
        if not path.is_file() or sha256_file(path) != extension["sha256"]:
            raise ValueError("DuckDB extension is missing or differs from its receipt: " + name)
    binary = home / "duckdb"
    no_links(binary)
    if not binary.is_file() or sha256_file(binary) != cfg.BINARY_SHA256:
        raise ValueError("DuckDB binary is missing or differs from its receipt")
    return {"name": NAME, "version": VERSION, "archive_sha512": cfg.BINARY_SHA512,
            "extensions": list(EXTENSION_NAMES), "verified_files": 3}


def install(binary_url=None, quack_extension_url=None, httpfs_extension_url=None):
    require_platform()
    binary_url = cfg.https_url(binary_url) if binary_url else cfg.BINARY_URL
    extension_urls = {
        "quack": cfg.https_url(quack_extension_url) if quack_extension_url else None,
        "httpfs": cfg.https_url(httpfs_extension_url) if httpfs_extension_url else None,
    }
    home = Path(HOME)
    directory(home.parent, "root", 0o755)
    lock = home.parent / ".install.lock"
    no_links(lock)
    descriptor = os.open(str(lock), os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        if home.exists():
            return verify_install(home)
        _install_locked(home, binary_url, extension_urls)
        return verify_install(home)
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def binary_version(binary=None):
    require_platform()
    binary = Path(BINARY if binary is None else binary)
    no_links(binary)
    if not binary.is_file():
        raise ValueError("DuckDB binary is not installed")
    completed = subprocess.run([str(binary), "-no-init", "-batch", "--version"],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               timeout=30, check=False)
    text = (completed.stdout or b"").decode("utf-8", "replace")
    if completed.returncode != 0 or cfg.REPORTED_VERSION not in text:
        raise ValueError("Installed DuckDB binary does not report the pinned version " + VERSION)
    return next((line.strip() for line in text.splitlines() if line.strip()), "")[:200]


def verify_extensions(binary=None, home=None):
    require_platform()
    binary = Path(BINARY if binary is None else binary)
    home = Path(HOME if home is None else home)
    no_links(binary)
    if not binary.is_file():
        raise ValueError("DuckDB binary is not installed")
    load = []
    for name in EXTENSION_NAMES:
        path = _extension_file(home, name)
        no_links(path)
        if not path.is_file():
            raise ValueError("DuckDB extension is not installed: " + name)
        load.append("LOAD '" + cfg.sql_literal(str(path)) + "';")
    command = (
        " ".join(load) + " SELECT count(*) FROM duckdb_extensions() "
        "WHERE extension_name IN ('httpfs', 'quack') AND loaded;"
    )
    completed = subprocess.run(
        [str(binary), "-no-init", "-batch", "-csv", "-noheader", "-c", command],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False)
    text = (completed.stdout or b"").decode("utf-8", "replace").strip()
    if completed.returncode != 0 or text.splitlines()[-1:] != ["2"]:
        detail = (completed.stderr or b"").decode("utf-8", "replace").strip()
        if len(detail) > 300:
            detail = detail[-300:]
        raise ValueError("The pinned DuckDB extensions could not be loaded: " + detail)
    return {"extensions": list(EXTENSION_NAMES), "loaded": 2}

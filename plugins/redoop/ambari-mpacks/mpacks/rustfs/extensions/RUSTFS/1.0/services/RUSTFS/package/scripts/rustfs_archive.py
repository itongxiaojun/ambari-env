"""
Licensed to the Apache Software Foundation (ASF) under one
or more contributor license agreements.  See the NOTICE file
distributed with this work for additional information
regarding copyright ownership.  The ASF licenses this file
to you under the Apache License, Version 2.0 (the
"License"); you may not use this file except in compliance
with the License.  You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
"""

import fcntl
import hashlib
import json
import os
import platform
import tempfile
import zipfile
from pathlib import Path

from managed_runtime import directory, download, no_links
from observations import atomic_json

ROOT = Path("/opt/ambari-mpacks")
CACHE = Path("/var/cache/ambari-mpacks")
NAME = "rustfs"
MAXIMUM_ARCHIVE = 256 * 1024 ** 2
MAXIMUM_BINARY = 400 * 1024 ** 2


def require_platform():
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ValueError("This RustFS BIGTOP package requires Linux x86_64")


def digest_file(path, algorithm):
    digest = hashlib.new(algorithm)
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _identity(version, archive_sha256, binary_sha256, binary_size):
    return {"schema_version": 1, "name": NAME, "version": version,
            "archive_sha256": archive_sha256, "binary_sha256": binary_sha256,
            "binary_size": binary_size}


def _home(version):
    return ROOT / NAME / version


def verify_rustfs(version, archive_sha256, binary_sha256, binary_size):
    home = _home(version)
    no_links(home)
    marker = home / ".ambari-receipt.json"
    no_links(marker)
    try:
        receipt = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("RustFS installation has no valid receipt")
    identity = _identity(version, archive_sha256, binary_sha256, binary_size)
    if (not isinstance(receipt, dict) or
            any(type(receipt.get(key)) is not type(value) or receipt[key] != value
                for key, value in identity.items())):
        raise ValueError("Installed RustFS distribution identity differs")
    binary = home / "rustfs"
    no_links(binary)
    if not binary.is_file() or binary.stat().st_size != binary_size:
        raise ValueError("Required RustFS binary is missing")
    if digest_file(binary, "sha256") != binary_sha256:
        raise ValueError("Installed RustFS binary differs from its receipt")
    return {"name": NAME, "version": version, "archive_sha256": archive_sha256,
            "binary_sha256": binary_sha256, "binary_size": binary_size,
            "install": str(home)}


def _extract(archive, target, binary_size, binary_sha256):
    with zipfile.ZipFile(str(archive)) as source:
        names = source.namelist()
        # The official 1.0.7 musl zip contains exactly one member named rustfs.
        # Refuse any other layout instead of matching arbitrary member names.
        if set(names) != {"rustfs"}:
            raise ValueError("Pinned RustFS archive must contain exactly one rustfs binary")
        info = source.getinfo("rustfs")
        if info.is_dir() or info.file_size != binary_size:
            raise ValueError("Pinned RustFS binary size differs")
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise ValueError("Unsupported RustFS archive compression")
        if info.flag_bits & 0x1:
            raise ValueError("Encrypted RustFS archive members are not supported")
        target.mkdir(mode=0o755)
        digest = hashlib.sha256()
        size = 0
        with source.open(info) as incoming, (target / "rustfs").open("xb") as outgoing:
            while True:
                block = incoming.read(1024 * 1024)
                if not block:
                    break
                size += len(block)
                if size > min(binary_size, MAXIMUM_BINARY):
                    raise ValueError("RustFS binary exceeds its pinned size")
                digest.update(block)
                outgoing.write(block)
            outgoing.flush()
            os.fsync(outgoing.fileno())
        if size != binary_size or digest.hexdigest() != binary_sha256:
            raise ValueError("RustFS binary differs from its pinned digest")
        (target / "rustfs").chmod(0o755)
    return target


def install_rustfs(version, url, archive_sha256, binary_sha256, binary_size):
    require_platform()
    if not isinstance(version, str) or not version:
        raise ValueError("Invalid RustFS version")
    if not all(isinstance(value, str) and len(value) == 64 for value in (archive_sha256, binary_sha256)):
        raise ValueError("Invalid pinned RustFS digest")
    if type(binary_size) is not int or binary_size <= 0 or binary_size > MAXIMUM_BINARY:
        raise ValueError("Invalid pinned RustFS binary size")
    home = _home(version)
    directory(home.parent, "root", 0o755)
    lock = home.parent / ".install.lock"
    no_links(lock)
    descriptor = os.open(str(lock), os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        if home.exists():
            return verify_rustfs(version, archive_sha256, binary_sha256, binary_size)
        cache = directory(CACHE, "root", 0o755) / ("rustfs-" + version + ".zip")
        no_links(cache)
        with tempfile.TemporaryDirectory(prefix=".install-", dir=str(home.parent)) as work:
            archive = cache
            if cache.exists():
                if digest_file(cache, "sha256") != archive_sha256:
                    raise ValueError("Cached RustFS distribution differs from its pinned digest")
            else:
                archive = Path(work) / "distribution.zip"
                download(url, archive, archive_sha256, algorithm="sha256",
                         maximum=MAXIMUM_ARCHIVE)
            target = Path(work) / "distribution"
            _extract(archive, target, binary_size, binary_sha256)
            atomic_json(target / ".ambari-receipt.json",
                        _identity(version, archive_sha256, binary_sha256, binary_size))
            os.rename(str(target), str(home))
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)
    return verify_rustfs(version, archive_sha256, binary_sha256, binary_size)

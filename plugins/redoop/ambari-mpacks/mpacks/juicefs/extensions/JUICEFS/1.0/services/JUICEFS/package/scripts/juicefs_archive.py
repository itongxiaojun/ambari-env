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
import hashlib
import json
import os
import platform
import re
import shutil
import tarfile
import tempfile
from pathlib import Path

from managed_runtime import directory, download, no_links
from observations import atomic_json

ROOT = Path("/opt/ambari-mpacks")
CACHE = Path("/var/cache/ambari-mpacks")


def require_platform():
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ValueError("This JuiceFS REDOOP package requires Linux x86_64")


def digest_file(path, algorithm):
    digest = hashlib.new(algorithm)
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _validate(name, version, tarball_sha256, tarball_sha512, required, binary_sha256):
    if not re.fullmatch(r"[a-z][a-z0-9-]*", name) or not re.fullmatch(r"[A-Za-z0-9._-]+", version):
        raise ValueError("Invalid distribution identity")
    if not re.fullmatch(r"[0-9a-f]{64}", tarball_sha256):
        raise ValueError("Invalid pinned tarball SHA-256")
    if not re.fullmatch(r"[0-9a-f]{128}", tarball_sha512):
        raise ValueError("Invalid pinned tarball SHA-512")
    if not re.fullmatch(r"[0-9a-f]{64}", binary_sha256):
        raise ValueError("Invalid pinned binary SHA-256")
    if not required or "juicefs" not in required:
        raise ValueError("Required file manifest must include the JuiceFS binary")
    for relative in required:
        if (not isinstance(relative, str) or not relative or "/" in relative or "\\" in relative
                or relative in {".", ".."}):
            raise ValueError("Invalid required file manifest")


def extract(archive, target, required, maximum_expanded=2 * 1024 ** 3):
    """Extract the official flat archive with root-level regular files only."""
    target = Path(target)
    no_links(target)
    target.mkdir(mode=0o755)
    seen = set()
    expanded = 0
    with tarfile.open(str(archive), "r:gz") as source:
        for entry in source:
            if not entry.isreg() or entry.isdir() or entry.issym() or entry.islnk() or entry.issparse():
                raise ValueError("Unsupported distribution member")
            name = entry.name
            if (name in {"", ".", ".."} or "/" in name or "\\" in name
                    or name.startswith(".") or Path(name).is_absolute()):
                raise ValueError("Archive member leaves its pinned distribution root")
            if len(seen) >= 64 or name in seen:
                raise ValueError("Duplicate or excessive archive members")
            expanded += entry.size
            if expanded > maximum_expanded:
                raise ValueError("Expanded distribution exceeds its limit")
            destination = target / name
            no_links(destination)
            with source.extractfile(entry) as incoming, destination.open("xb") as outgoing:
                shutil.copyfileobj(incoming, outgoing)
            destination.chmod(0o755 if entry.mode & 0o111 else 0o644)
            seen.add(name)
    for relative in required:
        if relative not in seen:
            raise ValueError("Pinned distribution lacks a required file: " + relative)
    return len(seen)


def install_archive(name, version, url, tarball_sha256, tarball_sha512, required, binary_sha256):
    require_platform()
    _validate(name, version, tarball_sha256, tarball_sha512, required, binary_sha256)
    home = ROOT / name / version
    directory(home.parent, "root", 0o755)
    lock = home.parent / ".install.lock"
    no_links(lock)
    descriptor = os.open(str(lock), os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        if home.exists():
            return verify_install(home, name, version, tarball_sha256, tarball_sha512,
                                  required, binary_sha256)
        return _install_locked(home, name, version, url, tarball_sha256, tarball_sha512,
                               required, binary_sha256)
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def _install_locked(home, name, version, url, tarball_sha256, tarball_sha512, required, binary_sha256):
    cache_parent = directory(CACHE, "root", 0o755)
    cache = cache_parent / (name + "-" + version + "-linux-amd64.tar.gz")
    no_links(cache)
    temporary = None
    try:
        with tempfile.TemporaryDirectory(prefix=".install-", dir=str(home.parent)) as work:
            if cache.exists():
                if digest_file(cache, "sha256") != tarball_sha256:
                    raise ValueError("Cached distribution differs from its pinned SHA-256")
                if digest_file(cache, "sha512") != tarball_sha512:
                    raise ValueError("Cached distribution differs from its pinned SHA-512")
                archive = cache
            else:
                descriptor, temporary = tempfile.mkstemp(prefix=".download-", dir=str(cache_parent))
                os.close(descriptor)
                os.unlink(temporary)
                temporary = Path(temporary)
                download(url, temporary, tarball_sha256, algorithm="sha256", maximum=512 * 1024 ** 2)
                if digest_file(temporary, "sha512") != tarball_sha512:
                    raise ValueError("Downloaded distribution differs from its pinned SHA-512")
                os.replace(str(temporary), str(cache))
                temporary = None
                archive = cache
            target = Path(work) / "distribution"
            extract(archive, target, required)
            hashes = {}
            for relative in required:
                path = target / relative
                no_links(path)
                if not path.is_file():
                    raise ValueError("Pinned distribution lacks a required file: " + relative)
                hashes[relative] = digest_file(path, "sha256")
            if hashes["juicefs"] != binary_sha256:
                raise ValueError("Extracted JuiceFS binary differs from its pinned SHA-256")
            if not os.access(str(target / "juicefs"), os.X_OK):
                raise ValueError("Extracted JuiceFS binary is not executable")
            atomic_json(target / ".ambari-receipt.json", {
                "schema_version": 1, "name": name, "version": version,
                "tarball_sha256": tarball_sha256, "tarball_sha512": tarball_sha512,
                "binary_sha256": binary_sha256, "required_sha256": hashes})
            os.rename(str(target), str(home))
        return verify_install(home, name, version, tarball_sha256, tarball_sha512,
                              required, binary_sha256)
    finally:
        if temporary is not None and os.path.exists(str(temporary)):
            os.unlink(str(temporary))


def verify_install(home, name, version, tarball_sha256, tarball_sha512, required, binary_sha256):
    home = Path(home)
    no_links(home)
    marker = home / ".ambari-receipt.json"
    no_links(marker)
    receipt = json.loads(marker.read_text(encoding="utf-8"))
    identity = {"schema_version": 1, "name": name, "version": version,
                "tarball_sha256": tarball_sha256, "tarball_sha512": tarball_sha512,
                "binary_sha256": binary_sha256}
    if not isinstance(receipt, dict):
        raise ValueError("Installed JuiceFS distribution has no valid receipt")
    if (type(receipt.get("schema_version")) is not int
            or receipt.get("schema_version") != 1
            or any(type(receipt.get(key)) is not type(value) or receipt[key] != value
                   for key, value in identity.items() if key != "schema_version")):
        raise ValueError("Installed JuiceFS distribution identity differs")
    hashes = receipt.get("required_sha256")
    if not isinstance(hashes, dict) or set(hashes) != set(required):
        raise ValueError("Installed JuiceFS distribution lacks required file identities")
    for relative in required:
        path = home / relative
        no_links(path)
        if not path.is_file() or not isinstance(hashes[relative], str) or not re.fullmatch(r"[0-9a-f]{64}", hashes[relative]):
            raise ValueError("Required JuiceFS distribution file is missing")
        if digest_file(path, "sha256") != hashes[relative]:
            raise ValueError("Installed JuiceFS distribution file differs from its receipt")
    binary = home / "juicefs"
    if digest_file(binary, "sha256") != binary_sha256 or not os.access(str(binary), os.X_OK):
        raise ValueError("Installed JuiceFS binary differs from its pinned SHA-256")
    return {"name": name, "version": version, "tarball_sha256": tarball_sha256,
            "tarball_sha512": tarball_sha512, "binary_sha256": binary_sha256,
            "verified_files": len(required), "install": str(home)}

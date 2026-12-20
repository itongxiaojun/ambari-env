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
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

from managed_runtime import no_links
from observations import atomic_json
import verified_archive

ROOT = Path("/opt/ambari-mpacks")
CACHE = Path("/var/cache/ambari-mpacks")


def require_x86_64():
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ValueError("This ETCD REDOOP package requires Linux x86_64")


def digest_file(path, algorithm):
    digest = hashlib.new(algorithm)
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _ensure_directory(path):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True, mode=0o755)
    no_links(path)
    if os.geteuid() == 0:
        os.chown(str(path), 0, 0)
    os.chmod(str(path), 0o755)
    return path


class _NoBadRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlsplit(newurl)
        if parsed.scheme not in {"http", "https"}:
            raise ValueError("Software mirror redirected outside HTTP(S)")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_url(url):
    opener = urllib.request.build_opener(_NoBadRedirect)
    request = urllib.request.Request(
        url, headers={"User-Agent": "ambari-mpack-etcd/1.0"}
    )
    return opener.open(request, timeout=60)


def download_verified(url, target, expected_sha256, expected_sha512, maximum=64 * 1024 * 1024):
    if not isinstance(url, str):
        raise ValueError("An explicit software source URL is required")
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme not in {"http", "https"} or not parsed.netloc
            or parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise ValueError(
            "Software download requires a plain HTTP(S) URL without credentials, query or fragment"
        )
    if (not re.fullmatch(r"[0-9a-f]{64}", expected_sha256 or "")
            or not re.fullmatch(r"[0-9a-f]{128}", expected_sha512 or "")):
        raise ValueError("A pinned archive SHA-256 and SHA-512 are required")
    digest256, digest512 = hashlib.sha256(), hashlib.sha512()
    count = 0
    target = Path(target)
    try:
        with _open_url(url) as response:
            final = urllib.parse.urlsplit(response.geturl())
            if final.scheme not in {"http", "https"}:
                raise ValueError("Software download redirected outside HTTP(S)")
            with target.open("xb") as stream:
                while True:
                    block = response.read(1024 * 1024)
                    if not block:
                        break
                    count += len(block)
                    if count > maximum:
                        raise ValueError("Software download exceeds its size limit")
                    stream.write(block)
                    digest256.update(block)
                    digest512.update(block)
                stream.flush()
                os.fsync(stream.fileno())
    except BaseException:
        try:
            target.unlink()
        except OSError:
            pass
        raise
    if digest256.hexdigest() != expected_sha256:
        target.unlink()
        raise ValueError("Software download differs from its pinned SHA-256")
    if digest512.hexdigest() != expected_sha512:
        target.unlink()
        raise ValueError("Software download differs from its pinned SHA-512")
    return count


def _verify_install(home, name, version, sha256, sha512, required):
    home = Path(home)
    no_links(home)
    receipt_path = home / ".ambari-receipt.json"
    no_links(receipt_path)
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("The installed distribution has no readable receipt")
    identity = {
        "schema_version": 1,
        "name": name,
        "version": version,
        "archive_sha256": sha256,
        "archive_sha512": sha512,
    }
    if any(type(receipt.get(key)) is not type(value) or receipt[key] != value
           for key, value in identity.items()):
        raise ValueError("The installed distribution identity differs from its receipt")
    hashes = receipt.get("required_sha256")
    if not isinstance(hashes, dict) or set(hashes) != set(required):
        raise ValueError("The installed distribution has an incomplete required file list")
    for relative in required:
        path = home / relative
        no_links(path)
        if not path.is_file() or not isinstance(hashes.get(relative), str) or not re.fullmatch(
                r"[0-9a-f]{64}", hashes[relative]):
            raise ValueError("The installed distribution is missing a required file")
        if digest_file(path, "sha256") != hashes[relative]:
            raise ValueError("An installed distribution file differs from its receipt")
    return {
        "name": name,
        "version": version,
        "archive_sha256": sha256,
        "archive_sha512": sha512,
        "verified_files": len(required),
    }


def verify_installed(name, version, sha256, sha512, required):
    return _verify_install(ROOT / name / version, name, version, sha256, sha512, required)


def install_archive(name, version, url, sha256, sha512, prefix, required,
                    maximum_archive=64 * 1024 * 1024,
                    maximum_expanded=2 * 1024 ** 3):
    require_x86_64()
    if not re.fullmatch(r"[a-z][a-z0-9-]*", name or "") or not re.fullmatch(
            r"[A-Za-z0-9._-]+", version or ""):
        raise ValueError("Invalid distribution identity")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", prefix or ""):
        raise ValueError("Invalid distribution archive prefix")
    if (not re.fullmatch(r"[0-9a-f]{64}", sha256 or "")
            or not re.fullmatch(r"[0-9a-f]{128}", sha512 or "")):
        raise ValueError("A pinned archive SHA-256 and SHA-512 are required")
    if (not required or any(Path(path).is_absolute() or ".." in Path(path).parts
                            or Path(path) == Path(".") for path in required)):
        raise ValueError("Invalid required file manifest")
    home = ROOT / name / version
    parent = home.parent
    _ensure_directory(ROOT)
    _ensure_directory(parent)
    lock = parent / ".install.lock"
    no_links(lock)
    descriptor = os.open(
        str(lock), os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600
    )
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        if home.exists():
            return _verify_install(home, name, version, sha256, sha512, required)
        cache_dir = _ensure_directory(CACHE)
        cache = cache_dir / (name + "-" + version + ".tar.gz")
        no_links(cache)
        with tempfile.TemporaryDirectory(prefix=".install-", dir=str(parent)) as work:
            archive = cache
            if cache.exists():
                if (digest_file(cache, "sha256") != sha256
                        or digest_file(cache, "sha512") != sha512):
                    raise ValueError("Cached distribution differs from its pinned digest")
            else:
                archive = Path(work) / "distribution.tar.gz"
                download_verified(url, archive, sha256, sha512, maximum_archive)
            target = Path(work) / "distribution"
            verified_archive.extract(archive, target, prefix, maximum_expanded)
            hashes = {}
            for relative in required:
                path = target / relative
                no_links(path)
                if not path.is_file():
                    raise ValueError("Pinned distribution lacks a required file")
                hashes[relative] = digest_file(path, "sha256")
            atomic_json(target / ".ambari-receipt.json", {
                "schema_version": 1,
                "name": name,
                "version": version,
                "archive_sha256": sha256,
                "archive_sha512": sha512,
                "required_sha256": hashes,
            })
            os.rename(str(target), str(home))
        return _verify_install(home, name, version, sha256, sha512, required)
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)

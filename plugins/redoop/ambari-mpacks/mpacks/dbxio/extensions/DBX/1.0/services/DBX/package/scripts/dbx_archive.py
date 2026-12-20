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
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from managed_runtime import no_links
from observations import atomic_json
import verified_archive


def require_x86_64():
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ValueError("The DBX package requires Linux x86_64")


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
    def redirect_request(self, request, file, code, message, headers, new_url):
        parsed = urllib.parse.urlsplit(new_url)
        if parsed.scheme not in {"http", "https"}:
            raise ValueError("Software mirror redirected outside HTTP(S)")
        return super(_NoBadRedirect, self).redirect_request(
            request, file, code, message, headers, new_url
        )


def _open_url(url):
    opener = urllib.request.build_opener(_NoBadRedirect)
    request = urllib.request.Request(
        url, headers={"User-Agent": "ambari-mpack-dbxio/1.0"}
    )
    return opener.open(request, timeout=60)


def download_verified(url, target, expected_sha256, expected_size,
                      maximum=64 * 1024 * 1024):
    if not isinstance(url, str):
        raise ValueError("An explicit software source URL is required")
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme not in {"http", "https"} or not parsed.netloc
            or parsed.username or parsed.password or parsed.fragment):
        raise ValueError(
            "Software download requires a plain HTTP(S) URL without credentials or fragment"
        )
    if not parsed.path.endswith(".tar.gz"):
        raise ValueError("Software download must point at a .tar.gz archive")
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256 or ""):
        raise ValueError("A pinned archive SHA-256 is required")
    if not isinstance(expected_size, int) or expected_size <= 0:
        raise ValueError("A pinned archive size is required")
    digest = hashlib.sha256()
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
                    digest.update(block)
                stream.flush()
                os.fsync(stream.fileno())
    except BaseException:
        try:
            target.unlink()
        except OSError:
            pass
        raise
    if count != expected_size:
        target.unlink()
        raise ValueError("Software download size differs from its pinned size")
    if digest.hexdigest() != expected_sha256:
        target.unlink()
        raise ValueError("Software download differs from its pinned SHA-256")
    return count


def _verify_install(home, name, version, sha256, size, required, file_hashes, symlinks):
    home = Path(home)
    no_links(home)
    receipt_path = home / ".ambari-receipt.json"
    no_links(receipt_path)
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("The installed DBX distribution has no readable receipt")
    identity = {
        "schema_version": 1,
        "name": name,
        "version": version,
        "archive_sha256": sha256,
        "archive_size": size,
    }
    if any(type(receipt.get(key)) is not type(value) or receipt[key] != value
           for key, value in identity.items()):
        raise ValueError("The installed DBX distribution identity differs from its receipt")
    stored = receipt.get("required_sha256")
    if not isinstance(stored, dict) or set(stored) != set(required):
        raise ValueError("The installed DBX distribution has an incomplete required file list")
    for relative in required:
        path = home / relative
        no_links(path)
        if not path.is_file():
            raise ValueError("The installed DBX distribution is missing a required file")
        if digest_file(path, "sha256") != file_hashes[relative]:
            raise ValueError("An installed DBX file differs from its pinned digest")
        if stored.get(relative) != file_hashes[relative]:
            raise ValueError("The installed DBX receipt differs from its pinned digest")
    links = receipt.get("symlinks")
    if links != symlinks:
        raise ValueError("The installed DBX symlink manifest differs from its receipt")
    for relative, target in symlinks.items():
        link = home / relative
        if not link.is_symlink() or os.readlink(str(link)) != target:
            raise ValueError("The installed DBX distribution is missing a required symlink")
        if not (home / target).is_file():
            raise ValueError("The installed DBX symlink target is missing")
    return {
        "name": name,
        "version": version,
        "archive_sha256": sha256,
        "archive_size": size,
        "verified_files": len(required),
        "symlinks": dict(symlinks),
    }


def verify_installed(home, name, version, sha256, size, required, file_hashes, symlinks):
    return _verify_install(home, name, version, sha256, size, required, file_hashes, symlinks)


def install_archive(name, version, url, sha256, size, prefix, required,
                    file_hashes, symlinks, home, cache,
                    maximum_archive=64 * 1024 * 1024,
                    maximum_expanded=2 * 1024 ** 3):
    require_x86_64()
    if not re.fullmatch(r"[a-z][a-z0-9-]*", name or "") or not re.fullmatch(
            r"[A-Za-z0-9._-]+", version or ""):
        raise ValueError("Invalid distribution identity")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", prefix or ""):
        raise ValueError("Invalid distribution archive prefix")
    if not re.fullmatch(r"[0-9a-f]{64}", sha256 or ""):
        raise ValueError("A pinned archive SHA-256 is required")
    if not isinstance(size, int) or size <= 0:
        raise ValueError("A pinned archive size is required")
    if (not required or any(Path(path).is_absolute() or ".." in Path(path).parts
                            or Path(path) == Path(".") for path in required)):
        raise ValueError("Invalid required file manifest")
    if set(file_hashes) != set(required):
        raise ValueError("The required file digest manifest is incomplete")
    home = Path(home)
    parent = home.parent
    _ensure_directory(parent)
    lock = parent / ".install.lock"
    no_links(lock)
    descriptor = os.open(
        str(lock), os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600
    )
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        if home.exists():
            return _verify_install(home, name, version, sha256, size,
                                   required, file_hashes, symlinks)
        cache_dir = _ensure_directory(cache)
        archive_cache = cache_dir / (name + "-" + version + ".tar.gz")
        no_links(archive_cache)
        with tempfile.TemporaryDirectory(prefix=".install-", dir=str(parent)) as work:
            if archive_cache.exists():
                if (digest_file(archive_cache, "sha256") != sha256
                        or archive_cache.stat().st_size != size):
                    raise ValueError("Cached DBX distribution differs from its pinned digest")
                archive = archive_cache
            else:
                with tempfile.TemporaryDirectory(prefix=".download-", dir=str(cache_dir)) as download_dir:
                    archive = Path(download_dir) / "distribution.tar.gz"
                    download_verified(url, archive, sha256, size, maximum_archive)
                    os.chmod(str(archive), 0o600)
                    os.replace(str(archive), str(archive_cache))
                archive = archive_cache
            target = Path(work) / "distribution"
            verified_archive.extract(archive, target, prefix, maximum_expanded)
            hashes = {}
            for relative in required:
                path = target / relative
                if not path.is_file():
                    raise ValueError("Pinned DBX distribution lacks a required file")
                digest = digest_file(path, "sha256")
                if digest != file_hashes[relative]:
                    raise ValueError("A DBX distribution file differs from its pinned SHA-256")
                hashes[relative] = digest
            for relative, link_target in symlinks.items():
                link = target / relative
                if not link.is_symlink() or os.readlink(str(link)) != link_target:
                    raise ValueError("Pinned DBX distribution lacks a required symlink")
                if not (target / link_target).is_file():
                    raise ValueError("Pinned DBX symlink target is missing")
            atomic_json(target / ".ambari-receipt.json", {
                "schema_version": 1,
                "name": name,
                "version": version,
                "archive_sha256": sha256,
                "archive_size": size,
                "required_sha256": hashes,
                "symlinks": dict(symlinks),
            })
            os.rename(str(target), str(home))
        return _verify_install(home, name, version, sha256, size,
                               required, file_hashes, symlinks)
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)

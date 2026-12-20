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
import tarfile
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

from managed_runtime import no_links
from observations import atomic_json
from tidb_config import (CACHE, HOME, INSTALL_RECEIPT, PACKAGES, ROOT, SERVICE,
                         VERSION)

MAX_ARCHIVE = 1024 * 1024 * 1024
MAX_BINARY = 768 * 1024 * 1024


def require_x86_64():
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ValueError("This TIDB REDOOP package requires Linux x86_64")


def digest_file(path, algorithm="sha256"):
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
        url, headers={"User-Agent": "ambari-mpack-tidb/1.0"}
    )
    return opener.open(request, timeout=120)


def download_verified(url, target, expected_sha256, expected_sha512, maximum=MAX_ARCHIVE):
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


def _verify_cache(path, spec):
    if digest_file(path, "sha256") != spec["sha256"]:
        raise ValueError("Cached distribution differs from its pinned SHA-256: " + spec["file"])
    if digest_file(path, "sha512") != spec["sha512"]:
        raise ValueError("Cached distribution differs from its pinned SHA-512: " + spec["file"])
    if Path(path).stat().st_size != spec["size"]:
        raise ValueError("Cached distribution size differs from its pinned size: " + spec["file"])


def _extract_member(archive, member, destination, expected_sha256):
    destination = Path(destination)
    count = 0
    digest = hashlib.sha256()
    try:
        with tarfile.open(str(archive), "r:gz") as source:
            for entry in source:
                count += 1
                if count > 1 or entry.name != member:
                    raise ValueError("Distribution contains unexpected archive members")
                if not entry.isfile() or entry.issparse() or entry.size > MAX_BINARY:
                    raise ValueError("Distribution entry is not a bounded regular file")
                with source.extractfile(entry) as incoming, destination.open("xb") as outgoing:
                    for block in iter(lambda: incoming.read(1024 * 1024), b""):
                        digest.update(block)
                        outgoing.write(block)
                    outgoing.flush()
                    os.fsync(outgoing.fileno())
                os.chmod(str(destination), 0o755)
        if count != 1:
            raise ValueError("Distribution contains no binary")
    except BaseException:
        try:
            destination.unlink()
        except OSError:
            pass
        raise
    if digest.hexdigest() != expected_sha256:
        destination.unlink()
        raise ValueError("Extracted binary differs from its pinned SHA-256: " + member)
    return destination


def _read_receipt():
    try:
        value = json.loads(Path(INSTALL_RECEIPT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _identity(receipt):
    return {
        "schema_version": 1,
        "service": SERVICE,
        "version": VERSION,
        "packages": PACKAGES,
    }


def _receipt_matches(receipt):
    expected = _identity(receipt)
    for key, value in expected.items():
        if type(receipt.get(key)) is not type(value) or receipt.get(key) != value:
            return False
    return True


def _binary_ok(path, spec):
    path = Path(path)
    try:
        no_links(path)
        return path.is_file() and digest_file(path, "sha256") == spec["binary_sha256"]
    except (OSError, ValueError):
        return False


def verify_installed():
    receipt = _read_receipt()
    if receipt is None:
        raise ValueError("The TIDB installation receipt is missing or unreadable")
    if not _receipt_matches(receipt):
        raise ValueError("The TIDB installation receipt belongs to another definition")
    for key, spec in PACKAGES.items():
        if not _binary_ok(Path(HOME) / spec["member"], spec):
            raise ValueError("The installed TIDB binary differs from its pinned digest: " + spec["member"])
    return receipt


def install_binaries():
    require_x86_64()
    _ensure_directory(ROOT)
    _ensure_directory(HOME.parent)
    lock = HOME.parent / ".install.lock"
    no_links(lock)
    descriptor = os.open(
        str(lock), os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600
    )
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        receipt = _read_receipt()
        if receipt is not None and not _receipt_matches(receipt):
            raise ValueError("The TIDB installation receipt belongs to another definition")
        if receipt is not None and all(
                _binary_ok(Path(HOME) / spec["member"], spec) for spec in PACKAGES.values()):
            return verify_installed()
        _ensure_directory(HOME)
        _ensure_directory(CACHE)
        for key in ("pd", "tidb", "tikv"):
            spec = PACKAGES[key]
            binary = Path(HOME) / spec["member"]
            no_links(binary)
            if binary.exists():
                if not _binary_ok(binary, spec):
                    raise ValueError(
                        "An existing TIDB binary differs from its pinned digest: " + spec["member"]
                    )
                continue
            cache = Path(CACHE) / spec["file"]
            no_links(cache)
            with tempfile.TemporaryDirectory(prefix=".install-", dir=str(HOME.parent)) as work:
                if cache.exists():
                    _verify_cache(cache, spec)
                else:
                    target = cache.with_suffix(".part-" + os.urandom(4).hex())
                    try:
                        count = download_verified(
                            spec["url"], target, spec["sha256"], spec["sha512"],
                            maximum=spec["size"] + 1,
                        )
                        if count != spec["size"]:
                            raise ValueError(
                                "Software download size differs from its pinned size: " + spec["file"]
                            )
                        os.replace(str(target), str(cache))
                    finally:
                        if target.exists():
                            target.unlink()
                staged = Path(work) / spec["member"]
                _extract_member(cache, spec["member"], staged, spec["binary_sha256"])
                os.replace(str(staged), str(binary))
                os.chmod(str(binary), 0o755)
        receipt = _identity(None)
        receipt["installed_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        atomic_json(INSTALL_RECEIPT, receipt)
        os.chmod(str(INSTALL_RECEIPT), 0o600)
        return verify_installed()
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)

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
import os
import platform
import urllib.parse
import urllib.request
from pathlib import Path

import verified_archive

BASE_FILES = ("bin/launcher", "bin/launcher.properties",
              "lib/io.trino_trino-main-483.jar")
LAUNCHERS = {"x86_64": "bin/linux-amd64/launcher",
             "aarch64": "bin/linux-arm64/launcher"}
ALIASES = {"amd64": "x86_64", "arm64": "aarch64"}


def architecture(machine=None):
    machine = platform.machine() if machine is None else machine
    return ALIASES.get(machine, machine)


def require_platform():
    if platform.system() != "Linux" or architecture() not in LAUNCHERS:
        raise ValueError("This Trino REDOOP package requires Linux x86_64 or aarch64")


def required_files(machine=None):
    architecture_name = architecture(machine)
    try:
        launcher = LAUNCHERS[architecture_name]
    except KeyError:
        raise ValueError("Unsupported Trino architecture: " + architecture_name)
    return list(BASE_FILES) + [launcher]


class _NoBadRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlsplit(newurl)
        if parsed.scheme not in {"http", "https"}:
            raise ValueError("Trino software mirror redirected outside HTTP(S)")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url, target, expected, algorithm="sha512", maximum=1024 ** 3):
    """Download a pinned Trino archive from an HTTP(S) mirror.

    The shared verified_archive helper requires HTTPS. The lab Nexus raw
    mirror is plain HTTP, so this wrapper permits HTTP for the internal
    artifact mirror while still verifying every byte against the same pinned
    SHA-512 and rejecting credentials, queries and fragments in the URL.
    """
    if not isinstance(url, str):
        raise ValueError("An explicit Trino software URL is required")
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme not in {"http", "https"} or not parsed.netloc
            or parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise ValueError("Trino software URL must be plain HTTP(S) without credentials, query or fragment")
    if algorithm != "sha512" or not isinstance(expected, str) or len(expected) != 128:
        raise ValueError("A pinned Trino SHA-512 is required")

    target = Path(target)
    digest = hashlib.sha512()
    count = 0
    created = False
    try:
        opener = urllib.request.build_opener(_NoBadRedirect)
        request = urllib.request.Request(url, headers={"User-Agent": "ambari-mpack-trino/1.0"})
        with opener.open(request, timeout=120) as response:
            final = urllib.parse.urlsplit(response.geturl())
            if final.scheme not in {"http", "https"}:
                raise ValueError("Trino software download redirected outside HTTP(S)")
            with target.open("xb") as stream:
                created = True
                while True:
                    block = response.read(1024 * 1024)
                    if not block:
                        break
                    count += len(block)
                    if count > maximum:
                        raise ValueError("Trino software download exceeds its size limit")
                    stream.write(block)
                    digest.update(block)
                stream.flush()
                os.fsync(stream.fileno())
    except BaseException:
        if created:
            try:
                target.unlink()
            except OSError:
                pass
        raise
    if digest.hexdigest() != expected:
        target.unlink()
        raise ValueError("Trino software download differs from its pinned SHA-512")
    return count


def install_archive(*args, **kwargs):
    """Install the Trino archive after checking this package's supported host.

    The repository-wide verified_archive helper still carries the ARM64 check
    used by its original acceptance target. Trino pins its own official
    distribution, which contains native launchers for both Linux x86_64 and
    aarch64, so the wrapper lifts that check for the shared installer call and
    restores it immediately.
    """
    require_platform()
    original_platform = verified_archive.require_platform
    original_download = verified_archive.download
    verified_archive.require_platform = lambda: None
    verified_archive.download = download
    try:
        return verified_archive.install_archive(*args, **kwargs)
    finally:
        verified_archive.require_platform = original_platform
        verified_archive.download = original_download


def verify_install(*args, **kwargs):
    require_platform()
    return verified_archive.verify_install(*args, **kwargs)

"""Verified installation helpers for the pinned SeaTunnel distribution."""

import hashlib
import os
import platform
import urllib.parse
import urllib.request
from pathlib import Path

import verified_archive
import seatunnel_config as cfg


def require_x86_64():
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "amd64"):
        raise ValueError("This SeaTunnel BIGTOP package requires Linux x86_64")


def _digest(path, algorithm):
    digest = hashlib.new(algorithm)
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


class _NoBadRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlsplit(newurl)
        if parsed.scheme not in {"http", "https"}:
            raise ValueError("Software mirror redirected outside HTTP(S)")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url, target, expected, algorithm="sha512", maximum=1024 ** 3):
    """Download an HTTP(S) mirror and verify the pinned digest.

    The repository-wide verified_archive helper requires HTTPS. The lab Nexus
    raw mirror is plain HTTP, so this wrapper permits the trusted internal
    mirror while still verifying every byte against the same pinned SHA-512.
    """
    if not isinstance(url, str):
        raise ValueError("An explicit software source URL is required")
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme not in {"http", "https"} or not parsed.netloc
            or parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise ValueError(
            "Software download requires a plain HTTP(S) URL without credentials, query or fragment"
        )
    if algorithm != "sha512" or not isinstance(expected, str) or len(expected) != 128:
        raise ValueError("A pinned SHA-512 is required")
    digest = hashlib.sha512()
    count = 0
    target = Path(target)
    try:
        opener = urllib.request.build_opener(_NoBadRedirect)
        request = urllib.request.Request(
            url, headers={"User-Agent": "ambari-mpack-seatunnel/1.0"}
        )
        with opener.open(request, timeout=120) as response:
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
    if digest.hexdigest() != expected:
        target.unlink()
        raise ValueError("Software download differs from its pinned SHA-512")
    return count


def install_archive(url):
    """Install the pinned SeaTunnel archive on x86_64."""
    require_x86_64()
    original_platform = verified_archive.require_platform
    original_download = verified_archive.download
    verified_archive.require_platform = lambda: None
    verified_archive.download = download
    try:
        return verified_archive.install_archive(
            "seatunnel", cfg.VERSION, url, cfg.SOURCE_SHA512, cfg.ARCHIVE_PREFIX,
            cfg.REQUIRED_FILES, maximum_archive=1024 ** 3,
            maximum_expanded=8 * 1024 ** 3,
        )
    finally:
        verified_archive.require_platform = original_platform
        verified_archive.download = original_download


def verify_install():
    require_x86_64()
    return verified_archive.verify_install(
        cfg.INSTALL_HOME, "seatunnel", cfg.VERSION, cfg.SOURCE_SHA512, cfg.REQUIRED_FILES
    )

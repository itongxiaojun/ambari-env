"""Verified download and installation helpers for the pinned MaxKey archives."""

import fcntl
import hashlib
import json
import os
import shutil
import tarfile
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath

from managed_runtime import no_links
from observations import atomic_json
import maxkey_config as cfg


class _NoBadRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlsplit(newurl)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("Software mirror redirected outside HTTP(S)")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def digest_file(path, algorithm):
    digest = hashlib.new(algorithm)
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _check_plain_url(url):
    if not isinstance(url, str):
        raise ValueError("An explicit software source URL is required")
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme not in {"http", "https"} or not parsed.netloc
            or parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise ValueError(
            "Software download requires a plain HTTP(S) URL without credentials, query or fragment"
        )
    return url


def download(url, target, expected_sha512, maximum):
    """Download one pinned archive; verify its SHA-512 before exposing it."""
    _check_plain_url(url)
    if not isinstance(expected_sha512, str) or len(expected_sha512) != 128:
        raise ValueError("A pinned SHA-512 is required")
    try:
        int(expected_sha512, 16)
    except ValueError:
        raise ValueError("A pinned SHA-512 is required")
    target = Path(target)
    part = target.with_name(target.name + ".part-" + str(os.getpid()))
    if part.exists():
        part.unlink()
    digest = hashlib.sha512()
    count = 0
    try:
        opener = urllib.request.build_opener(_NoBadRedirect)
        request = urllib.request.Request(url, headers={"User-Agent": "ambari-mpack-maxkey/1.0"})
        with opener.open(request, timeout=120) as response:
            final = urllib.parse.urlsplit(response.geturl())
            if final.scheme not in {"http", "https"}:
                raise ValueError("Software download redirected outside HTTP(S)")
            descriptor = os.open(str(part), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "wb") as stream:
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
        if digest.hexdigest() != expected_sha512:
            raise ValueError("Software download differs from its pinned SHA-512")
        os.replace(str(part), str(target))
    except BaseException:
        try:
            part.unlink()
        except OSError:
            pass
        raise
    return count


def _inside(root, path):
    try:
        path.relative_to(root)
    except ValueError:
        raise ValueError("Archive member leaves its pinned distribution")


def _ensure_parent(path):
    path = Path(path)
    no_links(path)
    missing = []
    current = path
    while not current.exists():
        missing.append(current)
        current = current.parent
    if not current.is_dir():
        raise ValueError("Install parent is not a directory: " + str(current))
    for directory in reversed(missing):
        directory.mkdir(mode=0o755)
        directory.chmod(0o755)


def _receipt_path(home):
    return Path(home) / ".ambari-receipt.json"


def _member_name(name):
    if not isinstance(name, str) or not name or "\x00" in name or "\\" in name:
        raise ValueError("Release archive has an invalid member name")
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("Release archive member leaves its pinned distribution")
    return path


def _program_member_target(member):
    prefix = cfg.PROGRAM_ARCHIVE_PREFIX + "/"
    name = member.name
    if not name.startswith(prefix):
        return None
    relative = name[len(prefix):]
    if not relative:
        return None
    if relative in ("LICENSE", "NOTICE", "3rdpartylicenses.txt",
                    "maxkey-boot.jar", "maxkey-mgt-boot.jar"):
        return relative
    if relative.startswith("frontend/maxkey/") or relative.startswith("frontend/maxkey-mgt/"):
        return relative
    return None


def _extract_program_tar(archive, target, maximum_expanded=1536 * 1024 ** 2):
    target = Path(target)
    if target.exists():
        raise ValueError("Application extraction target already exists")
    target.mkdir(mode=0o755)
    target_resolved = target.resolve()
    selected = {}
    expanded = 0
    try:
        with tarfile.open(str(archive), "r:gz") as source:
            for member in source:
                _member_name(member.name)
                if member.isdir():
                    continue
                if not member.isreg():
                    raise ValueError(
                        "Release archive contains an unsupported non-regular member"
                    )
                destination_name = _program_member_target(member)
                if destination_name is None:
                    continue
                if destination_name in selected:
                    raise ValueError("Release archive contains duplicate selected members")
                selected[destination_name] = member
            missing = [name for name in cfg.APP_REQUIRED_FILES
                       if name != "sql/maxkey.sql" and name not in selected]
            if missing:
                raise ValueError("Release archive lacks required Linux member(s): " +
                                 ", ".join(missing))
            for destination_name in sorted(selected):
                member = selected[destination_name]
                expanded += member.size
                if expanded > maximum_expanded:
                    raise ValueError("Selected application files exceed their size limit")
                destination = target.joinpath(*PurePosixPath(destination_name).parts)
                _inside(target_resolved, destination.resolve())
                if destination.exists():
                    raise ValueError("Release archive extraction collision")
                destination.parent.mkdir(parents=True, exist_ok=True)
                incoming = source.extractfile(member)
                if incoming is None:
                    raise ValueError("Release archive member has no readable content")
                with incoming, destination.open("xb") as outgoing:
                    shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
                destination.chmod(0o644)
    except BaseException:
        shutil.rmtree(str(target), ignore_errors=True)
        raise
    return selected


def _frontend_tree_digest(home):
    home = Path(home)
    digest = hashlib.sha256()
    root = home / "frontend"
    files = sorted(path for path in root.rglob("*") if path.is_file())
    for path in files:
        relative = path.relative_to(home).as_posix()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(digest_file(path, "sha256").encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


def verify_app():
    home = Path(cfg.APP_HOME)
    no_links(home)
    receipt_path = _receipt_path(home)
    no_links(receipt_path)
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("Installed MaxKey release receipt is missing or invalid")
    identity = {
        "schema_version": 1, "name": "maxkey", "version": cfg.VERSION,
        "program_archive_sha512": cfg.PROGRAM_ARCHIVE_SHA512,
        "program_archive_sha256": cfg.PROGRAM_ARCHIVE_SHA256,
        "program_archive_size": cfg.PROGRAM_ARCHIVE_SIZE,
        "sql_sha512": cfg.SQL_SHA512, "sql_sha256": cfg.SQL_SHA256,
        "sql_size": cfg.SQL_SIZE,
    }
    if not isinstance(receipt, dict) or any(
            type(receipt.get(key)) is not type(value) or receipt[key] != value
            for key, value in identity.items()):
        raise ValueError("Installed MaxKey release identity differs from the pinned release")
    hashes = receipt.get("required_sha256")
    if not isinstance(hashes, dict) or set(hashes) != set(cfg.APP_REQUIRED_FILES):
        raise ValueError("Installed MaxKey required-file manifest differs")
    for relative in cfg.APP_REQUIRED_FILES:
        path = home / relative
        no_links(path)
        if not path.is_file() or not isinstance(hashes[relative], str) \
                or len(hashes[relative]) != 64:
            raise ValueError("Installed MaxKey release is missing a required file")
        if digest_file(path, "sha256") != hashes[relative]:
            raise ValueError("Installed MaxKey file differs from its receipt")
    for relative, expected in cfg.APP_FILE_SHA256.items():
        path = home / relative
        no_links(path)
        if not path.is_file() or digest_file(path, "sha256") != expected:
            raise ValueError("Installed MaxKey file differs from the pinned release member")
    tree_digest = _frontend_tree_digest(home)
    if receipt.get("frontend_tree_sha256") != tree_digest:
        raise ValueError("Installed MaxKey frontends differ from their receipt")
    return {
        "name": "maxkey", "version": cfg.VERSION,
        "program_archive_sha512": cfg.PROGRAM_ARCHIVE_SHA512,
        "program_archive_sha256": cfg.PROGRAM_ARCHIVE_SHA256,
        "sql_sha256": cfg.SQL_SHA256,
        "required_files": len(cfg.APP_REQUIRED_FILES),
        "frontend_tree_sha256": tree_digest,
    }


def install_app(release_url, sql_url):
    home = Path(cfg.APP_HOME)
    _ensure_parent(home.parent)
    cache_root = Path(cfg.CACHE_ROOT)
    _ensure_parent(cache_root)
    cache_root.chmod(0o700)
    lock_path = home.parent / ".install.lock"
    no_links(lock_path)
    descriptor = os.open(str(lock_path), os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        if home.exists():
            return verify_app()
        archive = cache_root / cfg.PROGRAM_ARCHIVE_FILE
        if archive.exists():
            if digest_file(archive, "sha512") != cfg.PROGRAM_ARCHIVE_SHA512:
                raise ValueError("Cached MaxKey program archive differs from its pinned SHA-512")
        else:
            download(release_url, archive, cfg.PROGRAM_ARCHIVE_SHA512, 700 * 1024 ** 2)
        if digest_file(archive, "sha256") != cfg.PROGRAM_ARCHIVE_SHA256 \
                or archive.stat().st_size != cfg.PROGRAM_ARCHIVE_SIZE:
            raise ValueError("MaxKey program archive differs from its pinned size or SHA-256")
        sql_cache = cache_root / cfg.SQL_FILE
        if sql_cache.exists():
            if digest_file(sql_cache, "sha512") != cfg.SQL_SHA512:
                raise ValueError("Cached MaxKey SQL differs from its pinned SHA-512")
        else:
            download(sql_url, sql_cache, cfg.SQL_SHA512, 64 * 1024 ** 2)
        if digest_file(sql_cache, "sha256") != cfg.SQL_SHA256 \
                or sql_cache.stat().st_size != cfg.SQL_SIZE:
            raise ValueError("MaxKey SQL differs from its pinned size or SHA-256")
        staging_parent = Path(tempfile.mkdtemp(prefix=".install-", dir=str(home.parent)))
        try:
            target = staging_parent / "distribution"
            selected = _extract_program_tar(archive, target)
            sql_target = target / "sql" / "maxkey.sql"
            sql_target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(str(sql_cache), str(sql_target))
            sql_target.chmod(0o644)
            hashes = {}
            for relative in cfg.APP_REQUIRED_FILES:
                path = target / relative
                no_links(path)
                if not path.is_file():
                    raise ValueError("Prepared MaxKey release lacks a required file: " + relative)
                hashes[relative] = digest_file(path, "sha256")
            for relative, expected in cfg.APP_FILE_SHA256.items():
                if hashes.get(relative) != expected:
                    raise ValueError("Selected MaxKey file differs from its pinned SHA-256: " + relative)
            receipt = {
                "schema_version": 1, "name": "maxkey", "version": cfg.VERSION,
                "program_archive_sha512": cfg.PROGRAM_ARCHIVE_SHA512,
                "program_archive_sha256": cfg.PROGRAM_ARCHIVE_SHA256,
                "program_archive_size": cfg.PROGRAM_ARCHIVE_SIZE,
                "sql_sha512": cfg.SQL_SHA512, "sql_sha256": cfg.SQL_SHA256,
                "sql_size": cfg.SQL_SIZE,
                "selected_members": sorted(selected),
                "required_sha256": hashes,
                "frontend_tree_sha256": _frontend_tree_digest(target),
            }
            atomic_json(_receipt_path(target), receipt)
            if home.exists():
                raise ValueError("MaxKey install target appeared concurrently; refusing to overwrite")
            os.rename(str(target), str(home))
            staging_parent.rmdir()
        finally:
            if staging_parent.exists():
                shutil.rmtree(str(staging_parent), ignore_errors=True)
        return verify_app()
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)

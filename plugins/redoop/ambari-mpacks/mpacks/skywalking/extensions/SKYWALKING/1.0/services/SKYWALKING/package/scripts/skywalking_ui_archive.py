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

import os
import shutil
import tarfile
from pathlib import Path

from managed_runtime import no_links
import skywalking_archive
import verified_archive

# The official Apache SkyWalking Horizon UI 1.1.0 binary archive contains one
# pnpm workspace development link. Its target is absent from the published
# archive and lies outside the distribution root. The shared archive helper
# must reject every escaping link; this package verifies the official SHA-512
# and skips exactly this known dangling entry, never extracting or creating it.
SKIPPED_SYMLINK = "node_modules/.pnpm/node_modules/@skywalking-horizon-ui/bff"
SKIPPED_TARGET = "../../../../../apps/bff"


def _inside(root, path):
    try:
        path.relative_to(root)
    except ValueError:
        raise ValueError("Archive member leaves its distribution")


def extract(archive, target, prefix, maximum_expanded=16 * 1024 ** 3):
    target = Path(target)
    no_links(target)
    target.mkdir(mode=0o755)
    pending_links = []
    seen = set()
    expanded = 0
    with tarfile.open(str(archive), "r:gz") as source:
        for entry in source:
            parts = Path(entry.name).parts
            if not parts or parts[0] != prefix or ".." in parts or Path(entry.name).is_absolute():
                raise ValueError("Archive member leaves its pinned distribution")
            relative = Path(*parts[1:])
            if relative == Path("."):
                if not entry.isdir() or entry.size:
                    raise ValueError("Invalid distribution root")
                continue
            if len(seen) >= 250000 or str(relative) in seen:
                raise ValueError("Duplicate or excessive archive members")
            seen.add(str(relative))
            if (entry.issym() and str(relative) == SKIPPED_SYMLINK
                    and entry.linkname == SKIPPED_TARGET):
                continue
            destination = target / relative
            no_links(destination)
            if entry.isdir() and entry.size == 0:
                destination.mkdir(parents=True, exist_ok=True)
                destination.chmod(0o755)
            elif entry.isfile() and not entry.issparse():
                expanded += entry.size
                if expanded > maximum_expanded:
                    raise ValueError("Expanded distribution exceeds its limit")
                destination.parent.mkdir(parents=True, exist_ok=True)
                with source.extractfile(entry) as incoming, destination.open("xb") as outgoing:
                    shutil.copyfileobj(incoming, outgoing)
                destination.chmod(0o755 if entry.mode & 0o111 else 0o644)
            elif (entry.issym() or entry.islnk()) and entry.size == 0:
                pending_links.append((destination, entry.linkname, entry.issym()))
            else:
                raise ValueError("Unsupported distribution member")
    for destination, link, symbolic in pending_links:
        link_path = Path(link)
        if link_path.is_absolute() or ".." in link_path.parts and not symbolic:
            raise ValueError("Invalid distribution link")
        candidate = destination.parent / link if symbolic else target / link_path.relative_to(prefix)
        resolved = candidate.resolve()
        _inside(target.resolve(), resolved)
        if not resolved.is_file() and not resolved.is_dir():
            raise ValueError("Distribution link target is missing")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if symbolic:
            destination.symlink_to(link)
        elif resolved.is_file():
            os.link(str(resolved), str(destination))
        else:
            raise ValueError("Hard link does not point to a file")
    return len(seen)


def install_archive(*args, **kwargs):
    """Install the verified Horizon UI archive with the one known link skip.

    The shared installer still performs the official SHA-512 verification,
    cache handling, extraction, receipt creation, locking and final atomic
    rename. Only the extraction function is replaced for the duration of the
    UI install so that every other unusual archive member remains rejected.
    """
    original = verified_archive.extract
    verified_archive.extract = extract
    try:
        return skywalking_archive.install_archive(*args, **kwargs)
    finally:
        verified_archive.extract = original

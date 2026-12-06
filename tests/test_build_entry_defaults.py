#!/usr/bin/env python3
"""Regression test: all build entry points agree on prefix and source dir.

Background (2026-12):
  - the root Jenkinsfile defaulted BIGTOP_PARENT_DIR=/usr/hdp
  - component jobs / host scripts defaulted /usr/bigtop
  - build-components.sh defaulted BIGTOP_SRC=$WORK_ROOT/fork-bigtop
  - build-all.sh defaulted BIGTOP_SRC=$WORK_ROOT/bigtop

Any of these drifting again makes a component job classify a dependency as
MISMATCH (or build from a different source tree) and silently rebuild it.
This test fails on HEAD before the fix and passes after it.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_PREFIX = "/usr/bigtop"
EXPECTED_SRC_LEAF = "bigtop"

checks = 0
failures: list[str] = []


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def check(name: str, ok: bool, detail: str = "") -> None:
    global checks
    checks += 1
    if ok:
        print(f"PASS {name}")
    else:
        suffix = f": {detail}" if detail else ""
        print(f"FAIL {name}{suffix}")
        failures.append(name)


def groovy_default(rel: str, param: str) -> str | None:
    text = read(rel)
    match = re.search(
        rf"name:\s*'{re.escape(param)}',\s*defaultValue:\s*'([^']+)'", text
    )
    return match.group(1) if match else None


def shell_default(rel: str, inner: str, outer: str | None = None) -> str | None:
    outer = outer or inner
    text = read(rel)
    match = re.search(
        rf'{re.escape(outer)}="\$\{{{re.escape(inner)}:-([^}}]+)\}}"', text
    )
    return match.group(1) if match else None


def leaf(value: str | None) -> str | None:
    if value is None:
        return None
    return value.rstrip("/").split("/")[-1]


# 1) install-prefix defaults must all be /usr/bigtop
prefix_defaults = {
    "Jenkinsfile": ("BIGTOP_PARENT_DIR", groovy_default("Jenkinsfile", "BIGTOP_PARENT_DIR")),
    "bigtop-component-rpm.template": (
        "PARENT_DIR",
        groovy_default(
            "scripts/build/jenkins/pipelines/bigtop-component-rpm.template", "PARENT_DIR"
        ),
    ),
    "bigtop-360-rpm.groovy": (
        "PARENT_DIR",
        groovy_default(
            "scripts/build/jenkins/pipelines/bigtop-360-rpm.groovy", "PARENT_DIR"
        ),
    ),
    "bigtop-360-rpm-all.groovy": (
        "PARENT_DIR",
        groovy_default(
            "scripts/build/jenkins/pipelines/bigtop-360-rpm-all.groovy", "PARENT_DIR"
        ),
    ),
    "build-all.sh": (
        "BIGTOP_PARENT_DIR",
        shell_default("scripts/build/host/build-all.sh", "BIGTOP_PARENT_DIR"),
    ),
    "build-components.sh": (
        "PARENT_DIR",
        shell_default(
            "scripts/build/host/build-components.sh", "BIGTOP_PARENT_DIR", "PARENT_DIR"
        ),
    ),
    "version env": (
        "BIGTOP_PARENT_DIR",
        shell_default(
            "scripts/build/versions/ambari-3.1.0_bigtop-3.6.0.env", "BIGTOP_PARENT_DIR"
        ),
    ),
}

for label, (param, value) in prefix_defaults.items():
    check(
        f"prefix default {label} ({param})",
        value == EXPECTED_PREFIX,
        f"got {value!r}, want {EXPECTED_PREFIX!r}",
    )

# 2) source-dir defaults must point at the same tree
src_all = shell_default("scripts/build/host/build-all.sh", "BIGTOP_SRC")
src_components = shell_default("scripts/build/host/build-components.sh", "BIGTOP_SRC")
check(
    "source dir build-all.sh",
    leaf(src_all) == EXPECTED_SRC_LEAF,
    f"got {src_all!r}",
)
check(
    "source dir build-components.sh",
    leaf(src_components) == EXPECTED_SRC_LEAF,
    f"got {src_components!r}",
)
check(
    "source dir defaults are identical",
    src_all == src_components,
    f"build-all={src_all!r}, build-components={src_components!r}",
)

# 3) no stale /usr/hdp defaults left in entry-point docs/comments
check(
    "Jenkinsfile has no /usr/hdp",
    "/usr/hdp" not in read("Jenkinsfile"),
)
check(
    "jenkins/README.md has no /usr/hdp",
    "/usr/hdp" not in read("jenkins/README.md"),
)
check(
    "build-images.sh has no /usr/hdp",
    "/usr/hdp" not in read("scripts/build/docker/build-images.sh"),
)

# 4) modified shell scripts must still parse
for rel in [
    "scripts/build/host/build-all.sh",
    "scripts/build/host/build-components.sh",
    "scripts/build/docker/build-images.sh",
]:
    proc = subprocess.run(
        ["bash", "-n", str(ROOT / rel)], capture_output=True, text=True
    )
    check(f"bash -n {rel}", proc.returncode == 0, proc.stderr.strip())

print()
if failures:
    print(f"RESULT: FAIL ({len(failures)}/{checks} checks failed)")
    for name in failures:
        print(f"  - {name}")
    sys.exit(1)

print(f"RESULT: PASS ({checks}/{checks} checks)")

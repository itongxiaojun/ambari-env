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

import json
import os
import re
import subprocess
from pathlib import Path

from native_config import ConfigurationError, content, render_properties, validate_properties

SERVICE = "presto"
VERSION = "0.300"
JVM_ROOT = Path("/usr/lib/jvm")
DEFAULT_CATALOGS = '{"tpch":{"connector.name":"tpch"}}'
DEFAULT_JVM = (
    "-server\n"
    "-Djdk.attach.allowAttachSelf=true\n"
    "-XX:+UseG1GC\n"
    "-XX:+UseGCOverheadLimit\n"
    "-XX:+ExplicitGCInvokesConcurrent\n"
    "-XX:+HeapDumpOnOutOfMemoryError\n"
    "-XX:+ExitOnOutOfMemoryError\n"
)
JAVA_ENVIRONMENT_IGNORED = {
    "CLASSPATH", "PYTHONPATH", "PYTHONHOME", "JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS",
    "JDK_JAVA_OPTIONS", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "all_proxy", "no_proxy",
}


def catalogs(parameters):
    """Validate the native catalog JSON and return rendered catalog files."""
    raw = content(parameters, "presto-catalogs", DEFAULT_CATALOGS)

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ConfigurationError("Duplicate catalog or property")
            result[key] = value
        return result

    try:
        values = json.loads(raw, object_pairs_hook=unique)
    except Exception:
        raise ConfigurationError("Catalogs must be a JSON object of catalog names and property objects")
    if not isinstance(values, dict) or len(values) > 128:
        raise ConfigurationError("Invalid catalog inventory")
    for name, props in values.items():
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]*", name):
            raise ConfigurationError("Invalid catalog name")
        if not isinstance(props, dict):
            raise ConfigurationError("Each catalog must be a property object: " + name)
        validate_properties(props, "presto-catalogs")
        if not props.get("connector.name"):
            raise ConfigurationError("Each catalog requires connector.name: " + name)
    if not isinstance(values.get("tpch"), dict) or values["tpch"].get("connector.name") != "tpch":
        raise ConfigurationError("The tpch catalog is required by the service check")
    return {name + ".properties": render_properties(props) for name, props in values.items()}


def java_version_parts(text):
    first = next((line for line in text.splitlines() if line.strip()), "")
    match = re.search(r'version "([^"]+)"', first)
    if not match:
        raise ValueError("Unrecognized Java version output")
    version = match.group(1)
    if version.startswith("1."):
        fields = version.split(".")
        if len(fields) < 2 or not fields[1].isdigit():
            raise ValueError("Unrecognized Java version output")
        major = int(fields[1])
    else:
        lead = re.match(r"(\d+)", version)
        if not lead:
            raise ValueError("Unrecognized Java version output")
        major = int(lead.group(1))
    return version, major


def java_environment():
    return {key: value for key, value in os.environ.items() if key not in JAVA_ENVIRONMENT_IGNORED}


def java_version(binary):
    completed = subprocess.run(
        [str(binary), "-version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        timeout=30, check=False, universal_newlines=True, env=java_environment(),
    )
    if completed.returncode != 0:
        raise ValueError("Presto Java version command failed")
    return java_version_parts(completed.stdout or "")


def java_home_path(value):
    if (not isinstance(value, str)
            or not re.fullmatch(r"/usr/lib/jvm/[A-Za-z0-9][A-Za-z0-9._-]*", value)):
        raise ValueError("Presto java_home must be a directory under /usr/lib/jvm")
    try:
        resolved = Path(value).resolve()
        resolved.relative_to(JVM_ROOT.resolve())
    except (OSError, ValueError):
        raise ValueError("Presto java_home must stay under /usr/lib/jvm")
    if not (resolved / "bin" / "java").is_file():
        raise ValueError("Presto java_home has no bin/java")
    return resolved


def jdk_info(java_home=None):
    explicit = bool(java_home)
    if explicit:
        candidates = [java_home_path(java_home)]
    else:
        candidates, seen = [], set()
        try:
            entries = sorted(JVM_ROOT.iterdir(), key=lambda path: (0 if "17" in path.name else 1, path.name))
        except OSError:
            entries = []
        root = JVM_ROOT.resolve()
        for entry in entries:
            try:
                resolved = entry.resolve()
                resolved.relative_to(root)
            except (OSError, ValueError):
                continue
            if resolved in seen or not (resolved / "bin" / "java").is_file():
                continue
            seen.add(resolved)
            candidates.append(resolved)
    last_error = None
    for candidate in candidates:
        binary = candidate / "bin" / "java"
        try:
            version, major = java_version(binary)
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            last_error = error
            continue
        if major != 17:
            last_error = ValueError("Java major version is %d" % major)
            continue
        return {
            "java_home": str(candidate),
            "java_binary": str(binary),
            "version": version,
            "major": major,
        }
    if explicit and last_error is not None:
        raise ValueError("Presto 0.300 requires a Java 17 runtime at java_home: %s" % last_error)
    raise ValueError("Presto 0.300 package requires a Java 17 runtime under /usr/lib/jvm")

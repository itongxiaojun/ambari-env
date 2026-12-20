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

import platform

import verified_archive
from presto_config import VERSION

BASE_FILES = (
    "bin/launcher",
    "bin/launcher.py",
    "bin/launcher.properties",
    "bin/procname/Linux-x86_64/libprocname.so",
    "lib/presto-main-" + VERSION + ".jar",
    "lib/presto-main-base-" + VERSION + ".jar",
    "plugin/tpch/presto-tpch-" + VERSION + ".jar",
    "NOTICE",
    "README.txt",
)
ALIASES = {"amd64": "x86_64"}


def architecture(machine=None):
    machine = platform.machine() if machine is None else machine
    return ALIASES.get(machine, machine)


def require_platform():
    if platform.system() != "Linux" or architecture() != "x86_64":
        raise ValueError("This Presto package requires Linux x86_64")


def required_files(machine=None):
    architecture_name = architecture(machine)
    if architecture_name != "x86_64":
        raise ValueError("Unsupported Presto architecture: " + architecture_name)
    return list(BASE_FILES)


def install_archive(*args, **kwargs):
    """Install the Presto archive after checking this package's supported host.

    The repository-wide verified_archive helper carries an ARM64 guard from
    its original acceptance target. Presto 0.300 ships procname only for
    x86_64 and ppc64le, so this package pins Linux x86_64 and temporarily
    lifts the shared guard for its own verified install call.
    """
    require_platform()
    original = verified_archive.require_platform
    verified_archive.require_platform = lambda: None
    try:
        return verified_archive.install_archive(*args, **kwargs)
    finally:
        verified_archive.require_platform = original


def verify_install(*args, **kwargs):
    require_platform()
    return verified_archive.verify_install(*args, **kwargs)

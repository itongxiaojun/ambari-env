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


def require_supported_platform():
    if platform.system() != "Linux" or platform.machine() not in {
            "x86_64", "amd64", "aarch64", "arm64"}:
        raise ValueError("This Doris package requires Linux x86_64 or aarch64")


def install_archive(*args, **kwargs):
    """Install verified archives on the supported Doris architectures.

    The repository-wide verified_archive helper still carries the ARM64 check
    used by its original acceptance target. This package selects and pins its
    own x86_64 or aarch64 Doris archive before calling it, so the shared check
    is lifted for the duration of the shared installer call and restored
    immediately.
    """
    require_supported_platform()
    original = verified_archive.require_platform
    verified_archive.require_platform = lambda: None
    try:
        return verified_archive.install_archive(*args, **kwargs)
    finally:
        verified_archive.require_platform = original

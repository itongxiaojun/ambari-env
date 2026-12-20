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
import json
import os
import tempfile
from pathlib import Path

CONFIG = Path("/etc/milvus/configs/milvus.yaml")
DROPIN = Path("/etc/systemd/system/milvus.service.d/ambari.conf")
GLOG = Path("/etc/milvus/configs/glog.conf")
EMBED_ETCD = Path("/etc/milvus/configs/embedEtcd.yaml")
MARKER = Path("/etc/milvus/ambari/started.json")


def digest(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def main():
    marker = {
        "schema_version": 1,
        "service": "milvus",
        "config_sha256": digest(CONFIG),
        "dropin_sha256": digest(DROPIN),
        "glog_sha256": digest(GLOG),
        "embed_etcd_sha256": digest(EMBED_ETCD),
    }
    descriptor, temporary = tempfile.mkstemp(prefix=".started-", dir=str(MARKER.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(marker, output, sort_keys=True)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, 0o640)
        os.replace(temporary, str(MARKER))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


if __name__ == "__main__":
    main()

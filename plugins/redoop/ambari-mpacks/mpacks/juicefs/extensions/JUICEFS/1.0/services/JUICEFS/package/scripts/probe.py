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
import sys
import uuid
from pathlib import Path


def emit(record):
    sys.stdout.write(json.dumps(record, sort_keys=True))
    sys.stdout.flush()


def main():
    record = {"schema_version": 1, "execution_id": "", "outcome": "UNRESOLVED",
              "stage": "arguments", "mount_point": "", "directory": "", "file": "",
              "sha256": "", "cleanup": False}
    created_directory = False
    created_file = False
    if len(sys.argv) != 3:
        emit(record)
        return 1
    mount_point = Path(sys.argv[1])
    execution_id = sys.argv[2]
    record["execution_id"] = execution_id
    record["mount_point"] = str(mount_point)
    try:
        if str(uuid.UUID(execution_id)) != execution_id:
            raise ValueError("Non-canonical execution identity")
        directory = mount_point / ("ambari-mpack-juicefs-check-" + execution_id)
        file_path = directory / "probe"
        expected = ("ambari-mpack-juicefs:" + execution_id + "\n").encode("utf-8")
        record["directory"] = str(directory)
        record["file"] = str(file_path)
        record["stage"] = "create"
        if not mount_point.is_dir():
            raise ValueError("Mount point is not a directory")
        os.mkdir(str(directory), 0o700)
        created_directory = True
        record["stage"] = "write"
        descriptor = os.open(str(file_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        created_file = True
        with os.fdopen(descriptor, "wb") as output:
            output.write(expected)
            output.flush()
            os.fsync(output.fileno())
        record["stage"] = "read"
        observed = file_path.read_bytes()
        if observed != expected:
            raise ValueError("Probe content differs from the owned request")
        record["sha256"] = hashlib.sha256(observed).hexdigest()
        record["stage"] = "verified"
        record["outcome"] = "APPLIED"
    except Exception as error:
        record["outcome"] = "UNRESOLVED"
        record["error_type"] = type(error).__name__
        if record["stage"] != "verified":
            record["stage"] = record["stage"] if record["stage"] in {
                "create", "write", "read"} else "arguments"
    finally:
        cleanup = True
        try:
            if created_file:
                os.unlink(record["file"])
        except OSError:
            cleanup = False
        try:
            if created_directory:
                os.rmdir(record["directory"])
        except OSError:
            cleanup = False
        record["cleanup"] = cleanup
        if not cleanup:
            record["outcome"] = "UNRESOLVED"
            record["stage"] = "cleanup"
    emit(record)
    return 0 if record["outcome"] == "APPLIED" and record["cleanup"] else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as error:
        emit({"schema_version": 1, "execution_id": "", "outcome": "UNRESOLVED",
              "stage": "arguments", "mount_point": "", "directory": "", "file": "",
              "sha256": "", "cleanup": False, "error_type": type(error).__name__})
        raise SystemExit(1)

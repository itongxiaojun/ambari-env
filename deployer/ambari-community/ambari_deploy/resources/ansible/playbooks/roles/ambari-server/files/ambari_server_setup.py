"""
Licensed to the Apache Software Foundation (ASF) under one
or more contributor license agreements.  See the NOTICE file
distributed with this work for additional information
regarding copyright ownership.  The ASF licenses this file
to you under the Apache License, Version 2.0 (the
"License"); you may not use this file except in compliance
with the License.  You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
"""

import os
import runpy
import sys

AMBARI_SERVER_SCRIPT = "/usr/sbin/ambari-server.py"
AMBARI_SERVER_BIN = os.path.dirname(AMBARI_SERVER_SCRIPT)
AMBARI_SERVER_LIB = "/usr/lib/ambari-server/lib"
AMBARI_CONF_DIR = "/etc/ambari-server/conf"
DATABASE_PASSWORD_ENV = "AMBARI_DEPLOY_DATABASE_PASSWORD"


def main(arguments=None):
    password = os.environ.pop(DATABASE_PASSWORD_ENV, "")
    if not password:
        raise RuntimeError(f"{DATABASE_PASSWORD_ENV} is not set")
    if "\x00" in password:
        raise RuntimeError("The database password contains a null byte")
    if not os.path.isdir(AMBARI_SERVER_LIB):
        raise RuntimeError(f"Ambari Server library is missing: {AMBARI_SERVER_LIB}")

    arguments = sys.argv[1:] if arguments is None else arguments
    for path in (AMBARI_SERVER_BIN, AMBARI_SERVER_LIB):
        if path not in sys.path:
            sys.path.insert(0, path)
    os.environ.setdefault("AMBARI_CONF_DIR", AMBARI_CONF_DIR)
    sys.argv = [
        AMBARI_SERVER_SCRIPT,
        *arguments,
        f"--databasepassword={password}",
    ]
    runpy.run_path(AMBARI_SERVER_SCRIPT, run_name="__main__")


if __name__ == "__main__":
    main()

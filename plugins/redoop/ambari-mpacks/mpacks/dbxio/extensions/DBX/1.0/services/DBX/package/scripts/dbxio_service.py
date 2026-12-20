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

from resource_management.core.exceptions import Fail
from resource_management.libraries.script.script import Script

from managed_service_v2 import ManagedServiceV2


class DbxioService(ManagedServiceV2):
    service = "dbx"
    topology_fields = {"server_host": ("dbx_server_hosts", True, False)}
    install_timeout = 7200

    def observe(self, action, publish=True):
        config = Script.get_config()
        command = config.get("commandParams") or {}
        missing = [
            name for name in ("mpack_definition_snapshot", "mpack_execution_id")
            if name not in command
        ]
        if missing:
            raise Fail(
                "This DBX definition requires the Ambari management pack execution "
                "protocol: missing " + ", ".join(missing)
            )
        return super(DbxioService, self).observe(action, publish)

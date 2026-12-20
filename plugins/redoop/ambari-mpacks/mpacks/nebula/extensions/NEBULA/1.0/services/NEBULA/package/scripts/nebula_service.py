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


class NebulaService(ManagedServiceV2):
    service = "nebula"
    topology_fields = {
        "metad_hosts": ("nebula_metad_hosts", False, False),
        "storaged_hosts": ("nebula_storaged_hosts", False, False),
        "graphd_hosts": ("nebula_graphd_hosts", False, False),
    }

    def observe(self, action, publish=True):
        command = Script.get_config().get("commandParams", {}) or {}
        missing = [key for key in ("mpack_definition_snapshot", "mpack_execution_id")
                   if key not in command]
        if missing:
            raise Fail("This NEBULA definition requires the Ambari management pack execution "
                       "protocol: " + ", ".join(missing))
        return ManagedServiceV2.observe(self, action, publish)

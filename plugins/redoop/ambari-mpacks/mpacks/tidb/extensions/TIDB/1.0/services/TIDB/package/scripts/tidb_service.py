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


class TidbService(ManagedServiceV2):
    service = "tidb"
    topology_fields = {
        "pd_hosts": ("tidb_pd_hosts", False, False),
        "tikv_hosts": ("tikv_hosts", False, False),
        "tidb_hosts": ("tidb_hosts", False, False),
    }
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
                "This TIDB definition requires the Ambari management pack execution "
                "protocol: missing " + ", ".join(missing)
            )
        return super(TidbService, self).observe(action, publish)

    def install(self, env):
        if Script.get_config().get("repositoryFile"):
            Script.repository_util.create_repo_files()
        self.install_packages(env)
        self.observe("install")
